"""Independent analytic and evidence-rejection tests; no atmosphere runs."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile

import numpy as np

from labs.concave.advanced.settings import Experiment
from . import atmosphere_spectral_diagnostics as audit


def synthetic_result(refined=False):
    """Two explicitly defined piecewise-constant layers, with analytic metrics."""
    factor = 2 if refined else 1
    waves = [200., 400., 500., 700.] if refined else [200., 500., 700.]
    parameters = Experiment.from_dict({"duration_s": 0, "uv_step_nm": 10 if refined else 20,
                                      "visible_step_nm": 12.5 if refined else 25}).to_dict()
    files = {"synthetic-evidence-only.txt": "a"*64}
    species = {"O3": [10., 20.], "O1D": [1.*factor, 2.*factor]}
    initial = {"O3": [10., 20.], "O1D": [0., 0.]}
    return {
        "schema": "keum.atmosphere-experiment.v2", "status": "completed",
        "parameters": parameters,
        "source_binding": {"sha256": audit.canonical_sha256(files), "files_sha256": files},
        "grid": {"wavelengths_nm": waves, "z_edges_m": [0., 1000., 2000.],
                 "z_centres_m": [500., 1500.]},
        "background": {"temperature_K": [230., 260.]},
        "radiation": {
            "direct_down_flux_W_m2_nm": [[.004]*len(waves) for _ in range(3)],
            "diffuse_down_flux_W_m2_nm": [[.006]*len(waves) for _ in range(3)],
            "budget": {}, "convergence": {
                "n_streams": parameters["n_streams"],
                "quadrature_phase_normalization_correction": [0.]*len(waves),
                "maximum_sub_layer_optical_depth": [0.]*len(waves)}},
        "initial_concentrations_m3": initial, "concentrations_m3": species,
        "photolysis_rates_s1": {"J_O2_O_O1D": [0., 8.],
                               "J_O3_O2_O1D": [1.*factor, 2.*factor]},
        "emission_lines": [{"name": "A_6300", "wavelength_nm": 630.0304,
                            "photons_m3_s": [10.*factor, 20.*factor]}],
        "history": [{"time_s": 0., "solar_elevation_deg": parameters["solar_elevation_deg"],
                     "surface_direct_W_m2": 2., "surface_diffuse_W_m2": 3.,
                     "diffuse_balance_relative_error": 0.,
                     "species_columns_m2": {"O3": 30000., "O1D": 3000.*factor},
                     "emission_lines": {"A_6300": {"vertical_R": 3e-6*factor}}}],
        "diagnostics": {"source_unchanged_during_run": True,
                        "relative_element_column_drift": {"O": 0.}, "charge_column_change_m2": 0.},
        "display": {"srgb": [0., 0., 0.]},
    }


def synthetic_archive(directory, *, forged_summary=False, duplicate=False):
    results = [synthetic_result(), synthetic_result(True)]
    tasks, contents = {}, {}
    encode = lambda value: json.dumps(value, allow_nan=False).encode()
    for result, task, factor in zip(results, ("refinement-baseline", "refinement-spectral_step_half"), (1, 2)):
        if forged_summary and factor == 2:
            result["history"][-1]["species_columns_m2"]["O1D"] = 99999.
        parameters = result["parameters"]
        tasks[task] = {"kind": "experiment", "parameters": parameters,
                       "parameters_sha256": audit.canonical_sha256({"kind": "experiment", "parameters": parameters})}
        name = "results/" + task + ".json"
        contents[name] = encode(result)
        record = {
            "task": task, "status": "completed", "result_path": name,
            "result_sha256": audit.sha256(contents[name]), "bytes": len(contents[name]),
            "source_binding_sha256": result["source_binding"]["sha256"],
            "metrics": {"surface_direct_W_m2": 2., "surface_diffuse_W_m2": 3.,
                        "O3_column_m2": 30000., "O1D_column_m2": 3000.*factor,
                        "red_6300_R": 3e-6*factor}}
        contents["records/" + task + ".json"] = encode(record)
    plan = {"source_binding": results[0]["source_binding"], "tasks": tasks}
    plan["plan_sha256"] = audit.canonical_sha256(plan)
    contents["plan.json"] = encode(plan)
    archive_path, manifest_path = directory/"input.zip", directory/"manifest.json"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(archive_path, "w") as archive:
            for name, value in contents.items():
                archive.writestr(name, value)
            if duplicate:
                archive.writestr("plan.json", contents["plan.json"])
    payload = archive_path.read_bytes()
    manifest = {
        "schema": "keum.atmosphere-campaign-archive.v1", "plan_sha256": plan["plan_sha256"],
        "source_binding_sha256": plan["source_binding"]["sha256"],
        "archive": {"bytes": len(payload), "sha256": audit.sha256(payload)},
        "files": {name: {"bytes": len(value), "sha256": audit.sha256(value)}
                  for name, value in contents.items()}}
    manifest_path.write_bytes(encode(manifest))
    return archive_path, manifest_path


def assert_comparison_reproduced(test, actual, retained, results):
    """Keep exact evidence equality except for the five positive reductions.

    Dot products can change their summation/FMA order between BLAS kernels.
    For unit roundoff u=eps64/2, a positive reduction with at most k rounded
    operations per term has relative error gamma_k=k*u/(1-k*u). Comparing
    two evaluations therefore permits 2*gamma_k/(1-gamma_k) times their
    larger magnitude. There is no absolute tolerance or cancellation in
    these primitive reductions. Their subsequent, potentially cancelling
    difference must instead agree EXACTLY with each report's own operands.
    """
    test.assertEqual(len(results), 2)
    test.assertEqual({key: value for key, value in actual.items() if key != "metrics"},
                     {key: value for key, value in retained.items() if key != "metrics"})
    for comparison in (actual, retained):
        test.assertEqual(set(comparison["metrics"]), set(audit.METRICS))
        for metric in comparison["metrics"].values():
            test.assertEqual(set(metric), {"baseline", "refined", "difference", "symmetric_change_percent"})
            for value in metric.values():
                test.assertIn(type(value), (int, float))  # Exclude booleans.
                test.assertTrue(math.isfinite(value))

    unit_roundoff = np.finfo(np.float64).eps / 2
    for name in audit.METRICS:
        for side, result in zip(("baseline", "refined"), results):
            left = actual["metrics"][name][side]
            right = retained["metrics"][name][side]
            test.assertGreaterEqual(left, 0.)
            test.assertGreaterEqual(right, 0.)
            if name in ("surface_direct_W_m2", "surface_diffuse_W_m2"):
                # Each of n trapezoid terms: width subtraction, endpoint
                # addition, product, division; at most n-1 accumulation adds.
                operations = (len(result["grid"]["wavelengths_nm"]) - 1) + 3
            else:
                # n-term dot: width subtraction, product, n-1 adds.
                operations = (len(result["grid"]["z_edges_m"]) - 1) + 1
                if name == "red_6300_R":
                    operations += 1  # Rayleigh conversion after the dot.
            test.assertGreater(operations, 0)
            test.assertLess(operations * unit_roundoff, .5)
            gamma = operations * unit_roundoff / (1 - operations * unit_roundoff)
            bound = 2 * gamma / (1 - gamma) * max(abs(left), abs(right))
            test.assertLessEqual(abs(left - right), bound,
                                 f"{name}.{side} differs beyond binary64 reduction roundoff")
        for label, comparison in (("actual", actual), ("retained", retained)):
            metric = comparison["metrics"][name]
            before, after = metric["baseline"], metric["refined"]
            difference = after - before
            scale = max(abs(before), abs(after))
            percent = 0. if scale == 0 else 100 * (difference / scale)
            test.assertEqual(metric["difference"], difference, f"{label}.{name}.difference")
            test.assertEqual(metric["symmetric_change_percent"], percent,
                             f"{label}.{name}.symmetric_change_percent")


class ArchivedComparisonPortabilityTests(unittest.TestCase):
    def setUp(self):
        self.results = [synthetic_result(), synthetic_result(True)]
        for result in self.results:
            result["concentrations_m3"]["O3"] = [1e20, 2e20]
            result["initial_concentrations_m3"]["O3"] = [1e20, 2e20]
            result["history"][-1]["species_columns_m2"]["O3"] = 3e23
        self.retained = audit.compare_archived_pair(*self.results)

    @staticmethod
    def rederive(metric):
        before, after = metric["baseline"], metric["refined"]
        metric["difference"] = after - before
        scale = max(abs(before), abs(after))
        metric["symmetric_change_percent"] = 0. if scale == 0 else 100 * ((after - before) / scale)

    def test_few_ulp_reductions_allow_their_own_exact_cancelling_changes(self):
        actual = deepcopy(self.retained)
        for metric in actual["metrics"].values():
            for side, ulps in (("baseline", 3), ("refined", 2)):
                for _ in range(ulps):
                    metric[side] = math.nextafter(metric[side], math.inf)
            self.rederive(metric)
        # A few ULP at 3e23 creates a large absolute difference from zero.
        # It is valid only because the changed difference is derived exactly.
        self.assertNotEqual(actual["metrics"]["O3_column_m2"]["difference"],
                            self.retained["metrics"]["O3_column_m2"]["difference"])
        assert_comparison_reproduced(self, actual, self.retained, self.results)

    def test_changed_primitive_metric_is_rejected_even_with_consistent_derivatives(self):
        for name in audit.METRICS:
            for side in ("baseline", "refined"):
                with self.subTest(metric=name, side=side):
                    actual = deepcopy(self.retained)
                    actual["metrics"][name][side] *= 1 + 1e-10
                    self.rederive(actual["metrics"][name])
                    with self.assertRaises(AssertionError):
                        assert_comparison_reproduced(self, actual, self.retained, self.results)

    def test_small_and_zero_primitive_metrics_have_no_absolute_tolerance_floor(self):
        for before, after, altered in ((1e-200, 2e-200, 2.01e-200), (0., 0., math.ulp(0.))):
            with self.subTest(before=before):
                retained = deepcopy(self.retained)
                metric = retained["metrics"]["red_6300_R"]
                metric.update(baseline=before, refined=after)
                self.rederive(metric)
                actual = deepcopy(retained)
                actual["metrics"]["red_6300_R"]["refined"] = altered
                self.rederive(actual["metrics"]["red_6300_R"])
                with self.assertRaises(AssertionError):
                    assert_comparison_reproduced(self, actual, retained, self.results)

    def test_derived_fields_must_be_exact_in_each_report_even_if_both_are_forged(self):
        for field in ("difference", "symmetric_change_percent"):
            for changed in ((0,), (1,), (0, 1)):
                with self.subTest(field=field, changed=changed):
                    pair = [deepcopy(self.retained), deepcopy(self.retained)]
                    for index in changed:
                        metric = pair[index]["metrics"]["O1D_column_m2"]
                        metric[field] = math.nextafter(metric[field], math.inf)
                    with self.assertRaises(AssertionError):
                        assert_comparison_reproduced(self, *pair, self.results)

    def test_metadata_layers_tiny_photolysis_and_metric_schema_stay_exact(self):
        for mutation in (
            lambda value: value.update(source_binding_sha256="0" * 64),
            lambda value: value["baseline_parameters"].update(duration_s=1.),
            lambda value: value.update(layer_sum_closure_verified=False),
            lambda value: value["numerical_calculations_executed"].update(coupled_atmosphere_runs=1),
            lambda value: value["layers"][0]["final_photolysis"]["J_O2_O_O1D"].update(baseline_s1=1e-300),
            lambda value: value["metrics"]["O3_column_m2"].update(unexpected_field=0.),
            lambda value: value["metrics"].pop("red_6300_R"),
        ):
            actual = deepcopy(self.retained)
            mutation(actual)
            with self.assertRaises(AssertionError):
                assert_comparison_reproduced(self, actual, self.retained, self.results)


class AnalyticQuadratureTests(unittest.TestCase):
    def test_linear_flux_on_nonuniform_knots_has_exact_integral_and_units(self):
        waves = np.array([200., 201., 280., 400.])
        # sigma=2e-22, yield=.5, F=3e16*(lambda/200); integral F = 9e18.
        actual = audit.integrate_samples(waves, np.full(4, 1e-22), 3e16*waves/200)
        self.assertAlmostEqual(float(actual), 9e-4, places=16)

    def test_refined_quadrature_cannot_recover_an_unsampled_triangle(self):
        # A triangular spectral line on 200..202 has analytic area 1.
        native = [200., 201., 202.]
        native_flux = [0., 1., 0.]
        for count in (3, 21, 2001):
            fine = np.linspace(200, 202, count)
            full = audit.reconstruct_flux(native, native_flux, fine)
            lost = audit.reconstruct_flux([200., 202.], [0., 0.], fine)
            self.assertAlmostEqual(float(audit.integrate_samples(fine, np.ones(count), full)), 1.)
            self.assertEqual(float(audit.integrate_samples(fine, np.ones(count), lost)), 0.)

    def test_reference_refinement_resolves_a_known_quadratic_product(self):
        errors = []
        for intervals in (10, 20, 40):
            waves = np.linspace(1., 2., intervals+1)
            value = float(audit.integrate_samples(waves, waves, waves))
            errors.append(value-7/3)
        self.assertAlmostEqual(errors[0]/errors[1], 4., places=9)
        self.assertAlmostEqual(errors[1]/errors[2], 4., places=9)

    def test_nonfinite_boolean_shape_and_extrapolation_inputs_are_rejected(self):
        for waves, kernel, flux in (([1., 1.], [1., 1.], [1., 1.]),
                                     ([1., 2.], [1., True], [1., 1.]),
                                     ([1., 2.], [1., 1.], [1., float("nan")]),
                                     ([1., 2.], [-1., 1.], [1., 1.]),
                                     ([1., 2.], [1.], [1., 1.])):
            with self.subTest(waves=waves, kernel=kernel, flux=flux), self.assertRaises(ValueError):
                audit.integrate_samples(waves, kernel, flux)
        with self.assertRaises(ValueError):
            audit.reconstruct_flux([1., 2.], [1., 1.], [1., 3.])

    def test_zero_and_signed_symmetric_changes_have_defined_normalization(self):
        self.assertEqual(audit.symmetric_change(0., 0.), 0.)
        self.assertEqual(audit.symmetric_change(10., 20.), .5)
        self.assertEqual(audit.symmetric_change(20., 10.), -.5)
        for value in (True, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                audit.symmetric_change(value, 1.)


class ArchivedFieldTests(unittest.TestCase):
    def test_columns_rates_and_layer_changes_close_without_rerunning(self):
        baseline, refined = synthetic_result(), synthetic_result(True)
        preserved = deepcopy([baseline, refined])
        report = audit.compare_archived_pair(baseline, refined)
        self.assertEqual([baseline, refined], preserved)
        self.assertEqual(report["metrics"]["O1D_column_m2"]["symmetric_change_percent"], 50.)
        self.assertEqual([row["O1D_column_change_m2"] for row in report["layers"]], [1000., 2000.])
        self.assertTrue(report["layer_sum_closure_verified"])
        channel = report["layers"][0]["final_photolysis"]["J_O2_O_O1D"]
        self.assertIsNone(channel["refined_to_baseline_ratio"])
        self.assertEqual(channel["ratio_unavailable_reason"], "zero_baseline")
        self.assertEqual(report["numerical_calculations_executed"]["coupled_atmosphere_runs"], 0)

    def test_false_history_raw_emission_and_raw_surface_integrals_are_rejected(self):
        for mutation in (
            lambda value: value["history"][-1]["species_columns_m2"].update(O1D=1.),
            lambda value: value["concentrations_m3"]["O1D"].__setitem__(0, 100.),
            lambda value: value["emission_lines"][0]["photons_m3_s"].__setitem__(0, 100.),
            lambda value: value["radiation"]["direct_down_flux_W_m2_nm"][0].__setitem__(0, .1),
        ):
            baseline, refined = synthetic_result(), synthetic_result(True)
            mutation(refined)
            with self.assertRaises(ValueError):
                audit.compare_archived_pair(baseline, refined)

    def test_physical_parameter_background_and_initial_state_changes_are_rejected(self):
        for mutation in (
            lambda value: value["parameters"].update(aerosol_optical_depth_550=.2),
            lambda value: value["background"]["temperature_K"].__setitem__(0, 240.),
            lambda value: value["initial_concentrations_m3"]["O3"].__setitem__(0, 11.),
        ):
            baseline, refined = synthetic_result(), synthetic_result(True)
            mutation(refined)
            with self.assertRaises(ValueError):
                audit.compare_archived_pair(baseline, refined)

    def test_valid_synthetic_archive_checks_selected_bytes_and_receipts(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive, manifest = synthetic_archive(Path(temporary))
            results, verification = audit.load_archived_pair(archive, manifest)
            self.assertEqual(len(results), 2)
            self.assertEqual(len(verification["checked_members"]), 5)
            self.assertEqual(verification["archive_sha256"], audit.sha256(archive.read_bytes()))

    def test_rehashed_forged_summary_still_fails_raw_field_closure(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive, manifest = synthetic_archive(Path(temporary), forged_summary=True)
            with self.assertRaises(ValueError):
                audit.load_archived_pair(archive, manifest)

    def test_archive_digest_duplicate_members_and_manifest_membership_are_enforced(self):
        for mutation in ("digest", "duplicate", "membership"):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as temporary:
                archive, manifest = synthetic_archive(Path(temporary), duplicate=mutation == "duplicate")
                value = json.loads(manifest.read_text())
                if mutation == "digest":
                    value["archive"]["sha256"] = "0"*64
                elif mutation == "membership":
                    del value["files"]["plan.json"]
                manifest.write_text(json.dumps(value))
                with self.assertRaises(ValueError):
                    audit.load_archived_pair(archive, manifest)

    def test_nonfinite_and_duplicate_json_fields_are_rejected(self):
        for value in ('{"x": 1, "x": 2}', '{"x": NaN}', '{"x": Infinity}', '{"x": 1e309}'):
            with self.assertRaises(ValueError):
                audit.strict_json(value)


class RealPackagedDataTests(unittest.TestCase):
    def test_source_reference_stability_band_closure_and_scope(self):
        report = audit.audit_incident_source()
        self.assertTrue(report["reference_total_resolution_check_passed"])
        self.assertTrue(report["band_sum_closure_verified"])
        self.assertFalse(report["reference_band_resolution_gate_applied"])
        self.assertFalse(report["observational_validation"])
        self.assertFalse(report["atmospheric_spectral_convergence_established"])
        self.assertEqual(report["temperature_clipping"], [])
        # The quantum yield is zero above 340 nm. A boundary value must not
        # be smeared into a finite artificial band by a trapezoidal cell.
        for reference in report["reference_levels"]:
            self.assertLess(max(row[-1] for row in reference["band_J_s1_by_temperature"]), 1e-18)
        coarse, finest = report["source_sampling_ladder"][0], report["source_sampling_ladder"][-1]
        # This checks the actual data failure without accepting it as physics.
        self.assertLess(max(coarse["relative_to_numerical_reference_percent"]), -20.)
        self.assertLess(max(abs(v) for v in finest["relative_to_numerical_reference_percent"]), 1.)
        self.assertEqual(report["numerical_calculations_executed"]["coupled_atmosphere_runs"], 0)
        self.assertGreater(report["numerical_calculations_executed"]["scalar_quadrature_integrals"], 0)

    def test_real_archived_fields_reproduce_retained_residual_and_report_hash(self):
        root = audit.ROOT/"data/atmosphere_limits_2026-12-08"
        # Reintegrating stored physical fields requires no current physics solve.
        # Keep whole-ZIP SHA, membership, task/plan/source bindings and raw-field
        # closure checks. The archived full report retains its original source.
        results, verification = audit.load_archived_pair(root/"campaign.zip", root/"campaign-manifest.json")
        comparison = audit.compare_archived_pair(*results)
        actual = comparison["metrics"]["O1D_column_m2"]["symmetric_change_percent"]
        self.assertAlmostEqual(actual, 15.74862544650877, places=10)
        self.assertEqual(comparison["numerical_calculations_executed"]["coupled_atmosphere_runs"], 0)
        self.assertEqual(len(verification["checked_members"]), 5)
        report = audit.strict_json((root/"residual-audit/spectral-audit.json").read_bytes())
        assert_comparison_reproduced(self, comparison, report["archive_comparison"], results)
        self.assertEqual(report["inputs"], verification)
        self.assertEqual(report["new_coupled_atmosphere_runs"], 0)
        self.assertFalse(report["physics_fix_implemented"])
        self.assertEqual(report["report_sha256"], audit.canonical_sha256({
            key: value for key, value in report.items() if key != "report_sha256"}))

    def test_historical_source_analysis_refuses_changed_current_dependencies(self):
        root = audit.ROOT/"data/atmosphere_limits_2026-12-08"
        results, _ = audit.load_archived_pair(root/"campaign.zip", root/"campaign-manifest.json")
        changed = [name for name in audit.DEPENDENCIES
                   if audit.sha256((audit.ROOT/name).read_bytes())
                   != results[0]["source_binding"]["files_sha256"].get(name)]
        self.assertTrue(changed, "KEUM 2.2 must not silently relabel archived 2.1 source dependencies")
        with self.assertRaisesRegex(ValueError, "analysis dependency differs from the archived implementation"):
            audit.analyze(root/"campaign.zip", root/"campaign-manifest.json")
        # Current incident quadrature is independently covered in the preceding
        # test. It is never attached to the historical source binding as a rerun.

    def test_cli_preserves_existing_output_and_rejects_missing_inputs(self):
        with tempfile.TemporaryDirectory() as temporary, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            output = Path(temporary)/"previous.json"
            output.write_text("previous evidence")
            with patch.object(audit, "analyze", side_effect=AssertionError("Existing output must stop analysis")):
                self.assertEqual(audit.main(["--output", str(output)]), 2)
            self.assertEqual(output.read_text(), "previous evidence")
            missing = Path(temporary)/"not-there.zip"
            fresh = Path(temporary)/"fresh.json"
            self.assertEqual(audit.main(["--archive", str(missing), "--output", str(fresh)]), 2)
            self.assertFalse(fresh.exists())


if __name__ == "__main__":
    unittest.main()
