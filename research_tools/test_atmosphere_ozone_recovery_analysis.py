"""The compact loader must reproduce the unchanged campaign report exactly."""
import copy
from pathlib import Path
import unittest
from unittest.mock import patch

from research_tools import atmosphere_ozone_recovery_analysis as recovery


class RecoveryAnalysisTests(unittest.TestCase):
    def test_compact_report_equals_original_for_full_synthetic_campaign(self):
        campaign = recovery.campaign
        def result(level, shift=0.):
            ozone = 100. + 3. / level**2 + shift
            return {"grid": {"z_edges_m": [i / level for i in range(level + 1)]},
                    "concentrations_m3": {"O3": [ozone] * level, "O1D": [1.] * level},
                    "initial_concentrations_m3": {"O3": [100.] * level},
                    "_fixture_metrics": {key: ozone for key in campaign.convergence.METRIC_UNITS},
                    "unneeded_large_payload": [[1.] * 1000] * 100}
        task_names = ["r1_backend-equivalence"] + [f"r{level}_{role}" for role in
            ("height", "time-control", "ode-control") for level in (16, 32)]
        results = {name: result(int(name.split("_")[0][1:])) for name in task_names}
        provenance = {level: {"fixture": level} for level in (1, 4, 8)}
        plan = {"tasks": {name: {} for name in task_names}, "plan_sha256": "synthetic-plan",
                "upstream": [provenance[level] for level in (1, 4, 8)],
                "backend_equivalence_absolute_tolerance_m3": .1,
                "backend_equivalence_relative_tolerance": 3e-10,
                "control_contamination_limit_fraction": .1, "policy": campaign.convergence.POLICY}
        def upstream(level):
            return result(level), provenance[level]
        with patch.object(campaign, "read_plan", return_value=plan), \
             patch.object(campaign, "load", side_effect=lambda directory, name: copy.deepcopy(results[name])), \
             patch.object(campaign, "upstream", side_effect=upstream), \
             patch.object(campaign, "_metrics", side_effect=lambda value: value["_fixture_metrics"]):
            expected = campaign.analyze(Path("synthetic"))
            actual = recovery.analyze(Path("synthetic"))
            self.assertEqual(actual, expected)
            self.assertTrue(actual["ozone_supported_by_profile_and_controls"])


if __name__ == "__main__":
    unittest.main()
