import base64
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from web_support import smoke_webxr_graph as smoke
from web_support.smoke_webxr_graph import controller_target, graph_contract
from web_support.xr_evidence import source_bindings, audit_file


class ProductionGraphContractTests(unittest.TestCase):
    def setUp(self):
        self.catalog = [{"id": 1, "name": "Alpha"}, {"id": 2, "name": "Beta"}]
        self.graph = {"schema": "keum.knowledge_graph.v1", "nodes": [
            {"id": "ref:book", "kind": "reference", "label": "Source"},
            {"id": "concept:1", "kind": "concept", "label": "Alpha"},
            {"id": "concept:2", "kind": "concept", "label": "Beta"}],
            "edges": [{"source": "concept:1", "target": "ref:book"}]}

    def test_controlled_fixture_missing_or_relabelled_concepts_cannot_claim_production_coverage(self):
        valid = graph_contract(self.graph, self.catalog)
        self.assertEqual((valid["node_count"], valid["concept_count"], valid["edge_count"]), (3, 2, 1))
        mutations = [lambda g: g["nodes"][1].update(id="test:a"),
                     lambda g: g["nodes"][1].update(label="Controlled XR target"),
                     lambda g: g["nodes"].pop(),
                     lambda g: g["nodes"].append(g["nodes"][1]),
                     lambda g: g["edges"][0].update(target="missing")]
        for mutation in mutations:
            graph = copy.deepcopy(self.graph)
            mutation(graph)
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                graph_contract(graph, self.catalog)

    def test_controller_input_targets_an_existing_concept_without_injecting_a_pick(self):
        target = controller_target(self.graph)
        node = self.graph["nodes"][target["index"]]
        self.assertEqual(node["kind"], "concept")
        self.assertEqual((target["id"], target["label"]), (node["id"], node["label"]))
        x, y, z = target["world_position"]
        self.assertAlmostEqual(x * x + (y - 1.6) ** 2 + z * z, 4)
        with self.assertRaises(ValueError):
            controller_target({"nodes": [self.graph["nodes"][0]]})

    def test_controller_trigger_is_released_if_actual_frame_wait_fails(self):
        page = Mock()
        with patch.object(smoke, "wait_xr_frames", side_effect=TimeoutError("No actual XR frames")):
            with self.assertRaises(TimeoutError):
                smoke.trigger_on_xr_frames(page)
        self.assertEqual(page.evaluate.call_args_list[0].args[0], "__device.controllers.right.updateButtonValue('trigger', 1)")
        self.assertEqual(page.evaluate.call_args_list[-1].args[0], "__device.controllers.right.updateButtonValue('trigger', 0)")
        for count, timeout in ((0, 1000), (3, 1000), (True, 1000), (2, 0), (2, 60001)):
            with self.subTest(count=count, timeout=timeout), self.assertRaises(ValueError):
                smoke.wait_xr_frames(page, count, timeout)


