"""Exercise production Three.js scenes with a pinned, test-only WebXR runtime.

This is device emulation in a real browser, not a physical headset qualification.
Remote requests are blocked, and no emulator is installed by production code.
"""
import argparse
import hashlib
import json
from pathlib import Path

from web_support.offline import ROOT
from web_support.smoke_offline import local_server
from web_support.xr_evidence import audit_file


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def emulator_script():
    base = ROOT / "web_support/fixtures/iwer"
    manifest = json.loads((base / "manifest.json").read_bytes())
    if (manifest["name"], manifest["version"], manifest["license"]) != ("iwer", "2.9.1", "MIT"):
        raise ValueError("Wrong test runtime identity")
    for name, row in manifest["files"].items():
        if sha(base / name) != row["sha256"] or (base / name).stat().st_size != row["bytes"]:
            raise ValueError("Test runtime changed: " + name)
    return (base / "iwer.min.js").read_text() + """
window.__xrEvents = [];
document.addEventListener('keum-xr-state', event => {window.__xrEvents.push(event.detail); window.__xrState = event.detail;});
window.__device = new IWER.XRDevice(IWER.metaQuest3, {stereoEnabled: true});
window.__device.installRuntime({forceInstall: true});
"""


def wait_state(page, state):
    page.wait_for_function("expected => window.__xrState?.state === expected", arg=state)


def trigger(page):
    page.evaluate("__device.controllers.right.updateButtonValue('trigger', 1)")
    page.wait_for_timeout(120)
    page.evaluate("__device.controllers.right.updateButtonValue('trigger', 0)")


