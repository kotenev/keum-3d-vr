"""Reject altered XR evidence and keep operator statements below approval."""
import copy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from web_support import xr_evidence as xr


class XREvidenceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name in xr.SOURCES:
            (self.root / name).write_text("// synthetic test source: " + name, encoding="utf-8")
        subprocess.run(["git", "init", "-q", str(self.root)], check=True, capture_output=True)
        subprocess.run(["git", "add", "--", *xr.SOURCES], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "-c", "user.name=XR fixture", "-c", "user.email=fixture@example.invalid",
                        "commit", "-qm", "Synthetic test sources"], cwd=self.root, check=True, capture_output=True)
        self.commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=self.root, text=True).strip()
        self.sources = xr.source_bindings(self.root, self.commit)
        self.capture = {
            "schema": "keum.xr-diagnostic-capture.v1", "started_at": "2026-12-06T16:00:00Z",
            "captured_at": "2026-12-06T16:03:00Z", "page_path": "/", "user_agent": "Synthetic browser fixture",
            "secure_context": True, "source_bindings_at_start": copy.deepcopy(self.sources),
            "source_bindings_at_export": copy.deepcopy(self.sources), "source_changed_during_capture": False,
            "state_samples": [], "dropped_state_samples": 0,
            "xr_callback_intervals": {"callbacks": 90, "retained_samples": 85, "dropped_samples": 0,
                                      "unit": "milliseconds", "median": 16, "p95": 18, "maximum": 30},
            "hardware_identity_attested": False, "physical_headset_tested": False,
            "hardware_qualification_status": "requires_device_declaration_and_independent_review",
            "operator_device_declaration": None, "manual_scenario_results": None,
        }
        states = [("ready", 0, 0), ("presenting", 30, 0), ("presenting", 40, 1),
                  ("suspended", 45, 1), ("presenting", 60, 1), ("ready", 61, 1),
                  ("presenting", 91, 1), ("ready", 92, 1)]
        for index, (state, frames, selections) in enumerate(states):
            active = state in ("presenting", "suspended")
            self.capture["state_samples"].append({
                "state": state, "at_ms": 100 * index, "supported": True, "presenting": active,
                "controlsEnabled": not active, "poseAvailable": active,
                "frames": frames, "views": 2 if active else 0, "connectedControllers": 2 if active else 0,
                "selections": selections, "lastSelection": "synthetic-target" if selections else None,
                "visibility": "visible-blurred" if state == "suspended" else "visible" if active else None,
                "referenceSpace": "local-floor" if active else None, "camera": [0, 0, 6], "rig": [0, 0, 0],
            })

    def write(self, name, value):
        path = self.root / name
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def make_packet(self):
        atlas = self.write("atlas.json", self.capture)
        other = copy.deepcopy(self.capture)
        other["page_path"] = "/knowledge-xr.html"
        knowledge = self.write("knowledge.json", other)
        out = self.root / "review-packet"
        result = xr.packet([atlas, knowledge], out, self.commit, self.root)
        return out, result

    def test_valid_capture_reports_observations_without_hardware_approval(self):
        result = xr.audit(self.capture, self.sources)
        self.assertEqual(result["status"], "valid_capture", result)
        self.assertEqual(result["observed_telemetry"]["observed_session_entries"], 2)
        self.assertEqual(result["observed_telemetry"]["observed_completed_sessions"], 2)
        self.assertTrue(result["observed_telemetry"]["stereo_pose_observed"])
        self.assertTrue(result["observed_telemetry"]["desktop_controls_restored_at_end"])
        self.assertFalse(result["hardware_qualified"])
        self.assertFalse(result["hardware_identity_attested"])
        self.assertFalse(result["manual_scenarios_verified"])

    def test_source_changes_impossible_chronology_and_hardware_claims_fail(self):
        mutations = (
            lambda c: c["source_bindings_at_export"]["src.js"].update(sha256="0" * 64),
            lambda c: c.update(source_changed_during_capture=True),
            lambda c: c["state_samples"][3].update(at_ms=1),
            lambda c: c["state_samples"][4].update(frames=1),
            lambda c: c["state_samples"][3].update(selections=2),
            lambda c: c["state_samples"][-1].update(presenting=True),
            lambda c: c.update(physical_headset_tested=True),
            lambda c: c.update(hardware_identity_attested=True),
            lambda c: c.update(operator_device_declaration={"model": "Invented"}),
            lambda c: c["xr_callback_intervals"].update(median=50),
            lambda c: c["xr_callback_intervals"].update(callbacks=True),
            lambda c: c["xr_callback_intervals"].update(p95=float("nan")),
            lambda c: c.update(captured_at="2026-12-06T15:00:00Z"),
            lambda c: c.update(secure_context=False),
            lambda c: c["state_samples"][2].update(supported=False),
            lambda c: c["state_samples"][2].update(controlsEnabled=True),
            lambda c: c["state_samples"][2].update(at_ms=10 ** 400),
        )
        for mutation in mutations:
            changed = copy.deepcopy(self.capture)
            mutation(changed)
            with self.subTest(mutation=mutation):
                self.assertEqual(xr.audit(changed, self.sources)["status"], "invalid_capture")

    def test_truncation_remains_visible_and_does_not_invent_complete_history(self):
        self.capture["state_samples"] = self.capture["state_samples"][2:]
        self.capture["dropped_state_samples"] = 2
        result = xr.audit(self.capture, self.sources)
        self.assertEqual(result["status"], "valid_capture")
        self.assertTrue(result["observed_telemetry"]["state_samples_truncated"])
        self.assertTrue(result["observed_telemetry"]["capture_begins_inside_session"])
        self.assertEqual(result["observed_telemetry"]["observed_session_entries"], 1)
        self.assertFalse(result["manual_scenarios_verified"])

    def test_desktop_only_capture_does_not_claim_restored_session(self):
        self.capture["state_samples"] = self.capture["state_samples"][:1]
        self.capture["xr_callback_intervals"].update(callbacks=0, retained_samples=0, median=None, p95=None, maximum=None)
        result = xr.audit(self.capture, self.sources)
        self.assertEqual(result["status"], "valid_capture")
        self.assertFalse(result["observed_telemetry"]["desktop_controls_restored_at_end"])

    def test_rebound_manifest_cannot_substitute_another_scene_or_stale_audit(self):
        out, _ = self.make_packet()
        manifest, _ = xr.read(out / "manifest.json")
        original_capture = (out / "knowledge-capture.json").read_bytes()
        (out / "knowledge-capture.json").write_bytes((out / "atlas-capture.json").read_bytes())
        altered = (out / "knowledge-capture.json").read_bytes()
        manifest["files"]["knowledge-capture.json"] = {"sha256": xr.sha(altered), "bytes": len(altered)}
        (out / "manifest.json").write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "mislabelled"):
            xr.review_declaration(out, out / "operator-template.json", self.root)
        (out / "knowledge-capture.json").write_bytes(original_capture)
        manifest["files"]["knowledge-capture.json"] = {"sha256": xr.sha(original_capture), "bytes": len(original_capture)}
        changed, _ = xr.read(out / "knowledge-audit.json")
        changed["observed_telemetry"]["observed_session_entries"] = 100
        (out / "knowledge-audit.json").write_text(json.dumps(changed))
        raw = (out / "knowledge-audit.json").read_bytes()
        manifest["files"]["knowledge-audit.json"] = {"sha256": xr.sha(raw), "bytes": len(raw)}
        (out / "manifest.json").write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "does not reproduce"):
            xr.review_declaration(out, out / "operator-template.json", self.root)

    def test_strict_json_rejects_duplicate_and_nonfinite_fields(self):
        for raw in ('{"schema": "a", "schema": "b"}', '{"x": NaN}', '{"x": Infinity}', '{"extra": 1e309}', '[]'):
            path = self.root / "malformed.json"
            path.write_text(raw)
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                xr.read(path)

    def test_git_source_binding_does_not_accept_dirty_working_source(self):
        (self.root / "src.js").write_text("// changed since recorded commit")
        path = self.write("capture.json", self.capture)
        self.assertEqual(xr.audit_file(path, self.root, self.commit)["status"], "valid_capture")
        self.assertEqual(xr.audit_file(path, self.root)["status"], "invalid_capture")
        with self.assertRaises(ValueError):
            xr.source_bindings(self.root, "HEAD")

    def test_packet_requires_both_scenes_and_preserves_original_bytes(self):
        atlas = self.write("only-atlas.json", self.capture)
        with self.assertRaisesRegex(ValueError, "Both"):
            xr.packet([atlas], self.root / "incomplete", self.commit, self.root)
        self.assertFalse((self.root / "incomplete").exists())
        out, result = self.make_packet()
        self.assertEqual((out / "atlas-capture.json").read_bytes(), (self.root / "atlas.json").read_bytes())
        self.assertFalse(result["manual_results_prefilled"])
        template, _ = xr.read(out / "operator-template.json")
        self.assertEqual(len(template["scenarios"]), 18)
        self.assertTrue(all(r["status"] == "not_recorded" and r["observations"] is None for r in template["scenarios"]))
        with self.assertRaises(FileExistsError):
            xr.packet([self.root / "atlas.json", self.root / "knowledge.json"], out, self.commit, self.root)

    def test_complete_operator_assertion_still_requires_independent_review(self):
        out, _ = self.make_packet()
        with self.assertRaisesRegex(ValueError, "Missing operator"):
            xr.review_declaration(out, out / "operator-template.json", self.root)
        declaration, _ = xr.read(out / "operator-template.json")
        declaration.update(operator="Synthetic test operator", recorded_at="2026-12-06T17:00:00Z",
                           runtime_kind="physical_headset", device_model="Fixture only", device_firmware="Fixture 1",
                           browser_name_version="Fixture browser", connection_method="Synthetic test")
        for row in declaration["scenarios"]:
            row.update(status="passed", observations="Synthetic test assertion; no real headset was used.")
        path = self.write("declaration.json", declaration)
        result = xr.review_declaration(out, path, self.root)
        self.assertEqual(result["scenario_counts_declared"]["passed"], 18)
        self.assertEqual(result["independent_review_status"], "required")
        self.assertFalse(result["hardware_qualified"])
        self.assertFalse(result["hardware_identity_attested"])
        declaration["scenarios"].pop()
        self.write("declaration.json", declaration)
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            xr.review_declaration(out, path, self.root)
        (out / "atlas-capture.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "evidence changed"):
            xr.review_declaration(out, path, self.root)


if __name__ == "__main__":
    unittest.main()
