"""Analytic component/band tests plus replay of the immutable NOAA archive."""
from contextlib import redirect_stderr
from copy import deepcopy
import hashlib
import io
import json
import math
from pathlib import Path
import tempfile
import unittest
import zipfile

from . import atmosphere_surfrad_diagnostics as diagnostics
from .atmosphere_observations import ValidationError, canonical_sha256
from .atmosphere_surfrad import (
    AVOGADRO, LIGHT_SPEED, PLANCK, compare_par, make_par_plan, parse_surfrad,
)

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "data/atmosphere_observations_2026-12-08"


def synthetic_inputs(zenith=21.4):
    """Independent explicit NOAA columns and E(lambda)=lambda/400 spectrum."""
    fields = ["2020", "173", "6", "21", "19", "0", "19.000", str(zenith)] + ["0"] * 40
    # One-based NOAA columns 9, 13, 15, 31. These are synthetic mathematical
    # fixtures, never evidence of a real station, atmosphere or calibration.
    fields[8] = str(200 + 100 * math.cos(math.radians(zenith)))
    fields[12], fields[14], fields[30] = "100", "200", "100"
    raw = ("Synthetic diagnostic station\n40.05 -88.37 213 m version 1\n" +
           " ".join(fields) + "\n").encode()
    daily = parse_surfrad(raw, source_uri="https://example.invalid/synthetic.dat")
    params = {
        "case": "synthetic", "geometry": "exterior", "solar_elevation_deg": 90 - zenith,
        "end_solar_elevation_deg": None, "surface_altitude_m": 213,
        "duration_s": 0, "preillumination_s": 0, "aerosol_optical_depth_550": 0.05,
        "aerosol_angstrom": 1.3, "aerosol_single_scattering_albedo": .94,
        "aerosol_asymmetry": .7, "cloud_liquid_water_g_m3": 0,
        "cloud_base_m": 2000, "cloud_thickness_m": 1000, "droplet_radius_um": 10,
        "surface_albedo": .08, "solar_scale": 1,
    }
    x, z = [350, 413, 550, 690, 760], [213, 1000]
    files = {"synthetic-model.txt": "a" * 64}
    model = {
        "schema": "keum.atmosphere-experiment.v2", "status": "completed",
        "diagnostics": {"source_unchanged_during_run": True},
        "source_binding": {"sha256": canonical_sha256(files), "files_sha256": files},
        "parameters": params, "grid": {"wavelengths_nm": x, "z_edges_m": z},
        "radiation": {"wavelengths_nm": x, "z_edges_m": z,
                      "down_flux_W_m2_nm": [[wave / 400 for wave in x]] * 2,
                      "direct_down_flux_W_m2_nm": [[.6 * wave / 400 for wave in x]] * 2,
                      "diffuse_down_flux_W_m2_nm": [[.4 * wave / 400 for wave in x]] * 2},
        "history": [{"solar_elevation_deg": 90 - zenith, "time_s": 0}],
    }
    plan = make_par_plan(daily, "2020-06-21T19:00:00Z", params,
                         rationale="Synthetic analytic component test, not a physical observation")
    return raw, daily, model, plan


