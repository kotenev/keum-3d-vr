"""Input bounds protect physical units and the local interactive worker."""
import unittest
import numpy as np

from .settings import Experiment, json_ready, spectral_weights


class SettingsTests(unittest.TestCase):
    def test_presets_and_line_resolved_nonuniform_grid(self):
        cloud = Experiment.from_dict({"case": "overcast", "vertical_refinement": 2})
        z, w = cloud.grids()
        self.assertIn(cloud.cloud_base_m, z)
        self.assertIn(cloud.cloud_base_m+cloud.cloud_thickness_m, z)
        for line in (557.734, 630.0304, 636.3776):
            self.assertIn(line, w)
        self.assertAlmostEqual(float(spectral_weights(w).sum()), w[-1]-w[0])

    def test_rejects_nonfinite_unknown_and_unsupported_equilibrium(self):
        for value in ({"duration_s": float("nan")}, {"solar_scale": True},
                      {"n_streams": 3}, {"unknown": 2},
                      {"geometry": "concave"}, {"duration_s": 3600, "coupling_step_s": .25}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Experiment.from_dict(value)
        with self.assertRaises(ValueError):
            json_ready(np.array([1., float("inf")]))

    def test_source_history_and_display_are_separate(self):
        a = Experiment.from_dict({"case": "sunset", "display_exposure": 10})
        self.assertEqual(a.elevation_at(0), 3)
        self.assertEqual(a.elevation_at(a.duration_s), 0)
        self.assertEqual(a.display_exposure, 10)


if __name__ == "__main__":
    unittest.main()
