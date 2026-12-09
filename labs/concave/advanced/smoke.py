"""Real Chromium smoke for the standalone viewer and its local Python API.

Requires a previously computed, current-source-bound gallery and Playwright's
Chromium. It never substitutes synthetic spectra or a mocked solver. Example:
python -m labs.concave.advanced.smoke --gallery build/atmosphere/gallery.json
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import threading

from .coupled import ROOT
from .server import make_server, strict_json
from .settings import PRESETS


def _validate_inputs(packet, standalone=None, *, allow_partial_gallery=False):
    """Require both browser entry points to represent the same current inputs.

    A caller-supplied standalone document must not bypass the exporter's source
    checks or silently exercise an older viewer while the HTTP page uses new code.
    This preflight does not replace the real browser checks below.
    """
    from .viewer import render_viewer, validate_gallery

    packet = validate_gallery(packet)
    if not allow_partial_gallery:
        missing = sorted(set(PRESETS) - set(packet["results"]))
        if missing:
            raise ValueError("Full smoke requires every saved scenario; missing: " + ", ".join(missing))
        if not packet.get("components"):
            raise ValueError("Full smoke requires computed gallery components; use --allow-partial-gallery only for preliminary checks")
    rendered, metadata = render_viewer(packet)
    if standalone is not None and Path(standalone).read_bytes() != rendered:
        raise ValueError("Supplied standalone HTML does not match the current viewer and input gallery")
    return packet, metadata


@contextmanager
def _server(root):
    server = make_server(0, root=root)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        worker.join(timeout=10)
        server.server_close()
        server.laboratory_jobs.close()


def _download(page, output):
    with page.expect_download() as downloaded:
        page.locator("#export-button").click()
    downloaded.value.save_as(output)
    value = json.loads(output.read_text())
    assert value["schema"] == "keum.atmosphere-experiment.v2"
    assert value["status"] == "completed"
    assert value["diagnostics"]["source_unchanged_during_run"] is True
    return value


def _ready(page):
    page.wait_for_function("document.documentElement.dataset.ready === 'true'", timeout=60000)
    assert page.locator("#notice.error:not([hidden])").count() == 0, page.locator("#notice").inner_text()
    assert page.locator("#export-button").is_enabled()


def _checks(page, entry, output, report, *, live, require_components, run_api, expected_cases, expected_packet):
    output.mkdir(parents=True, exist_ok=True)
    checks = report.setdefault("checks", {})
    page.goto(entry, wait_until="load")
    _ready(page)
    assert page.locator("#compute-button").is_enabled() is live
    checks["correct_offline_or_live_mode"] = "passed"

    initial = _download(page, output/"initial.json")
    assert page.locator("#spectrum-chart path").count() >= 2
    assert page.locator("#metric-direct").inner_text() != "—"
    assert page.locator("#metric-diffuse").inner_text() != "—"
    checks["physical_result_and_spectral_series_rendered"] = "passed"

    options = page.locator("#case option:not([disabled])").evaluate_all("els=>els.map(e=>e.value)")
    displayed = []
    for key in options:
        # A live page also offers presets that were not stored in a partial
        # gallery; only verify saved results here, not silently calculate them.
        page.locator("#case").select_option(key)
        if "ещё нет результата" in page.locator("#notice").inner_text():
            continue
        item = _download(page, output/f"case-{key}.json")
        assert item["parameters"]["case"] == key
        displayed.append(key)
    assert set(displayed) == set(expected_cases), {"expected": sorted(expected_cases), "displayed": sorted(displayed)}
    report["saved_cases_checked"] = displayed
    checks["saved_scenarios_select_and_export"] = "passed"
    page.locator("#case").select_option(initial["parameters"]["case"])

    for tab in ("spectrum", "chemistry", "space", "checks"):
        page.locator(f'[data-tab="{tab}"]').click()
        assert page.locator(f"#panel-{tab}").is_visible()
        assert page.locator('[data-tab][aria-selected="true"]').count() == 1
        page.screenshot(path=str(output/f"tab-{tab}.png"), full_page=True)
    for chart in ("chemistry-chart", "photolysis-chart", "emission-chart"):
        # Zero physical emission is allowed, but must be an explicit empty-state
        # label rather than a blank or failed chart.
        assert page.locator(f"#{chart} path, #{chart} .chart-empty").count() > 0, chart
    assert page.locator("#budget-table tbody tr").count() > 0
    assert page.locator("#resolution-details dd").count() >= 5
    assert page.locator("#warnings li").count() > 0
    checks["all_result_tabs_charts_and_diagnostics_populated"] = "passed"

    if require_components:
        for chart in ("ionosphere-chart", "refraction-chart"):
            assert page.locator(f"#{chart} path").count() > 0, chart
        page.locator('[data-tab="space"]').click()
        before = page.locator("#cloud-canvas").evaluate("canvas=>canvas.toDataURL()")
        assert page.locator("#cloud-frame").get_attribute("max") != "0"
        page.locator("#cloud-frame").evaluate("e=>{e.value=e.max;e.dispatchEvent(new Event('input',{bubbles:true}));}")
        after = page.locator("#cloud-canvas").evaluate("canvas=>canvas.toDataURL()")
        assert before != after, "Cloud advection did not change its rendered computed field"
        assert page.locator("#mc-context").inner_text() not in ("", "—")
        checks["ionosphere_refraction_cloud_frames_and_mc_rendered"] = "passed"
        flux_image = page.locator("#mc-canvas").evaluate("canvas=>canvas.toDataURL()")
        page.locator("#mc-view").select_option("relative_error")
        assert page.locator("#mc-canvas").get_attribute("data-mode") == "relative_error"
        assert page.locator("#mc-canvas").evaluate("canvas=>canvas.toDataURL()") != flux_image
        assert "%" in page.locator("#mc-range-label").inner_text()
        assert "без траекторий" in page.locator("#mc-statistics").inner_text()
        assert "Нет зарегистрированных траекторий" in page.locator("#mc-legend").inner_text()
        assert "не ошибка физической модели" in page.locator("#mc-uncertainty-note").inner_text()
        page.screenshot(path=str(output/"mc-relative-standard-error.png"), full_page=True)
        page.locator("#mc-view").select_option("flux")
        checks["mc_uncertainty_mode_and_unsampled_legend_rendered"] = "passed"

    saved = _download(page, output/"before-import.json")
    malformed = json.loads(json.dumps(saved))
    malformed["radiation"].pop("budget", None)
    rejected_inputs = [b'{"schema":"invalid"}', b'{"schema":', json.dumps(malformed).encode()]
    bad_case = json.loads(json.dumps(expected_packet))
    first_case = next(iter(bad_case["results"]))
    bad_case["results"][first_case]["parameters"]["case"] = "night" if first_case != "night" else "clear"
    rejected_inputs.append(json.dumps(bad_case).encode())
    if "components" in expected_packet:
        bad_components = json.loads(json.dumps(expected_packet))
        bad_components["components"]["source_binding"]["sha256"] = "0" * 64
        rejected_inputs.append(json.dumps(bad_components).encode())
    if "coupled" in expected_packet.get("validation", {}):
        for field, invalid in (("source_binding", {"sha256": "0" * 64}), ("source_unchanged_during_study", False)):
            bad_refinement = json.loads(json.dumps(expected_packet))
            bad_refinement["validation"]["coupled"][field] = invalid
            rejected_inputs.append(json.dumps(bad_refinement).encode())
    for index, raw in enumerate(rejected_inputs):
        page.locator("#import-file").set_input_files({"name": f"invalid-{index}.json",
                                                     "mimeType": "application/json", "buffer": raw})
        page.locator("#notice.error").wait_for(state="visible")
        after_rejection = _download(page, output/f"after-rejected-{index}.json")
        assert after_rejection == saved, "Rejected import altered the active experiment"
    checks["invalid_json_rejected_without_state_loss"] = "passed"
    report["invalid_import_cases_checked"] = len(rejected_inputs)
    page.locator("#import-file").set_input_files(str(output/"before-import.json"))
    page.wait_for_function("document.getElementById('notice').textContent.includes('импортирован')")
    restored = _download(page, output/"roundtrip.json")
    assert restored == saved
    checks["export_import_roundtrip_preserves_complete_experiment"] = "passed"

    # Exercise browser sanitization and validity on real controls, without
    # fabricating an imported physical result or performing a mocked API call.
    checked_controls = []
    for control, value in (("sun-angle", "-89.123456"), ("sun-angle", "89.654321"),
                           ("cloud-water", "0.789123"), ("aerosol", "2.987654"),
                           ("duration", "1.75"), ("step", "0.25"),
                           ("uv-step", "0.6789"), ("visible-step", "1.2345"),
                           ("surface-altitude", "123.456")):
        observed = page.locator(f"#{control}").evaluate(
            "(e,v)=>{e.value=v;e.dispatchEvent(new Event('input',{bubbles:true}));return {value:e.value,valid:e.validity.valid};}", value)
        assert observed == {"value": value, "valid": True}, {"control": control, **observed}
        checked_controls.append({"control": control, "value": value})
    report["fractional_controls_checked"] = checked_controls
    checks["full_domain_fractional_controls_preserved"] = "passed"
    page.locator("#case").select_option(initial["parameters"]["case"])

    if run_api:
        page.locator("#case").select_option("clear")
        for control, value in (("duration", "0"), ("step", "60"), ("uv-step", "20"), ("visible-step", "25")):
            page.locator(f"#{control}").evaluate("(e,value)=>{e.value=value;e.dispatchEvent(new Event('input',{bubbles:true}));}", value)
        page.locator("#streams").select_option("4")
        for control, value in (("sun-angle", "35.125"), ("cloud-water", "0"), ("aerosol", "0.05")):
            page.locator(f"#{control}").evaluate("(e,value)=>{e.value=value;e.dispatchEvent(new Event('input',{bubbles:true}));}", value)
        page.locator("#compute-button").click()
        page.wait_for_function("document.getElementById('progress').hidden && !document.getElementById('compute-button').disabled", timeout=180000)
        assert "Расчёт завершён" in page.locator("#notice").inner_text(), page.locator("#notice").inner_text()
        actual = _download(page, output/"live-api-result.json")
        assert actual["parameters"]["solar_elevation_deg"] == 35.125
        assert actual["parameters"]["duration_s"] == 0
        assert actual["parameters"]["n_streams"] == 4
        assert actual["parameters"]["uv_step_nm"] == 20
        assert actual["diagnostics"]["source_unchanged_during_run"] is True
        assert actual["history"][-1]["surface_direct_W_m2"] > 0
        report["live_source_binding_sha256"] = actual["source_binding"]["sha256"]
        checks["real_local_api_duration_zero_job_completed"] = "passed"

    page.set_viewport_size({"width": 360, "height": 900})
    report["mobile_layout"] = {}
    for tab in ("spectrum", "chemistry", "space", "checks"):
        page.locator(f'[data-tab="{tab}"]').click()
        layout = page.evaluate("""() => ({
            viewport_width: window.innerWidth,
            document_width: document.documentElement.scrollWidth,
            overflow_elements: [...document.querySelectorAll('body *')].flatMap(element => {
                const rect = element.getBoundingClientRect();
                if (!rect.width || rect.right <= window.innerWidth + 1) return [];
                return [{tag: element.tagName, id: element.id, class: element.className.baseVal ?? element.className,
                         left: rect.left, right: rect.right, width: rect.width}];
            }).slice(0, 30)
        })""")
        report["mobile_layout"][tab] = layout
        page.screenshot(path=str(output/f"mobile-360-{tab}.png"), full_page=True)
        assert layout["document_width"] <= layout["viewport_width"]+1, {"tab": tab, **layout}
    page.locator('[data-tab="spectrum"]').click()
    page.screenshot(path=str(output/"mobile-360.png"), full_page=True)
    checks["mobile_360_without_horizontal_overflow"] = "passed"


def run(gallery, output, standalone=None, browser_path=None, skip_api=False,
        allow_partial_gallery=False):
    from playwright.sync_api import sync_playwright
    from .viewer import export_viewer

    output, gallery = Path(output).resolve(), Path(gallery).resolve()
    if not output.is_relative_to(ROOT/"build"):
        raise ValueError("Smoke output must be under build/")
    output.mkdir(parents=True, exist_ok=True)
    report = {"schema": "keum.atmosphere-browser-smoke.v2", "status": "running",
              "runs": {}, "external_requests": [], "page_errors": [], "console_errors": [],
              "scope": "Actual Chromium UI, file:// offline document, and optional real local Python API; no empirical atmospheric validation"}
    try:
        report["input_gallery_sha256"] = hashlib.sha256(gallery.read_bytes()).hexdigest()
        packet, preflight = _validate_inputs(strict_json(gallery.read_bytes()), standalone,
                                             allow_partial_gallery=allow_partial_gallery)
        report["source_binding_sha256"] = preflight["source_binding_sha256"]
        report["expected_cases"] = sorted(packet["results"])
        report["preflight"] = {"current_source_binding": "passed", "matched_standalone": "passed",
                               "full_gallery_required": not allow_partial_gallery}
        require_components = not allow_partial_gallery
        if standalone is None:
            standalone = output/"atmosphere-standalone.html"
            export_viewer(gallery, standalone, force=True)
        standalone = Path(standalone).resolve()
        report["standalone_sha256"] = hashlib.sha256(standalone.read_bytes()).hexdigest()
        with tempfile.TemporaryDirectory(dir=output) as temp:
            root = Path(temp)
            (root/"demos").mkdir()
            for name in ("atmosphere-lab.html", "atmosphere-lab.css", "atmosphere-lab.mjs"):
                shutil.copyfile(ROOT/"demos"/name, root/"demos"/name)
            shutil.copyfile(gallery, root/"demos"/"atmosphere-gallery.json")
            with _server(root) as base, sync_playwright() as playwright:
                options = {"headless": True}
                if browser_path:
                    options["executable_path"] = browser_path
                with playwright.chromium.launch(**options) as browser:
                    report["browser_version"] = browser.version
                    for label, entry, live in (("standalone_file", standalone.as_uri(), False),
                                               ("hosted_api", base+"/demos/atmosphere-lab.html", True)):
                        current = {"checks": {}}
                        report["runs"][label] = current
                        context = browser.new_context(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
                        def intercept(route, *, label=label, entry=entry):
                            url = route.request.url
                            allowed = (url.startswith(base+"/") if label == "hosted_api" else url == entry)
                            if allowed or url.startswith(("data:", "blob:")):
                                route.continue_()
                            else:
                                report["external_requests"].append({"run": label, "url": url})
                                route.abort()
                        context.route("**/*", intercept)
                        page = context.new_page()
                        page.on("pageerror", lambda error, label=label: report["page_errors"].append({"run": label, "error": str(error)}))
                        page.on("console", lambda message, label=label: report["console_errors"].append({"run": label, "error": message.text}) if message.type == "error" else None)
                        _checks(page, entry, output/label, current, live=live,
                                require_components=require_components, run_api=live and not skip_api,
                                expected_cases=packet["results"], expected_packet=packet)
                        context.close()
        assert not report["external_requests"], report["external_requests"]
        assert not report["page_errors"], report["page_errors"]
        assert not report["console_errors"], report["console_errors"]
        report["status"] = "passed"
    except Exception as error:
        report["status"] = "failed"
        report["error"] = {"type": type(error).__name__, "message": str(error)}
    report["artifacts"] = {str(path.relative_to(output)): {"bytes": path.stat().st_size,
                           "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                           for path in sorted(output.rglob("*")) if path.is_file() and path.name != "report.json"}
    (output/"report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n")
    print(json.dumps({key: report[key] for key in ("status", "runs", "external_requests", "page_errors", "console_errors", "error") if key in report}, ensure_ascii=False))
    return int(report["status"] != "passed")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gallery", type=Path, required=True)
    parser.add_argument("--standalone", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT/"build"/"atmosphere-smoke")
    parser.add_argument("--browser", help="Installed Chromium executable")
    parser.add_argument("--skip-api", action="store_true", help="Skip the live numerical job, retaining hosted-page checks")
    parser.add_argument("--allow-partial-gallery", action="store_true", help="Preliminary checks without all spatial/ionospheric components")
    args = parser.parse_args(argv)
    return run(args.gallery, args.output, args.standalone, args.browser,
               args.skip_api, args.allow_partial_gallery)


if __name__ == "__main__":
    raise SystemExit(main())
