"""Independent numerical-contract checks for the new grid family."""
from __future__ import annotations

from decimal import Decimal, localcontext
import copy
import math
import unittest

import numpy as np

from labs.concave.advanced import photodata
from research_tools import atmosphere_convergence as convergence
from research_tools import atmosphere_knot_aligned as aligned


class AlignedGridTests(unittest.TestCase):
    def config(self, level=1):
        return aligned.AlignedExperiment(vertical_refinement=level,
                                         vertical_profile_policy="conservative")

    def test_native_profile_knots_are_boundaries(self):
        native = photodata._read("atmosphere_reference.json")["altitude_m"]
        for level in aligned.LEVELS:
            edges, _ = self.config(level).grids()
            self.assertTrue(set(native).issubset(edges))
            self.assertEqual(len(edges)-1, 140*level)
            self.assertTrue(np.all(np.diff(edges) > 0))

    def test_no_temperature_branch_crosses_a_cell_interior(self):
        profile = photodata._read("atmosphere_reference.json")
        edges, _ = self.config().grids()
        endpoint_t = np.interp(edges, profile["altitude_m"], profile["T_K"])
        for ta, tb in zip(endpoint_t, endpoint_t[1:]):
            for knot in aligned.temperature_knots():
                # Interpolation at a constructed intersection is binary64;
                # the guard is at a few ulps, not a physical temperature band.
                self.assertFalse(min(ta, tb)+4e-13 < knot < max(ta, tb)-4e-13)

    def test_refinements_are_uniform_within_identical_base_intervals(self):
        base, _ = self.config().grids()
        for level in aligned.LEVELS:
            edges, _ = self.config(level).grids()
            np.testing.assert_array_equal(edges[::level], base)
            for i, (lower, upper) in enumerate(zip(base, base[1:])):
                np.testing.assert_allclose(np.diff(edges[i*level:(i+1)*level+1]),
                                           (upper-lower)/level, rtol=1e-10, atol=1e-10)

    def test_same_initial_number_columns_across_families(self):
        from research_tools.atmosphere_batched_radiation import ResearchExperiment
        old_edges, _ = ResearchExperiment(vertical_refinement=4).grids()
        reference = photodata.reference_atmosphere(old_edges, vertical_profile_policy="conservative")
        for level in (1, 4):
            edges, _ = self.config(level).grids()
            new = photodata.reference_atmosphere(edges, vertical_profile_policy="conservative")
            for species in reference["concentrations_m3"]:
                expected = float(aligned.decimal_column(old_edges, reference["concentrations_m3"][species]))
                actual = float(aligned.decimal_column(edges, new["concentrations_m3"][species]))
                self.assertTrue(math.isclose(actual, expected, rel_tol=2e-14, abs_tol=0), species)

    def test_policy_is_explicit_and_legacy_settings_unchanged(self):
        from labs.concave.advanced.settings import Experiment
        with self.assertRaises(ValueError):
            aligned.AlignedExperiment.from_dict({"vertical_profile_policy": "legacy_midpoint"})
        with self.assertRaises(ValueError):
            aligned.AlignedExperiment.from_dict({"vertical_profile_policy": "conservative", "vertical_grid_policy": "unsupported"})
        self.assertNotIn("vertical_grid_policy", Experiment().to_dict())
        config = self.config(3)
        self.assertEqual(aligned.AlignedExperiment.from_dict(config.to_dict()), config)
        self.assertEqual(convergence.POLICY["order_spread_relative_tolerance"], .25)


