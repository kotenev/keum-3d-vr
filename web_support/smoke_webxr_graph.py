"""Exercise the full current knowledge graph in a real, emulated WebXR session.

This supplements the controlled two-node controller fixture. The browser loads
the unchanged production graph endpoint, renders its actual nodes and edges,
and selects a real registry concept through the production raycasting path.
The original twelve-check WebXR report remains a separate contract.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path

from web_support.offline import GRAPH_INPUTS, ROOT, graph_snapshot, verify_assets
from web_support.smoke_offline import local_server
from web_support.smoke_webxr import emulator_script, sha, wait_state
from web_support.xr_evidence import audit_file, read as read_evidence

SOURCE_FILES = (*GRAPH_INPUTS, "knowledge-xr.html", "knowledge-xr.js", "webxr-session.js", "src.js",
                "xr-diagnostics.js", "serve.py", "concept_engine/knowledge_graph.py",
                "web_support/offline.py", "web_support/smoke_offline.py", "web_support/smoke_webxr.py",
                "web_support/smoke_webxr_graph.py", "web_support/xr_evidence.py",
                "vendor/three/manifest.json", "web_support/fixtures/iwer/manifest.json")
CHECK_NAMES = (
    "exact_current_graph_and_all_canonical_concepts", "full_graph_stereo_webgl_rendering",
    "real_registry_concept_controller_selection", "search_preserves_full_graph_and_real_selection",
    "exit_restores_desktop_and_full_graph_reentry", "full_graph_diagnostic_export",
    "no_browser_errors_or_remote_requests",
)
SCREENSHOT_FILES = ("production-graph-desktop.png", "production-graph-vr.png")
ARTIFACT_FILES = ("loaded-graph.json", "production-graph-diagnostics.json", "production-graph-diagnostics-audit.json")

# Test-only observation of native WebGL calls. Every intercepted invocation is
# delegated unchanged. No scene objects, graph data or pick results are replaced.
WEBGL_OBSERVER = """
(() => {
  const counts = window.__productionGraphGL = {
    contexts: 0, calls: 0, triangles: 0, lines: 0, contextLost: 0
  };
  const seen = new WeakSet();
  const getContext = HTMLCanvasElement.prototype.getContext;
  HTMLCanvasElement.prototype.getContext = function(type, ...args) {
    const gl = getContext.call(this, type, ...args);
    if (!gl || !['webgl', 'webgl2', 'experimental-webgl'].includes(type) || seen.has(gl)) return gl;
    seen.add(gl); counts.contexts++;
    this.addEventListener('webglcontextlost', () => { counts.contextLost++; });
    for (const name of ['drawArrays', 'drawElements', 'drawArraysInstanced', 'drawElementsInstanced']) {
      if (typeof gl[name] !== 'function') continue;
      const original = gl[name];
      gl[name] = function(...values) {
        counts.calls++;
        if (values[0] === gl.TRIANGLES) counts.triangles++;
        if (values[0] === gl.LINES || values[0] === gl.LINE_STRIP) counts.lines++;
        return original.apply(this, values);
      };
    }
    return gl;
  };
})();
"""

XR_FRAME_WAIT = """
({count, timeoutMs}) => new Promise((resolve, reject) => {
  const session = window.__device?.activeSession;
  if (!session) { reject(new Error('No active emulated XR session')); return; }
  let remaining = count, handle = null, finished = false;
  const finish = error => {
    if (finished) return;
    finished = true; clearTimeout(timer);
    session.removeEventListener('end', ended);
    if (handle !== null) session.cancelAnimationFrame(handle);
    error ? reject(error) : resolve();
  };
  const ended = () => finish(new Error('XR session ended while waiting for input frames'));
  const timer = setTimeout(() => finish(new Error('Timed out waiting for actual XR input frames')), timeoutMs);
  session.addEventListener('end', ended);
  const frame = () => {
    handle = null;
    if (window.__device.activeSession !== session) { ended(); return; }
    if (--remaining === 0) { finish(); return; }
    handle = session.requestAnimationFrame(frame);
  };
  handle = session.requestAnimationFrame(frame);
})
"""


def wait_xr_frames(page, count=2, timeout_ms=30000):
    if type(count) is not int or not 1 <= count <= 2 or type(timeout_ms) is not int or not 1 <= timeout_ms <= 60000:
        raise ValueError("XR input wait must use one or two frames and a bounded timeout")
    page.evaluate(XR_FRAME_WAIT, {"count": count, "timeoutMs": timeout_ms})


def trigger_on_xr_frames(page):
    """Keep the press observable even when full-graph software rendering is slow."""
    try:
        page.evaluate("__device.controllers.right.updateButtonValue('trigger', 1)")
        wait_xr_frames(page)
    finally:
        page.evaluate("__device.controllers.right.updateButtonValue('trigger', 0)")
    wait_xr_frames(page)


def graph_contract(graph, catalog):
    """Require every canonical concept, not a count-compatible fixture."""
    if not isinstance(graph, dict) or graph.get("schema") != "keum.knowledge_graph.v1":
        raise ValueError("Production knowledge graph schema is required")
    nodes, edges = graph.get("nodes"), graph.get("edges")
    if not isinstance(nodes, list) or not nodes or not isinstance(edges, list) or not edges:
        raise ValueError("The complete production graph needs nodes and edges")
    expected = {"concept:" + str(row["id"]): row["name"] for row in catalog}
    if not expected or len(expected) != len(catalog):
        raise ValueError("Canonical concept IDs must be unique")
    ids, concepts, kinds = set(), {}, Counter()
    for node in nodes:
        if not isinstance(node, dict) or not isinstance(node.get("id"), str) or node["id"] in ids or \
                not isinstance(node.get("kind"), str) or not isinstance(node.get("label"), str):
            raise ValueError("Graph nodes must have unique IDs, kinds and labels")
        ids.add(node["id"])
        kinds[node["kind"]] += 1
        if node["kind"] == "concept":
            concepts[node["id"]] = node["label"]
    if concepts != expected:
        raise ValueError("Graph does not contain every exact canonical concept ID and label")
    if any(not isinstance(edge, dict) or edge.get("source") not in ids or edge.get("target") not in ids
           for edge in edges):
        raise ValueError("Graph edge endpoints must exist")
    return {"node_count": len(nodes), "edge_count": len(edges), "concept_count": len(concepts),
            "node_counts_by_kind": dict(sorted(kinds.items())),
            "concept_ids_sha256": hashlib.sha256(json.dumps(sorted(concepts), separators=(",", ":")).encode()).hexdigest()}


def controller_target(graph):
    """Aim at a real front-facing concept using the scene's published layout.

    The ray is placed just in front of the node; the production controller
    handler and Three.js intersection still decide whether the selection works.
    This is repeatable emulator input, not a claim about physical reachability.
    """
    candidates = []
    for index, node in enumerate(graph["nodes"]):
        if node["kind"] != "concept":
            continue
        y = 1 - 2 * (index + .5) / len(graph["nodes"])
        radius, angle = math.sqrt(1 - y * y), index * 2.399963
        position = [2 * radius * math.cos(angle), 1.6 + 2 * y, 2 * radius * math.sin(angle)]
        candidates.append({"id": node["id"], "label": node["label"], "index": index, "world_position": position})
    if not candidates:
        raise ValueError("A canonical concept is required for controller selection")
    return max(candidates, key=lambda row: row["world_position"][2])


def exercise(page, base, expected_raw, graph, output, report):
    with page.expect_response(lambda response: response.url == base + "/graph.json") as response_event:
        page.goto(base + "/knowledge-xr.html?xr-diagnostics=1")
    response = response_event.value
    loaded = response.body()
    (output / "loaded-graph.json").write_bytes(loaded)
    report["graph_response"] = {"path": "/graph.json", "status": response.status, "bytes": len(loaded),
                                "sha256": hashlib.sha256(loaded).hexdigest()}
    assert response.status == 200 and loaded == expected_raw, "Browser did not load the exact current graph snapshot"
    page.wait_for_function("document.body.dataset.graphReady === 'true'")
    wait_state(page, "ready")
    assert page.locator("#graph-error").is_hidden()
    assert page.locator("#file").evaluate("input => input.files.length") == 0, "A fixture upload replaced production data"
    report["observed_graph"] = {"dom_node_count": int(page.locator("body").get_attribute("data-node-count")),
                                "initial_count_label": page.locator("#info").inner_text(),
                                "uploaded_files": page.locator("#file").evaluate("input => input.files.length")}
    assert report["observed_graph"]["dom_node_count"] == report["graph"]["node_count"]
    assert report["observed_graph"]["initial_count_label"] == f'{report["graph"]["node_count"]} узлов / {report["graph"]["edge_count"]} связей'
    report["checks"]["exact_current_graph_and_all_canonical_concepts"] = "passed"
    report["desktop_camera"] = page.evaluate("__xrState.camera")
    page.screenshot(path=str(output / "production-graph-desktop.png"))
    report["webgl_before_xr"] = page.evaluate("__productionGraphGL")

    page.locator("#xr-session-button").click()
    wait_state(page, "presenting")
    page.wait_for_function("__xrState.frames >= 60 && __xrState.views === 2 && __xrState.connectedControllers === 2",
                           timeout=180000)
    session = page.evaluate("__xrState")
    assert session["presenting"] is True and session["controlsEnabled"] is False
    assert session["referenceSpace"] == "local-floor"
    report["stereo_session"] = session
    report["webgl_during_xr"] = page.evaluate("__productionGraphGL")
    before, during = report["webgl_before_xr"], report["webgl_during_xr"]
    assert during["contexts"] >= 1 and during["contextLost"] == 0
    assert during["triangles"] > before["triangles"] and during["lines"] > before["lines"], \
        "The full graph did not produce both node and edge draws during XR"
    report["checks"]["full_graph_stereo_webgl_rendering"] = "passed"

    target = controller_target(graph)
    position = [target["world_position"][axis] - session["rig"][axis] for axis in range(3)]
    position[2] += .12
    report["controller_target"] = {**target, "emulated_controller_position": position,
                                   "input_scope": "Repeatable test pose; native controller/raycast/pick handler is not replaced"}
    page.evaluate("p => {__device.controllers.right.position.set(...p); __device.controllers.right.quaternion.set(0,0,0,1);}", position)
    wait_xr_frames(page)
    trigger_on_xr_frames(page)
    page.wait_for_function("id => __xrState.selections >= 1 && __xrState.lastSelection === id", arg=target["id"], timeout=60000)
    assert page.locator("#info").inner_text() == target["id"] + " — " + target["label"]
    report["checks"]["real_registry_concept_controller_selection"] = "passed"
    page.locator("#query").fill(target["label"])
    wait_xr_frames(page)
    assert int(page.locator("body").get_attribute("data-node-count")) == report["graph"]["node_count"]
    assert page.locator("#file").evaluate("input => input.files.length") == 0
    trigger_on_xr_frames(page)
    page.wait_for_function("id => __xrState.selections >= 2 && __xrState.lastSelection === id", arg=target["id"], timeout=60000)
    report["checks"]["search_preserves_full_graph_and_real_selection"] = "passed"
    report["selected_state"] = page.evaluate("__xrState")
    page.screenshot(path=str(output / "production-graph-vr.png"))

    page.locator("#xr-session-button").click()
    wait_state(page, "ready")
    restored = page.evaluate("__xrState")
    assert restored["controlsEnabled"] is True and restored["presenting"] is False
    assert max(abs(a - b) for a, b in zip(restored["camera"], report["desktop_camera"])) < 1e-8
    assert int(page.locator("body").get_attribute("data-node-count")) == report["graph"]["node_count"]
    page.locator("#xr-session-button").click()
    wait_state(page, "presenting")
    first_frames = page.evaluate("__xrState.frames")
    page.wait_for_function("frames => __xrState.frames >= frames + 30 && __xrState.views === 2", arg=first_frames, timeout=180000)
    page.evaluate("__device.activeSession.end()")
    wait_state(page, "ready")
    report["checks"]["exit_restores_desktop_and_full_graph_reentry"] = "passed"
    report["session_events"] = page.evaluate("__xrEvents")
    with page.expect_download() as downloaded:
        page.locator("#xr-export-diagnostics").click()
    capture = output / "production-graph-diagnostics.json"
    downloaded.value.save_as(str(capture))
    audit = audit_file(capture)
    assert audit["status"] == "valid_capture", audit["errors"]
    assert audit["hardware_qualified"] is False
    (output / "production-graph-diagnostics-audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n")
    report["checks"]["full_graph_diagnostic_export"] = "passed"
    report["webgl_after_exit"] = page.evaluate("__productionGraphGL")
    assert report["webgl_after_exit"]["contextLost"] == 0


def audit_production_graph_report(directory, root=ROOT):
    """Replay retained source/data/telemetry bindings without launching a browser.

    A valid bundle is a consistent record of its source run. Neither hashes nor
    this structural replay authenticate a physical headset or repeat rendering.
    """
    directory, root = Path(directory), Path(root)

    def require(condition, message):
        if not condition:
            raise ValueError(message)

    def integer(value):
        return type(value) is int and value >= 0

    def vector(value):
        return isinstance(value, list) and len(value) == 3 and all(
            type(item) in (int, float) and math.isfinite(item) for item in value)

    report, report_raw = read_evidence(directory / "report.json")
    require(report.get("schema") == "keum.production-graph-webxr-smoke.v1" and
            report.get("status") == "passed" and report.get("error") is None,
            "Production graph browser report is not a successful source run")
    require(report.get("checks") == dict.fromkeys(CHECK_NAMES, "passed"),
            "Production graph report requires all seven exact checks")
    require(all(report.get(field) == [] for field in ("page_errors", "console_errors", "remote_requests", "http_errors")),
            "Production graph run contains missing diagnostics, browser errors or remote requests")
    require(report.get("physical_headset_tested") is False and report.get("fixture_graph_uploaded") is False,
            "A fixture or physical-headset assertion cannot replace production graph emulation")
    require(report.get("emulator") == {"name": "iwer", "version": "2.9.1", "profile": "metaQuest3", "stereo": True}
            and isinstance(report.get("browser_version"), str) and bool(report["browser_version"].strip()),
            "Missing or unexpected browser/emulator identity")
    sources = {name: sha(root / name) for name in SOURCE_FILES}
    require(report.get("files_sha256") == sources, "Production graph source bindings differ")
    require(report.get("assets") == verify_assets(root), "Pinned Three.js asset audit differs")

    artifacts = {}
    for field, names in (("screenshots_sha256", SCREENSHOT_FILES), ("artifacts_sha256", ARTIFACT_FILES)):
        bindings = report.get(field)
        require(isinstance(bindings, dict) and set(bindings) == set(names), "Incomplete production graph artifact inventory")
        for name in names:
            path = directory / name
            require(not path.is_symlink() and path.is_file(), "Referenced artifact is not a regular file: " + name)
            raw = path.read_bytes()
            require(bool(raw) and hashlib.sha256(raw).hexdigest() == bindings[name], "Referenced artifact hash differs: " + name)
            if name in SCREENSHOT_FILES:
                require(raw.startswith(b"\x89PNG\r\n\x1a\n"), "Referenced screenshot is not a PNG: " + name)
            artifacts[name] = raw
    expected_raw = graph_snapshot(root)
    require(artifacts["loaded-graph.json"] == expected_raw, "Browser graph differs from exact current production snapshot")
    graph, _ = read_evidence(directory / "loaded-graph.json")
    contract = graph_contract(graph, json.loads((root / "data/catalog.json").read_bytes()))
    source_inputs = {name: sources[name] for name in GRAPH_INPUTS}
    require(graph.get("source_sha256") == source_inputs and
            report.get("graph") == {**contract, "source_sha256": source_inputs},
            "Production graph counts or canonical input bindings differ")
    graph_sha = hashlib.sha256(expected_raw).hexdigest()
    require(report.get("graph_response") == {"path": "/graph.json", "status": 200,
                                            "bytes": len(expected_raw), "sha256": graph_sha},
            "Observed production graph HTTP response binding differs")
    require(report.get("observed_graph") == {
        "dom_node_count": contract["node_count"], "uploaded_files": 0,
        "initial_count_label": f'{contract["node_count"]} узлов / {contract["edge_count"]} связей'},
        "Observed graph DOM count or fixture state differs")

    before, during, after = (report.get(name) for name in ("webgl_before_xr", "webgl_during_xr", "webgl_after_exit"))
    gl_fields = {"contexts", "calls", "triangles", "lines", "contextLost"}
    require(all(isinstance(row, dict) and set(row) == gl_fields and all(integer(value) for value in row.values())
                for row in (before, during, after)), "Invalid observed WebGL counters")
    require(during["contexts"] >= 1 and before["contextLost"] == during["contextLost"] == after["contextLost"] == 0
            and during["triangles"] > before["triangles"] and during["lines"] > before["lines"]
            and during["calls"] > before["calls"] and all(after[key] >= during[key] for key in gl_fields),
            "The recorded XR run lacks node/edge rendering or lost its WebGL context")
    session, selected = report.get("stereo_session"), report.get("selected_state")
    require(isinstance(session, dict) and isinstance(selected, dict), "Missing actual XR session or selected state")
    require(session.get("state") == "presenting" and session.get("presenting") is True and
            session.get("controlsEnabled") is False and session.get("referenceSpace") == "local-floor" and
            integer(session.get("frames")) and session["frames"] >= 60 and session.get("views") == 2 and
            session.get("connectedControllers") == 2 and vector(session.get("rig")),
            "Recorded full graph did not enter the expected stereo session")
    target = controller_target(graph)
    recorded_target = report.get("controller_target")
    require(isinstance(recorded_target, dict) and all(recorded_target.get(key) == value for key, value in target.items()),
            "Recorded controller target is not the selected canonical graph concept")
    position = [target["world_position"][axis] - session["rig"][axis] for axis in range(3)]
    position[2] += .12
    require(recorded_target.get("emulated_controller_position") == position and
            selected.get("lastSelection") == target["id"] and integer(selected.get("selections")) and selected["selections"] >= 2,
            "Recorded controller pose or selection differs from the real graph target")

    capture, _ = read_evidence(directory / "production-graph-diagnostics.json")
    capture_audit = audit_file(directory / "production-graph-diagnostics.json", root=root)
    recorded_audit, _ = read_evidence(directory / "production-graph-diagnostics-audit.json")
    require(capture_audit["status"] == "valid_capture" and capture_audit == recorded_audit,
            "Production graph diagnostic audit differs from exact source replay")
    facts = capture_audit["observed_telemetry"]
    require(facts["scene"] == "knowledge" and facts["stereo_pose_observed"] and facts["two_controllers_observed"]
            and facts["observed_completed_sessions"] >= 2 and facts["desktop_controls_restored_at_end"]
            and facts["selection_count_at_last_sample"] >= 2 and not facts["state_samples_truncated"],
            "Production graph diagnostics do not retain selection, reentry and desktop restoration")
    selected_core = {key: value for key, value in selected.items() if key != "history"}
    require(any({key: value for key, value in row.items() if key != "at_ms"} == selected_core
                for row in capture["state_samples"]), "Selected state is not present in the original diagnostic capture")
    require(vector(report.get("desktop_camera")) and
            max(abs(a - b) for a, b in zip(capture["state_samples"][-1]["camera"], report["desktop_camera"])) < 1e-8,
            "Final capture does not retain the restored desktop camera")
    return {"schema": "keum.production-graph-webxr-audit.v1", "status": "retained_evidence_verified",
            "check_count": len(CHECK_NAMES), "node_count": contract["node_count"], "concept_count": contract["concept_count"],
            "edge_count": contract["edge_count"], "selected_concept_id": target["id"],
            "report_sha256": hashlib.sha256(report_raw).hexdigest(), "loaded_graph_sha256": graph_sha,
            "source_digest_sha256": hashlib.sha256(json.dumps(sources, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
            "new_browser_execution": False, "physical_headset_tested": False,
            "scope": "Exact-source replay of retained production graph, screenshots and recorded browser telemetry; not a new browser run or hardware qualification"}


def run(output, browser_path=None):
    from playwright.sync_api import sync_playwright
    output = Path(output).resolve()
    if not output.is_relative_to(ROOT / "build"):
        raise ValueError("Use a build/ output folder")
    if output.exists() and any(output.iterdir()):
        raise ValueError("Use a new or empty build/ output folder to preserve previous browser evidence")
    output.mkdir(parents=True, exist_ok=True)
    bindings = {name: sha(ROOT / name) for name in SOURCE_FILES}
    report = {"schema": "keum.production-graph-webxr-smoke.v1", "status": "running",
              "emulator": {"name": "iwer", "version": "2.9.1", "profile": "metaQuest3", "stereo": True},
              "checks": {}, "page_errors": [], "console_errors": [], "remote_requests": [], "http_errors": [],
              "physical_headset_tested": False, "fixture_graph_uploaded": False,
              "files_sha256": bindings,
              "scope": "Actual current registry graph loaded and drawn in Chromium/Three.js with emulated WebXR and real raycasting. No physical headset, tracking, comfort, performance qualification or scientific validation."}
    try:
        report["assets"] = verify_assets(ROOT)
        expected_raw = graph_snapshot(ROOT)
        graph = json.loads(expected_raw)
        report["graph"] = graph_contract(graph, json.loads((ROOT / "data/catalog.json").read_bytes()))
        report["graph"]["source_sha256"] = graph["source_sha256"]
        assert graph["source_sha256"] == {name: bindings[name] for name in GRAPH_INPUTS}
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
                        report["remote_requests"].append(request.request.url)
                        request.abort()

                context.route("**/*", route)
                context.add_init_script(init)
                context.add_init_script(WEBGL_OBSERVER)
                page = context.new_page()
                page.on("pageerror", lambda exc: report["page_errors"].append(str(exc)))
                page.on("console", lambda message: report["console_errors"].append(message.text)
                        if message.type == "error" else None)
                page.on("response", lambda response: report["http_errors"].append({"url": response.url, "status": response.status})
                        if response.status >= 400 else None)
                try:
                    exercise(page, base, expected_raw, graph, output, report)
                    for field in ("page_errors", "console_errors", "remote_requests", "http_errors"):
                        assert not report[field], {field: report[field]}
                    report["checks"]["no_browser_errors_or_remote_requests"] = "passed"
                except Exception:
                    try:
                        page.screenshot(path=str(output / "failure.png"), timeout=10000)
                        report["last_state"] = page.evaluate("window.__xrState || null")
                    except Exception:
                        pass
                    raise
                finally:
                    context.close()
        assert {name: sha(ROOT / name) for name in SOURCE_FILES} == bindings, "Sources changed during browser execution"
        report["status"] = "passed"
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = {"type": type(exc).__name__, "message": str(exc)}
    report["screenshots_sha256"] = {path.name: sha(path) for path in sorted(output.glob("*.png"))}
    report["artifacts_sha256"] = {path.name: sha(path) for path in sorted(output.glob("*.json")) if path.name != "report.json"}
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    if report["status"] == "passed":
        try:
            audit_production_graph_report(output)
        except Exception as exc:
            report["status"] = "failed"
            report["error"] = {"type": type(exc).__name__, "message": "Retained browser evidence audit: " + str(exc)}
            (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: report[key] for key in ("status", "graph", "checks", "page_errors") if key in report}, ensure_ascii=False))
    if report.get("error"):
        print(json.dumps(report["error"], ensure_ascii=False))
    return int(report["status"] != "passed")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/webxr-production-graph")
    parser.add_argument("--browser")
    args = parser.parse_args(argv)
    return run(args.output, args.browser)


if __name__ == "__main__":
    raise SystemExit(main())
