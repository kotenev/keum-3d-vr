import csv
import json
import unittest

import numpy as np
from labs.concave.advanced import coupled, radiation
from .ozone import adaptive, feedback, grazing, holdout, instant, nested
from .review_packet import DEST


class AdaptiveTests(unittest.TestCase):
    def test_scattering_basis(self):
        c, z, w, t, air, state = instant.initial(8)
        waves = w[[0, 40, 250, -1]]
        exact = coupled.build_optics(c, z, waves, t, air, state)["phase_function"]
        mix = adaptive.mixture(c, z, waves, air)
        for n in (2, 8, 32, 48):
            mu, weights = radiation.angular_quadrature(n)
            for i, j in [(0, 3), (30, 2), (70, 1), (139, 0)]:
                def phase(cosine, layer=i, wave=j):
                    return exact(cosine, layer, wave)
                args = mu, weights, .57, "rayleigh", 0., None, phase
                actual = mix(*args)
                expected = radiation._redistribution(*args)
                for x, y in zip(actual, expected):
                    np.testing.assert_allclose(x, y, rtol=2e-14, atol=2e-14)
                np.testing.assert_allclose(weights@actual[0], 2., atol=1e-14, rtol=0)

    def test_quadrature(self):
        for n in (4, 8, 16, 32):
            for quad in (grazing.mapped, instant.composite):
                mu, w = quad(n)
                self.assertEqual(len(mu), n)
                self.assertTrue(np.all(np.diff(mu) > 0) and np.all(w > 0))
                self.assertAlmostEqual(w@abs(mu), 1.)
                self.assertAlmostEqual(sum(w), 2.)

    def test_nested_nextafter(self):
        w = np.array([120., np.nextafter(120., 121.), 121., 200.])
        for r in (2, 4, 8):
            out = nested.refine(w, r)
            self.assertTrue(np.all(np.diff(out) > 0))
            np.testing.assert_array_equal(out[:2], w[:2])
            self.assertTrue(np.isin(nested.refine(w, r//2), out).all())

    def test_feedback_fail_closed(self):
        seed = {"j": np.array([1.])}
        with self.assertRaises(ArithmeticError):
            feedback.fixed_point(seed, lambda x: {"j": 3-x["j"]}, [])
        for bad in [{}, {"j": np.array([np.nan])}, {"j": np.array([-1.])}]:
            with self.assertRaises(ValueError):
                feedback.fixed_point(seed, lambda x: bad, [])
        history = []
        result = feedback.fixed_point(seed, lambda x: {"j": np.array([2.])}, history)
        self.assertEqual(result["j"][0], 2.)
        self.assertEqual(history, [[.5, 0.]])

    def test_held_out_year(self):
        old = json.loads((holdout.FOLDER/"holdout.json").read_bytes())
        new = holdout.report()
        self.assertEqual(old["sources"], new["sources"])
        self.assertEqual(len(new["test"]), 12)
        self.assertTrue(all("_2025_" in n for n in new["test"]))
        for k, v in old["mean_relative_l1"].items():
            self.assertAlmostEqual(new["mean_relative_l1"][k], v, places=10)
        self.assertEqual(new["seasonal_wins_over_physics"], 11)

    def test_operator_materials_have_no_verdict(self):
        with (DEST/"quest-pro.csv").open(encoding="utf-8-sig") as file:
            rows = list(csv.DictReader(file))
        self.assertEqual(len(rows), 18)
        self.assertTrue(all(r["status"] == "not_recorded" for r in rows))
        with (DEST/"images.csv").open(encoding="utf-8-sig") as file:
            rows = list(csv.DictReader(file))
        self.assertEqual(len(rows), 93)
        self.assertFalse(any(r["reviewer"] for r in rows))
        self.assertFalse(json.loads((DEST.parent/"quest-pro-emulation.json").read_bytes())["physical_device"])

    def test_secondary_evidence(self):
        data = json.loads((DEST.parent/"secondary-passages.json").read_bytes())
        self.assertEqual(len(data["records"]), 8)
        self.assertTrue(all(r["text_match"] and not r["original_byte_match"] for r in data["records"]))
        self.assertFalse(data["independent_human_review"])
