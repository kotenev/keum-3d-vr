"""CIE tabulated data, absolute radiometry and display-only exposure."""
import unittest

import numpy as np
from numpy.testing import assert_allclose

from .colour import (colour_matching_functions, colour_matching_table,
                     line_to_xyz, spectrum_to_xyz, xyz_to_srgb)


class ColourTests(unittest.TestCase):
    def test_official_table_shape_and_zero_outside(self):
        table = colour_matching_table()  # Loader verifies the published SHA-256.
        self.assertEqual(table.shape, (471, 4))
        assert_allclose(table[[0, -1], 0], [360, 830])
        assert_allclose(colour_matching_functions([200, 900]), 0)

    def test_555_nm_line_luminance(self):
        self.assertAlmostEqual(line_to_xyz(555, 1)[1], 683, places=10)
        assert_allclose(line_to_xyz(555, [1, 2])[1], 2*line_to_xyz(555, 1))

    def test_equal_energy_white_chromaticity(self):
        xyz = spectrum_to_xyz([360, 830], [1, 1])
        assert_allclose(xyz/xyz.sum(), [1/3]*3, atol=7e-5)

    def test_srgb_d65_white_and_exposure(self):
        white = np.array([.3127/.3290, 1, (1-.3127-.3290)/.3290])
        a = xyz_to_srgb(white)
        b = xyz_to_srgb(white, exposure=.1, tone_map=True)
        assert_allclose(a["srgb"], [1, 1, 1], atol=1e-9)
        assert_allclose(a["linear_rgb"], b["linear_rgb"])
        self.assertTrue(np.all(b["srgb"] < a["srgb"]))

    def test_power_and_batch_linearity(self):
        w = np.arange(360, 831, 10)
        spec = np.exp(-((w-550)/40)**2)
        assert_allclose(spectrum_to_xyz(w, np.stack([spec, 2*spec]))[1], 2*spectrum_to_xyz(w, spec))

    def test_coverage_and_invalid_inputs(self):
        with self.assertRaises(ValueError):
            spectrum_to_xyz([400, 700], [1, 1])
        self.assertGreater(spectrum_to_xyz([400, 700], [1, 1], strict_visible_coverage=False)[1], 0)
        for w, spec in (([360, np.nan, 830], [1, 1, 1]), ([360, 830], [-1, 1]), ([830, 360], [1, 1])):
            with self.assertRaises(ValueError):
                spectrum_to_xyz(w, spec)


if __name__ == "__main__":
    unittest.main()
