"""Regression tests for the blocked profile and spectral calculations."""
import csv
from datetime import date
import unittest
import zipfile

import numpy as np

from .profiles import audit, features, fit, initialize, predict
from .profiles.collect import SOURCE, ROOT
from .transfer import angles, dense, thermal


class ProfileTests(unittest.TestCase):
    def test_exact_weighted_blend(self):
        rng = np.random.default_rng(42)
        for size in (1, 21, 1000):
            a, b, y, w = rng.uniform(size=(4, size))
            t = fit.mixture(a, b, y, w)
            chosen = w@abs(fit.blend(a, b, t)-y)
            for x in np.linspace(0, 1, 101):
                self.assertLessEqual(chosen, w@abs(fit.blend(a, b, x)-y)+1e-12)
            self.assertEqual(fit.mixture(a, a, y, w), 0.)
        with self.assertRaises(ValueError):
            fit.blend(a, b, 1.01)

    def test_no_ozone_predictor(self):
        name = "bu1105_2025_02_04_17.l100"
        with zipfile.ZipFile(SOURCE) as f:
            raw = f.read(name)
        text = raw.decode().splitlines()
        for row in features.parse(raw)[0]["rows"]:
            i = row["source_line"]-1
            fields = text[i].split()
            # Change all ozone products, pump temperature and uncertainty.
            fields[7:] = ["1.25"]*7
            text[i] = " ".join(fields)
        changed = "\n".join(text).encode()
        before, after = initialize.grid(raw), initialize.grid(changed)
        for a,b in zip(before, after):
            np.testing.assert_array_equal(a, b)
        data = audit.load(audit.DEFAULT/"column_2.5.json")["fields"]
        fit0 = audit.load(audit.FOLDER/"holdout.json")["fits"]["seasonal"]
        first, second = [features.sounding(name, v, data, fit0) for v in (raw, changed)]
        self.assertFalse(np.array_equal(first.measured, second.measured))
        np.testing.assert_array_equal(first.x, second.x)

    def test_hygrometer_variant(self):
        with zipfile.ZipFile(SOURCE) as f:
            raw = f.read("bu1197_2026_09_03_16.l100")
        profile, kind = features.parse(raw)
        self.assertEqual(kind, "hygrometer")
        self.assertTrue(all(v["O3_reported_uncertainty_percent"] is None for v in profile["rows"]))
        self.assertGreater(len(profile["rows"]), 50)

    def test_ozone_free_example(self):
        day = date(2025, 2, 4)
        centers, widths, features_ = predict.inputs(day, ROOT/"example-weather.csv")
        self.assertEqual(len(centers), 272)
        self.assertTrue(np.all(widths > 0) and np.all(np.isfinite(features_)))
        self.assertEqual(predict.inputs(day)[2].shape[1], 3)
        table = next(a for k, a in audit.tables() if k.startswith("bu1105_"))
        with (ROOT/"example-forecast.csv").open() as f:
            values = np.array([float(r["ozone_column_m2"]) for r in csv.DictReader(f)])
        np.testing.assert_array_equal(np.rint(values/1e10), table[:,3])

    def test_locked_splits(self):
        design = audit.load(audit.MODELS/"design.json")
        self.assertEqual((design["n_train"], design["n_validation"]), (396, 101))
        report = audit.load(ROOT/"report.json")["profiles"]
        self.assertEqual(len(report["scores"]), 126)
        for group, n, wins in [("previous_12",12,12),("2025",55,53),("2026",71,66)]:
            summary = report["summaries"][group]
            self.assertEqual(summary["n"], n)
            self.assertEqual(summary["wins"]["weather"], wins)
        self.assertNotIn(report["excluded"], report["scores"])

    def test_subcell_conservation(self):
        z = np.array([0., 10., 20.])
        prior = dict(edges=[3., 12., 15.], columns_m2=[27., 12.])
        state = dict(O3=np.array([1., 2.]), O2=np.array([100., 110.]))
        moved = thermal.project(z, state, prior)
        np.testing.assert_allclose(3*moved["O3"]+2*moved["O2"], 3*state["O3"]+2*state["O2"])
        after = np.array([2., 4.])
        edges, start, end = audit.resolve_subcells(z, prior, state["O3"], moved["O3"], after)
        np.testing.assert_allclose(start, [1., 3., 3., 4., 2.])
        self.assertAlmostEqual(float(np.diff(edges)@end), float(np.diff(z)@after))
        self.assertTrue(np.all(end >= 0))

    def test_angular_moments(self):
        for n in angles.LEVELS:
            mu, weights = angles.quadrature(n)
            self.assertAlmostEqual(weights.sum(), 2.)
            self.assertAlmostEqual(weights@abs(mu), 1.)
            self.assertAlmostEqual(weights@mu, 0.)

    @unittest.skipUnless(dense.LIB.is_file(), "Build the optional two-stream library first")
    def test_two_stream_equivalence(self):
        self.assertLess(max(v["worst_wave"] for v in dense.check()), 1e-9)

    def test_convergence_claim_boundaries(self):
        t = audit.transfer()
        self.assertTrue(t["dense"]["loss"]["passed"])
        self.assertFalse(t["dense"]["column"]["passed"])
        self.assertFalse(t["angle"]["loss"]["passed"])


if __name__ == "__main__":
    unittest.main()
