"""Reproduce the Moon fit and keep the laser comparison independent of orbital phase."""
import math
import unittest

from labs.concave import lunar_check as check


class LunarCheckTests(unittest.TestCase):
    def test_jpl_normal_point(self):
        # Published example from the UCSD field specification.
        sample = "512008 330123950000000026170710379889370610207   317312B 72439 -5134 5320A 250A"
        self.assertAlmostEqual(check.round_trip(sample), 2.6170710379889, places=13)
        with self.assertRaises(ValueError):
            check.round_trip(sample[1:])

    def test_reference_data(self):
        self.assertEqual(check.OUTPUT.read_text(), check.module())
        summary = check.calculate()
        laser = summary["apollo"]
        self.assertEqual(laser["count"], 4296)
        self.assertEqual(laser["excluded"], laser["count"])
        self.assertAlmostEqual(laser["seconds"][0], 2.3276462805779)
        self.assertAlmostEqual(laser["seconds"][1], 2.6804146552498)
        self.assertAlmostEqual(laser["directLimit"], .07204377455)
        # Even a direct return across the entire cavity would be too short.
        self.assertLess(laser["directLimit"], 4 * check.EARTH / check.C)
        self.assertGreater(min(laser["rangeKm"]), 2 * check.EARTH)

    def test_angular_fit_on_shifted_grid(self):
        data = check.calculate()
        self.assertEqual(data["nasa"]["hours"], 8784)
        self.assertAlmostEqual(data["nasa"]["meanDeg"], .517605704)
        self.assertAlmostEqual(data["radiusKm"] * 2, 68.59, places=2)
        angles = []
        for i in range(720):
            phase = math.tau * (i + .5) / 720
            a = data["orbitKm"]
            distance = math.hypot(a * math.cos(phase),
                                  a * math.sin(phase) * math.sin(.34) - 6370.998,
                                  a * math.sin(phase) * math.cos(.34))
            angles.append(2 * math.degrees(math.asin(data["radiusKm"] / distance)))
        self.assertAlmostEqual(sum(angles) / len(angles), data["nasa"]["meanDeg"], places=10)
        self.assertLess(min(angles), min(data["nasa"]["angleDeg"]))
        self.assertGreater(max(angles), max(data["nasa"]["angleDeg"]))
