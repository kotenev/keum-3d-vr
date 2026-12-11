"""Independent analytical controls for the NOAA ozone observation adapter."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from research_tools import atmosphere_ozonesonde as ozone


def sounding(rows=None):
    # 1e17 m^-3 at 250 K corresponds to this partial pressure in mPa.
    partial = 1e17 * ozone.K_BOLTZMANN * 250 * 1e3
    rows = rows or [(i, f"{i / 10:.3f}", 1., partial) for i in range(10, 15)]
    header = "\n".join([
        "Ozone Sonde Vertical Profile Data: 02 April 2020, SkySonde Processor Version test",
        "Data are 0.10-km vertical averages centered on the listed altitudes.",
        "Station        : Synthetic control (not an observation)",
        "Station Height : 1000 meters", "Latitude       : 0", "Longitude      : 0",
        "Flight Number  : SYNTHETIC", "Launch Date    : 01 April 2020", "Launch Time    : 21:23:51 GMT",
        ozone.HEADER, ozone.UNITS,
    ])
    values = [f"{level} 900 {height} 300 -23.15 999.9 999 {p} 0.1 0 20 {n} 200 5"
              for level, height, n, p in rows]
    return (header + "\n" + "\n".join(values) + "\n").encode()


class OzonesondeTests(unittest.TestCase):
    def test_units_and_launch_date_use_metadata_not_processing_date(self):
        profile = ozone.parse_l100(sounding())
        row = profile["rows"][1]
        self.assertEqual(profile["launch_time_utc"], "2020-04-01T21:23:51+00:00")
        self.assertEqual(row["O3_number_density_m3"], 1e17)
        self.assertAlmostEqual(row["temperature_K"], 250.)
        self.assertEqual(row["pressure_Pa"], 90000.)
        self.assertAlmostEqual(row["independent_p_over_kT_m3"] / 1e17, 1.)
        self.assertEqual(row["O3_reported_uncertainty_percent"], 5.)
        self.assertIsNone(profile["uncertainty_coverage_factor"])
        self.assertFalse(profile["altitude_datum_matched_to_model"])

    def test_rejects_relabelled_units(self):
        for old, new in ((b"mPa", b"Pa"), (b"10^11/cc", b"m-3"), (b"0.10-km", b"1.00-km")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                ozone.parse_l100(sounding().replace(old, new))

    def test_rejects_reordered_columns_and_nonfinite_records(self):
        for data in (sounding().replace(b"Press Alt", b"Alt Press"),
                     sounding().replace(b"900", b"nan", 1), sounding().replace(b"900", b"inf", 1)):
            with self.assertRaises(ValueError):
                ozone.parse_l100(data)

    def test_rejects_duplicate_and_descending_heights(self):
        for heights in ([(10, "1.000", 1, 1), (11, "1.000", 1, 1), (12, "1.200", 1, 1)],
                        [(10, "1.000", 1, 1), (11, "0.900", 1, 1), (12, "1.200", 1, 1)]):
            with self.assertRaises(ValueError):
                ozone.parse_l100(sounding(heights))

    def test_piecewise_model_bin_integral_handles_cell_edges(self):
        # [100, 200] overlaps 30 m of density 2 and 70 m of density 6.
        self.assertEqual(ozone.model_bin_average([0, 130, 400], [2, 6], 100, 200), 4.8)
        self.assertEqual(ozone.model_bin_average([0, 130, 400], [2, 6], 130, 400), 6.)

    def test_extrapolation_is_rejected(self):
        for bounds in ((-1, 100), (10, 401), (100, 100)):
            with self.assertRaises(ValueError):
                ozone.model_bin_average([0, 400], [2], *bounds)

    def test_constant_density_analytical_column_and_no_false_validation(self):
        profile = ozone.parse_l100(sounding())
        result = ozone.compare_profile(profile, [0, 2000], [1e17])
        # Exclude first/last rows because full bins lack supported endpoint extent.
        self.assertEqual(result["used_bins"], 3)
        self.assertEqual(result["compared_depth_m"], 300.)
        self.assertEqual(result["observed_partial_column_m2"], 3e19)
        self.assertEqual(result["model_partial_column_m2"], 3e19)
        self.assertEqual(result["normalized_L1_profile_difference"], 0.)
        self.assertFalse(result["total_column_comparison"])
        self.assertFalse(result["observational_validation"])

    def test_missing_ozone_bin_is_not_bridged_or_dropped_from_extent(self):
        rows = [(i, f"{i / 10:.3f}", 999.9 if i == 12 else 1., 1.) for i in range(10, 15)]
        profile = ozone.parse_l100(sounding(rows))
        result = ozone.compare_profile(profile, [0, 2000], [1e17])
        self.assertEqual(result["used_bins"], 2)
        self.assertEqual(result["missing_depth_inside_extent_m"], 100.)
        self.assertEqual(result["observed_partial_column_m2"], 2e19)
        self.assertEqual(result["model_partial_column_m2"], 2e19)

    def test_rounded_pressure_does_not_replace_native_mean_number_density(self):
        rows = [(i, f"{i / 10:.3f}", 1., 0.) for i in range(10, 15)]
        result = ozone.compare_profile(ozone.parse_l100(sounding(rows)), [0, 2000], [1e17])
        self.assertEqual(result["observed_partial_column_m2"], 3e19)

    def test_equal_columns_do_not_hide_profile_error(self):
        profile = ozone.parse_l100(sounding())
        result = ozone.compare_profile(profile, [0, 1150, 1250, 2000], [.5e17, 1e17, 1.5e17])
        self.assertEqual(result["normalized_mean_bias"], 0.)
        self.assertAlmostEqual(result["normalized_L1_profile_difference"], 1 / 3)
        self.assertFalse(result["observational_validation"])

    def test_no_network_during_replay(self):
        root = ozone.ROOT / "data/atmosphere_ozonesonde_2026-12-11"
        if not (root / "acquisition.json").exists():
            self.skipTest("raw-source campaign is not installed")
        with patch.object(ozone, "urlopen", side_effect=AssertionError("network during replay")):
            receipt = ozone.acquire(root)
        self.assertEqual(len(receipt["sources"]), 4)
        self.assertTrue(all(row["status"] == "acquired" for row in receipt["sources"]))

    def test_modified_acquisition_or_raw_bytes_fail_closed(self):
        root = ozone.ROOT / "data/atmosphere_ozonesonde_2026-12-11"
        if not (root / "acquisition.json").exists():
            self.skipTest("raw-source campaign is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "plan.json").write_bytes((root / "plan.json").read_bytes())
            (path / "acquisition.json").write_bytes((root / "acquisition.json").read_bytes())
            (path / "raw").mkdir()
            for source in ozone.FILES:
                (path / "raw" / source).write_bytes((root / "raw" / source).read_bytes())
            target = path / "raw" / ozone.FILES[0]
            target.write_bytes(target.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "raw observation changed"):
                ozone.acquire(path)


if __name__ == "__main__":
    unittest.main()
