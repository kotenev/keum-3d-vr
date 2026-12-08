"""Physical budgets and analytic limits of the explicitly reduced ionosphere."""
import importlib.util
import json
import unittest
from unittest.mock import patch

import numpy as np
from scipy.integrate import solve_ivp

from .chemistry import compile_mechanism
from .ionosphere import (
    ABSORBERS, DATA, euvac_spectrum, euv_photoionization,
    integrate_ionosphere, ion_mechanism, ion_reaction_coefficients,
    reference_thermosphere, run_reference_ionosphere, spherical_slant_path_lengths,
)


class EUVTests(unittest.TestCase):
    def test_reference_flux_activity_units_and_line_bins(self):
        reference = euvac_spectrum(80, 80)
        self.assertEqual(len(reference["wavelength_nm"]), 37)
        self.assertEqual(reference["photons_m2_s_per_bin"][0], 1.2e13)
        self.assertEqual(reference["photons_m2_s_per_bin"][8], 6.9e13)
        self.assertEqual(np.count_nonzero(reference["line_bin"]), 17)
        self.assertTrue(np.all(reference["irradiance_W_m2_per_bin"] > 0))
        high = euvac_spectrum(100, 100)
        self.assertAlmostEqual(high["photons_m2_s_per_bin"][0]/1.2e13, 1+.010017*20)
        np.testing.assert_allclose(euvac_spectrum(distance_au=2)["photons_m2_s_per_bin"], reference["photons_m2_s_per_bin"]/4)
        self.assertTrue(euvac_spectrum(60, 60)["clipped_bin_ids"])
        with self.assertRaises(ValueError):
            euvac_spectrum(-1, 80)

    def test_vertical_shell_lengths_and_tangent_geometry(self):
        edges = np.array([100_000, 110_000, 130_000.0])
        vertical = spherical_slant_path_lengths(edges, 0)
        np.testing.assert_allclose(vertical["path_lengths_m"], [[5000, 20000], [0, 10000]], atol=1e-7)
        tangent = spherical_slant_path_lengths(edges, 90)
        r = 6371000 + 105000
        expected = np.sqrt((6371000+130000)**2-r*r)
        self.assertAlmostEqual(tangent["path_lengths_m"][0].sum()/expected, 1, places=12)
        self.assertFalse(tangent["shadowed"].any())
        self.assertTrue(spherical_slant_path_lengths(edges, 180)["shadowed"].all())

    def test_vacuum_and_deep_night(self):
        edges = np.array([100000, 110000, 120000.0])
        result = euv_photoionization(edges, {})
        expected = np.broadcast_to(result["spectrum"]["photons_m2_s_per_bin"], (2, 37))
        np.testing.assert_allclose(result["chemistry_photons_m2_s_per_bin"], expected)
        self.assertTrue(np.all(result["electron_production_m3_s"] == 0))
        night = euv_photoionization(edges, {"O2": 1e17}, 180)
        self.assertTrue(np.all(night["electron_production_m3_s"] == 0))
        self.assertTrue(night["shadowed"].all())
        self.assertIsNone(night["vertical_photon_budget"])

    def test_single_band_beer_lambert_and_exact_thick_cell_budget(self):
        photons = np.zeros(37)
        photons[0] = 2e13
        n = 2e18
        depth = 20000
        sigma = 1.18e-22  # upstream O2 absorption == ionization, 5-10 nm
        tau = n*sigma*depth
        result = euv_photoionization([100000, 100000+depth], {"O2": n},
                                    incident_photons_m2_s_per_bin=photons)
        np.testing.assert_allclose(result["centre_photons_m2_s_per_bin"][0, 0], photons[0]*np.exp(-tau/2), rtol=1e-13)
        expected_ions = photons[0]*(-np.expm1(-tau))
        actual = result["electron_production_m3_s"][0]*depth
        self.assertAlmostEqual(actual/expected_ions, 1, places=13)
        self.assertLess(actual, photons[0])
        self.assertLess(result["vertical_photon_budget"]["maximum_relative_residual"], 1e-14)

    def test_mixed_column_photon_budget_and_grid_refinement(self):
        coarse = euv_photoionization([100000, 140000], {"O": 1e17, "O2": 5e17, "N2": 1e18, "NO": 1e12})
        edges = np.linspace(100000, 140000, 21)
        fine = euv_photoionization(edges, {"O": 1e17, "O2": 5e17, "N2": 1e18, "NO": 1e12})
        b = fine["vertical_photon_budget"]
        self.assertLess(b["maximum_relative_residual"], 1e-13)
        self.assertTrue(np.all(b["primary_ionizations_m2_s_per_bin"] <= b["absorbed_photons_m2_s_per_bin"]*(1+1e-13)))
        for gas in ABSORBERS:
            total_c = coarse["ion_production_m3_s"][gas+"+"][0]*40000
            total_f = np.sum(fine["ion_production_m3_s"][gas+"+"]*np.diff(edges))
            self.assertAlmostEqual(total_c/total_f, 1, places=12)

    def test_spherical_twilight_shadow_does_not_remove_high_layers(self):
        r = euv_photoionization([100000, 150000, 250000, 500000], {"O": 1e14}, 100)
        self.assertTrue(r["shadowed"][0])
        self.assertFalse(r["shadowed"][-1])
        self.assertGreater(r["electron_production_m3_s"][-1], 0)
        self.assertIn("spherical", r["sampling"])