def make_archive(folder):
    raw, daily, model, plan = synthetic_inputs()
    def encoded(value):
        return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()
    members = {"snapshot.json": encoded(model), "parameters.json": encoded(model["parameters"]),
               "plan.json": encoded(plan), "comparison.json": encoded(compare_par(daily, model, plan)),
               diagnostics.RAW_MEMBER: raw}
    path = folder / "calculation.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zipped:
        for name, payload in members.items():
            zipped.writestr(name, payload)
    archive_raw = path.read_bytes()
    manifest = {
        "schema": "keum.surfrad-recalculation-archive.v1", "status": "completed",
        "source_binding_sha256": model["source_binding"]["sha256"], "plan_sha256": plan["plan_sha256"],
        "archive": {"path": path.name, "bytes": len(archive_raw),
                    "sha256": hashlib.sha256(archive_raw).hexdigest()},
        "members": [{"path": name, "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}
                    for name, payload in members.items()],
    }
    manifest_path = folder / "manifest.json"
    manifest_path.write_bytes(encoded(manifest))
    pin = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    return path, manifest_path, pin


class AnalyticComponentTests(unittest.TestCase):
    def test_linear_spectrum_closed_form_energy_photons_and_conditional_bound(self):
        _, daily, model, plan = synthetic_inputs()
        report = diagnostics.component_diagnostics(daily, model, plan)
        energy = (700**2 - 400**2) / 800
        photons = ((700**3 - 400**3) / 1200) * 1e-3 / (PLANCK * LIGHT_SPEED * AVOGADRO)
        components = report["model_par_components"]["components"]
        for key, weight in (("total_down", 1), ("direct_down", .6), ("diffuse_down", .4)):
            self.assertAlmostEqual(components[key]["energy_W_m2"], weight * energy, places=10)
            self.assertAlmostEqual(components[key]["ppfd_umol_m2_s"], weight * photons, places=10)
        self.assertAlmostEqual(report["model_par_components"]["diffuse_photon_fraction"], .4)
        direct_observed = 100 * math.cos(math.radians(21.4))
        bound = report["conditional_direct_band_bound"]
        self.assertAlmostEqual(bound["lower_bound_model_full_band_minus_nominal_observation_W_m2"],
                               .6 * energy - direct_observed)
        self.assertAlmostEqual(bound["model_subband_to_nominal_observed_full_band_ratio"],
                               .6 * energy / direct_observed)
        self.assertTrue(bound["nominal_bound_exceeds_zero"])
        self.assertFalse(bound["model_full_band_integral_computed"])
        self.assertFalse(bound["unmodelled_spectrum_filled_or_extrapolated"])

    def test_direct_normal_uses_horizontal_projection_and_retains_band_difference(self):
        _, daily, model, plan = synthetic_inputs(zenith=60)
        report = diagnostics.component_diagnostics(daily, model, plan)
        observed = report["observed_broadband_components"]
        self.assertAlmostEqual(observed["direct_horizontal_midpoint_proxy_W_m2"], 50)
        self.assertAlmostEqual(observed["diffuse_fraction"], .8)
        self.assertAlmostEqual(observed["component_sum_minus_global_W_m2"], 0)
        self.assertEqual(observed["nominal_band_nm"], [280, 3000])
        self.assertEqual(report["model_par_components"]["band_nm"], [400, 700])
        self.assertTrue(any("not a matched-band residual" in note for note in report["limits"]))

    def test_no_scientific_success_even_for_matching_ppfd(self):
        _, daily, model, plan = synthetic_inputs()
        first = diagnostics.component_diagnostics(daily, model, plan)
        daily["records"][0]["values"]["par"] = first["historical_ppfd_comparison_recomputed"]["model"] / 4.6
        report = diagnostics.component_diagnostics(daily, model, plan)
        self.assertAlmostEqual(report["historical_ppfd_comparison_recomputed"]["model_minus_observed"], 0)
        self.assertFalse(report["observational_validation"])
        self.assertIsNone(report["scientific_gate_passed"])
        self.assertIsNone(report["scientific_acceptance_threshold"])
        self.assertEqual(report["new_physical_solver_runs"], 0)
        self.assertEqual(report["parameters_fitted"], [])
        self.assertEqual(len(report["conditional_direct_band_bound"]["assumptions_not_established"]), 4)

    def test_geometry_final_time_and_parameters_cannot_be_substituted(self):
        _, daily, original, plan = synthetic_inputs()
        for mutation in (
            lambda m: m["parameters"].update(geometry="inversion"),
            lambda m: m["parameters"].update(surface_altitude_m=0),
            lambda m: m["history"][0].update(time_s=1),
            lambda m: m["history"][0].update(solar_elevation_deg=20),
        ):
            model = deepcopy(original)
            mutation(model)
            with self.assertRaises(ValidationError):
                diagnostics.component_diagnostics(daily, model, plan)
        _, daily, model, plan = synthetic_inputs(zenith=90)
        with self.assertRaisesRegex(ValidationError, "daylight geometry"):
            diagnostics.component_diagnostics(daily, model, plan)

    def test_negative_nonfinite_boolean_shape_and_component_closure_rejected(self):
        _, daily, original, plan = synthetic_inputs()
        for value in (-.1, float("nan"), float("inf"), True):
            for component in ("direct_down_flux_W_m2_nm", "diffuse_down_flux_W_m2_nm"):
                model = deepcopy(original)
                model["radiation"][component][0][2] = value
                with self.subTest(component=component, value=value), self.assertRaises(ValidationError):
                    diagnostics.component_diagnostics(daily, model, plan)
        model = deepcopy(original)
        model["radiation"]["direct_down_flux_W_m2_nm"][0] = [1]
        with self.assertRaises(ValidationError):
            diagnostics.component_diagnostics(daily, model, plan)
        model = deepcopy(original)
        model["radiation"]["direct_down_flux_W_m2_nm"][0][2] += .1
        with self.assertRaisesRegex(ValidationError, "direct plus diffuse"):
            diagnostics.component_diagnostics(daily, model, plan)

    def test_complete_par_band_required_without_extrapolation(self):
        _, daily, model, plan = synthetic_inputs()
        model["grid"]["wavelengths_nm"][0] = 401
        with self.assertRaisesRegex(ValidationError, "complete instrument band"):
            diagnostics.component_diagnostics(daily, model, plan)

    def test_qc_and_missing_component_observations_block_diagnostics(self):
        _, original, model, plan = synthetic_inputs()
        for channel in ("dw_solar", "direct_n", "diffuse"):
            for missing in (False, True):
                daily = deepcopy(original)
                if missing:
                    daily["records"][0]["values"][channel] = None
                else:
                    daily["records"][0]["qc"][channel] = 2
                with self.subTest(channel=channel, missing=missing), self.assertRaisesRegex(ValidationError, channel):
                    diagnostics.component_diagnostics(daily, model, plan)

    def test_nonpositive_observed_direct_is_preserved_and_not_divided(self):
        _, daily, model, plan = synthetic_inputs()
        for value in (0, -.2):
            daily["records"][0]["values"]["direct_n"] = value
            report = diagnostics.component_diagnostics(daily, model, plan)
            self.assertEqual(report["observed_broadband_components"]["direct_normal_W_m2"], value)
            bound = report["conditional_direct_band_bound"]
            self.assertEqual(bound["status"], "not_evaluated_nonpositive_direct_reference")
            self.assertIsNone(bound["model_subband_to_nominal_observed_full_band_ratio"])
            self.assertIsNone(bound["lower_bound_model_full_band_minus_nominal_observation_W_m2"])

    def test_analysis_does_not_mutate_inputs(self):
        _, daily, model, plan = synthetic_inputs()
        saved = deepcopy((daily, model, plan))
        diagnostics.component_diagnostics(daily, model, plan)
        self.assertEqual((daily, model, plan), saved)


class ArchiveIntegrityTests(unittest.TestCase):
    def test_archive_replay_identifies_inputs_and_postprocessing_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive, manifest, pin = make_archive(Path(temporary))
            report = diagnostics.analyze_archive(archive, manifest, expected_manifest_sha256=pin)
            self.assertEqual(report["inputs"]["manifest_sha256"], pin)
            self.assertTrue(report["inputs"]["historical_comparison_exactly_reproduced"])
            self.assertTrue(report["inputs"]["all_member_bytes_sha256_and_crc_verified"])
            self.assertEqual(report["analysis_file_sha256"], hashlib.sha256(Path(diagnostics.__file__).read_bytes()).hexdigest())
            self.assertEqual(report, diagnostics.analyze_archive(archive, manifest, expected_manifest_sha256=pin))

    def test_changed_manifest_archive_and_external_raw_bytes_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            archive, manifest, pin = make_archive(folder)
            raw = folder / "other.dat"
            raw.write_bytes(synthetic_inputs()[0] + b"\n")
            with self.assertRaisesRegex(ValidationError, "external observation bytes"):
                diagnostics.analyze_archive(archive, manifest, expected_manifest_sha256=pin, raw_path=raw)
            archive.write_bytes(archive.read_bytes() + b"unexpected")
            with self.assertRaisesRegex(ValidationError, "archive bytes"):
                diagnostics.analyze_archive(archive, manifest, expected_manifest_sha256=pin)
            manifest.write_bytes(manifest.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValidationError, "manifest bytes"):
                diagnostics.analyze_archive(archive, manifest, expected_manifest_sha256=pin)

    def test_manifest_member_digest_and_duplicate_inventory_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive, manifest_path, _ = make_archive(Path(temporary))
            original = json.loads(manifest_path.read_bytes())
            for mutation, error in (
                (lambda m: m["members"][0].update(sha256="0" * 64), "member SHA-256"),
                (lambda m: m["members"].append(m["members"][0]), "duplicate archive member"),
                (lambda m: m.update(source_binding_sha256="0" * 64), "source binding"),
            ):
                manifest = deepcopy(original)
                mutation(manifest)
                manifest_path.write_text(json.dumps(manifest))
                pin = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
                with self.subTest(error=error), self.assertRaisesRegex(ValidationError, error):
                    diagnostics.analyze_archive(archive, manifest_path, expected_manifest_sha256=pin)

    def test_cli_is_exactly_replayable_and_refuses_changed_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            archive, manifest, pin = make_archive(folder)
            output, markdown = folder / "result.json", folder / "result.md"
            args = ["--archive", str(archive), "--manifest", str(manifest),
                    "--expected-manifest-sha256", pin, "--output", str(output), "--markdown", str(markdown)]
            self.assertEqual(diagnostics.main(args), 0)
            before = (output.read_bytes(), markdown.read_bytes())
            self.assertEqual(diagnostics.main(args), 0)
            self.assertEqual(before, (output.read_bytes(), markdown.read_bytes()))
            output.write_text("unrelated previous output")
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                diagnostics.main(args)
            self.assertEqual(caught.exception.code, 2)
            self.assertEqual(output.read_text(), "unrelated previous output")

    def test_strict_json_rejects_duplicate_keys_and_nonfinite_constants(self):
        for payload in (b'{"a":1,"a":2}', b'{"a":NaN}', b'{"a":Infinity}'):
            with self.subTest(payload=payload), self.assertRaises(ValidationError):
                diagnostics._json(payload, "synthetic bad input")


class ArchivedNOAAReplayTests(unittest.TestCase):
    def test_two_preserved_archives_have_identical_components_without_a_solver(self):
        reports = []
        for folder in (BUNDLE, BUNDLE / "recalculation-v2"):
            manifest = folder / "calculation-manifest.json"
            pin = hashlib.sha256(manifest.read_bytes()).hexdigest()
            reports.append(diagnostics.analyze_archive(folder / "calculation.zip", manifest,
                expected_manifest_sha256=pin,
                raw_path=BUNDLE / "noaa-surfrad/bon20173.dat"))
        self.assertEqual(reports[0]["model_par_components"], reports[1]["model_par_components"])
        self.assertEqual(reports[0]["conditional_direct_band_bound"], reports[1]["conditional_direct_band_bound"])
        report = reports[1]
        self.assertAlmostEqual(report["historical_ppfd_comparison_recomputed"]["relative_to_observed"], 1.0633772175564355)
        self.assertAlmostEqual(report["model_par_components"]["components"]["direct_down"]["energy_W_m2"], 397.5581846798807)
        self.assertAlmostEqual(report["observed_broadband_components"]["direct_horizontal_midpoint_proxy_W_m2"], 24.207451212425735)
        bound = report["conditional_direct_band_bound"]
        self.assertAlmostEqual(bound["lower_bound_model_full_band_minus_nominal_observation_W_m2"], 373.350733467455)
        self.assertAlmostEqual(bound["model_subband_to_nominal_observed_full_band_ratio"], 16.42296750662512)
        self.assertFalse(report["observational_validation"])
        self.assertEqual(report["new_physical_solver_runs"], 0)


if __name__ == "__main__":
    unittest.main()