def run(output, browser_path=None):
    from playwright.sync_api import sync_playwright
    output = Path(output).resolve()
    if not output.is_relative_to(ROOT / "build"):
        raise ValueError("Use a build/ output folder")
    output.mkdir(parents=True, exist_ok=True)
    report = {"schema": "keum.webxr-emulation-smoke.v1", "status": "running",
              "emulator": {"name": "iwer", "version": "2.9.1", "profile": "metaQuest3", "stereo": True},
              "checks": {}, "page_errors": [], "remote_requests": [], "sessions": {},
              "physical_headset_tested": False,
              "scope": "Actual browser/WebGL/Three.js session and input paths through emulated WebXR. No hardware tracking, latency, comfort or native device compatibility claim."}
    try:
        init = emulator_script()
        with local_server(ROOT) as base, sync_playwright() as playwright:
            options = {"headless": True, "args": ["--enable-unsafe-swiftshader", "--use-angle=swiftshader"]}
            if browser_path:
                options["executable_path"] = browser_path
            with playwright.chromium.launch(**options) as browser:
                report["browser_version"] = browser.version
                context = browser.new_context(viewport={"width": 1440, "height": 1000})
                def route(request):
                    if request.request.url.startswith(base + "/"):
                        request.continue_()
                    else:
                        report["remote_requests"].append(request.request.url); request.abort()
                context.route("**/*", route)
                context.add_init_script(init)
                page = context.new_page()
                page.on("pageerror", lambda exc: report["page_errors"].append(str(exc)))
                for name, path in (("atlas", "/"), ("knowledge", "/knowledge-xr.html")):
                    page.goto(base + path + '?xr-diagnostics=1')
                    page.wait_for_function("document.body.dataset.catalogReady === 'true' || document.body.dataset.graphReady === 'true'")
                    wait_state(page, "ready")
                    desktop = page.evaluate("__xrState.camera")
                    if name == "atlas":
                        # A rejected actual request must recover on the next click.
                        page.evaluate("""() => {
                          const request = navigator.xr.requestSession.bind(navigator.xr);
                          navigator.xr.requestSession = (...args) => {
                            navigator.xr.requestSession = request;
                            return Promise.reject(new DOMException('Injected permission rejection', 'NotAllowedError'));
                          };
                        }""")
                        page.locator("#xr-session-button").click(); wait_state(page, "error")
                        assert page.evaluate("__xrState.controlsEnabled") is True
                        assert "не разрешён" in page.locator("#xr-session-status").inner_text()
                        report["checks"]["permission_rejection_and_retry"] = "passed"
                    else:
                        assert int(page.locator("body").get_attribute("data-node-count")) >= 581
                        fixture = {"schema": "keum.knowledge_graph.v1", "nodes": [
                            {"id": "test:a", "kind": "concept", "label": "Controlled XR target"},
                            {"id": "test:b", "kind": "concept", "label": "Second XR target"}],
                            "edges": [{"source": "test:a", "target": "test:b"}]}
                        page.locator("#file").set_input_files({"name": "xr-targets.json", "mimeType": "application/json",
                                                               "buffer": json.dumps(fixture).encode()})
                        page.wait_for_function("document.body.dataset.nodeCount === '2'")
                    page.locator("#xr-session-button").click(); wait_state(page, "presenting")
                    page.wait_for_function("__xrState.frames >= 30 && __xrState.views === 2 && __xrState.connectedControllers === 2")
                    assert page.evaluate("__xrState.controlsEnabled") is False
                    assert page.evaluate("__xrState.referenceSpace") == "local-floor"
                    # The ray travels through the production controller -> Three.js
                    # intersection -> registry detail/HUD path, not a mock pick().
                    position = [0, 0, -.3] if name == "atlas" else [3 ** .5, 2.6, -.3]
                    page.evaluate("p => {__device.controllers.right.position.set(...p); __device.controllers.right.quaternion.set(0,0,0,1);}", position)
                    page.wait_for_timeout(200); trigger(page)
                    page.wait_for_function("__xrState.selections === 1")
                    expected = "171" if name == "atlas" else "test:a"
                    assert page.evaluate("__xrState.lastSelection") == expected
                    assert expected in page.locator("#detail" if name == "atlas" else "#info").inner_text()
                    report["checks"][name + "_stereo_session_and_controller_pick"] = "passed"
                    page.screenshot(path=str(output / (name + "-vr.png")))
                    page.evaluate("__device.updateVisibilityState('visible-blurred')")
                    wait_state(page, "suspended")
                    trigger(page)
                    assert page.evaluate("__xrState.selections") == 1
                    page.evaluate("__device.updateVisibilityState('visible')"); wait_state(page, "presenting")
                    report["checks"][name + "_visibility_suspends_selection"] = "passed"
                    page.evaluate("__device.controllers.left.connected = false")
                    page.wait_for_function("__xrState.connectedControllers === 1")
                    page.evaluate("__device.controllers.left.connected = true")
                    page.wait_for_function("__xrState.connectedControllers === 2")
                    report["checks"][name + "_controller_disconnect_reconnect"] = "passed"
                    page.locator("#xr-session-button").click(); wait_state(page, "ready")
                    assert page.evaluate("__xrState.controlsEnabled") is True
                    assert page.evaluate("__xrState.presenting") is False
                    restored = page.evaluate("__xrState.camera")
                    assert max(abs(a - b) for a, b in zip(restored, desktop)) < 1e-8, (restored, desktop)
                    page.locator("#xr-session-button").click(); wait_state(page, "presenting")
                    page.evaluate("__device.activeSession.end()"); wait_state(page, "ready")
                    report["checks"][name + "_exit_restores_camera_and_reentry"] = "passed"
                    report["sessions"][name] = page.evaluate("__xrEvents")
                    with page.expect_download() as downloaded:
                        page.locator('#xr-export-diagnostics').click()
                    capture_path = output / (name + '-diagnostics.json')
                    downloaded.value.save_as(str(capture_path))
                    captured = json.loads(capture_path.read_bytes())
                    assert captured['schema'] == 'keum.xr-diagnostic-capture.v1'
                    assert captured['physical_headset_tested'] is False
                    assert captured['hardware_identity_attested'] is False
                    assert captured['source_changed_during_capture'] is False
                    assert captured['source_bindings_at_start']['webxr-session.js']['sha256'] == sha(ROOT / 'webxr-session.js')
                    assert captured['xr_callback_intervals']['callbacks'] > 0
                    assert captured['xr_callback_intervals']['median'] > 0
                    assert captured['state_samples'][-1]['presenting'] is False
                    capture_audit = audit_file(capture_path)
                    assert capture_audit['status'] == 'valid_capture', capture_audit['errors']
                    assert capture_audit['hardware_qualified'] is False
                    (output / (name + '-diagnostics-audit.json')).write_text(
                        json.dumps(capture_audit, ensure_ascii=False, indent=2) + '\n')
                    report['checks'][name + '_diagnostic_export'] = 'passed'
                context.close()
                # Browser without XR is a separate context with no emulator.
                native = browser.new_context()
                native.route("**/*", route)
                native.add_init_script("Object.defineProperty(navigator, 'xr', {value: undefined, configurable: true});")
                page = native.new_page()
                page.on("pageerror", lambda exc: report["page_errors"].append(str(exc)))
                page.goto(base + "/")
                page.wait_for_function("document.body.dataset.catalogReady === 'true'")
                assert page.locator(".keum-xr").get_attribute("data-state") == "unavailable"
                assert page.locator("#xr-session-button").is_disabled()
                assert page.locator('#xr-export-diagnostics').count() == 0
                page.locator("#search").fill("171"); page.locator("#catalog .entry").click()
                assert "#171" in page.locator("#detail").inner_text()
                report["checks"]["native_unavailable_keeps_desktop_working"] = "passed"
                assert not report["page_errors"], report["page_errors"]
                assert not report["remote_requests"], report["remote_requests"]
                report["status"] = "passed"
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = {"type": type(exc).__name__, "message": str(exc)}
    report["files_sha256"] = {name: sha(ROOT / name) for name in (
        "src.js", "knowledge-xr.js", "webxr-session.js", "xr-diagnostics.js", "web_support/smoke_webxr.py",
        "web_support/xr_evidence.py", "web_support/fixtures/iwer/manifest.json")}
    report["screenshots_sha256"] = {p.name: sha(p) for p in sorted(output.glob("*.png"))}
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: report[key] for key in ("status", "checks", "page_errors")}, ensure_ascii=False))
    if report.get("error"):
        print(json.dumps(report["error"], ensure_ascii=False))
    return int(report["status"] != "passed")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/webxr-smoke")
    parser.add_argument("--browser")
    args = parser.parse_args(argv)
    return run(args.output, args.browser)


if __name__ == "__main__":
    raise SystemExit(main())
