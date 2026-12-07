"""Exercise the actual offline ZIP in Chromium while blocking all remote requests."""
import argparse
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import tempfile
import threading
import zipfile

from web_support.offline import ROOT, bundle
from serve import make_server


@contextmanager
def local_server(root):
    server = make_server(0, root=root)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:" + str(server.server_port)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


def run(output, browser_path=None):
    from playwright.sync_api import sync_playwright
    output = Path(output).resolve()
    if not output.is_relative_to(ROOT / "build"):
        raise ValueError("Smoke output must be under build/")
    output.mkdir(parents=True, exist_ok=True)
    report = {"schema": "keum.offline-browser-smoke.v1", "status": "running",
              "checks": {}, "external_requests": [], "page_errors": [],
              "scope": "Desktop WebGL and offline functionality; no headset or scientific validation."}
    try:
        with tempfile.TemporaryDirectory(dir=output) as temp:
            temp = Path(temp)
            report["archive"] = bundle(temp / "atlas.zip")
            with zipfile.ZipFile(temp / "atlas.zip") as archive:
                archive.extractall(temp / "atlas")
            expected = len(json.loads((temp / "atlas/data/catalog.json").read_bytes()))
            with local_server(temp / "atlas") as base, sync_playwright() as playwright:
                options = {"headless": True, "args": ["--use-gl=angle", "--use-angle=swiftshader",
                                                     "--enable-unsafe-swiftshader"]}
                if browser_path:
                    options["executable_path"] = browser_path
                with playwright.chromium.launch(**options) as browser:
                    report["browser_version"] = browser.version
                    context = browser.new_context(viewport={"width": 1440, "height": 1000})
                    def route(request):
                        if request.request.url.startswith(base + "/"):
                            request.continue_()
                        else:
                            report["external_requests"].append(request.request.url)
                            request.abort()
                    context.route("**/*", route)
                    page = context.new_page()
                    page.on("pageerror", lambda error: report["page_errors"].append(str(error)))
                    page.goto(base + "/")
                    page.wait_for_function("document.body.dataset.catalogReady === 'true'")
                    assert str(expected) in page.locator("#catalog-heading").inner_text()
                    assert page.locator("canvas").count() == 1
                    page.locator("#catalog-more").click()
                    assert page.locator("#catalog .entry").count() == 160
                    page.locator("#search").fill(str(expected))
                    assert page.locator("#catalog .entry").count() == 1
                    page.locator("#catalog .entry").click()
                    assert "#" + str(expected) in page.locator("#detail").inner_text()
                    page.screenshot(path=str(output / "atlas.png"))
                    report["checks"]["atlas_webgl_current_registry_pagination"] = "passed"
                    page.goto(base + "/knowledge-xr.html")
                    page.wait_for_function("document.body.dataset.graphReady === 'true'")
                    assert int(page.locator("body").get_attribute("data-node-count")) > expected
                    page.locator("#file").set_input_files({"name": "invalid.json", "mimeType": "application/json",
                                                          "buffer": b'{"nodes":[]}'})
                    page.wait_for_function("!document.getElementById('graph-error').hidden")
                    assert page.locator("body").get_attribute("data-graph-ready") == "true"
                    page.screenshot(path=str(output / "graph.png"))
                    report["checks"]["bound_graph_and_invalid_upload"] = "passed"
                    page.goto(base + "/demos/")
                    page.wait_for_function("document.body.dataset.ready === 'true'")
                    assert float(page.locator("#diffusion-metrics").get_attribute("data-conservation-error")) < 1e-10
                    step = page.locator("#step").input_value()
                    page.locator("#step").fill("99")
                    page.locator("#diffuse").click()
                    assert page.locator("#error").is_visible()
                    page.locator("#step").fill(step)
                    page.locator("#diffuse").click()
                    assert not page.locator("#error").is_visible()
                    page.screenshot(path=str(output / "mathematics.png"), full_page=True)
                    report["checks"]["mathematical_models_and_unsafe_step_rejected"] = "passed"
                    page.goto(base + "/review-backlog.html")
                    page.wait_for_function("document.body.dataset.ready === 'true'")
                    expected_backlog = json.loads((temp / "atlas/backlog.json").read_bytes())
                    page.locator("#kind").select_option("editorial_passage")
                    count = expected_backlog["summary"]["tasks_by_kind"]["editorial_passage"]
                    assert "из " + str(count) + " задач" in page.locator("#count").inner_text()
                    page.locator("#tasks button").first.click()
                    with page.expect_download() as downloaded:
                        page.locator("#download").click()
                    packet_path = temp / "task.json"
                    downloaded.value.save_as(packet_path)
                    packet = json.loads(packet_path.read_bytes())
                    assert packet["decision"] is None
                    assert packet["input_manifest"] == expected_backlog["input_manifest"]
                    assert packet["canonical_promotion_permitted"] is False
                    page.screenshot(path=str(output / "backlog.png"), full_page=True)
                    report["checks"]["bound_backlog_filter_and_unapproved_task_export"] = "passed"
                    assert not report["external_requests"], report["external_requests"]
                    assert not report["page_errors"], report["page_errors"]
                    report["checks"]["no_external_requests"] = "passed"
                    report["status"] = "passed"
    except Exception as error:
        report["status"] = "failed"
        report["error"] = {"type": type(error).__name__, "message": str(error)}
    for name in ("atlas.png", "graph.png", "mathematics.png", "backlog.png"):
        path = output / name
        if path.exists():
            report.setdefault("screenshots", {})[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: report[key] for key in ("status", "checks", "external_requests")}, ensure_ascii=False))
    return int(report["status"] != "passed")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/offline-smoke")
    parser.add_argument("--browser", help="Optional installed Chromium executable for local validation")
    args = parser.parse_args(argv)
    return run(args.output, args.browser)


if __name__ == "__main__":
    raise SystemExit(main())