class IonChemistryTests(unittest.TestCase):
    def test_every_reaction_conserves_charge_and_N_O_atoms(self):
        mechanism = compile_mechanism(ion_mechanism(500, 1000))
        np.testing.assert_array_equal(mechanism.element_matrix @ mechanism.stoichiometry, 0)
        self.assertIn("charge", mechanism.element_names)
        self.assertEqual(len(mechanism.species), 12)

    def test_measured_recombination_coefficients_and_explicit_validity(self):
        rates = ion_reaction_coefficients(300, 300)
        self.assertAlmostEqual(rates["O2p_DR"]/2.4e-13, 1, places=14)
        self.assertAlmostEqual(rates["N2p_DR"]/3.5e-13, 1, places=14)
        self.assertAlmostEqual(rates["NOp_DR"]/2.3e-13, 1, places=14)
        self.assertAlmostEqual(ion_reaction_coefficients(300, 600)["O2p_DR"]/rates["O2p_DR"], 2**(-.7), places=14)
        for ti, te in [(299, 300), (6000, 300), (300, 199), (np.nan, 300)]:
            with self.assertRaises(ValueError):
                ion_reaction_coefficients(ti, te)

    def test_pure_O2_recombination_matches_analytic_electron_decay(self):
        n0 = 5e11
        duration = 30
        result = integrate_ionosphere({"O2+": [n0]}, [300], 300, 300, {}, duration,
                                      rtol=1e-9, max_step_s=.2)
        expected = n0/(1+2.4e-13*n0*duration)
        self.assertAlmostEqual(result["concentrations_m3"]["e"][0]/expected, 1, delta=2e-8)
        self.assertLess(result["diagnostics"]["max_relative_charge_error"], 1e-12)
        self.assertLess(result["diagnostics"]["max_atom_or_charge_budget_relative_error"], 1e-11)
        # The Kella four-channel yield is an auditable parameter, not guessed
        # emissivity: ground=.86, O1D=1.09, O1S=.05 per DR event.
        dr = result["reaction_rates_m3_s"]
        total_dr = sum(dr[f"O2p_DR_{i}"][0] for i in range(4))
        source = result["excited_oxygen_production_from_DR_m3_s"]
        self.assertAlmostEqual(source["O1D"][0]/total_dr, 1.09, places=12)
        self.assertAlmostEqual(source["O1S"][0]/total_dr, .05, places=12)
        green = next(line for line in result["emission_lines"] if line["name"] == "A_5577")
        self.assertGreater(green["photons_m3_s"][0], 0)
        self.assertGreater(green["integrated_photons_m3"][0], 0)

    def test_pure_atomic_radiative_recombination_analytic_limit(self):
        n0 = 8e11
        duration = 80000
        coefficient = ion_reaction_coefficients(400, 800)["Op_RR"]
        result = integrate_ionosphere({"O+": [n0]}, [300], 400, 800, {}, duration, rtol=1e-9)
        expected = n0/(1+coefficient*n0*duration)
        self.assertAlmostEqual(result["concentrations_m3"]["e"][0]/expected, 1, delta=2e-8)

    def test_primary_ionization_from_initially_neutral_gas_preserves_charge(self):
        result = integrate_ionosphere({"N2": [2e16], "O2": [4e15], "O": [1e15]},
                                      [300], 300, 500, {"N2": 1e-7, "O2": 2e-7, "O": 1e-7}, 20)
        self.assertGreater(result["concentrations_m3"]["e"][0], 1e8)
        self.assertTrue(all(np.all(value >= 0) for value in result["concentrations_m3"].values()))
        self.assertLess(result["diagnostics"]["max_relative_charge_error"], 1e-12)
        self.assertLess(result["diagnostics"]["max_atom_or_charge_budget_relative_error"], 1e-10)

    def test_stiff_fallback_audit_keeps_actual_layer_and_method(self):
        calls = []
        def reject_first_layer_bdf(*args, **kwargs):
            result = solve_ivp(*args, **kwargs)
            calls.append(kwargs["method"])
            if len(calls) <= 2:
                result.success = False
                result.message = "Controlled BDF failure exercises fallback audit"
            return result
        with patch("labs.concave.advanced.chemistry.solve_ivp", side_effect=reject_first_layer_bdf):
            result = integrate_ionosphere({"O2+": [5e11, 3e11]}, [300, 300], 300, 300, {}, 1)
        diagnostics = result["diagnostics"]
        self.assertIn("Radau", diagnostics["solver"])
        self.assertEqual(diagnostics["retry_count"], 2)
        self.assertEqual(diagnostics["negative_acceptance_bound_m3"], -.1)
        layers = diagnostics["solver_layers"]
        self.assertEqual([row["layer"] for row in layers], [0, 1])
        self.assertEqual([row["accepted_method"] for row in layers], ["Radau", "BDF"])
        self.assertEqual([row["retry_count"] for row in layers], [2, 0])
        self.assertEqual(len(layers[0]["attempts"]), 3)
        for rejected in layers[0]["attempts"][:-1]:
            self.assertFalse(rejected["accepted"])
            self.assertIn("did_not_reach_requested_time", rejected["rejection_reasons"])
        self.assertLess(diagnostics["max_relative_charge_error"], 1e-12)

    def test_bad_charge_and_branch_inputs_rejected(self):
        with self.assertRaisesRegex(ValueError, "electron"):
            integrate_ionosphere({"O2+": [1e11], "e": [0]}, [300], 300, 300, {}, 1)
        with self.assertRaises(ValueError):
            ion_mechanism(300, 300, dr_branches=[1, 1, 1, 1])
        with self.assertRaises(ValueError):
            integrate_ionosphere({"Na+": [1e11]}, [300], 300, 300, {}, 1)
        # A caller must explicitly choose a policy for the restricted evaluated
        # neutral-quenching temperature ranges, even in a thermosphere run.
        with self.assertRaises(ValueError):
            integrate_ionosphere({}, [900], 900, 1200, {}, 0)
        clipped = integrate_ionosphere({}, [900], 900, 1200, {}, 0, temperature_policy="clip")
        self.assertTrue(clipped["diagnostics"]["temperature_clipping"])


