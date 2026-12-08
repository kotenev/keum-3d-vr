"""Independent analytic and conservation checks for atmospheric transport."""
import unittest

import numpy as np

from .dynamics import (
    BOLTZMANN, MOLAR_GAS_CONSTANT, DRY_AIR_MOLAR_MASS,
    hydrostatic_column, diffuse_column, saturation_vapour_pressure,
    saturation_adjustment, cloud_droplet_properties, advect_periodic,
    make_cloud_field,
)


class HydrostaticTests(unittest.TestCase):
    def test_isothermal_constant_gravity_matches_barometric_solution(self):
        z = np.array([0, 100, 1200, 6000, 10000.0])
        temperature, gravity = 280.0, 9.81
        result = hydrostatic_column(z, temperature, gravity_m_s2=gravity)
        height = MOLAR_GAS_CONSTANT * temperature / (DRY_AIR_MOLAR_MASS * gravity)
        np.testing.assert_allclose(result["pressure_edges_Pa"], 101325 * np.exp(-z / height), rtol=2e-14)
        np.testing.assert_allclose(result["number_density_m3"], result["pressure_Pa"] / (BOLTZMANN * temperature))

    def test_variable_gravity_integral_and_unconfined_shell(self):
        z = np.linspace(0, 100000, 13)
        radius, g0, temperature = 6371000.0, 9.80665, 250.0
        result = hydrostatic_column(z, temperature)
        integrated_g = g0 * radius * z / (radius + z)
        expected = 101325 * np.exp(-DRY_AIR_MOLAR_MASS * integrated_g / (MOLAR_GAS_CONSTANT * temperature))
        np.testing.assert_allclose(result["pressure_edges_Pa"], expected, rtol=3e-13)
        self.assertLess(result["gravity_m_s2"][-1], result["gravity_m_s2"][0])
        with self.assertRaisesRegex(ValueError, "zero interior gravity"):
            hydrostatic_column(z, temperature, geometry="concave")
        with self.assertRaises(ValueError):
            hydrostatic_column(z, temperature, gravity_m_s2=0)
        imposed = hydrostatic_column(z, temperature, geometry="concave", gravity_m_s2=1.0)
        self.assertIn("not derived", imposed["support_assumption"])


class DiffusionTests(unittest.TestCase):
    def test_closed_unequal_cells_preserve_species_and_positivity(self):
        z = np.array([0, 100, 300, 1000, 2000.0])
        n = np.array([3e22, 2e22, 8e21, 1e21])
        species = {"O3": np.array([0, 0, 1e18, 0.0]),
                   "H2O": n * np.array([0.01, 0.002, 0.001, 0.0])}
        result = diffuse_column(species, z, n, 100.0, 1e6)
        for name in species:
            self.assertTrue(np.all(result["concentrations_m3"][name] >= 0))
            budget = result["budgets"][name]
            self.assertLess(abs(budget["relative_residual"]), 1e-12)
            self.assertEqual(budget["boundary_change_m2"], 0)
        self.assertLess(result["concentrations_m3"]["O3"][2], species["O3"][2])

    def test_constant_mixing_ratio_is_equilibrium_on_variable_background(self):
        edges = np.array([0, 1, 2, 4, 8.0])
        n = np.array([1e25, 4e23, 8e22, 1e21])
        result = diffuse_column({"X": n * 1e-6}, edges, n, [0, 5, 10, 2, 0], 100)
        np.testing.assert_allclose(result["concentrations_m3"]["X"], n * 1e-6, rtol=1e-12)

    def test_open_fixed_mixing_ratio_preserves_linear_steady_state(self):
        edges = np.linspace(0, 1000, 11)
        centres = (edges[:-1] + edges[1:]) / 2
        n = np.full(10, 1e22)
        initial = n * (1e-6 + centres / 1000 * 2e-6)
        conditions = {"X": {"bottom": {"kind": "mixing_ratio", "value": 1e-6},
                             "top": {"kind": "mixing_ratio", "value": 3e-6}}}
        result = diffuse_column({"X": initial}, edges, n, 100, 10000, boundary=conditions)
        np.testing.assert_allclose(result["concentrations_m3"]["X"], initial, rtol=2e-14)
        np.testing.assert_allclose(result["fluxes_m2_s"]["X"], -2e15, rtol=2e-13)

    def test_explicit_flux_budget_and_population_exhaustion(self):
        conditions = {"X": {"bottom": {"kind": "flux", "value": 2.0},
                             "top": {"kind": "flux", "value": 1.0}}}
        result = diffuse_column({"X": [10, 10]}, [0, 1, 2], [100, 100], 0, 3, boundary=conditions)
        np.testing.assert_allclose(result["concentrations_m3"]["X"], [16, 7])
        self.assertEqual(result["budgets"]["X"]["boundary_change_m2"], 3)
        self.assertEqual(result["budgets"]["X"]["residual_m2"], 0)
        with self.assertRaisesRegex(ValueError, "negative"):
            diffuse_column({"X": [1, 1]}, [0, 1, 2], [100, 100], 0, 3, boundary=conditions)


