import contextlib
from copy import deepcopy
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from empirical_protocol import (ProtocolError, analyze, canonical_sha256, file_sha256, freeze_protocol,
                                load_json, main, measurement_payload, protocol_blockers, protocol_template,
                                synthetic_fixture, validate_manifest)


class EmpiricalExecutionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temporary.name) / "fixture"
        cls.protocol, cls.manifest, cls.allocation, cls.data = synthetic_fixture(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def run_data(self, data=None, manifest=None, allocation=None, mode="synthetic", relock=False):
        data = deepcopy(self.data if data is None else data)
        if relock:
            data["measurement_lock_sha256"] = canonical_sha256(measurement_payload(data))
        return analyze(deepcopy(self.manifest if manifest is None else manifest),
                       deepcopy(self.allocation if allocation is None else allocation), data, self.root, mode=mode)

    def test_empty_real_template_is_blocked_without_fabricated_readiness(self):
        template = protocol_template()
        blockers = protocol_blockers(template, self.root)
        self.assertTrue(any("laboratory" in item for item in blockers))
        self.assertTrue(any("12 distinct" in item for item in blockers))
        self.assertTrue(any("48 angle plants" in item for item in blockers))
        self.assertEqual(template["observations_collected_by_template"], 0)
        with self.assertRaisesRegex(ProtocolError, "Cannot freeze"):
            freeze_protocol(template, self.root)

    def test_synthetic_complete_run_is_never_an_empirical_result(self):
        report = self.run_data()
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["decision"], "synthetic_only")
        self.assertEqual(report["supplied_real_primary_records"], 0)
        self.assertEqual(report["new_real_observations_generated"], 0)
        self.assertEqual(report["scientific_claim_promotions"], 0)
        for endpoint in report["endpoints"].values():
            self.assertEqual(endpoint["decision"], "synthetic_only")
            self.assertEqual(endpoint["simulated_decision"], "supported_in_scope")
            self.assertEqual(endpoint["interval"]["n_units"], 48)
            self.assertEqual(endpoint["interval"]["n_strata"], 3)
            self.assertEqual(endpoint["interval"]["resamples"], 10000)
            self.assertEqual(endpoint["interval"]["confidence"], 0.975)
        self.assertAlmostEqual(report["endpoints"]["auxin_reporter_contrast"]["interval"]["mean"], 0.8)

    def test_private_allocation_is_committed_but_not_in_public_manifest(self):
        public = json.dumps(self.manifest)
        self.assertNotIn('"assignments"', public)
        self.assertNotIn('"seed": 20261204', public)
        self.assertEqual(canonical_sha256(self.allocation), self.manifest["allocation_commitment_sha256"])
        self.assertEqual((self.root / "allocation.synthetic.private.json").stat().st_mode & 0o777, 0o600)
        for assignment in self.allocation["assignments"].values():
            self.assertEqual(sorted(assignment.values()), ["NPA", "vehicle"])

    def test_randomization_is_reproduced_not_just_trusted(self):
        altered = deepcopy(self.allocation)
        first = next(iter(altered["assignments"].values()))
        first.update({key: "vehicle" if value == "NPA" else "NPA" for key, value in first.items()})
        manifest = deepcopy(self.manifest)
        manifest["allocation_commitment_sha256"] = canonical_sha256(altered)
        manifest["manifest_sha256"] = canonical_sha256({k: v for k, v in manifest.items() if k != "manifest_sha256"})
        with self.assertRaisesRegex(ProtocolError, "does not reproduce"):
            validate_manifest(manifest, altered, self.root)

    def test_protocol_and_implementation_cannot_drift(self):
        for field in ("protocol", "implementation_files_sha256"):
            with self.subTest(field=field):
                manifest = deepcopy(self.manifest)
                if field == "protocol":
                    manifest[field]["design"]["angles"]["threshold_degrees"] = 40
                else:
                    manifest[field]["concept_engine/empirical_protocol.py"] = "0" * 64
                result = self.run_data(manifest=manifest)
                self.assertEqual(result["status"], "invalid_input")
                self.assertEqual(result["decision"], "inconclusive")

    def test_recomputed_manifest_does_not_allow_changing_registered_threshold(self):
        protocol = deepcopy(self.protocol)
        protocol["design"]["contrast"]["minimum_effect"] = 0
        self.assertTrue(any("registered design" in item for item in protocol_blockers(protocol, self.root)))
        with self.assertRaises(ProtocolError):
            freeze_protocol(protocol, self.root, synthetic_created_at="2030-01-01T00:00:00Z")

    def test_rosters_require_three_exact_blocks_and_no_pilot_reuse(self):
        changes = (
            lambda p: p["cohorts"]["angle_plants"].pop(),
            lambda p: p["cohorts"]["contrast_pairs"].pop(),
            lambda p: p["cohorts"]["angle_plants"][0].update(block="block-2"),
            lambda p: p["cohorts"]["contrast_pairs"][0].update(plant_a=p["cohorts"]["angle_plants"][0]["id"]),
            lambda p: p["pilot"]["plant_ids"].__setitem__(0, p["cohorts"]["angle_plants"][0]["id"]),
        )
        for change in changes:
            protocol = deepcopy(self.protocol); change(protocol)
            with self.subTest(change=change):
                self.assertTrue(protocol_blockers(protocol, self.root))

    def test_pilot_calibration_and_lab_fields_are_required_for_freeze(self):
        for change in (lambda p: p["laboratory"].update(segmentation_method_and_version=None),
                       lambda p: p["pilot"].update(angular_error_bound_degrees=2.1),
                       lambda p: p["pilot"].update(imaging_viability_passed=False),
                       lambda p: p["laboratory"].update(same_vehicle_in_both_arms=False),
                       lambda p: p["laboratory"].update(contrast_capture_tolerance_minutes=1),
                       lambda p: p["pilot"].update(registered_design_changed=True)):
            protocol = deepcopy(self.protocol); change(protocol)
            self.assertTrue(protocol_blockers(protocol, self.root))

    def test_any_missing_primary_unit_prevents_confirmatory_decisions(self):
        data = deepcopy(self.data); missing = data["angle_records"].pop()
        report = self.run_data(data, relock=True)
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(report["simulated_study_decision"], "inconclusive")
        self.assertEqual(report["endpoints"]["golden_angle"]["complete_units"], 47)
        for endpoint in report["endpoints"].values():
            self.assertEqual(endpoint["simulated_decision"], "inconclusive")
            self.assertIsNone(endpoint["interval"])
        self.assertEqual(report["endpoints"]["golden_angle"]["missing_primary_records"][0]["plant_id"], missing["plant_id"])

    def test_missing_member_is_not_replaced_or_unpaired(self):
        data = deepcopy(self.data); data["contrast_records"].pop()
        report = self.run_data(data, relock=True)
        endpoint = report["endpoints"]["auxin_reporter_contrast"]
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(endpoint["complete_units"], 47)
        self.assertEqual(endpoint["assigned_units"], 48)
        self.assertEqual(endpoint["imputation"], "none")

    def test_duplicate_or_unknown_records_are_rejected(self):
        for field in ("angle_records", "contrast_records", "raw_sources"):
            data = deepcopy(self.data); data[field].append(deepcopy(data[field][0]))
            report = self.run_data(data, relock=True)
            self.assertEqual(report["status"], "invalid_input")
        data = deepcopy(self.data); data["angle_records"][0]["plant_id"] = "replacement-plant"
        self.assertEqual(self.run_data(data, relock=True)["status"], "invalid_input")

    def test_wrong_block_pair_or_dose_cannot_be_silently_relabelled(self):
        for field, key, value in (("angle_records", "block", "block-2"),
                                  ("contrast_records", "pair_id", "synthetic-pair-47"),
                                  ("contrast_records", "npa_concentration_micromolar_if_assigned", 10)):
            data = deepcopy(self.data); data[field][0][key] = value
            self.assertEqual(self.run_data(data, relock=True)["status"], "invalid_input")

    def test_baseline_chirality_is_not_fit_to_outcomes(self):
        data = deepcopy(self.data); row = data["angle_records"][0]
        row["outcome_angles_degrees"] = [-value for value in row["outcome_angles_degrees"]]
        report = self.run_data(data, relock=True)
        self.assertGreater(report["endpoints"]["golden_angle"]["unit_values"][row["plant_id"]], 80)
        row["fixed_chirality"] = -1
        self.assertEqual(self.run_data(data, relock=True)["status"], "invalid_input")

    def test_unresolved_baseline_is_missing_not_zero_error(self):
        data = deepcopy(self.data); row = data["angle_records"][0]
        row["baseline_angles_degrees"] = [0, 0, 0]; row["fixed_chirality"] = None
        report = self.run_data(data, relock=True)
        self.assertEqual(report["status"], "incomplete")
        self.assertNotIn(row["plant_id"], report["endpoints"]["golden_angle"]["unit_values"])

    def test_nongolden_pattern_is_retained_and_can_falsify_the_synthetic_prediction(self):
        data = deepcopy(self.data)
        for row in data["angle_records"]:
            row["outcome_angles_degrees"] = [180] * 6
        report = self.run_data(data, relock=True)
        endpoint = report["endpoints"]["golden_angle"]
        self.assertEqual(endpoint["complete_units"], 48)
        self.assertEqual(endpoint["simulated_decision"], "falsified_in_scope")
        self.assertAlmostEqual(endpoint["interval"]["mean"], 180 - 137.50776405003785)

    def test_zero_signal_and_incomplete_sectors_are_missing_not_uniformity(self):
        for sectors in ([0] * 24, [1] * 23, [1] * 23 + [None]):
            data = deepcopy(self.data); data["contrast_records"][0]["sector_intensities"] = sectors
            report = self.run_data(data, relock=True)
            self.assertEqual(report["status"], "incomplete")
            self.assertEqual(report["endpoints"]["auxin_reporter_contrast"]["complete_units"], 47)

    def test_extra_sector_negative_intensity_and_bad_angle_are_invalid(self):
        for field, key, value in (("contrast_records", "sector_intensities", [1] * 25),
                                  ("contrast_records", "sector_intensities", [-1] + [1] * 23),
                                  ("angle_records", "outcome_angles_degrees", [181] * 6),
                                  ("angle_records", "baseline_angles_degrees", [True] * 3),
                                  ("angle_records", "increment_ordinals", [True] + list(range(2, 10)))):
            data = deepcopy(self.data); data[field][0][key] = value
            self.assertEqual(self.run_data(data, relock=True)["status"], "invalid_input")

    def test_injury_is_reported_without_excluding_an_unfavourable_pair(self):
        data = deepcopy(self.data); row = data["contrast_records"][0]
        row["quality"]["l1_injury_fraction"] = 0.3
        report = self.run_data(data, relock=True)
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["endpoints"]["auxin_reporter_contrast"]["complete_units"], 48)
        self.assertIn(row["plant_id"], report["mechanism"]["injury_or_phototoxicity_plants"])
        self.assertFalse(report["mechanism"]["specific_PIN1_or_universal_golden_angle_proof"])

    def test_file_tampering_duplicate_image_and_path_escape_are_rejected(self):
        for change in (lambda d: d["raw_sources"][0].update(sha256="0" * 64),
                       lambda d: d["raw_sources"][1].update(path=d["raw_sources"][0]["path"], sha256=d["raw_sources"][0]["sha256"]),
                       lambda d: d["raw_sources"][0].update(path="../outside.tif")):
            data = deepcopy(self.data); change(data)
            self.assertEqual(self.run_data(data, relock=True)["status"], "invalid_input")

    def test_frozen_table_cannot_change_after_its_lock(self):
        data = deepcopy(self.data); data["angle_records"][0]["outcome_angles_degrees"][0] = 100
        result = self.run_data(data)
        self.assertEqual(result["status"], "invalid_input")
        self.assertIn("table changed", result["errors"][0])

    def test_chirality_and_unblinding_timing_cannot_be_reversed(self):
        data = deepcopy(self.data); data["angle_records"][0]["chirality_fixed_at"] = "2030-01-02T00:00:00Z"
        self.assertEqual(self.run_data(data, relock=True)["status"], "invalid_input")
        data = deepcopy(self.data); data["allocation_revealed_to_analyst_at"] = data["measurements_locked_at"]
        self.assertEqual(self.run_data(data)["status"], "invalid_input")

    def test_real_flag_cannot_reclassify_synthetic_inputs(self):
        report = self.run_data(mode="real")
        self.assertEqual(report["status"], "invalid_input")
        self.assertEqual(report["decision"], "inconclusive")
        self.assertEqual(report["new_real_observations_generated"], 0)

    def test_future_self_reported_real_observations_are_rejected(self):
        # A mocked clock and test-only "real" declarations exercise the temporal
        # gate; these inputs never constitute biological observations.
        protocol = deepcopy(self.protocol); protocol["mode"] = "real"
        for key in protocol["laboratory"]:
            if isinstance(protocol["laboratory"][key], str):
                protocol["laboratory"][key] = "declared test metadata, no real experiment"
        with patch("empirical_protocol.utcnow", return_value=datetime(2030, 1, 1, tzinfo=timezone.utc)):
            manifest, allocation = freeze_protocol(protocol, self.root, seed=20261204)
            data = deepcopy(self.data); data["mode"] = "real"
            data["frozen_manifest_sha256"] = manifest["manifest_sha256"]
            data["measurement_lock_reference"] = "test-only declared commitment"
            result = self.run_data(data, manifest, allocation, mode="real")
        self.assertEqual(result["status"], "invalid_input")
        self.assertIn("future", result["errors"][0])

    def test_late_statistical_failure_cannot_leave_success_or_partial_support(self):
        with patch("empirical_protocol.bootstrap_mean_interval", side_effect=ValueError("simulated statistical failure")):
            report = self.run_data()
        self.assertEqual(report["status"], "analysis_failed")
        self.assertEqual(report["decision"], "inconclusive")
        self.assertEqual(report["endpoints"], {})
        self.assertTrue(report["errors"])

    def test_roundoff_does_not_assign_chirality_to_exact_half_turns(self):
        from empirical_protocol import _fixed_chirality
        self.assertIsNone(_fixed_chirality([180, 180, 180], 0))
        self.assertIsNone(_fixed_chirality([0, 0, 0], 0))

    def test_duplicate_json_keys_and_nonfinite_numbers_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "input.json"
            for content in ('{"x":1,"x":2}', '{"x":NaN}', '{"x":Infinity}', '{"x":1e309}'):
                path.write_text(content)
                with self.assertRaises((ProtocolError, ValueError)):
                    load_json(path)

    def test_cli_template_and_expected_blocked_exit_code(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "protocol.json"
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main(["template", "--out", str(path)]), 0)
            self.assertEqual(json.loads(output.getvalue())["observations"], 0)
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main(["check", "--protocol", str(path), "--data-root", temp]), 2)
            result = json.loads(output.getvalue())
            self.assertEqual(result["status"], "blocked")
            self.assertTrue(result["blockers"])

    def test_freeze_cannot_overwrite_existing_files(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "already.json"; path.write_text("original")
            with contextlib.redirect_stdout(io.StringIO()):
                code = main(["freeze", "--protocol", str(self.root / "protocol.synthetic.json"),
                             "--data-root", str(self.root), "--out", str(path),
                             "--private-allocation", str(Path(temp) / "allocation.json")])
            self.assertEqual(code, 2)
            self.assertEqual(path.read_text(), "original")


if __name__ == "__main__":
    unittest.main()
