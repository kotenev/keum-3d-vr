"""Synthetic format/arithmetic tests and an exact archived NOAA record check."""
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import tempfile
import unittest

from . import atmosphere_surfrad as surfrad
from .atmosphere_observations import ValidationError, canonical_sha256

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "https://example.invalid/synthetic-surfrad.dat"


def raw_fixture(*, year=2020, month=6, day=21, hour=19, minute=0, par=100, flag=0):
    date = datetime(year, month, day)
    values = {name: 0.0 for name in surfrad.MEASUREMENTS}
    values["par"] = par
    fields = [year, date.timetuple().tm_yday, month, day, hour, minute,
              f"{hour+minute/60:.3f}", 21.4]
    for name in surfrad.MEASUREMENTS:
        fields.extend([values[name], flag if name == "par" else 0])
    return ("Synthetic test station\n40.05 -88.37 213 m version 1\n"+
            " ".join(map(str, fields))+"\n").encode()


def model_fixture():
    parameters = {
        "case": "clear", "geometry": "exterior", "solar_elevation_deg": 68.6,
        "end_solar_elevation_deg": None, "surface_altitude_m": 213,
        "duration_s": 0, "preillumination_s": 0, "aerosol_optical_depth_550": 0.05,
        "aerosol_angstrom": 1.3, "aerosol_single_scattering_albedo": .94,
        "aerosol_asymmetry": .7, "cloud_liquid_water_g_m3": 0,
        "cloud_base_m": 2000, "cloud_thickness_m": 1000, "droplet_radius_um": 10,
        "surface_albedo": .08, "solar_scale": 1,
    }
    files = {"synthetic-model.py": "a"*64}
    x, z = [300, 400, 700, 830], [213, 1000]
    return {"schema": "keum.atmosphere-experiment.v2", "status": "completed",
            "diagnostics": {"source_unchanged_during_run": True},
            "source_binding": {"sha256": canonical_sha256(files), "files_sha256": files},
            "parameters": parameters, "grid": {"wavelengths_nm": x, "z_edges_m": z},
            "radiation": {"wavelengths_nm": x, "z_edges_m": z,
                          "down_flux_W_m2_nm": [[1, 1, 1, 1], [1, 1, 1, 1]]},
            "history": [{"solar_elevation_deg": 68.6, "time_s": 0}]}


