"""Analytical tests of the separately implemented fixed-grid audit."""
from decimal import Decimal
import unittest

from . import independent_ozone_refinement_audit as audit


POLICY = {"relative_difference_noise_floor": 1e-8, "roundoff_ulps": 64,
          "order_search_minimum": .001, "order_search_maximum": 10.,
          "order_spread_relative_tolerance": .25, "gci_safety_factor": 1.25,
          "relative_tolerance": .05, "minimum_observed_order": 0.}


class IndependentOzoneAuditTests(unittest.TestCase):
    def test_exact_rectangular_overlap_integrals(self):
        # Two cells, densities 2 and 6; cross-cell interval [1,3] integrates to 8.
        columns = audit.common_columns([0., 2., 4.], [2., 6.], [0., 1., 3., 4.])
        self.assertEqual(columns, [Decimal(2), Decimal(8), Decimal(6)])
        self.assertEqual(sum(columns), Decimal(16))

    def test_same_partition_recovers_analytical_second_order(self):
        columns = {r: [Decimal(10) + Decimal(1) / r**2, Decimal(40) + Decimal(4) / r**2]
                   for r in audit.LEVELS}
        result = audit.fixed_profile_analysis(columns, POLICY)
        self.assertEqual(result["observed_orders"], [2., 2.])
        self.assertEqual(result["order_spread_relative"], 0.)
        self.assertTrue(result["conditional_fixed_grid_profile_diagnostic_passed"])
        self.assertFalse(result["full_profile_norm"])

    def test_within_common_cell_cancellation_cannot_pass(self):
        a = audit.common_columns([0., 1., 2.], [9., 11.], [0., 2.])
        b = audit.common_columns([0., 1., 2.], [10., 10.], [0., 2.])
        self.assertEqual(a, b)
        result = audit.fixed_profile_analysis({r: a for r in audit.LEVELS}, POLICY)
        self.assertFalse(result["conditional_fixed_grid_profile_diagnostic_passed"])
        self.assertFalse(result["within_common_cell_cancellation_resolved"])

    def test_scalar_exact_limit_and_gci(self):
        values = [10. + 3. / r**2 for r in audit.LEVELS]
        result = audit.scalar_convergence(values, POLICY)
        self.assertEqual(result["orders"], [2., 2.])
        self.assertAlmostEqual(result["finest_GCI_relative"], 1.25 * (3 / 32**2) / values[-1])
        self.assertTrue(result["conditional_gate_passed"])

    def test_noise_and_oscillation_do_not_establish_scalar_order(self):
        for values in ([10. + 1e-10 / r**2 for r in audit.LEVELS], [10.1, 10.05, 10.08, 10.02]):
            self.assertFalse(audit.scalar_convergence(values, POLICY)["conditional_gate_passed"])

    def test_invalid_profiles_and_domain_changes_rejected(self):
        for edges, density, common in (([0., 1.], [-1.], [0., 1.]),
                                       ([0., 1.], [float("nan")], [0., 1.]),
                                       ([0., 1.], [1.], [0., 2.]),
                                       ([0., 1., .5], [1., 1.], [0., .5])):
            with self.assertRaises(ValueError):
                audit.common_columns(edges, density, common)

    def test_grouped_backend_requires_both_exact_source_bindings(self):
        sources = {"research_tools/atmosphere_grouped_radiation.py": "wrapper",
                   "research_tools/atmosphere_batched_radiation.py": "kernel"}
        backend = {"name": "grouped_spectral_paths.v1", "source_sha256": "wrapper",
                   "batched_kernel_sha256": "kernel", "physical_algorithm_changed": False,
                   "independent_physical_validation": False}
        self.assertEqual(audit.backend_audit.validate_backend_sources(backend, sources),
                         "research_tools/atmosphere_grouped_radiation.py")
        for key in ("source_sha256", "batched_kernel_sha256", "name", "physical_algorithm_changed"):
            altered = {**backend, key: "changed"}
            with self.assertRaises(ValueError):
                audit.backend_audit.validate_backend_sources(altered, sources)


if __name__ == "__main__":
    unittest.main()
