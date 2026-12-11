"""Independent kinetics, spectral budgets and domain guards for carbon boxes."""
from copy import deepcopy
import math
import unittest

import numpy as np
from scipy.integrate import quad

from labs.concave.advanced import chemistry
from . import atmosphere_carbon_followup as carbon


class CarbonFollowupTests(unittest.TestCase):
    def test_complex_numpy_input_never_discards_imaginary_part(self):
        for value in (1 + 2j, np.complex64(1 + 2j), np.complex128(1 + 2j), np.complex128(1 + 0j)):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "finite real"):
                carbon.real(value, "scientific input")
        self.assertEqual(carbon.real(np.float64(1.25), "scientific input"), 1.25)

    def test_new_reactions_conserve_each_element_and_species_inventory(self):
        compiled = chemistry.compile_mechanism(carbon.build_mechanism())
        self.assertEqual(len(compiled.species), 31)
        self.assertEqual(len(compiled.reactions), 89)
        np.testing.assert_array_equal(compiled.element_matrix @ compiled.stoichiometry, 0.)
        self.assertEqual(len({r["id"] for r in compiled.reactions}), len(compiled.reactions))

    def test_self_reaction_uses_two_radicals_per_event(self):
        raw = carbon.build_mechanism()
        raw["reactions"] = [r for r in raw["reactions"] if r["id"].startswith("C_CH3O2_SELF_")]
        initial = 1e15
        duration = 100.
        k = 1.03e-19 * math.exp(365 / 298.)
        result = chemistry.integrate_chemistry({"CH3O2": [initial]}, [298.], {}, duration,
                                              mechanism=raw, rtol=1e-9)
        expected = initial / (1 + 2 * k * initial * duration)
        self.assertLess(abs(result["concentrations_m3"]["CH3O2"][0] / expected - 1), 2e-7)
        final = result["concentrations_m3"]
        carbon_sum = sum(final[name][0] for name in ("CH3O2", "CH3O", "CH3OH", "HCHO"))
        self.assertLess(abs(carbon_sum / initial - 1), 1e-12)

    def test_co_oxidation_retains_published_pressure_increment(self):
        raw = carbon.build_mechanism()
        raw["reactions"] = [r for r in raw["reactions"] if r["id"].startswith("C_OH_CO_")]
        initial, air, duration = 1e16, 1e5 / (carbon.K_B * 298), 100.
        result = chemistry.integrate_chemistry({"CO": [initial], "OH": [initial], "N2": [.79 * air], "O2": [.21 * air]},
                                              [298.], {}, duration, mechanism=raw, rtol=1e-9,
                                              air_number_density_m3=[air])
        # Independently convert the published cm^-3 and cm^3 expression.
        k = 1.44e-13 * (1 + (air / 1e6) / 4.2e19) * 1e-6
        expected = initial / (1 + k * initial * duration)
        self.assertLess(abs(result["concentrations_m3"]["CO"][0] / expected - 1), 2e-7)
        self.assertAlmostEqual(result["concentrations_m3"]["CO2"][0] / (initial - expected), 1., places=5)

    def test_hcho_two_branch_photolysis_matches_exponential_solution(self):
        raw = carbon.build_mechanism()
        raw["reactions"] = [r for r in raw["reactions"] if r["id"] in carbon.HCHO_CHANNELS]
        initial, duration = 1e16, 200.
        j1, j2 = 2e-4, 3e-4
        result = chemistry.integrate_chemistry({"HCHO": [initial]}, [298.],
            {carbon.HCHO_CHANNELS[0]: [j1], carbon.HCHO_CHANNELS[1]: [j2]}, duration,
            mechanism=raw, rtol=1e-9)
        expected = initial * math.exp(-(j1 + j2) * duration)
        final = result["concentrations_m3"]
        self.assertLess(abs(final["HCHO"][0] / expected - 1), 2e-7)
        self.assertAlmostEqual(final["HCO"][0] / final["CO"][0], j1 / j2, places=10)
        self.assertAlmostEqual(final["H"][0] / final["HCO"][0], 1., places=12)
        self.assertAlmostEqual(final["H2"][0] / final["CO"][0], 1., places=12)

    def test_table_and_quantum_yield_units_match_independently_read_values(self):
        table = carbon.load_tables()
        cross = {row["wavelength_center_nm_air"]: row["sigma_1e21_cm2"]
                 for row in table["cross_sections"]["rows"]}
        self.assertEqual(len(cross), 150)
        self.assertEqual(cross[240], .782)
        self.assertEqual(cross[304], 72.185)
        self.assertEqual(cross[360], .087)
        yields = {row["wavelength_nm_air"]: row for row in table["quantum_yields"]["rows"]}
        self.assertEqual(yields[303.75]["radical_yield"], .780)
        self.assertEqual(yields[340.]["radical_yield"], 0.)
        self.assertEqual(yields[360.]["molecular_yield"], .030)

    def test_piecewise_integration_matches_independent_adaptive_quadrature(self):
        table = carbon.load_tables()
        cross = {row["wavelength_center_nm_air"]: row["sigma_1e21_cm2"] * 1e-25
                 for row in table["cross_sections"]["rows"]}
        ys = table["quantum_yields"]["rows"]
        yw = [r["wavelength_nm_air"] for r in ys]
        actual = carbon.hcho_photolysis([240., 360.], [1e17, 3e17])["photolysis_s1"]
        split = sorted(set([240., 360., *np.arange(240.5, 360., 1.), *yw]))
        for channel, field in zip(carbon.HCHO_CHANNELS, ("radical_yield", "molecular_yield")):
            q = [r[field] for r in ys]
            def integrand(w):
                sigma = cross[int(math.floor(w + .5))]
                flux = 1e17 + (w - 240.) / 120. * 2e17
                return sigma * flux * np.interp(w, yw, q)
            expected = math.fsum(quad(integrand, a, b, epsabs=1e-20, epsrel=1e-12)[0]
                                 for a, b in zip(split, split[1:]))
            self.assertLess(abs(actual[channel] / expected - 1), 2e-14)

    def test_absorption_and_both_photolysis_budgets_close(self):
        for column in (0., 1e5, 1e23, 1e26):
            with self.subTest(column=column):
                value = carbon.hcho_photolysis([240, 360], [1e17, 1e17], column_m2=column)
                self.assertLess(value["photon_balance_relative_residual"], 1e-14)
                self.assertLess(max(value["branch_budget_relative_residual"].values()), 1e-14)
                self.assertLessEqual(sum(value["branch_absorbed_photons_m2_s"].values()),
                                     value["absorbed_band_photons_m2_s"] * (1 + 1e-14))

    def test_self_shielding_reduces_mean_j_and_dark_flux_is_zero(self):
        thin = carbon.hcho_photolysis([240, 360], [1e17, 1e17])
        thick = carbon.hcho_photolysis([240, 360], [1e17, 1e17], column_m2=1e26)
        dark = carbon.hcho_photolysis([240, 360], [0., 0.], column_m2=1e26)
        for name in carbon.HCHO_CHANNELS:
            self.assertLess(thick["photolysis_s1"][name], thin["photolysis_s1"][name])
            self.assertEqual(dark["photolysis_s1"][name], 0.)

    def test_no_pressure_temperature_or_spectral_extrapolation(self):
        for kwargs in ({"temperature_K": 297.}, {"pressure_Pa": 101325.}, {"column_m2": True}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                carbon.hcho_photolysis([240, 360], [1e17, 1e17], **kwargs)
        for waves, flux in (([240, 350], [1., 1.]), ([241, 360], [1., 1.]),
                            ([240, 240, 360], [1., 1., 1.]), ([240, 360], [True, 1.]),
                            ([240, 360], [float("nan"), 1.]), ([240, 360], [-1., 1.])):
            with self.subTest(waves=waves, flux=flux), self.assertRaises(ValueError):
                carbon.hcho_photolysis(waves, flux)

    def test_box_preserves_input_and_carbon_and_exposes_scope(self):
        initial = {"HCHO": 1e18, "CO": 1e17, "OH": 1e12}
        saved = deepcopy(initial)
        result = carbon.run_box(initial, [240, 360], [1e17, 1e17], duration_s=2., coupling_step_s=1.)
        self.assertEqual(initial, saved)
        self.assertLess(abs(result["relative_element_drift"]["C"]), 1e-10)
        self.assertEqual(len(result["history"]), 3)
        self.assertTrue(result["suppressed_other_photolysis_channels"])
        self.assertFalse(result["observational_validation"])
        self.assertFalse(result["full_atmosphere_coupling"])
        self.assertTrue(all(not row["temperature_clipping"] for row in result["chemistry_diagnostics"]))

    def test_roundoff_replay_allows_ulp_but_rejects_physical_or_metadata_changes(self):
        expected = carbon.hcho_photolysis([240, 360], [1e17, 1e17], column_m2=1e23)
        changed = deepcopy(expected)
        name = carbon.HCHO_CHANNELS[0]
        changed["photolysis_s1"][name] = math.nextafter(changed["photolysis_s1"][name], math.inf)
        changed["photon_balance_relative_residual"] += np.finfo(float).eps
        carbon.check_radiation_replay(changed, expected)
        changed["photolysis_s1"][name] *= 1.00001
        with self.assertRaisesRegex(ValueError, "replay budget"):
            carbon.check_radiation_replay(changed, expected)
        changed = deepcopy(expected)
        changed["table_sha256"] = "wrong"
        with self.assertRaisesRegex(ValueError, "metadata"):
            carbon.check_radiation_replay(changed, expected)


if __name__ == "__main__":
    unittest.main()
