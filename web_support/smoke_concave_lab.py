"""Exercise the laboratory from an offline ZIP and a standalone file:// document."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import tempfile
import zipfile

from web_support.offline import ROOT, bundle
from web_support.export_concave_lab import export as export_standalone
from web_support.smoke_offline import local_server


def run_concave_lab_checks(page, base, output, report, *, entry_url=None):
    """Check physical distinctions and state persistence in the bundled lab.

    Kept separate so the same checks can run against a checkout during targeted
    development. The caller owns request blocking and page-error collection.
    """
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    checks = report.setdefault("checks", {})

    def settled():
        page.wait_for_function(
            "document.body.dataset.ready === 'true' && "
            "document.body.dataset.rendering === 'false'",
            timeout=60000,
        )
        assert page.locator("#error").is_hidden(), page.locator("#error").inner_text()

    def metrics():
        element = page.locator("#metrics")
        values = {key: float(element.get_attribute("data-" + key))
                  for key in ("direct", "diffuse", "emission")}
        assert all(math.isfinite(value) and value >= 0 for value in values.values()), values
        return values

    def scenario(value):
        page.locator("#scenario").select_option(value)
        settled()
        return metrics()

    def exported(name):
        with page.expect_download() as downloaded:
            page.locator("#export-state").click()
        path = output / name
        downloaded.value.save_as(path)
        packet = json.loads(path.read_bytes())
        assert packet["schema"] == "keum.concave-atmosphere.v1"
        for key in ("parameters", "display", "gas", "results"):
            assert isinstance(packet[key], dict), key
        return path, packet

    previous_viewport = page.viewport_size
    page.goto(entry_url or (base + "/demos/concave-lab.html"))
    settled()
    assert page.locator("#diagnostics").inner_text().strip()
    assert page.locator("#explanation").inner_text().strip()

    clear = scenario("clear")
    assert clear["direct"] > 0, clear
    overcast = scenario("overcast")
    assert overcast["direct"] < 0.1 * clear["direct"], (clear, overcast)
    assert overcast["diffuse"] > 0, overcast
    checks["concave_lab_cloud_blocks_direct_but_preserves_diffuse"] = "passed"

    night = scenario("night")
    assert night["direct"] <= 1e-12, night
    checks["concave_lab_exterior_night_geometric_shadow"] = "passed"

    scenario("concave")
    assert page.locator("#geometry").input_value() == "concave"
    page.locator("#occultor").uncheck()
    page.locator("#sunEnabled").check()
    settled()
    concave = metrics()
    assert concave["direct"] > 0, concave
    checks["concave_lab_empty_cavity_has_visible_source"] = "passed"

    scenario("clear")
    page.locator("#geometry").select_option("inversion")
    settled()
    page.locator("#compare").click()
    page.wait_for_function(
        "(() => { const value = document.getElementById('comparison').dataset.error; "
        "return value !== undefined && value !== '' && Number.isFinite(Number(value)); })()",
        timeout=60000,
    )
    error = float(page.locator("#comparison").get_attribute("data-error"))
    assert 0 <= error <= 1e-10, error
    assert page.locator("#comparison").inner_text().strip()
    checks["concave_lab_inversion_preserves_physical_predictions"] = "passed"

    path, saved = exported("concave-lab-state.json")
    saved_geometry = page.locator("#geometry").input_value()
    scenario("night")
    page.locator("#import-state").set_input_files(str(path))
    settled()
    assert page.locator("#geometry").input_value() == saved_geometry
    _, restored = exported("concave-lab-roundtrip.json")
    for key in ("parameters", "display", "gas"):
        assert restored[key] == saved[key], (key, saved[key], restored[key])
    checks["concave_lab_export_import_preserves_model_and_display"] = "passed"

    page.locator("#import-state").set_input_files({
        "name": "invalid-lab.json", "mimeType": "application/json",
        "buffer": b'{"schema":"not-a-keum-laboratory"}',
    })
    page.locator("#error").wait_for(state="visible")
    assert page.locator("#geometry").input_value() == saved_geometry
    _, after_rejection = exported("concave-lab-rejected-import-state.json")
    for key in ("parameters", "display", "gas"):
        assert after_rejection[key] == saved[key], (key, saved[key], after_rejection[key])
    page.locator("#import-state").set_input_files(str(path))
    settled()
    checks["concave_lab_wrong_schema_rejected_without_state_loss"] = "passed"
    page.screenshot(path=str(output / "concave-lab.png"), full_page=True)

    page.set_viewport_size({"width": 360, "height": 900})
    settled()
    page.wait_for_function("document.documentElement.scrollWidth <= window.innerWidth + 1")
    assert page.locator("#export-state").is_visible()
    assert page.locator("#geometry").is_visible()
    page.screenshot(path=str(output / "concave-lab-mobile.png"), full_page=True)
    checks["concave_lab_mobile_360_without_horizontal_overflow"] = "passed"
    if previous_viewport:
        page.set_viewport_size(previous_viewport)
    report["concave_lab"] = {
        "clear": clear, "overcast": overcast, "night": night, "concave": concave,
        "inversion_max_absolute_error": error,
        "metric_units": {"direct": "normalized_flux_fraction",
                         "diffuse": "normalized_flux_fraction",
                         "emission": "line_radiance_W_m-2_sr-1"},
        "export_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "scope": "Numerical and UI behavior under declared assumptions; no empirical validation.",
    }


def run(output, browser_path=None):
    from playwright.sync_api import sync_playwright
    output = Path(output).resolve()
    if not output.is_relative_to(ROOT / "build"):
        raise ValueError("Smoke output must be under build/")
    output.mkdir(parents=True, exist_ok=True)
    report = {
        "schema": "keum.concave-lab-browser-smoke.v1", "status": "running",
        "checks": {}, "runs": {}, "external_requests": [], "page_errors": [],
        "scope": "Declared numerical and UI behavior in an offline archive and file:// HTML; no empirical validation.",
    }
    try:
        with tempfile.TemporaryDirectory(dir=output) as temp:
            temp = Path(temp)
            report["archive"] = bundle(temp / "atlas.zip")
            with zipfile.ZipFile(temp / "atlas.zip") as archive:
                archive.extractall(temp / "atlas")
            standalone = ROOT / "build/concave-lab/concave-atmosphere-lab.html"
            report["standalone"] = export_standalone(standalone, force=True)
            manifest = json.loads(standalone.with_suffix(".manifest.json").read_bytes())
            for name, metadata in manifest["inputs"].items():
                assert hashlib.sha256((temp / "atlas" / name).read_bytes()).hexdigest() == metadata["sha256"], name
            report["checks"]["archive_and_standalone_bind_the_same_source_bytes"] = "passed"
            report["standalone_input_binding_sha256"] = manifest["input_binding_sha256"]
            with local_server(temp / "atlas") as base, sync_playwright() as playwright:
                options = {"headless": True}
                if browser_path:
                    options["executable_path"] = browser_path
                with playwright.chromium.launch(**options) as browser:
                    report["browser_version"] = browser.version
                    for label, entry in (
                        ("offline_archive", base + "/demos/concave-lab.html"),
                        ("standalone_file", standalone.as_uri()),
                    ):
                        current = {"checks": {}}
                        report["runs"][label] = current
                        context = browser.new_context(viewport={"width": 1440, "height": 1000},
                                                      accept_downloads=True)

                        def route(request, *, current_label=label, current_entry=entry):
                            url = request.request.url
                            local = (url.startswith(base + "/") if current_label == "offline_archive"
                                     else url == current_entry)
                            if local or url.startswith(("data:", "blob:")):
                                request.continue_()
                            else:
                                report["external_requests"].append({"run": current_label, "url": url})
                                request.abort()

                        context.route("**/*", route)
                        page = context.new_page()
                        page.on("pageerror", lambda error, current_label=label:
                                report["page_errors"].append({"run": current_label, "error": str(error)}))
                        run_concave_lab_checks(page, base, output / label, current, entry_url=entry)
                        context.close()
                    for key in ("clear", "overcast", "night", "concave"):
                        first = report["runs"]["offline_archive"]["concave_lab"][key]
                        second = report["runs"]["standalone_file"]["concave_lab"][key]
                        assert first == second, (key, first, second)
                    report["checks"]["file_document_matches_archive_model_results"] = "passed"
                    assert not report["external_requests"], report["external_requests"]
                    assert not report["page_errors"], report["page_errors"]
                    report["checks"]["no_external_requests_or_page_errors"] = "passed"
                    report["status"] = "passed"
    except Exception as error:
        report["status"] = "failed"
        report["error"] = {"type": type(error).__name__, "message": str(error)}
    for label, current in report["runs"].items():
        for name, status in current["checks"].items():
            report["checks"][label + "/" + name] = status
    report["artifacts"] = {
        str(path.relative_to(output)): {"bytes": path.stat().st_size,
                                       "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        for path in sorted(output.rglob("*")) if path.is_file() and path.name != "report.json"
    }
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: report[key] for key in ("status", "checks", "external_requests", "page_errors")},
                     ensure_ascii=False))
    return int(report["status"] != "passed")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/concave-smoke")
    parser.add_argument("--browser", help="Optional installed Chromium executable for local validation")
    args = parser.parse_args(argv)
    return run(args.output, args.browser)


if __name__ == "__main__":
    raise SystemExit(main())
