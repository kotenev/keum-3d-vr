"""Integration checks of connected physical inputs and exported UI fields."""
import json
import unittest

import numpy as np

from .components import SCHEMA, run_components


class ComponentIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = run_components(n_packets=64, ionosphere_duration_s=0)
        cls.dry = run_components(n_packets=32, ionosphere_duration_s=0,
                                 cloud_times_s=(0,), initial_relative_humidity=1)

    def test_schema_serialization_and_shared_grid(self):
        result = self.result
        json.dumps(result, allow_nan=False)
        self.assertEqual(result["schema"], SCHEMA)
        self.assertEqual(result["clouds"]["array_order"], "[z][x]")
        self.assertEqual(result["monte_carlo"]["array_order"], "[z][x]")
        np.testing.assert_array_equal(result["clouds"]["z_m"], result["monte_carlo"]["z_m"])
        np.testing.assert_array_equal(result["clouds"]["x_m"], result["monte_carlo"]["x_m"])
        shape = (len(result["clouds"]["z_m"]), len(result["clouds"]["x_m"]))
        for frame in result["clouds"]["frames"]:
            self.assertEqual(np.shape(frame["water_slice_kg_m3"]), shape)
            self.assertEqual(np.shape(frame["direct_transmission"]), shape)
        self.assertEqual(np.shape(result["monte_carlo"]["actinic_xz_photons_m2_s_nm"]), shape)

    def test_condensation_mass_drives_cloud_and_droplet_optics(self):
        result = self.result
        moisture = result["moisture"]
        self.assertGreater(moisture["after"]["temperature_K"], moisture["before"]["temperature_K"])
        self.assertAlmostEqual(moisture["after"]["relative_humidity"], 1, places=12)
        self.assertLess(abs(moisture["budgets"]["water_residual_kg_kg_dry"]), 1e-14)
        self.assertLess(abs(moisture["budgets"]["enthalpy_residual_J_kg_dry"]), 1e-5)
        lwc = moisture["mean_cloud_liquid_water_kg_m3"]
        # Six 6000x4000x200-m cloud layers: prescribed heterogeneity must
        # redistribute, not create, the mass derived from condensation.
        expected_mass = lwc*6000*4000*1200
        self.assertAlmostEqual(result["clouds"]["frames"][0]["total_water_kg"]/expected_mass, 1, places=12)
        optics = result["clouds"]["optics"]
        extinction = moisture["droplets"]["geometric_cross_section_m2_m3"]*optics["Qext"]
        self.assertAlmostEqual(extinction/(lwc*optics["extinction_per_water_m2_kg"]), 1, places=12)
        self.assertLess(optics["phase_normalization_error"], 1e-3)

    def test_three_dimensional_advection_preserves_exported_mass(self):
        frames = self.result["clouds"]["frames"]
        self.assertEqual([frame["time_s"] for frame in frames], [0,60,120])
        initial = frames[0]["total_water_kg"]
        for frame in frames:
            exported_mass = np.sum(frame["water_slice_kg_m3"])*250*200*4000
            self.assertAlmostEqual(exported_mass/initial, 1, places=12)
            self.assertAlmostEqual(frame["total_water_kg"]/initial, 1, places=12)
            self.assertTrue(np.all(np.asarray(frame["water_slice_kg_m3"]) >= 0))
        self.assertGreater(np.max(np.abs(np.asarray(frames[-1]["water_slice_kg_m3"])-frames[0]["water_slice_kg_m3"])), 1e-6)
        self.assertGreater(frames[-1]["advection_budget"]["substeps"], 0)

    def test_real_cloud_extinction_changes_direct_shadow_field(self):
        cloudy = np.asarray(self.result["clouds"]["frames"][0]["direct_transmission"])
        dry = np.asarray(self.dry["clouds"]["frames"][0]["direct_transmission"])
        self.assertLess(self.dry["moisture"]["mean_cloud_liquid_water_kg_m3"], 1e-12)
        self.assertTrue(np.all((cloudy >= 0) & (cloudy <= 1)))
        self.assertTrue(np.all(cloudy <= dry+1e-10))
        self.assertGreater(np.max(dry-cloudy), .2)
        np.testing.assert_allclose(dry, np.broadcast_to(dry[:, :1], dry.shape), atol=1e-12)
        self.assertGreater(np.ptp(cloudy[0]), .02)
        frames = self.result["clouds"]["frames"]
        self.assertGreater(np.max(np.abs(np.asarray(frames[0]["ground_direct_transmission"])-frames[-1]["ground_direct_transmission"])), .01)

    def test_monte_carlo_has_energy_budget_and_unsmoothed_uncertainty(self):
        mc = self.result["monte_carlo"]
        fractions = mc["budget"]["fractions"]
        self.assertAlmostEqual(sum(fractions.values()), 1, places=12)
        self.assertLess(mc["summary"]["maximum_packet_closure_error"], 1e-12)
        self.assertTrue(mc["diagnostics"]["polarisation"])
        self.assertIn("Mie", mc["diagnostics"]["particle_phase"])
        values = np.asarray(mc["actinic_xz_photons_m2_s_nm"])
        errors = np.asarray(mc["standard_error_xz"])
        mask = np.asarray(mc["sampled_mask_xz"])
        self.assertTrue(np.any(values > 0))
        self.assertTrue(np.all(errors >= 0))
        self.assertTrue(np.all(values[~mask] == 0))
        self.assertEqual(np.count_nonzero(~mask), mc["summary"]["unvisited_voxels"])
        self.assertIn("not proof", mc["uncertainty_note"])
        self.assertGreater(mc["diagnostics"]["real_collisions"], 0)

    def test_hydrostatic_column_drives_actual_refractive_bending(self):
        hydro = self.result["hydrostatic"]
        self.assertTrue(np.all(np.diff(hydro["pressure_Pa"]) < 0))
        self.assertFalse(hydro["symmetric_empty_shell_equilibrium"]["supported"])
        ray = self.result["refraction"]
        self.assertLess(ray["bending_m"][-1], -10)
        self.assertGreater(ray["excess_optical_path_m"], 0)
        self.assertLess(ray["momentum_constraint_max_error"], 1e-7)
        np.testing.assert_allclose(np.asarray(ray["height_m"])-ray["straight_height_m"], ray["bending_m"])

    def test_upper_atmosphere_retains_distinct_profile_and_provenance(self):
        ion = self.result["ionosphere"]
        self.assertEqual(ion["z_edges_m"][0], 100000)
        self.assertEqual(ion["z_edges_m"][-1], 500000)
        self.assertTrue(ion["provenance"]["neutral_profile"]["generated_with_actual_backend"])
        self.assertGreater(np.sum(ion["primary_electron_production_m3_s"]), 0)
        self.assertEqual(ion["diagnostics"]["species_count"], 12)
        self.assertEqual(ion["diagnostics"]["reaction_count"], 33)

    def test_bounded_request_guards(self):
        for arguments in ({"n_packets": 100001}, {"n_packets": True},
                          {"wind_m_s": [10,0,1]}, {"cloud_times_s": [60,0]},
                          {"initial_relative_humidity": 1.5}, {"wavelength_nm": 120}):
            with self.assertRaises(ValueError):
                run_components(**arguments)


if __name__ == "__main__":
    unittest.main()
