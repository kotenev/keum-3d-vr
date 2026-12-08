"""Small real radiation/photolysis/chemistry experiments with an upper screen.

Only the grid and repository-binding fixture are controlled. Solar photodata,
AFGL/MSIS profiles, radiation, photolysis, the stiff chemistry and diagnostics
are executed normally. These tests establish coupling behaviour, not the
accuracy of the deliberately coarse four-layer/sparse-wavelength experiment.
"""
import json
import unittest
from unittest.mock import patch

import numpy as np

from . import coupled
from .settings import Experiment


class RealUpperBoundaryCouplingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        edges = np.array([0., 30000., 80000., 95000., 100000.])
        waves = np.array([120.5, 121.35, 121.6, 122., 130., 135., 139., 145.,
                          150., 160., 170., 175.4, 177.7, 180.2, 200., 250.,
                          297.229, 350., 400., 450., 500., 550., 557.734, 600.,
                          630.0304, 636.3776, 639.1733, 650., 700., 780., 830.])
        common = {"case": "clear", "solar_elevation_deg": 35., "end_solar_elevation_deg": 25.,
                  "coupling_step_s": .25, "n_streams": 2, "eddy_diffusivity_m2_s": 0.,
                  "aerosol_optical_depth_550": 0., "surface_albedo": 0., "chemistry_rtol": 1e-6}
        cls.results = {}
        # A controlled hash avoids unrelated edits in concurrently developed
        # sources becoming test inputs. This is not a released evidence binding.
        binding = {"sha256": "a"*64, "files_sha256": {"controlled-test-fixture": "b"*64}}
        with patch.object(Experiment, "grids", return_value=(edges, waves)), \
             patch.object(coupled, "source_binding", return_value=binding):
            for mode in ("none", "reference_o2"):
                for duration in (0., .25):
                    cls.results[mode, duration] = coupled.run_experiment(
                        {**common, "upper_boundary_screen": mode, "duration_s": duration})
            cls.no_solar = coupled.run_experiment(
                {**common, "upper_boundary_screen": "reference_o2", "duration_s": 0., "solar_scale": 0.})

    def test_real_o2_photolysis_responds_to_the_external_absorption(self):
        original = self.results["none", 0.]
        screened = self.results["reference_o2", 0.]
        original_j = np.asarray(original["photolysis_rates_s1"]["J_O2_O_O1D"])
        screened_j = np.asarray(screened["photolysis_rates_s1"]["J_O2_O_O1D"])
        self.assertGreater(original_j[-1], 0)
        self.assertLess(screened_j[-1], .9*original_j[-1])
        for channel, values in original["photolysis_rates_s1"].items():
            # At duration zero there is no emission. The positive linear
            # transport/photolysis operator cannot amplify a dimmer source.
            reference = np.asarray(values)
            actual = np.asarray(screened["photolysis_rates_s1"][channel])
            self.assertTrue(np.all(actual <= reference*(1+1e-10)+1e-30), channel)

    def test_real_chemistry_changes_oxygen_excitation_without_losing_atoms(self):
        original = self.results["none", .25]
        screened = self.results["reference_o2", .25]
        original_o1d = np.asarray(original["concentrations_m3"]["O1D"])
        screened_o1d = np.asarray(screened["concentrations_m3"]["O1D"])
        self.assertGreater(original_o1d[-1], 0)
        self.assertGreater(screened_o1d[-1], 0)
        self.assertLess(screened_o1d[-1], .9*original_o1d[-1])
        for result in (original, screened):
            self.assertTrue(result["diagnostics"]["chemistry_steps"])
            self.assertEqual(result["history"][-1]["time_s"], .25)
            for element, drift in result["diagnostics"]["relative_element_column_drift"].items():
                self.assertLess(abs(drift), 1e-9, element)
            self.assertTrue(all(np.all(np.asarray(value) >= 0)
                                for value in result["concentrations_m3"].values()))

    def test_dark_input_does_not_create_photons_or_photolysis(self):
        result = self.no_solar
        self.assertTrue(result["upper_boundary"]["enabled"])
        np.testing.assert_array_equal(result["radiation"]["actinic_photon_flux_m2_s_nm"], 0)
        for channel in result["photolysis_rates_s1"].values():
            np.testing.assert_array_equal(channel, 0)
        for line in result["emission_lines"]:
            np.testing.assert_array_equal(line["photons_m3_s"], 0)

    def test_boundary_diagnostics_track_changed_solar_angle_and_actual_model(self):
        initial = self.results["reference_o2", 0.]
        evolved = self.results["reference_o2", .25]
        first = initial["upper_boundary"]["final_boundary"]
        last = evolved["upper_boundary"]["final_boundary"]
        self.assertEqual(first["solar_zenith_deg"], 55.)
        self.assertEqual(last["solar_zenith_deg"], 65.)
        self.assertFalse(np.array_equal(first["transmittance"], last["transmittance"]))
        np.testing.assert_allclose(last["transmittance"],
                                   evolved["radiation"]["external_direct_screen"]["top_boundary_transmittance"], rtol=2e-13)
        self.assertEqual(evolved["parameters"]["upper_boundary_screen"], "reference_o2")
        self.assertTrue(evolved["diagnostics"]["source_unchanged_during_run"])
        self.assertIn("Not matched", evolved["upper_boundary"]["diagnostics"]["lower_profile_consistency"])
        self.assertFalse(evolved["diagnostics"]["observational_validation"])
        self.assertFalse(evolved["diagnostics"]["resolution_convergence_tested"])
        self.assertEqual(evolved["upper_boundary"]["diagnostics"]["represented_absorbers"], ["O2"])
        json.dumps(evolved, allow_nan=False)

    def test_absence_of_screen_is_explicit_and_preserves_input_boundary(self):
        result = self.results["none", 0.]
        self.assertFalse(result["upper_boundary"]["enabled"])
        self.assertIsNone(result["upper_boundary"]["diagnostics"])
        self.assertFalse(result["radiation"]["external_direct_screen"]["enabled"])
        np.testing.assert_array_equal(result["radiation"]["external_direct_screen"]["top_boundary_transmittance"], 1)


if __name__ == "__main__":
    unittest.main()