class ProductionGraphReplayTests(unittest.TestCase):
    """Synthetic local telemetry only; no fixture asserts an actual browser run."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.raw = smoke.graph_snapshot(smoke.ROOT)
        self.graph = json.loads(self.raw)
        self.target = controller_target(self.graph)
        self.contract = graph_contract(self.graph, json.loads((smoke.ROOT / "data/catalog.json").read_bytes()))
        self.sources = {name: smoke.sha(smoke.ROOT / name) for name in smoke.SOURCE_FILES}
        self.desktop = [0, 1.6, 6]
        samples = []
        for i, (state, frames, selections) in enumerate((("ready", 0, 0), ("presenting", 60, 0),
                ("presenting", 90, 2), ("ready", 91, 2), ("presenting", 120, 2), ("ready", 121, 2))):
            active = state == "presenting"
            samples.append({"state": state, "at_ms": 100 * i, "supported": True,
                            "presenting": active, "controlsEnabled": not active, "poseAvailable": active,
                            "frames": frames, "views": 2 if active else 0, "connectedControllers": 2 if active else 0,
                            "selections": selections, "lastSelection": self.target["id"] if selections else None,
                            "visibility": "visible" if active else None, "referenceSpace": "local-floor" if active else None,
                            "camera": [0, 1.6, 0] if active else self.desktop, "rig": [0, 0, 6] if active else [0, 0, 0]})
        snapshot = lambda index: {**{key: value for key, value in samples[index].items() if key != "at_ms"}, "history": []}
        capture = {"schema": "keum.xr-diagnostic-capture.v1", "started_at": "2026-12-06T16:00:00Z",
                   "captured_at": "2026-12-06T16:03:00Z", "page_path": "/knowledge-xr.html",
                   "user_agent": "Synthetic unit fixture; not a browser run", "secure_context": True,
                   "source_bindings_at_start": source_bindings(smoke.ROOT),
                   "source_bindings_at_export": source_bindings(smoke.ROOT), "source_changed_during_capture": False,
                   "state_samples": samples, "dropped_state_samples": 0,
                   "xr_callback_intervals": {"callbacks": 121, "retained_samples": 117, "dropped_samples": 0,
                                             "unit": "milliseconds", "median": 16, "p95": 18, "maximum": 30},
                   "hardware_identity_attested": False, "physical_headset_tested": False,
                   "hardware_qualification_status": "requires_device_declaration_and_independent_review",
                   "operator_device_declaration": None, "manual_scenario_results": None}
        (self.directory / "loaded-graph.json").write_bytes(self.raw)
        self.write("production-graph-diagnostics.json", capture)
        self.write("production-graph-diagnostics-audit.json", audit_file(self.directory / "production-graph-diagnostics.json", root=smoke.ROOT))
        png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/l9sAAAAASUVORK5CYII=")
        for name in smoke.SCREENSHOT_FILES:
            (self.directory / name).write_bytes(png)
        position = [self.target["world_position"][axis] - samples[1]["rig"][axis] for axis in range(3)]
        position[2] += .12
        self.report = {"schema": "keum.production-graph-webxr-smoke.v1", "status": "passed",
                       "checks": dict.fromkeys(smoke.CHECK_NAMES, "passed"),
                       "emulator": {"name": "iwer", "version": "2.9.1", "profile": "metaQuest3", "stereo": True},
                       "browser_version": "synthetic-unit-fixture-no-browser", "physical_headset_tested": False,
                       "fixture_graph_uploaded": False, "page_errors": [], "console_errors": [], "remote_requests": [], "http_errors": [],
                       "files_sha256": self.sources, "assets": smoke.verify_assets(smoke.ROOT),
                       "screenshots_sha256": {name: smoke.sha(self.directory / name) for name in smoke.SCREENSHOT_FILES},
                       "artifacts_sha256": {name: smoke.sha(self.directory / name) for name in smoke.ARTIFACT_FILES},
                       "graph": {**self.contract, "source_sha256": self.graph["source_sha256"]},
                       "graph_response": {"path": "/graph.json", "status": 200, "bytes": len(self.raw),
                                          "sha256": hashlib.sha256(self.raw).hexdigest()},
                       "observed_graph": {"dom_node_count": self.contract["node_count"], "uploaded_files": 0,
                                          "initial_count_label": f'{self.contract["node_count"]} узлов / {self.contract["edge_count"]} связей'},
                       "webgl_before_xr": {"contexts": 1, "calls": 2, "triangles": 1, "lines": 1, "contextLost": 0},
                       "webgl_during_xr": {"contexts": 1, "calls": 20, "triangles": 18, "lines": 2, "contextLost": 0},
                       "webgl_after_exit": {"contexts": 1, "calls": 22, "triangles": 19, "lines": 3, "contextLost": 0},
                       "stereo_session": snapshot(1), "selected_state": snapshot(2), "desktop_camera": self.desktop,
                       "controller_target": {**self.target, "emulated_controller_position": position}}
        self.write("report.json", self.report)

    def write(self, name, value):
        (self.directory / name).write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def test_retained_graph_replay_does_not_execute_a_browser(self):
        with patch.object(smoke, "local_server", side_effect=AssertionError("Network execution forbidden")), \
                patch.object(smoke, "emulator_script", side_effect=AssertionError("Browser runtime forbidden")):
            result = smoke.audit_production_graph_report(self.directory)
        self.assertEqual(result["status"], "retained_evidence_verified")
        self.assertEqual(result["concept_count"], len(json.loads((smoke.ROOT / "data/catalog.json").read_bytes())))
        self.assertEqual(result["check_count"], 7)
        self.assertFalse(result["new_browser_execution"])
        self.assertFalse(result["physical_headset_tested"])

    def test_replay_rejects_flag_count_input_render_and_selection_tampering(self):
        mutations = [lambda r: r["checks"].pop(smoke.CHECK_NAMES[0]),
                     lambda r: r.update(physical_headset_tested=True),
                     lambda r: r["remote_requests"].append("https://example.invalid/fixture"),
                     lambda r: r["files_sha256"].update({"knowledge-xr.js": "0" * 64}),
                     lambda r: r["observed_graph"].update(dom_node_count=2),
                     lambda r: r["graph_response"].update(bytes=2),
                     lambda r: r["webgl_during_xr"].update(triangles=1),
                     lambda r: r["selected_state"].update(lastSelection="test:a"),
                     lambda r: r["artifacts_sha256"].update({"../escape.json": "0" * 64})]
        for mutation in mutations:
            report = copy.deepcopy(self.report)
            mutation(report)
            self.write("report.json", report)
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                smoke.audit_production_graph_report(self.directory)

    def test_rebound_graph_or_diagnostic_hash_cannot_replace_the_original_evidence(self):
        # Rebinding hashes does not turn a different graph into this source snapshot.
        graph = copy.deepcopy(self.graph)
        graph["nodes"][0]["label"] = "Changed after browser run"
        self.write("loaded-graph.json", graph)
        changed = copy.deepcopy(self.report)
        changed["artifacts_sha256"]["loaded-graph.json"] = smoke.sha(self.directory / "loaded-graph.json")
        self.write("report.json", changed)
        with self.assertRaisesRegex(ValueError, "exact current production snapshot"):
            smoke.audit_production_graph_report(self.directory)
        (self.directory / "loaded-graph.json").write_bytes(self.raw)
        capture = json.loads((self.directory / "production-graph-diagnostics.json").read_bytes())
        capture["state_samples"][2]["lastSelection"] = "test:a"
        self.write("production-graph-diagnostics.json", capture)
        self.write("production-graph-diagnostics-audit.json", audit_file(self.directory / "production-graph-diagnostics.json", root=smoke.ROOT))
        changed = copy.deepcopy(self.report)
        changed["artifacts_sha256"] = {name: smoke.sha(self.directory / name) for name in smoke.ARTIFACT_FILES}
        self.write("report.json", changed)
        with self.assertRaisesRegex(ValueError, "Selected state is not present"):
            smoke.audit_production_graph_report(self.directory)


if __name__ == "__main__":
    unittest.main()