class UnequalRefinementOrderTests(unittest.TestCase):
    def test_manufactured_orders_one_two_three_and_both_signs(self):
        # Generate f(h)=100+C*h**p independently in Decimal. No production
        # difference/order helper is used to calculate the expected order.
        for order in (1, 2, 3):
            for coefficient in (-2, 2):
                with localcontext() as context:
                    context.prec = 70
                    values = [float(Decimal(100)+Decimal(coefficient)/Decimal(r)**order)
                              for r in aligned.LEVELS]
                result = convergence.analyze_sequence(aligned.LEVELS, values)
                self.assertTrue(result["conditional_convergence_gate_passed"])
                for triplet in result["triplets"]:
                    self.assertAlmostEqual(triplet["observed_order"], order, places=10)
                    self.assertAlmostEqual(triplet["estimate"]["extrapolated_zero_spacing_value"], 100., places=10)

    def test_unequal_refinement_order_is_not_equal_ratio_log_formula(self):
        values = [100+1/r**2 for r in aligned.LEVELS]
        naive = math.log((values[0]-values[1])/(values[1]-values[2]), 2)
        self.assertGreater(abs(naive-2), .1)
        checked = convergence.analyze_sequence(aligned.LEVELS, values)
        self.assertAlmostEqual(checked["triplets"][0]["observed_order"], 2., places=10)

    def test_unresolved_or_oscillatory_sequences_cannot_pass(self):
        for values in ([100., 100.+1e-10, 100.+2e-10, 100.+3e-10],
                       [101., 100.2, 100.4, 100.1]):
            result = convergence.analyze_sequence(aligned.LEVELS, values)
            self.assertFalse(result["conditional_convergence_gate_passed"])
        result = convergence.analyze_sequence([1, 2, 3], [101., 100.25, 100.+1/9])
        self.assertFalse(result["conditional_convergence_gate_passed"])
        self.assertEqual(result["reason"], "fourth_level_required_to_check_order_consistency")


class IndependentProbeIntegralTests(unittest.TestCase):
    def profile(self, temperatures, densities):
        return {"altitude_m": [0., 10.], "T_K": temperatures,
                "concentrations_m3": {"O3": densities}}

    def test_constant_density_linear_temperature(self):
        from research_tools.diagnose_ozone_knots import exact_temperature_weighted_column
        value = exact_temperature_weighted_column(self.profile([220., 240.], [2., 2.]))
        self.assertEqual(value, Decimal(4600))

    def test_clipping_is_split_at_the_crossing(self):
        from research_tools.diagnose_ozone_knots import exact_temperature_weighted_column
        # T=210+2z: first four metres use 218 K; next six form a trapezoid.
        value = exact_temperature_weighted_column(self.profile([210., 230.], [2., 2.]))
        self.assertEqual(value, Decimal(2)*(Decimal(4)*218+Decimal(6)*(218+230)/2))

    def test_exponential_density_constant_temperature(self):
        from research_tools.diagnose_ozone_knots import exact_temperature_weighted_column
        value = exact_temperature_weighted_column(self.profile([230., 230.], [2., 4.]))
        with localcontext() as context:
            context.prec = 70
            expected = Decimal(10)*230*(4-2)/Decimal(2).ln()
            self.assertLess(abs(value-expected), Decimal("1e-60"))


