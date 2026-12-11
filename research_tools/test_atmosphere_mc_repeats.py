"""Evidence and arithmetic checks for the fixed four-seed MC experiment.

Synthetic records exercise the retention contract; none of these tests launches
photons or treats synthetic results as evidence for the physical experiment.
"""
from copy import deepcopy
from datetime import datetime, timedelta
import math
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from . import atmosphere_mc_repeats as repeats


class DistinctSeedRepeatTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        frozen = repeats.ROOT / "data/atmosphere_mc_repeats_2026-12-11"
        for name in ("plan.json", "scene.json", "executed-driver.py"):
            shutil.copyfile(frozen / name, self.directory / name)
        self.plan = repeats.read_plan(self.directory)
        self.forbidden = patch.object(
            repeats.monte_carlo, "simulate_spherical",
            side_effect=AssertionError("Evidence verification must not launch photons"),
        ).start()
        self.addCleanup(patch.stopall)

    def record(self, seed):
        index = repeats.SEEDS.index(seed) + 1
        values = np.full((24, 1, 20), float(index))
        values.flat[0] = 0
        values.flat[1] = float(index) if index % 2 == 0 else 0
        errors = np.where(values > 0, .5, 0.)
        fractions = dict(zip(repeats.BUDGET_NAMES,
                             (.25 + .01 * index, .3 - .01 * index, .4, .05, 0.)))
        started = datetime.fromisoformat(self.plan["prepared_at_utc"]) + timedelta(seconds=index)
        return {
            "schema": repeats.SCHEMA, "status": "completed",
            "plan_sha256": self.plan["plan_sha256"],
            "scene_sha256": self.plan["scene_sha256"],
            "photon_seed": seed, "cloud_seed": 7, "packets": repeats.PACKETS,
            "started_at_utc": started.isoformat(),
            "finished_at_utc": (started + timedelta(seconds=1)).isoformat(),
            "wall_seconds": 1.,
            "runtime": {"fixture": "synthetic; no physical kernel execution"},
            "result": {
                "diagnostics": {"seed": seed, "n_packets": repeats.PACKETS,
                                "polarisation": True, "particle_phase": "synthetic Mie fixture",
                                "maximum_degree_of_polarisation": .8},
                "budget": {
                    "fractions": fractions,
                    "fraction_standard_errors": {name: .01 for name in repeats.BUDGET_NAMES},
                    "batch_fraction_standard_errors": {name: .02 for name in repeats.BUDGET_NAMES},
                    "maximum_packet_closure_error": 0., "unfinished_included_in_budget": True,
                },
                "voxel_detector": {
                    "shape": [24, 1, 20],
                    "actinic_photon_flux_m2_s_nm": values.tolist(),
                    "actinic_standard_error_m2_s_nm": errors.tolist(),
                    "sampled_mask": (values > 0).tolist(),
                    "unvisited_cells": int(np.count_nonzero(values == 0)),
                },
                "actinic_photon_flux_m2_s_nm": [float(index)] * 20,
                "actinic_standard_error_m2_s_nm": [.5] * 20,
            },
        }

    def save_all(self):
        for seed in repeats.SEEDS:
            record = self.record(seed)
            relative = "results/" + str(seed) + ".json.gz"
            receipt = repeats.write_new(self.directory / relative, record, compressed=True)
            receipt.update(photon_seed=seed, plan_sha256=self.plan["plan_sha256"], result_path=relative)
            repeats.write_new(self.directory / "receipts" / (str(seed) + ".json"), receipt)
            repeats.write_new(self.directory / "attempts" / (str(seed) + ".json"), {
                "seed": seed, "started_at_utc": record["started_at_utc"],
                "plan_sha256": self.plan["plan_sha256"], "attempt": 1,
            })

    def test_sample_sd_and_standard_error_match_hand_calculation(self):
        row = repeats.variation([1, 2, 3, 4], [.5] * 4)
        sd = math.sqrt(5 / 3)
        self.assertEqual(row["mean"], 2.5)
        self.assertAlmostEqual(row["sample_sd"], sd)
        self.assertAlmostEqual(row["between_run_standard_error_of_mean"], sd / 2)
        self.assertEqual((row["minimum"], row["maximum"]), (1., 4.))
        self.assertEqual(row["rms_within_run_standard_error"], .5)
        self.assertAlmostEqual(row["sd_over_rms_internal_error"], sd / .5)

    def test_zero_internal_error_keeps_undefined_ratio_explicit(self):
        row = repeats.variation([0, 0, 0, 0], [0, 0, 0, 0])
        self.assertIsNone(row["sd_over_rms_internal_error"])
        self.assertEqual(row["sample_sd"], 0.)

    def test_incomplete_or_extra_seeds_cannot_be_summarized(self):
        records = {seed: self.record(seed) for seed in repeats.SEEDS}
        with self.assertRaisesRegex(ValueError, "Missing or extra seed"):
            repeats.summarize(self.plan, {seed: row for seed, row in records.items() if seed != 4409})
        with self.assertRaisesRegex(ValueError, "Missing or extra seed"):
            repeats.summarize(self.plan, {**records, 9999: records[1103]})

    def test_all_cells_remain_in_summary_with_zero_and_partial_coverage(self):
        report = repeats.summarize(self.plan, {seed: self.record(seed) for seed in repeats.SEEDS})
        voxel = report["voxel_between_run_variation"]
        self.assertEqual(voxel["grid_cells"], 480)
        self.assertEqual(voxel["visited_run_count"][0][0][:3], [0, 2, 4])
        self.assertEqual(voxel["mean"][0][0][:3], [0., 1.5, 2.5])
        self.assertEqual([row["unvisited_cells"] for row in report["per_run"]], [2, 1, 2, 1])
        whole_field_means = [(478 * index + (index if index % 2 == 0 else 0)) / 480
                             for index in range(1, 5)]
        expected_mean = math.fsum(whole_field_means) / 4
        expected_sd = math.sqrt(math.fsum((value - expected_mean) ** 2
                                         for value in whole_field_means) / 3)
        whole_field = report["equal_volume_voxel_mean_between_run_variation"]
        self.assertAlmostEqual(whole_field["mean"], expected_mean)
        self.assertAlmostEqual(whole_field["sample_sd"], expected_sd)
        self.assertFalse(report["statistical_significance_claimed"])
        self.assertFalse(report["independent_algorithm"])

    def test_roundtrip_recomputes_report_without_transport(self):
        self.save_all()
        report = repeats.analyze(self.directory)
        repeats.write_new(self.directory / "report.json", report)
        verification = repeats.verify(self.directory)
        self.assertTrue(verification["verification_passed"])
        self.assertEqual(verification["new_solver_calls"], 0)
        self.assertEqual(verification["total_retained_packets"], 80000)
        self.forbidden.assert_not_called()

    def test_partial_result_inventory_cannot_be_accepted(self):
        self.save_all()
        (self.directory / "results/4409.json.gz").unlink()
        with self.assertRaisesRegex(ValueError, "Full exact run inventory"):
            repeats.analyze(self.directory)
        self.forbidden.assert_not_called()

    def test_changed_result_bytes_are_rejected(self):
        self.save_all()
        path = self.directory / "results/1103.json.gz"
        raw = path.read_bytes()
        path.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        with self.assertRaisesRegex(ValueError, "raw report bytes changed"):
            repeats.analyze(self.directory)

    def test_saved_analysis_cannot_change_independently_of_raw_fields(self):
        self.save_all()
        report = repeats.analyze(self.directory)
        report["budget_between_run_variation"]["escaped"]["mean"] += .1
        repeats.write_new(self.directory / "report.json", report)
        with self.assertRaisesRegex(ValueError, "Saved inter-run analysis differs"):
            repeats.verify(self.directory)

    def test_retained_failure_prevents_complete_experiment_claim(self):
        self.save_all()
        repeats.write_new(self.directory / "failures/1103.json", {"seed": 1103, "status": "failed"})
        with self.assertRaisesRegex(ValueError, "Retained failed run"):
            repeats.analyze(self.directory)

    def test_repeat_attempt_and_preplan_execution_are_rejected(self):
        self.save_all()
        path = self.directory / "attempts/1103.json"
        attempt = repeats.read(path)
        attempt["attempt"] = 2
        path.write_bytes(repeats.encoded(attempt))
        with self.assertRaisesRegex(ValueError, "Attempt chronology changed"):
            repeats.analyze(self.directory)
        record = self.record(1103)
        record["started_at_utc"] = "2000-01-01T00:00:00+00:00"
        with self.assertRaisesRegex(ValueError, "chronology precedes preregistration"):
            repeats.validate_run(record, self.plan, 1103)

    def test_completed_seed_cannot_be_run_again(self):
        self.save_all()
        with self.assertRaisesRegex(ValueError, "No reruns or overwrites"):
            repeats.run_seed(self.directory, 1103)
        self.forbidden.assert_not_called()

    def test_rehashed_plan_cannot_change_registered_seeds(self):
        plan = deepcopy(self.plan)
        plan["photon_seeds"][0] = 7777
        plan["plan_sha256"] = repeats.canonical({key: value for key, value in plan.items()
                                                if key != "plan_sha256"})
        (self.directory / "plan.json").write_bytes(repeats.encoded(plan))
        with self.assertRaisesRegex(ValueError, "experiment design differs"):
            repeats.read_plan(self.directory)

    def test_changed_source_binding_or_archived_driver_is_rejected(self):
        with patch.object(repeats, "source_binding", return_value={"sha256": "changed"}):
            with self.assertRaisesRegex(ValueError, "Source bytes differ"):
                repeats.read_plan(self.directory)
        with (self.directory / "executed-driver.py").open("ab") as stream:
            stream.write(b"\n# altered archived driver\n")
        with self.assertRaisesRegex(ValueError, "Executed driver differs"):
            repeats.read_plan(self.directory)

    def test_changed_scene_is_rejected(self):
        scene = repeats.read(self.directory / "scene.json")
        scene["cloud_seed"] = 8
        (self.directory / "scene.json").write_bytes(repeats.encoded(scene))
        with self.assertRaisesRegex(ValueError, "Fixed physical scene changed"):
            repeats.read_plan(self.directory)

    def test_wrong_seed_invalid_photon_budget_and_nonfinite_field_are_rejected(self):
        record = self.record(1103)
        record["photon_seed"] = 2207
        with self.assertRaisesRegex(ValueError, "Run identity"):
            repeats.validate_run(record, self.plan, 1103)
        record = self.record(1103)
        record["result"]["budget"]["fractions"]["escaped"] += .01
        with self.assertRaisesRegex(ValueError, "photon conservation"):
            repeats.validate_run(record, self.plan, 1103)
        record = self.record(1103)
        record["result"]["voxel_detector"]["actinic_photon_flux_m2_s_nm"][0][0][2] = float("nan")
        with self.assertRaisesRegex(ValueError, "Invalid retained field"):
            repeats.validate_run(record, self.plan, 1103)


if __name__ == "__main__":
    unittest.main()