class ReferenceProfileTests(unittest.TestCase):
    def test_reference_runner_is_serializable_and_audits_whole_intervals(self):
        result = run_reference_ionosphere(duration_s=120, chemistry_step_s=60, solar_zenith_deg=0)
        json.dumps(result, allow_nan=False)
        self.assertEqual(result["diagnostics"]["chemistry_intervals"], 2)
        self.assertGreater(result["summary"]["peak_electron_density_m3"], 0)
        self.assertLess(result["budgets"]["charge"]["relative_error"], 1e-10)
        self.assertLess(result["budgets"]["N"]["relative_error"], 1e-10)
        self.assertLess(result["budgets"]["O"]["relative_error"], 1e-10)
        self.assertLess(result["vertical_photon_budget"]["maximum_relative_residual"], 1e-12)
        self.assertGreater(result["budgets"]["electron_continuity"]["recombination_events_inferred_from_continuity_m2"], 0)
        lines = {row["name"]: row for row in result["summary"]["line_emissions"]}
        self.assertGreater(lines["A_5577"]["time_integrated_column_photons_m2"], 0)
        self.assertAlmostEqual(lines["A_5577"]["column_photons_m2_s"] / lines["A_2972"]["column_photons_m2_s"], 1.26/.0754, places=10)

    def test_packaged_MSIS_provenance_and_actual_EUV_chemistry_run(self):
        profile = reference_thermosphere()
        self.assertEqual(profile["provenance"]["backend_version"], "0.1.2")
        self.assertTrue(profile["provenance"]["generated_with_actual_backend"])
        self.assertEqual(profile["z_edges_m"][-1], 500000)
        self.assertTrue(np.all(profile["temperature_K"] > 0))
        self.assertGreater(profile["concentrations_m3"]["O"][0], 0)
        euv = euv_photoionization(profile["z_edges_m"], profile["concentrations_m3"], 30)
        # End-to-end test at five selected altitudes uses the complete overlying
        # MSIS optical column, then solves their physical reaction systems.
        choose = np.array([1, 5, 12, 20, 32])
        tn = profile["temperature_K"][choose]
        ions = integrate_ionosphere(
            {s: v[choose] for s, v in profile["concentrations_m3"].items()}, tn,
            np.maximum(tn, 300), np.maximum(tn, 500),
            {s: v[choose] for s, v in euv["photoionization_s1"].items()}, 60,
            temperature_policy="clip",
        )
        self.assertTrue(np.all(ions["concentrations_m3"]["e"] > 0))
        self.assertLess(ions["diagnostics"]["max_relative_charge_error"], 1e-10)
        self.assertLess(ions["diagnostics"]["max_atom_or_charge_budget_relative_error"], 1e-9)
        self.assertTrue(any(np.sum(line["photons_m3_s"]) > 0 for line in ions["emission_lines"]))

    @unittest.skipUnless(importlib.util.find_spec("nrlmsise00"), "optional offline NRLMSISE generator backend absent")
    def test_reference_regeneration_with_real_native_backend(self):
        spec = importlib.util.spec_from_file_location("ionosphere_profile_generator", DATA/"ionosphere_generate_profile.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        regenerated = module.generate_profile()
        stored = reference_thermosphere()
        np.testing.assert_allclose(regenerated["temperature_K"], stored["temperature_K"], rtol=1e-13)
        for gas in stored["concentrations_m3"]:
            np.testing.assert_allclose(regenerated["concentrations_m3"][gas], stored["concentrations_m3"][gas], rtol=1e-13)


if __name__ == "__main__":
    unittest.main()
