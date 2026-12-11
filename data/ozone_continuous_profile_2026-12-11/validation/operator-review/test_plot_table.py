"""Small synthetic guards for the report-to-chart table, without rendering."""
import copy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from research_tools import plot_ozone_continuation as plot


def fixture():
    pairs = [{"refinements": list(pair), "relative_L1": value} for pair, value in
        zip(((4, 8), (8, 16), (16, 32)), (.04, .02, .01))]
    controls = {}
    for kind in ("time-control", "ode-control"):
        controls[kind] = {"relative_to_nominal_spatial_L1": 0.,
            "below_declared_contamination_limit": True,
            "per_grid_full_profile_sensitivity": {
                str(level): {"relative_to_nominal_column": .125,
                             "acceptance_threshold_applied": False} for level in (16, 32)}}
    continuous = {"height_refinements": [4, 8, 16, 32], "vertical_layers": [76, 152, 304, 608],
        "continuous_profile_analysis": {"pairs": pairs, "observed_orders": [1., 1.]},
        "sensitivity_controls": controls}
    fixed = {"fixed_common_grid_cells": 76,
        "fixed_common_grid_profile_analysis": {"pairs": copy.deepcopy(pairs), "observed_orders": [2., 2.]}}
    scalar = {"height_analysis": {"O3_column_m2": {"refinements": [4, 8, 16, 32],
        "values": [16., 12., 11., 10.75], "triplets": [
            {"refinements": [4, 8, 16], "observed_order": 2.},
            {"refinements": [8, 16, 32], "observed_order": 2.}]}}}
    return continuous, fixed, scalar


class PlotTableTests(unittest.TestCase):
    def test_shared_control_shift_survives_zero_interaction(self):
        rows = plot.table_rows(*fixture())
        self.assertEqual(len(rows), 21)
        self.assertEqual([row["value"] for row in rows if row["panel"] == "full_control_shift"], [12.5] * 4)
        self.assertEqual([row["value"] for row in rows if row["panel"] == "spatial_difference_control"], [0., 0.])
        scalar = next(row for row in rows if row["panel"] == "relative_difference" and row["metric"] == "scalar_column")
        self.assertAlmostEqual(scalar["value"], 100 * 4 / 12)
        self.assertEqual(scalar["vertical_cells"], "76/152")

    def test_unidentified_orders_are_preserved_without_nan(self):
        continuous, fixed, scalar = fixture()
        continuous["continuous_profile_analysis"]["observed_orders"] = []
        scalar["height_analysis"]["O3_column_m2"]["triplets"] = []
        rows = plot.table_rows(continuous, fixed, scalar)
        self.assertEqual(sum(row["status"] == "not_identified" for row in rows), 4)
        self.assertNotIn(b"nan", plot.csv_bytes(rows).lower())
        self.assertIn(b",,dimensionless,not_identified", plot.csv_bytes(rows))

    def test_misaligned_pairs_and_nonfinite_values_are_rejected(self):
        continuous, fixed, scalar = fixture()
        fixed["fixed_common_grid_profile_analysis"]["pairs"][0]["refinements"] = [8, 16]
        with self.assertRaises(ValueError):
            plot.table_rows(continuous, fixed, scalar)
        continuous, fixed, scalar = fixture()
        continuous["sensitivity_controls"]["time-control"]["per_grid_full_profile_sensitivity"]["16"]["relative_to_nominal_column"] = float("nan")
        with self.assertRaises(ValueError):
            plot.table_rows(continuous, fixed, scalar)

    def test_new_full_shift_acceptance_threshold_is_rejected(self):
        continuous, fixed, scalar = fixture()
        continuous["sensitivity_controls"]["time-control"]["per_grid_full_profile_sensitivity"]["16"]["acceptance_threshold_applied"] = True
        with self.assertRaises(ValueError):
            plot.table_rows(continuous, fixed, scalar)


if __name__ == "__main__":
    unittest.main()