class IndependentArchiveAuditTests(unittest.TestCase):
    def report_fixture(self, values=None):
        from research_tools.independent_ozone_knot_audit import canonical
        columns = {f"r{r}_height": Decimal(100)+Decimal(2)/Decimal(r)**2
                   if values is None else Decimal(str(values[r-1])) for r in aligned.LEVELS}
        for r in (3,4):
            columns[f"r{r}_time-control"] = columns[f"r{r}_height"]+Decimal("0.00001")
            columns[f"r{r}_ode-control"] = columns[f"r{r}_height"]+Decimal("0.00000001")
        analysis = convergence.analyze_sequence(aligned.LEVELS,[float(columns[f"r{r}_height"]) for r in aligned.LEVELS])
        nominal = columns["r3_height"]-columns["r4_height"]
        report = {"status":"completed","historical_negative_result_preserved":True,
            "full_multidimensional_convergence_established":False,
            "observational_validation":False,"rigorous_error_bound":False,
            "independent_decimal_columns_m2":{k:str(v) for k,v in columns.items()},
            "metrics":{k:{"O3_column_m2":float(v)} for k,v in columns.items()},
            "height_analysis":{"O3_column_m2":analysis},
            "ozone_conditional_height_gate_passed":analysis["conditional_convergence_gate_passed"],
            "sensitivity_controls":{kind:{"nominal_spatial_difference_m2":str(nominal),
                "controlled_spatial_difference_m2":str(columns[f"r3_{kind}"]-columns[f"r4_{kind}"]),
                "relative_change":0.,"limit":.1,"passed":True,"rigorous_error_bound":False}
                for kind in ("time-control","ode-control")}}
        report["report_sha256"] = canonical(report)
        controls = {kind:{"relative_change":0.,"passed":True} for kind in ("time-control","ode-control")}
        return report,columns,controls

    def test_failed_order_diagnostic_prefix_is_validated_without_rejecting_honest_failure(self):
        from research_tools.independent_ozone_knot_audit import check_report_scalar
        cases = [([4.,3.,2.,1.],1,"no_positive_observed_order"),
                 ([104.,101.,100.5,100.],2,"no_positive_observed_order"),
                 ([100+1/r**12 for r in aligned.LEVELS],1,"no_root_in_declared_order_interval"),
                 ([-.01+2/r**2 for r in aligned.LEVELS],1,"negative_extrapolated_physical_limit")]
        with localcontext() as context:
            context.prec = 80
            for values,count,reason in cases:
                report,columns,controls = self.report_fixture(values)
                scalar = report["height_analysis"]["O3_column_m2"]
                self.assertEqual(len(scalar["triplets"]),count)
                self.assertEqual(scalar["reason"],reason)
                self.assertFalse(scalar["conditional_convergence_gate_passed"])
                result = check_report_scalar(report,columns,convergence.POLICY,controls)
                self.assertFalse(result["gate_passed"])

    def test_negative_extrapolation_cannot_acquire_a_prefix_estimate(self):
        from research_tools.independent_ozone_knot_audit import check_report_scalar,canonical
        with localcontext() as context:
            context.prec = 80
            report,columns,controls = self.report_fixture([-.01+2/r**2 for r in aligned.LEVELS])
            scalar = report["height_analysis"]["O3_column_m2"]
            self.assertIsNotNone(scalar["triplets"][0]["observed_order"])
            self.assertIsNone(scalar["triplets"][0]["estimate"])
            scalar["triplets"][0]["estimate"] = {"gci_relative":0.01}
            report["report_sha256"] = canonical({k:v for k,v in report.items() if k != "report_sha256"})
            with self.assertRaises(ValueError):
                check_report_scalar(report,columns,convergence.POLICY,controls)

    def test_failed_order_prefix_tampering_is_rejected_after_rehash(self):
        from research_tools.independent_ozone_knot_audit import check_report_scalar,canonical
        with localcontext() as context:
            context.prec = 80
            report,columns,controls = self.report_fixture([104.,101.,100.5,100.])
            def missing_prefix(scalar): scalar["triplets"] = scalar["triplets"][1:]
            def hidden_failure(scalar): scalar["triplets"].pop()
            def prefix_order(scalar): scalar["triplets"][0]["observed_order"] += .1
            def prefix_estimate(scalar): scalar["triplets"][0]["estimate"]["gci_relative"] *= 2
            def fabricated_order(scalar): scalar["triplets"][-1]["observed_order"] = 2.
            def fabricated_estimate(scalar): scalar["triplets"][-1]["estimate"] = scalar["triplets"][0]["estimate"]
            def false_reason(scalar): scalar["triplets"][-1]["reason"] = "no_root_in_declared_order_interval"
            def unearned_final(scalar): scalar["finest_estimate"] = scalar["triplets"][0]["estimate"]
            for mutate in (missing_prefix,hidden_failure,prefix_order,prefix_estimate,
                           fabricated_order,fabricated_estimate,false_reason,unearned_final):
                changed = copy.deepcopy(report)
                mutate(changed["height_analysis"]["O3_column_m2"])
                changed["report_sha256"] = canonical({k:v for k,v in changed.items() if k != "report_sha256"})
                with self.assertRaises(ValueError,msg=mutate.__name__):
                    check_report_scalar(changed,columns,convergence.POLICY,controls)

    def test_early_failure_has_no_diagnostic_triplets_or_unearned_estimates(self):
        from research_tools.independent_ozone_knot_audit import check_report_scalar,canonical
        with localcontext() as context:
            context.prec = 80
            for values in ([100.,100.+1e-10,100.+2e-10,100.+3e-10],
                           [101.,100.2,100.4,100.1]):
                report,columns,controls = self.report_fixture(values)
                self.assertEqual(report["height_analysis"]["O3_column_m2"]["triplets"],[])
                check_report_scalar(report,columns,convergence.POLICY,controls)
                report["height_analysis"]["O3_column_m2"]["triplets"] = [{"observed_order":2.}]
                report["report_sha256"] = canonical({k:v for k,v in report.items() if k != "report_sha256"})
                with self.assertRaises(ValueError):
                    check_report_scalar(report,columns,convergence.POLICY,controls)

    def test_scientific_scope_and_status_tampering_is_rejected_after_rehash(self):
        from research_tools.independent_ozone_knot_audit import check_report_scalar,canonical
        with localcontext() as context:
            context.prec = 80
            report,columns,controls = self.report_fixture()
            for level,fields in (("top",("full_multidimensional_convergence_established",
                                         "observational_validation","rigorous_error_bound")),
                                 ("scalar",("solver_noise_empirically_quantified",
                                    "asymptotic_convergence_established","observational_validation","rigorous_error_bound")),
                                 ("control",("rigorous_error_bound",))):
                for field in fields:
                    changed = copy.deepcopy(report)
                    target = (changed if level == "top" else
                              changed["height_analysis"]["O3_column_m2"] if level == "scalar" else
                              changed["sensitivity_controls"]["time-control"])
                    target[field] = True
                    changed["report_sha256"] = canonical({k:v for k,v in changed.items() if k != "report_sha256"})
                    with self.assertRaises(ValueError,msg=level+" "+field):
                        check_report_scalar(changed,columns,convergence.POLICY,controls)
            for field,value in (("status","physically_validated"),("reason","physical_validation_completed")):
                changed = copy.deepcopy(report)
                changed["height_analysis"]["O3_column_m2"][field] = value
                changed["report_sha256"] = canonical({k:v for k,v in changed.items() if k != "report_sha256"})
                with self.assertRaises(ValueError,msg=field):
                    check_report_scalar(changed,columns,convergence.POLICY,controls)
            changed = copy.deepcopy(report)
            changed["height_analysis"]["O3_column_m2"]["triplets"][0]["estimate"]["interpretation"] = "Rigorous physical bound"
            changed["report_sha256"] = canonical({k:v for k,v in changed.items() if k != "report_sha256"})
            with self.assertRaises(ValueError):
                check_report_scalar(changed,columns,convergence.POLICY,controls)

    def test_numeric_report_tampering_is_rejected_even_with_rehashed_report(self):
        from research_tools.independent_ozone_knot_audit import check_report_scalar,canonical
        with localcontext() as context:
            context.prec = 80
            report,columns,controls = self.report_fixture()
            check_report_scalar(report,columns,convergence.POLICY,controls)
            def column_change(row):row["metrics"]["r1_height"]["O3_column_m2"] += .01
            def difference_change(row):row["height_analysis"]["O3_column_m2"]["coarse_minus_fine_differences"][0] += .01
            def order_change(row):row["height_analysis"]["O3_column_m2"]["triplets"][0]["observed_order"] += .01
            def gci_change(row):row["height_analysis"]["O3_column_m2"]["triplets"][0]["estimate"]["gci_relative"] *= 2
            def spread_change(row):row["height_analysis"]["O3_column_m2"]["order_spread_relative"] += .01
            def control_change(row):row["sensitivity_controls"]["time-control"]["relative_change"] = .01
            for mutate in (column_change,difference_change,order_change,gci_change,spread_change,control_change):
                changed = copy.deepcopy(report)
                mutate(changed)
                changed["report_sha256"] = canonical({k:v for k,v in changed.items() if k != "report_sha256"})
                with self.assertRaises(ValueError,msg=mutate.__name__):
                    check_report_scalar(changed,columns,convergence.POLICY,controls)

    def test_report_self_hash_is_checked(self):
        from research_tools.independent_ozone_knot_audit import check_report_scalar
        with localcontext() as context:
            context.prec = 80
            report,columns,controls = self.report_fixture()
            report["report_sha256"] = "0"*64
            with self.assertRaises(ValueError):
                check_report_scalar(report,columns,convergence.POLICY,controls)

    def test_direct_power_equation_identifies_orders_and_limit(self):
        from research_tools.independent_ozone_knot_audit import diagnose
        with localcontext() as context:
            context.prec = 80
            for power in (1, 2, 3):
                for coefficient in (-2, 2):
                    values = [Decimal(100)+Decimal(coefficient)/Decimal(r)**power
                              for r in aligned.LEVELS]
                    result = diagnose(aligned.LEVELS, values, convergence.POLICY)
                    self.assertTrue(result["gate_passed"])
                    for actual in result["observed_orders"]:
                        self.assertAlmostEqual(actual, power, places=14)

    def test_independent_gate_rejects_unresolved_and_sign_changing_series(self):
        from research_tools.independent_ozone_knot_audit import diagnose
        with localcontext() as context:
            context.prec = 80
            for values in (["100", "100.00000000001", "100.00000000002", "100.00000000003"],
                           ["101", "100.2", "100.4", "100.1"]):
                result = diagnose(aligned.LEVELS, [Decimal(v) for v in values], convergence.POLICY)
                self.assertFalse(result["gate_passed"])


if __name__ == "__main__":
    unittest.main()