class FormatTests(unittest.TestCase):
    def test_exact_record_retains_time_interval_and_midpoint(self):
        raw = raw_fixture()
        data = surfrad.parse_surfrad(raw, source_uri=SOURCE,
                                    expected_sha256=hashlib.sha256(raw).hexdigest())
        row = surfrad.select_sample(data, "2020-06-21T19:00:00Z")
        self.assertEqual(row["time"], {"start_utc": "2020-06-21T18:59:00Z",
                                     "end_utc": "2020-06-21T19:00:00Z",
                                     "midpoint_utc": "2020-06-21T18:59:30Z",
                                     "averaging_seconds": 60, "sampling": "interval_average"})
        self.assertEqual(row["values"]["par"], 100)
        self.assertEqual(row["source_line"], 3)
        self.assertFalse(data["source"]["authenticity_verified_by_parser"])

    def test_midnight_and_legacy_three_minute_window(self):
        data = surfrad.parse_surfrad(raw_fixture(year=2008, month=1, day=1, hour=0), source_uri=SOURCE)
        time = data["records"][0]["time"]
        self.assertEqual(time["start_utc"], "2007-12-31T23:57:00Z")
        self.assertEqual(time["midpoint_utc"], "2007-12-31T23:58:30Z")

    def test_no_nearest_time_substitution_and_explicit_utc(self):
        data = surfrad.parse_surfrad(raw_fixture(), source_uri=SOURCE)
        for value in ("2020-06-21T19:00:01Z", "2020-06-21T19:00:00", "2020-06-21T20:00:00+01:00"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                surfrad.select_sample(data, value)

    def test_source_digest_mismatch_and_changed_bytes_rejected(self):
        raw = raw_fixture()
        with self.assertRaisesRegex(ValidationError, "SHA-256 mismatch"):
            surfrad.parse_surfrad(raw+b"\n", source_uri=SOURCE,
                                  expected_sha256=hashlib.sha256(raw).hexdigest())

    def test_missing_values_require_flag_one_and_are_not_zero(self):
        data = surfrad.parse_surfrad(raw_fixture(par=-9999.9, flag=1), source_uri=SOURCE)
        self.assertIsNone(data["records"][0]["values"]["par"])
        with self.assertRaisesRegex(ValidationError, "missing value requires"):
            surfrad.parse_surfrad(raw_fixture(par=-9999.9, flag=0), source_uri=SOURCE)

    def test_negative_sensor_offset_is_preserved(self):
        data = surfrad.parse_surfrad(raw_fixture(par=-.2), source_uri=SOURCE)
        self.assertEqual(data["records"][0]["values"]["par"], -.2)

    def test_bad_field_count_date_decimal_time_and_nonfinite_rejected(self):
        base = raw_fixture().decode().splitlines()
        for index, replacement in ((1, "172"), (6, "18.000"), (7, "nan"), (7, "181"), (30, "inf"), (31, "-1")):
            parts = base[2].split(); parts[index] = replacement
            altered = ("\n".join([*base[:2], " ".join(parts)])+"\n").encode()
            with self.subTest(index=index, replacement=replacement), self.assertRaises(ValidationError):
                surfrad.parse_surfrad(altered, source_uri=SOURCE)
        with self.assertRaisesRegex(ValidationError, "48 fields"):
            surfrad.parse_surfrad(raw_fixture().rstrip()+b" 1\n", source_uri=SOURCE)

    def test_duplicate_unsorted_dates_and_unsupported_version_rejected(self):
        raw = raw_fixture()
        duplicate = raw + raw.splitlines()[-1] + b"\n"
        with self.assertRaisesRegex(ValidationError, "strictly time ordered"):
            surfrad.parse_surfrad(duplicate, source_uri=SOURCE)
        with self.assertRaisesRegex(ValidationError, "version"):
            surfrad.parse_surfrad(raw.replace(b"version 1", b"version 2"), source_uri=SOURCE)


class BandIntegrationTests(unittest.TestCase):
    def test_constant_spectrum_photon_integral_has_independent_closed_form(self):
        result = surfrad.par_ppfd([300, 500, 800], [1, 1, 1])
        expected = 300*550e-9/(surfrad.PLANCK*surfrad.LIGHT_SPEED*surfrad.AVOGADRO)*1e6
        self.assertAlmostEqual(result, expected, places=10)

    def test_linear_spectrum_exact_photon_weighting_and_nonuniform_band_edges(self):
        x = [350, 413, 550, 690, 760]
        y = [w/400 for w in x]
        expected = (700**3-400**3)/1200 *1e-3/(surfrad.PLANCK*surfrad.LIGHT_SPEED*surfrad.AVOGADRO)
        self.assertAlmostEqual(surfrad.par_ppfd(x, y), expected, places=10)
        energy = surfrad._integral(x, y, 400, 700)
        self.assertAlmostEqual(energy, (700**2-400**2)/800)
        self.assertFalse(math.isclose(surfrad.par_ppfd(x, y), energy*4.6, rel_tol=1e-3))

    def test_missing_band_cannot_be_extrapolated(self):
        for x in ([401, 700], [400, 699], [401, 699]):
            with self.subTest(x=x), self.assertRaisesRegex(ValidationError, "complete instrument band"):
                surfrad.par_ppfd(x, [1, 1])

    def test_current_model_band_cannot_be_called_surfrad_broadband(self):
        with self.assertRaisesRegex(ValidationError, "complete instrument band"):
            surfrad.broadband_irradiance([120.5, 400, 830], [1, 1, 1])
        self.assertEqual(surfrad.broadband_irradiance([200, 4000], [1, 1]), 2720)

    def test_invalid_spectra_rejected(self):
        for x, y in (([400, 400, 700], [1, 1, 1]), ([400, 700], [1, float("nan")]),
                     ([400, 700], [1, -1]), ([400, 700], [True, 1]), ([400, 700], [1])):
            with self.subTest(x=x, y=y), self.assertRaises(ValidationError):
                surfrad.par_ppfd(x, y)


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.daily = surfrad.parse_surfrad(raw_fixture(), source_uri=SOURCE)
        self.model = model_fixture()
        self.plan = surfrad.make_par_plan(self.daily, "2020-06-21T19:00:00Z", self.model["parameters"],
                                          rationale="Synthetic fixed test minute; not a natural observation.")

    def test_conversion_keeps_scientific_gate_unestablished(self):
        report = surfrad.compare_par(self.daily, self.model, self.plan)
        self.assertAlmostEqual(report["comparison"]["observed"], 460)
        self.assertEqual(report["model"]["snapshot_utc"], "2020-06-21T18:59:30Z")
        self.assertFalse(report["observational_validation"])
        self.assertIsNone(report["scientific_gate_passed"])
        self.assertIsNone(report["threshold"])
        self.assertEqual(len(report["readiness_gaps"]), 5)
        self.assertFalse(report["fitting_performed"])

    def test_zero_residual_cannot_create_validation(self):
        scale = 460/surfrad.par_ppfd([300, 400, 700, 830], [1]*4)
        self.model["radiation"]["down_flux_W_m2_nm"] = [[scale]*4, [scale]*4]
        report = surfrad.compare_par(self.daily, self.model, self.plan)
        self.assertAlmostEqual(report["comparison"]["model_minus_observed"], 0)
        self.assertFalse(report["observational_validation"])

    def test_qc_flag_and_missing_measurement_rejected(self):
        for value, flag in ((100, 1), (-9999.9, 1), (100, 2)):
            daily = surfrad.parse_surfrad(raw_fixture(par=value, flag=flag), source_uri=SOURCE)
            plan = surfrad.make_par_plan(daily, "2020-06-21T19:00:00Z", self.model["parameters"], rationale="Synthetic test")
            with self.subTest(flag=flag), self.assertRaisesRegex(ValidationError, "quality control"):
                surfrad.compare_par(daily, self.model, plan)

    def test_changed_parameters_source_and_policy_rejected(self):
        altered = deepcopy(self.model); altered["parameters"]["aerosol_optical_depth_550"] = .2
        with self.assertRaisesRegex(ValidationError, "parameters differ"):
            surfrad.compare_par(self.daily, altered, self.plan)
        altered = deepcopy(self.plan); altered["response"]["reported_PAR_to_PPFD_factor"] = 1
        altered["plan_sha256"] = canonical_sha256({k: v for k, v in altered.items() if k != "plan_sha256"})
        with self.assertRaisesRegex(ValidationError, "fixed channel"):
            surfrad.compare_par(self.daily, self.model, altered)
        changed_daily = surfrad.parse_surfrad(raw_fixture(par=101), source_uri=SOURCE)
        with self.assertRaisesRegex(ValidationError, "source differs"):
            surfrad.compare_par(changed_daily, self.model, self.plan)

    def test_nonzero_duration_mismatched_altitude_angle_and_geometry_rejected(self):
        for key, value in (("duration_s", 60), ("surface_altitude_m", 0), ("solar_elevation_deg", 35),
                           ("end_solar_elevation_deg", 68.6), ("geometry", "inversion"), ("preillumination_s", 60)):
            params = deepcopy(self.model["parameters"]); params[key] = value
            with self.subTest(key=key), self.assertRaises(ValidationError):
                surfrad.make_par_plan(self.daily, "2020-06-21T19:00:00Z", params, rationale="Synthetic test")

    def test_false_model_lower_boundary_and_source_binding_rejected(self):
        model = deepcopy(self.model)
        model["grid"]["z_edges_m"][0] = 0
        with self.assertRaisesRegex(ValidationError, "lower boundary"):
            surfrad.compare_par(self.daily, model, self.plan)
        model = deepcopy(self.model); model["source_binding"]["sha256"] = "0"*64
        with self.assertRaisesRegex(ValidationError, "digest"):
            surfrad.compare_par(self.daily, model, self.plan)

    def test_cli_inspect_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary); raw = folder/"synthetic.dat"; output = folder/"observation.json"
            raw.write_bytes(raw_fixture())
            args = ["inspect", "--raw", str(raw), "--source-uri", SOURCE, "--expected-sha256",
                    hashlib.sha256(raw.read_bytes()).hexdigest(), "--end-utc", "2020-06-21T19:00:00Z",
                    "--output", str(output)]
            self.assertEqual(surfrad.main(args), 0)
            self.assertEqual(json.loads(output.read_text())["sample"]["values"]["par"], 100)
            with self.assertRaises(SystemExit) as caught:
                surfrad.main(args)
            self.assertEqual(caught.exception.code, 2)


class ArchivedMeasurementTests(unittest.TestCase):
    def test_archived_real_measurement_checksum_time_and_quantum_conversion(self):
        path = ROOT/"data/atmosphere_observations_2026-12-08/noaa-surfrad/bon20173.dat"
        raw = path.read_bytes()
        daily = surfrad.parse_surfrad(raw,
            source_uri="https://gml.noaa.gov/aftp/data/radiation/surfrad/bon/2020/bon20173.dat",
            expected_sha256="40e5168044902068cb15f9ff7ef1263deeee099b63e2ac6e1a66223cf1e4a7ee")
        self.assertEqual(len(daily["records"]), 1440)
        self.assertEqual(daily["station"]["surface_altitude_m"], 213)
        row = surfrad.select_sample(daily, "2020-06-21T19:00:00Z")
        self.assertEqual(row["source_line"], 1143)
        self.assertEqual(row["qc"]["par"], 0)
        self.assertEqual(row["values"]["par"], 216.8)
        self.assertAlmostEqual(row["values"]["par"]*surfrad.PAR_TO_PPFD, 997.28)
        self.assertIsNone(row["values"]["windspd"])
        self.assertEqual(row["qc"]["windspd"], 1)


if __name__ == "__main__":
    unittest.main()
