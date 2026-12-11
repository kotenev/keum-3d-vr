"""Physical guards and budget tests for the opt-in coupled carbon chamber."""
import copy
import unittest
from unittest.mock import patch

import numpy as np

from . import atmosphere_carbon_chamber as chamber


class CarbonChamberTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = chamber.run_chamber({"duration_s": 1., "coupling_step_s": 1., "cells": 2})

    def test_sourced_air_vacuum_mapping_and_inverse(self):
        # NIST ASD example: 200.0648 vacuum nm corresponds to 200.0000 air nm.
        self.assertAlmostEqual(float(chamber.air_to_vacuum(200.)), 200.0648, delta=5e-6)
        air = np.array([240., 280., 300., 360.])
        vacuum = chamber.air_to_vacuum(air)
        np.testing.assert_allclose(vacuum / chamber.air_refractive_index(vacuum), air, rtol=2e-15)
        self.assertTrue(np.all(vacuum > air))
        for wave in (100., 1800., np.nan):
            with self.assertRaises(ValueError):
                chamber.air_refractive_index(wave)

    def test_HCHO_bin_edges_are_converted_and_no_extra_slab_shielding_occurs(self):
        waves = chamber.air_to_vacuum(np.array([239.9, 300.1, 360.1]))
        sigma, branches = chamber.hcho_tables_on_vacuum(waves)
        table = chamber.carbon.load_tables()
        row = next(r for r in table["cross_sections"]["rows"] if r["wavelength_center_nm_air"] == 300)
        self.assertEqual(sigma[1], row["sigma_1e21_cm2"] * 1e-25)
        self.assertEqual(sigma[0], 0.)
        self.assertEqual(sigma[2], 0.)
        self.assertLessEqual(sum(value[1] for value in branches.values()), 1.)
        with patch.object(chamber.carbon, "hcho_photolysis", side_effect=AssertionError("Old slab must not be used")):
            chamber.prepare_optics(chamber.validate_parameters({"cells": 1}), chamber.quadrature(2.)[0])

    def test_temperature_and_pressure_domain_refuses_AFGL_use(self):
        for override in ({"temperature_K": 250.}, {"pressure_Pa": 25000.},
                         {"temperature_K": True}, {"cells": 2.5}, {"unexpected": 1}):
            with self.subTest(override=override), self.assertRaises(ValueError):
                chamber.run_chamber(override)

    def test_initial_trace_columns_are_conserved_under_layer_refinement(self):
        mechanism = chamber.chemistry.compile_mechanism(chamber.carbon.build_mechanism())
        columns = []
        for cells in (2, 4, 8, 16):
            p = chamber.validate_parameters({"cells": cells})
            edges, _, state = chamber.initial_state(p, mechanism)
            columns.append(float(state["HCHO"] @ np.diff(edges)))
        np.testing.assert_allclose(columns, chamber.TRACE_MIXTURE["HCHO"] * chamber.COMMON["height_m"], rtol=2e-15)

    def test_full_channel_binding_and_no_kinetic_temperature_clipping(self):
        result = self.result
        self.assertEqual((result["species_count"], result["reaction_count"]), (31, 89))
        self.assertEqual(len(result["evaluated_photolysis_channels"]), 19)
        for detail in result["chemistry_diagnostics"]:
            self.assertEqual(detail["photolysis_missing_assumed_zero"], [])
            self.assertEqual(detail["temperature_clipping"], [])
        clipping = result["optical_data_diagnostics"]["neutral_cross_sections"]["temperature_clipping"]
        self.assertTrue(any(row["dataset"] == "NO2_1" for row in clipping))
        self.assertEqual(result["optical_data_diagnostics"]["carbon_temperature_clipping"], [])
        self.assertFalse(result["full_atmosphere_photochemistry_complete"])
        self.assertFalse(result["observational_validation"])

    def test_atomic_transport_radiative_and_photon_branch_budgets(self):
        result = self.result
        self.assertLess(max(abs(v) for v in result["relative_element_column_drift"].values()), 1e-11)
        self.assertTrue(all(v >= 0 for row in result["concentrations_m3"].values() for v in row))
        for step in result["transport_diagnostics"]:
            self.assertLess(max(abs(v["relative_residual"]) for v in step.values()), 1e-12)
        for sample in result["history"]:
            radiation = sample["radiation"]
            self.assertLess(radiation["radiation_closure_relative_residual"], 1e-12)
            self.assertLess(radiation["HCHO_branch_budget_overshoot"], 1e-14)
            for name in chamber.carbon.HCHO_CHANNELS:
                np.testing.assert_allclose(radiation["HCHO_branch_photons_m3_s"][name],
                    np.asarray(sample["concentrations_m3"]["HCHO"]) * radiation["photolysis_rates_s1"][name], rtol=2e-15)

    def test_more_HCHO_reduces_direct_light_and_changes_J(self):
        p = chamber.validate_parameters({"cells": 1})
        mechanism = chamber.chemistry.compile_mechanism(chamber.carbon.build_mechanism())
        edges, air, state = chamber.initial_state(p, mechanism)
        waves, weights = chamber.quadrature(2.)
        prepared = chamber.prepare_optics(p, waves)
        rates, low, _ = chamber.radiation_state(p, edges, air, state, mechanism, waves, weights, prepared)
        more = copy.deepcopy(state)
        more["HCHO"] *= 2
        rates_more, high, _ = chamber.radiation_state(p, edges, air, more, mechanism, waves, weights, prepared)
        self.assertLess(high["surface_direct_W_m2"], low["surface_direct_W_m2"])
        for name in chamber.carbon.HCHO_CHANNELS:
            self.assertLess(rates_more[name][0], rates[name][0])
        self.assertAlmostEqual(high["maximum_HCHO_vertical_optical_depth"], 2 * low["maximum_HCHO_vertical_optical_depth"])


if __name__ == "__main__":
    unittest.main()
