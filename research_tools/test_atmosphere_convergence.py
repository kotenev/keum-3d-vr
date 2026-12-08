"""Analytic convergence and synthetic evidence tests; no atmospheric solve is run."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from labs.concave.advanced import study
from labs.concave.advanced.settings import Experiment
from . import atmosphere_convergence as convergence


def synthetic_result(refinement):
    """All five metrics follow explicit second-order functions, not observations."""
    value = 10 + 2 / refinement**2
    parameters = Experiment.from_dict({"case": "clear", "duration_s": 0,
                                      "vertical_refinement": refinement}).to_dict()
    files = {"synthetic-only.txt": "a" * 64}
    binding = {"sha256": convergence.canonical_sha256(files), "files_sha256": files}
    edges = [1000 * index / refinement for index in range(2 * refinement + 1)]
    nz = len(edges) - 1
    direct, diffuse, ozone, excited, red = value, 2 * value, 1e20 * value, 1e8 * value, value
    species = {"O3": [ozone / 2000] * nz, "O1D": [excited / 2000] * nz}
    return {
        "schema": "keum.atmosphere-experiment.v2", "status": "completed",
        "parameters": parameters, "source_binding": binding,
        "grid": {"wavelengths_nm": [400, 500, 600], "z_edges_m": edges,
                 "z_centres_m": [(a + b) / 2 for a, b in zip(edges, edges[1:])]},
        "radiation": {
            "direct_down_flux_W_m2_nm": [[direct / 200] * 3 for _ in edges],
            "diffuse_down_flux_W_m2_nm": [[diffuse / 200] * 3 for _ in edges],
            "budget": {"scope": "Synthetic arithmetic fixture only"},
            "convergence": {"n_streams": parameters["n_streams"],
                            "quadrature_phase_normalization_correction": [0] * 3,
                            "maximum_sub_layer_optical_depth": [0] * 3}},
        "initial_concentrations_m3": deepcopy(species), "concentrations_m3": species,
        "photolysis_rates_s1": {"J_O3_O1D": [0] * nz},
        "emission_lines": [{"name": "A_6300", "wavelength_nm": 630.0304,
                            "photons_m3_s": [red * 1e10 / 2000] * nz}],
        "history": [{"time_s": 0, "solar_elevation_deg": parameters["solar_elevation_deg"],
                     "surface_direct_W_m2": direct, "surface_diffuse_W_m2": diffuse,
                     "diffuse_balance_relative_error": 0,
                     "species_columns_m2": {"O3": ozone, "O1D": excited},
                     "emission_lines": {"A_6300": {"vertical_R": red}}}],
        "diagnostics": {"source_unchanged_during_run": True,
                        "relative_element_column_drift": {"O": 0}, "charge_column_change_m2": 0,
                        "observational_validation": False, "resolution_convergence_tested": False},
        "display": {"srgb": [0, 0, 0]},
        "warnings": ["Synthetic analysis fixture; no atmosphere simulation or measurement"],
    }


def write_synthetic_study(directory, refinements=(1, 2, 3, 4)):
    directory.mkdir()
    baseline = synthetic_result(refinements[0])
    variants = {"baseline": {}, **{
        "height_" + str(level): {"vertical_refinement": level} for level in refinements[1:]}}
    with patch.object(study, "source_binding", return_value=baseline["source_binding"]):
        plan = study.make_plan(baseline, variants=variants)
    checkpoints = {}
    for name, changes in variants.items():
        level = changes.get("vertical_refinement", refinements[0])
        checkpoints[name] = study._checkpoint(plan, name, synthetic_result(level), 0.01)
        study._write_new(directory / (name + ".json"), checkpoints[name])
    study._write_new(directory / "plan.json", plan)
    study._write_new(directory / "report.json", study._report(plan, checkpoints, {}))
    return plan, checkpoints


def replace_checkpoint(directory, plan, checkpoints, name, result):
    """Rehash a mutation deliberately to exercise checks beyond the stored digest."""
    checkpoints[name] = study._checkpoint(plan, name, result, 0.01)
    (directory / (name + ".json")).write_text(json.dumps(checkpoints[name]))
    (directory / "report.json").write_text(json.dumps(study._report(plan, checkpoints, {})))


class ObservedOrderTests(unittest.TestCase):
    def test_second_order_equal_and_unequal_refinement_ratios(self):
        for refinements in ([1, 2, 4, 8], [1, 2, 3, 4], [1, 3, 5, 8]):
            with self.subTest(refinements=refinements):
                result = convergence.analyze_sequence(refinements, [10 + 2 / r**2 for r in refinements])
                self.assertTrue(result["conditional_convergence_gate_passed"])
                self.assertTrue(result["order_consistency_passed"])
                for triple in result["triplets"]:
                    self.assertAlmostEqual(triple["observed_order"], 2, places=10)
                    self.assertAlmostEqual(triple["estimate"]["extrapolated_zero_spacing_value"], 10, places=11)
                fine_error = 2 / refinements[-1]**2
                self.assertAlmostEqual(result["finest_estimate"]["gci_absolute"], 1.25 * fine_error, places=11)
                self.assertFalse(result["observational_validation"])
                self.assertFalse(result["asymptotic_convergence_established"])
                self.assertFalse(result["rigorous_error_bound"])

    def test_noninteger_observed_order_and_increasing_values_are_supported(self):
        refinements = [1, 2, 3, 4]
        for order, coefficient in ((1.7, 0.5), (2, -2)):
            with self.subTest(order=order, coefficient=coefficient):
                result = convergence.analyze_sequence(refinements, [10 + coefficient / r**order for r in refinements])
                self.assertTrue(result["conditional_convergence_gate_passed"])
                self.assertAlmostEqual(result["triplets"][-1]["observed_order"], order, places=10)

    def test_three_levels_cannot_certify_their_own_fitted_order(self):
        result = convergence.analyze_sequence([1, 2, 4], [12, 10.5, 10.125])
        self.assertEqual(result["status"], "conditional_estimate")
        self.assertTrue(result["finest_estimate"]["within_relative_tolerance"])
        self.assertFalse(result["conditional_convergence_gate_passed"])
        self.assertEqual(result["reason"], "fourth_level_required_to_check_order_consistency")

    def test_zero_constant_noise_negative_and_oscillatory_sequences_never_pass(self):
        cases = [([0, 0, 0, 0], "zero_sequence_does_not_identify_order"),
                 ([10, 10, 10, 10], "differences_unresolved_above_declared_noise_floor"),
                 ([10 + 1e-12 / r**2 for r in (1, 2, 3, 4)], "differences_unresolved_above_declared_noise_floor"),
                 ([2, 1, 0, -1], "negative_physical_metric"),
                 ([10, 11, 10.5, 10.75], "oscillatory_sequence")]
        for values, reason in cases:
            with self.subTest(reason=reason):
                result = convergence.analyze_sequence([1, 2, 3, 4], values)
                self.assertEqual(result["status"], "insufficient_evidence")
                self.assertEqual(result["reason"], reason)
                self.assertFalse(result["conditional_convergence_gate_passed"])
                self.assertIsNone(result["finest_estimate"])

    def test_negative_order_missing_root_and_inconsistent_orders_do_not_pass(self):
        for values, reason in (
            ([2, 4, 6, 8], "no_positive_observed_order"),
            ([10 + 2 / r**12 for r in (1, 2, 3, 4)], "no_root_in_declared_order_interval"),
            ([12, 10.5, 10 + 2 / 9, 10.2], "observed_orders_inconsistent"),
        ):
            with self.subTest(reason=reason):
                result = convergence.analyze_sequence([1, 2, 3, 4], values)
                self.assertEqual(result["status"], "insufficient_evidence")
                self.assertEqual(result["reason"], reason)
                self.assertFalse(result["conditional_convergence_gate_passed"])

    def test_coherent_order_still_fails_unchanged_five_percent_gci_tolerance(self):
        result = convergence.analyze_sequence([1, 2, 3, 4], [0.01 + 100 / r**2 for r in (1, 2, 3, 4)])
        self.assertTrue(result["order_consistency_passed"])
        self.assertEqual(result["status"], "conditional_estimate")
        self.assertGreater(result["finest_estimate"]["gci_relative"], 0.05)
        self.assertFalse(result["conditional_convergence_gate_passed"])
        self.assertEqual(convergence.POLICY["relative_tolerance"], 0.05)

    def test_negative_limit_and_too_close_grids_are_insufficient(self):
        result = convergence.analyze_sequence([1, 2, 4, 8], [1 / r**2 - .01 for r in (1, 2, 4, 8)])
        self.assertEqual(result["reason"], "negative_extrapolated_physical_limit")
        self.assertFalse(result["conditional_convergence_gate_passed"])
        result = convergence.analyze_sequence([20, 21, 22, 23], [10 + 2 / r**2 for r in (20, 21, 22, 23)])
        self.assertEqual(result["reason"], "refinement_ratio_below_declared_minimum")

    def test_malformed_numerical_inputs_are_rejected(self):
        for levels, values in (([1, 1, 2], [1, 2, 3]), ([1, True, 3], [1, 2, 3]),
                               ([1, 2, 3], [1, float("nan"), 2]), ([1, 2], [1])):
            with self.subTest(levels=levels, values=values), self.assertRaises(ValueError):
                convergence.analyze_sequence(levels, values)


class StudyEvidenceTests(unittest.TestCase):
    def test_analysis_reintegrates_raw_fields_and_preserves_original_negative_report(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "study"
            plan, checkpoints = write_synthetic_study(source)
            before = {path.name: path.read_bytes() for path in source.iterdir()}
            with patch.object(study, "run_experiment", side_effect=AssertionError("No solver call allowed")):
                report = convergence.analyze_study(source)
            self.assertTrue(report["conditional_convergence_gate_passed"])
            self.assertFalse(report["original_sensitivity_gate_passed"])
            self.assertEqual(report["study_plan_sha256"], plan["plan_sha256"])
            self.assertEqual(report["thresholds"]["relative_tolerance"], 0.05)
            self.assertEqual(report["thresholds_sha256"], convergence.canonical_sha256(report["thresholds"]))
            self.assertEqual(report["report_sha256"], convergence.canonical_sha256({
                key: value for key, value in report.items() if key != "report_sha256"}))
            self.assertEqual(report["inputs_manifest_sha256"], convergence.canonical_sha256(report["inputs"]))
            self.assertEqual([row["vertical_refinement"] for row in report["selected_levels"]], [1, 2, 3, 4])
            self.assertEqual(before, {path.name: path.read_bytes() for path in source.iterdir()})

    def test_tampered_result_and_rehashed_false_summaries_are_rejected(self):
        for rehash in (False, True):
            with self.subTest(rehash=rehash), tempfile.TemporaryDirectory() as temporary:
                source = Path(temporary) / "study"
                plan, checkpoints = write_synthetic_study(source)
                result = deepcopy(checkpoints["height_2"]["result"])
                result["concentrations_m3"]["O3"][0] *= 1.1
                if rehash:
                    replace_checkpoint(source, plan, checkpoints, "height_2", result)
                else:
                    checkpoints["height_2"]["result"] = result
                    (source / "height_2.json").write_text(json.dumps(checkpoints["height_2"]))
                with self.assertRaises(ValueError):
                    convergence.analyze_study(source)

    def test_report_and_source_binding_tampering_are_rejected(self):
        for target in ("report", "binding"):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as temporary:
                source = Path(temporary) / "study"
                plan, checkpoints = write_synthetic_study(source)
                if target == "report":
                    value = json.loads((source / "report.json").read_text())
                    value["sensitivity_gate_passed"] = True
                    (source / "report.json").write_text(json.dumps(value))
                else:
                    checkpoints["height_2"]["source_binding"]["sha256"] = "0" * 64
                    (source / "height_2.json").write_text(json.dumps(checkpoints["height_2"]))
                with self.assertRaises(ValueError):
                    convergence.analyze_study(source)

    def test_mixed_physical_conditions_are_rejected_even_with_height_label(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "study"
            plan, checkpoints = write_synthetic_study(source)
            value = checkpoints["height_2"]
            value["parameters"]["solar_scale"] = .95
            value["result"]["parameters"]["solar_scale"] = .95
            value["result_sha256"] = convergence.canonical_sha256(value["result"])
            (source / "height_2.json").write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError, "parameters"):
                convergence.analyze_study(source)

    def test_nonuniform_refinement_and_mixed_spectral_grids_are_rejected(self):
        for mutation in ("height", "spectrum"):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as temporary:
                source = Path(temporary) / "study"
                plan, checkpoints = write_synthetic_study(source)
                result = deepcopy(checkpoints["height_2"]["result"])
                if mutation == "height":
                    result["grid"]["z_edges_m"][1] += 5
                    edges = result["grid"]["z_edges_m"]
                    result["grid"]["z_centres_m"] = [(a + b) / 2 for a, b in zip(edges, edges[1:])]
                else:
                    result["grid"]["wavelengths_nm"][1] = 450
                replace_checkpoint(source, plan, checkpoints, "height_2", result)
                with self.assertRaises(ValueError):
                    convergence.analyze_study(source)

    def test_cli_writes_new_report_without_overwriting_inputs_or_existing_outputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, output = root / "study", root / "analysis.json"
            write_synthetic_study(source)
            args = ["analyze", "--study", str(source), "--output", str(output), "--strict"]
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(convergence.main(args), 0)
                before = output.read_bytes()
                self.assertEqual(convergence.main(args), 2)
                self.assertEqual(output.read_bytes(), before)
                self.assertEqual(convergence.main([
                    "analyze", "--study", str(source), "--output", str(source / "report.json")]), 2)


if __name__ == "__main__":
    unittest.main()
