"""Synthetic inputs below test the comparator, never the atmospheric model."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import hashlib
import io
import json
import math
from pathlib import Path
import tempfile
import unittest

from research_tools.atmosphere_observations import (
    CONDITION_BOUNDS, IRRADIANCE_UNITS, RADIANCE_UNITS, ValidationError,
    canonical_sha256, compare_observation, main, observation_template,
    read_json, select_experiment, validate_observation,
)


def synthetic_pair():
    """Analytic straight line and explicitly synthetic values, not measurements."""
    conditions = {
        "surface_altitude_m": 0.0, "solar_elevation_deg": 35.0,
        "aerosol_optical_depth_550": 0.05, "aerosol_angstrom": 1.3,
        "aerosol_single_scattering_albedo": 0.94, "aerosol_asymmetry": 0.7,
        "cloud_liquid_water_g_m3": 0.0, "cloud_base_m": 2000.0,
        "cloud_thickness_m": 1000.0, "droplet_radius_um": 10.0,
        "surface_albedo": 0.08, "solar_scale": 1.0,
    }
    obs = observation_template()
    obs.update({"id": "synthetic-comparator-unit-test", "conditions": conditions,
                "conditions_unavailable": {}})
    obs["spectrum"].update({"wavelengths": [425, 475, 525, 575], "values": [1, 2, 3, 4],
                            "resolution_note": "Synthetic mathematical point values."})
    obs["geometry"].update({"model_geometry": "exterior", "model_geometry_unavailable_reason": None,
                            "angular_response": "hemisphere", "notes": "Synthetic horizontal receiver."})
    obs["time"] = {"start_utc": "2000-01-01T00:00:00Z", "end_utc": "2000-01-01T00:00:00Z",
                   "sampling": "instantaneous", "unavailable_reason": None}
    obs["provenance"] = {
        "kind": "synthetic", "source_uri": "urn:keum:test:atmosphere-observation-comparator",
        "citation": "Analytic test fixture; no observational data.",
        "instrument": "None: generated numbers.", "calibration": "Not applicable: synthetic.",
        "processing": "Analytic straight-line test with fixed 0.5 offset.",
        "independent_of_model": False, "raw_data_sha256": None,
        "raw_data_unavailable_reason": "No measurement was performed.",
    }
    obs["uncertainty"] = {"kind": "standard", "units": IRRADIANCE_UNITS,
                          "values": [0.25] * 4, "coverage_factor": 1,
                          "spectral_correlation": "independent",
                          "notes": "Synthetic diagonal uncertainty for arithmetic tests only."}
    files = {"synthetic-model.txt": hashlib.sha256(b"analytic line, not a physical solver").hexdigest()}
    parameters = {k: v for k, v in conditions.items() if k != "surface_altitude_m"}
    parameters.update({"case": "example", "geometry": "exterior", "display_exposure": 100,
                       "solar_elevation_deg": 20.0})
    matrix = [[1.0, 3.0, 5.0], [1.0, 3.0, 5.0]]
    experiment = {
        "schema": "keum.atmosphere-experiment.v2", "status": "completed",
        "model_version": "synthetic-test-only", "parameters": parameters,
        "source_binding": {"sha256": canonical_sha256(files), "files_sha256": files},
        "grid": {"wavelengths_nm": [400, 500, 600], "z_edges_m": [0, 1000]},
        "radiation": {"wavelengths_nm": [400, 500, 600], "z_edges_m": [0, 1000],
                      "down_flux_W_m2_nm": matrix,
                      "direct_down_flux_W_m2_nm": deepcopy(matrix),
                      "diffuse_down_flux_W_m2_nm": deepcopy(matrix)},
        "history": [{"time_s": 60, "solar_elevation_deg": 35.0}],
        "diagnostics": {"source_unchanged_during_run": True},
    }
    return obs, experiment


class ObservationComparisonTests(unittest.TestCase):
    def setUp(self):
        self.obs, self.model = synthetic_pair()

    def test_analytic_interpolation_integrals_residuals_and_uncertainty(self):
        report = compare_observation(self.obs, self.model)
        self.assertEqual(report["samples"]["model_W_m2_nm"], [1.5, 2.5, 3.5, 4.5])
        self.assertEqual(report["samples"]["residual_W_m2_nm"], [0.5] * 4)
        self.assertEqual(report["metrics"]["rmse_W_m2_nm"], 0.5)
        self.assertEqual(report["metrics"]["observation_integral_W_m2"], 375)
        self.assertEqual(report["metrics"]["model_integral_W_m2"], 450)
        self.assertEqual(report["metrics"]["integral_difference_W_m2"], 75)
        self.assertEqual(report["uncertainty"]["standardized_residuals"], [2] * 4)
        self.assertAlmostEqual(report["uncertainty"]["observation_integral_standard_uncertainty_W_m2"],
                               0.25 * math.sqrt(25**2 + 50**2 + 50**2 + 25**2))
        self.assertFalse(report["observational_validation"])
        self.assertEqual(report["empirical_status"], "not_established")

    def test_no_fitted_scale_offset_or_display_exposure(self):
        self.obs["spectrum"]["values"] = [3, 5, 7, 9]
        report = compare_observation(self.obs, self.model)
        self.assertEqual(report["samples"]["residual_W_m2_nm"], [-1.5, -2.5, -3.5, -4.5])
        self.assertGreater(report["metrics"]["rmse_W_m2_nm"], 3)
        self.assertEqual(report["method"]["scale_factor"], 1)
        self.assertEqual(report["method"]["offset"], 0)
        self.assertFalse(report["method"]["display_exposure_used"])
        self.assertEqual(report["method"]["fitted_parameters"], [])

    def test_excludes_outside_points_and_reports_actual_coverage(self):
        self.obs["spectrum"]["wavelengths"] = [350, 425, 575, 650]
        report = compare_observation(self.obs, self.model)
        self.assertEqual(report["samples"]["wavelengths_nm"], [425, 575])
        self.assertEqual(report["coverage"]["excluded_observation_indices"], [0, 3])
        self.assertEqual(report["coverage"]["common_range_nm"], [400, 600])
        self.assertEqual(report["coverage"]["evaluated_range_nm"], [425, 575])
        self.assertEqual(report["coverage"]["observation_point_fraction"], 0.5)
        self.assertEqual(report["coverage"]["observation_span_fraction"], 0.5)
        self.assertEqual(report["coverage"]["largest_compared_observation_gap_nm"], 150)
        self.assertFalse(report["coverage"]["continuous_spectral_coverage_verified"])

    def test_requested_range_does_not_invent_boundary_values(self):
        report = compare_observation(self.obs, self.model, minimum_nm=450, maximum_nm=550)
        self.assertEqual(report["coverage"]["evaluated_range_nm"], [475, 525])
        self.assertEqual(report["samples"]["observation_indices"], [1, 2])
        for bounds in ({"minimum_nm": 600}, {"maximum_nm": 450},
                       {"minimum_nm": 550, "maximum_nm": 450}, {"minimum_nm": math.nan}):
            with self.subTest(bounds=bounds), self.assertRaises(ValidationError):
                compare_observation(self.obs, self.model, **bounds)

    def test_rejects_unsorted_repeated_or_nonfinite_grid_and_boolean_values(self):
        for field, values in (("wavelengths", [425, 475, 475, 575]),
                              ("wavelengths", [425, 525, 475, 575]),
                              ("wavelengths", [425, 475, math.nan, 575]),
                              ("values", [1, True, 3, 4]), ("values", [1, 2, math.inf, 4])):
            obs = deepcopy(self.obs)
            obs["spectrum"][field] = values
            with self.subTest(field=field, values=values), self.assertRaises(ValidationError):
                validate_observation(obs)

    def test_radiance_is_valid_metadata_but_incompatible_with_irradiance(self):
        self.obs["quantity"].update({"kind": "spectral_radiance", "units": RADIANCE_UNITS})
        self.obs["uncertainty"]["units"] = RADIANCE_UNITS
        self.obs["geometry"].update({"measurement_plane": "view_direction", "angular_response": "directional"})
        self.assertTrue(validate_observation(self.obs)["well_formed"])
        with self.assertRaisesRegex(ValidationError, "radiance"):
            compare_observation(self.obs, self.model)

    def test_units_normal_plane_band_averages_and_wrong_component_geometry_rejected(self):
        variants = [
            ("quantity", "units", "W m-2 um-1"),
            ("spectrum", "wavelength_units", "um"),
            ("geometry", "measurement_plane", "sun_normal"),
            ("geometry", "direction", "upwelling"),
            ("spectrum", "sampling", "band_average"),
            ("geometry", "angular_response", "solar_beam"),
        ]
        for section, key, value in variants:
            obs = deepcopy(self.obs)
            obs[section][key] = value
            with self.subTest(key=key), self.assertRaises(ValidationError):
                compare_observation(obs, self.model)

    def test_expanded_uncertainty_is_converted_using_declared_factor(self):
        self.obs["uncertainty"].update({"kind": "expanded", "coverage_factor": 2, "values": [0.5] * 4})
        report = compare_observation(self.obs, self.model)
        self.assertEqual(report["uncertainty"]["standard_uncertainty_W_m2_nm"], [0.25] * 4)
        self.assertEqual(report["uncertainty"]["rms_standardized_residual"], 2)
        self.assertIsNone(report["uncertainty"]["statistical_acceptance_test"])

    def test_unknown_covariance_has_no_integral_uncertainty(self):
        self.obs["uncertainty"]["spectral_correlation"] = "unknown"
        report = compare_observation(self.obs, self.model)
        self.assertIsNone(report["uncertainty"]["observation_integral_standard_uncertainty_W_m2"])
        self.assertEqual(report["uncertainty"]["standardized_residuals"], [2] * 4)

    def test_absent_uncertainty_is_explicit_and_never_treated_as_zero(self):
        self.obs["uncertainty"].update({"kind": "not_available", "values": None,
                                       "coverage_factor": None, "spectral_correlation": "unknown"})
        report = compare_observation(self.obs, self.model)
        self.assertFalse(report["uncertainty"]["available"])
        self.assertIsNone(report["uncertainty"]["standardized_residuals"])
        for kind, factor, values in (("standard", 2, [1] * 4), ("standard", 1, [0] * 4),
                                    ("expanded", 0, [1] * 4), ("standard", 1, [1])):
            obs = deepcopy(self.obs)
            obs["uncertainty"].update({"kind": kind, "coverage_factor": factor, "values": values})
            with self.subTest(kind=kind, factor=factor, values=values), self.assertRaises(ValidationError):
                validate_observation(obs)

    def test_every_known_condition_mismatch_blocks_comparison(self):
        for key in CONDITION_BOUNDS:
            obs = deepcopy(self.obs)
            obs["conditions"][key] += 0.001
            with self.subTest(condition=key), self.assertRaisesRegex(ValidationError, key):
                compare_observation(obs, self.model)
        self.obs["geometry"]["model_geometry"] = "inversion"
        with self.assertRaisesRegex(ValidationError, "model_geometry"):
            compare_observation(self.obs, self.model)

    def test_final_solar_elevation_used_and_unknown_conditions_marked(self):
        report = compare_observation(self.obs, self.model)
        solar = next(c for c in report["compatibility_checks"] if c["field"] == "solar_elevation_deg")
        self.assertEqual(solar["model"], 35)  # Initial parameter is 20 degrees.
        self.obs["conditions"]["surface_altitude_m"] = None
        self.obs["conditions_unavailable"]["surface_altitude_m"] = "Site altitude missing."
        report = compare_observation(self.obs, self.model)
        altitude = next(c for c in report["compatibility_checks"] if c["field"] == "surface_altitude_m")
        self.assertEqual(altitude["status"], "unchecked")
        self.assertFalse(report["observational_validation"])
        del self.obs["conditions_unavailable"]["surface_altitude_m"]
        with self.assertRaises(ValidationError):
            validate_observation(self.obs)

    def test_interval_average_cannot_be_compared_to_final_instant(self):
        self.obs["time"].update({"sampling": "interval_average", "end_utc": "2000-01-01T00:01:00Z"})
        with self.assertRaisesRegex(ValidationError, "interval-averaged"):
            compare_observation(self.obs, self.model)

    def test_finite_bandwidth_remains_unchecked_and_does_not_imply_validation(self):
        self.obs["spectrum"].update({"bandwidth_fwhm_nm": 2, "instrument_line_shape": "Gaussian"})
        self.obs["provenance"].update({"kind": "measurement", "independent_of_model": True})
        report = compare_observation(self.obs, self.model)
        check = next(c for c in report["compatibility_checks"] if c["field"] == "instrument_spectral_response")
        self.assertEqual(check["status"], "unchecked")
        self.assertFalse(report["observational_validation"])
        self.assertEqual(report["empirical_status"], "not_established")

    def test_negative_measurements_are_preserved_and_zero_integral_has_no_relative_metric(self):
        self.obs["spectrum"]["values"] = [-1, -1, 1, 1]
        report = compare_observation(self.obs, self.model)
        self.assertEqual(report["negative_observation_count"], 2)
        self.assertEqual(report["metrics"]["observation_integral_W_m2"], 0)
        self.assertIsNone(report["metrics"]["relative_integral_bias"])

    def test_forged_synthetic_independence_or_validation_field_is_rejected(self):
        self.obs["provenance"]["independent_of_model"] = True
        with self.assertRaisesRegex(ValidationError, "synthetic"):
            validate_observation(self.obs)
        self.obs["provenance"]["independent_of_model"] = False
        self.obs["observational_validation"] = True
        with self.assertRaisesRegex(ValidationError, "unexpected keys"):
            validate_observation(self.obs)

    def test_numeric_sha256_cannot_impersonate_string_digest(self):
        self.obs["provenance"].update(raw_data_sha256=int("1" * 64), raw_data_unavailable_reason=None)
        with self.assertRaisesRegex(ValidationError, "SHA-256"):
            validate_observation(self.obs)
        self.obs["provenance"]["raw_data_sha256"] = "1" * 64
        self.assertTrue(validate_observation(self.obs)["well_formed"])

    def test_gallery_key_cannot_relabel_a_different_experiment_case(self):
        gallery = {"schema": "keum.atmosphere-gallery.v2", "results": {"clear": self.model}}
        with self.assertRaisesRegex(ValidationError, "parameters.case"):
            select_experiment(gallery, "clear")
        self.model["parameters"]["case"] = "clear"
        self.assertEqual(select_experiment(gallery, "clear"), self.model)

    def test_model_shape_digest_status_and_grid_guards(self):
        broken_models = []
        for mutate in (
            lambda m: m.update(status="running"),
            lambda m: m["diagnostics"].update(source_unchanged_during_run=False),
            lambda m: m["source_binding"].update(sha256="0" * 64),
            lambda m: m["radiation"].update(wavelengths_nm=[400, 500, 601]),
            lambda m: m["radiation"].update(down_flux_W_m2_nm=[[1, 3, 5]]),
            lambda m: m["radiation"].update(down_flux_W_m2_nm=[[1, -1, 5]] * 2),
            lambda m: m.update(history=[]),
        ):
            model = deepcopy(self.model)
            mutate(model)
            broken_models.append(model)
        for index, model in enumerate(broken_models):
            with self.subTest(index=index), self.assertRaises(ValidationError):
                compare_observation(self.obs, model)

    def test_inputs_are_unchanged(self):
        before = deepcopy((self.obs, self.model))
        compare_observation(self.obs, self.model)
        self.assertEqual(before, (self.obs, self.model))

    def test_real_archived_experiment_can_be_read_without_running_solver(self):
        path = Path(__file__).resolve().parents[1] / "demos/atmosphere-gallery.json"
        gallery, _ = read_json(path)
        model = select_experiment(gallery, "clear")
        obs = deepcopy(self.obs)
        obs["conditions"] = {key: model["parameters"][key] for key in CONDITION_BOUNDS
                             if key not in {"surface_altitude_m", "solar_elevation_deg"}}
        obs["conditions"].update(surface_altitude_m=model["grid"]["z_edges_m"][0],
                                  solar_elevation_deg=model["history"][-1]["solar_elevation_deg"])
        report = compare_observation(obs, model)
        self.assertEqual(report["numerical_status"], "computed_descriptive_metrics")
        self.assertFalse(report["observational_validation"])

    def test_cli_file_hashes_and_overwrite_guards(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            obs_path, model_path, output = folder / "obs.json", folder / "model.json", folder / "report.json"
            obs_path.write_text(json.dumps(self.obs), encoding="utf-8")
            model_path.write_text(json.dumps(self.model), encoding="utf-8")
            args = ["compare", "--observation", str(obs_path), "--experiment", str(model_path), "--output", str(output)]
            self.assertEqual(main(args), 0)
            report = json.loads(output.read_text())
            self.assertEqual(report["observation_file_sha256"], hashlib.sha256(obs_path.read_bytes()).hexdigest())
            self.assertEqual(report["experiment_file_sha256"], hashlib.sha256(model_path.read_bytes()).hexdigest())
            with redirect_stderr(io.StringIO()):
                self.assertEqual(main(args), 2)
                self.assertEqual(main(args[:-1] + [str(obs_path), "--force"]), 2)
            self.assertEqual(main(args + ["--force"]), 0)

    def test_strict_json_rejects_duplicates_and_nonfinite_constants(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.json"
            for content in ('{"a":1,"a":2}', '{"a":NaN}', '{"a":Infinity}'):
                path.write_text(content)
                with self.subTest(content=content), self.assertRaises(ValidationError):
                    read_json(path)

    def test_gallery_requires_case_and_template_is_not_fabricated_data(self):
        gallery = {"schema": "keum.atmosphere-gallery.v2", "results": {"example": self.model}}
        with self.assertRaises(ValidationError):
            select_experiment(gallery)
        self.assertEqual(select_experiment(gallery, "example"), self.model)
        with self.assertRaises(ValidationError):
            select_experiment(self.model, "example")
        with self.assertRaises(ValidationError):
            validate_observation(observation_template())
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["template"]), 0)
        self.assertEqual(json.loads(output.getvalue())["spectrum"]["values"], [])


if __name__ == "__main__":
    unittest.main()