class MoistCloudTests(unittest.TestCase):
    def test_saturation_triple_point_and_validity_range(self):
        # Water triple-point saturation pressure is approximately 611.657 Pa.
        self.assertAlmostEqual(float(saturation_vapour_pressure(273.16)), 611.657, delta=0.01)
        self.assertAlmostEqual(float(saturation_vapour_pressure(273.16, "ice")), 611.657, delta=0.01)
        self.assertGreater(float(saturation_vapour_pressure(250)), float(saturation_vapour_pressure(250, "ice")))
        for args in [(333, "liquid"), (100, "ice"), (280, "ice")]:
            with self.assertRaises(ValueError):
                saturation_vapour_pressure(*args)

    def test_condensation_conserves_water_and_enthalpy_and_heats_parcel(self):
        result = saturation_adjustment(280, 80000, 0.012, 0.001)
        self.assertGreater(float(result["temperature_K"]), 280)
        self.assertGreater(float(result["condensed_mixing_ratio"]), 0)
        self.assertAlmostEqual(float(result["relative_humidity"]), 1.0, places=12)
        self.assertAlmostEqual(float(result["water_residual_kg_kg"]), 0.0, places=15)
        self.assertAlmostEqual(float(result["enthalpy_change_J_kg_dry"]), 0.0, delta=2e-7)

    def test_evaporation_cools_and_is_limited_by_available_liquid(self):
        result = saturation_adjustment(280, 80000, 0.001, 0.0001)
        self.assertLess(float(result["temperature_K"]), 280)
        self.assertAlmostEqual(float(result["vapour_mixing_ratio"]), 0.0011, places=14)
        self.assertEqual(float(result["liquid_mixing_ratio"]), 0)
        self.assertLess(float(result["relative_humidity"]), 1)
        self.assertAlmostEqual(float(result["enthalpy_change_J_kg_dry"]), 0, delta=2e-7)
        fixed = saturation_adjustment([280, 285], [80000, 90000], [0.02, 0.02], conserve_enthalpy=False)
        np.testing.assert_array_equal(fixed["temperature_K"], [280, 285])
        self.assertFalse(fixed["enthalpy_conserved"])

    def test_droplet_mass_and_area_connect_to_optical_efficiency(self):
        result = cloud_droplet_properties(1e-3, 10e-6)
        self.assertAlmostEqual(float(result["geometric_cross_section_m2_m3"]), 0.075)
        self.assertAlmostEqual(float(result["volume_fraction"]), 1e-6)
        reconstructed = result["number_density_m3"] * 4 / 3 * np.pi * (10e-6) ** 3 * 1000
        self.assertAlmostEqual(float(reconstructed), 1e-3)

    def test_advection_exact_grid_shift_and_closed_box_mass(self):
        initial = np.zeros((9, 7, 5))
        initial[2, 3, 2] = 1e-3
        result = advect_periodic(initial, [5, 0, 0], [10, 10, 10], 2, max_courant=1)
        np.testing.assert_array_equal(result["field"], np.roll(initial, 1, axis=0))
        self.assertEqual(result["integral_residual"], 0)
        many = advect_periodic(initial, [4, -5, 2], [10, 12, 8], 100)
        self.assertTrue(np.all(many["field"] >= 0))
        self.assertAlmostEqual(many["after_integral"], many["before_integral"], places=13)

    def test_upwind_advection_converges_to_translated_sinusoid(self):
        errors = []
        for count in (32, 64, 128):
            x = (np.arange(count) + 0.5) / count
            initial = np.broadcast_to((1 + 0.5 * np.sin(2 * np.pi * x))[:, None, None], (count, 2, 2)).copy()
            result = advect_periodic(initial, [1, 0, 0], [1 / count, 1, 1], 0.125)
            expected = 1 + 0.5 * np.sin(2 * np.pi * (x - 0.125))
            errors.append(np.sqrt(np.mean((result["field"][:, 0, 0] - expected) ** 2)))
        self.assertLess(errors[1], 0.6 * errors[0])
        self.assertLess(errors[2], 0.6 * errors[1])

    def test_cloud_field_is_seeded_three_dimensional_and_mass_preserving(self):
        first = make_cloud_field(shape=(12, 10, 12), seed=42)
        second = make_cloud_field(shape=(12, 10, 12), seed=42)
        np.testing.assert_array_equal(first.liquid_water_kg_m3, second.liquid_water_kg_m3)
        before = first.total_water_kg
        first.advect([10, -5, 0], 120)
        self.assertAlmostEqual(first.total_water_kg / before, 1.0, places=13)
        self.assertEqual(float(first.sample([500, 500, -100])), 0)
        self.assertGreater(float(first.sample([500, 500, 2000])), 0)
        self.assertEqual(float(first.sample([500, 500, 2000])), float(first.sample([3500, 500, 2000])))


if __name__ == "__main__":
    unittest.main()
