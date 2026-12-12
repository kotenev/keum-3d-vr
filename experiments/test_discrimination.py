"""Regression and invariance checks for the matched illumination experiments."""
import unittest
from datetime import datetime, timedelta, timezone
import numpy as np
from experiments.concavity.trajectory import bent
from experiments.persistent import read
from experiments.discrimination import ROOT, collect, factors, joint, ozone, solar, flip, window


class SolarTests(unittest.TestCase):
    def test_exact_remainder_and_horizon(self):
        for q in (0., .0217784, .061, .12):
            x = np.linspace(q, 1, 2001)
            y = bent(x, 1., q)
            residual = joint.projection_residual(q, x)
            self.assertTrue((residual >= 0).all())
            np.testing.assert_allclose(x-q*(1-x*x)-y, residual, atol=1e-15, rtol=0.)
            self.assertAlmostEqual(y[0], 0., delta=5.e-16)
            self.assertLess(bent(q-1e-6, 1., q), 0.)
            self.assertGreater(bent(q+1e-6, 1., q), 0.)

    def test_consecutive_direct_measurements(self):
        t = datetime(2022, 1, 7, tzinfo=timezone.utc)
        def minute(i, qc=0, flux=100):
            return dict(time=dict(start_utc=(t+timedelta(minutes=i)).isoformat(),
                                  end_utc=(t+timedelta(minutes=i+1)).isoformat()),
                        values=dict(direct_n=flux), qc=dict(direct_n=qc), source_line=i)
        series = [minute(0), minute(2), minute(3, 1), minute(4), minute(5, flux=99),
                  minute(6), minute(7), minute(8, flux=None), minute(9)]
        pairs = list(solar.adjacent(series, 40., -105., 100))
        self.assertEqual([p["line"] for p in pairs], [6])

    def test_locked_test(self):
        plan = collect.frozen()
        self.assertEqual(len(plan["sources"]), 168)
        self.assertEqual({s["date"][:4] for s in plan["sources"].values()}, {"2022"})
        scores = read("scores.json", collect.FOLDER)
        self.assertEqual(scores["blocks"], 9532)
        self.assertEqual(scores["primary"]["dates"], 24)
        self.assertEqual(scores["primary"]["inverse_wins"], 7)
        self.assertAlmostEqual(scores["mae"]["inverse"]-scores["mae"]["quadratic"],
                               scores["primary"]["mean_W_m2"])

    def test_shared_projection(self):
        fit = read("common.json", ROOT)
        self.assertAlmostEqual(fit["q"], .04337815, places=6)
        self.assertEqual(fit["conflicts_at_one_degree"], 32)
        self.assertEqual(set(fit["years"]), {"2022", "2023", "2025"})
        for row in fit["years"].values():
            self.assertAlmostEqual(row["mae"]["inverse"]-row["mae"]["quadratic"],
                                   row["vs_quadratic"]["mean_W_m2"])

    def test_horizon_counts(self):
        records = read("twilight.json", ROOT).values()
        self.assertEqual(sum(r["eligible"] for r in records), 306)
        for key, n in zip(("refit", "fixed", "outside"), (55, 0, 0)):
            totals = [sum(r[f"{key}_{a}"]["site_days"] for r in records) for a in (0.,.5,1.,1.5,2.)]
            self.assertEqual(totals, sorted(totals, reverse=True))
            self.assertEqual(totals[2], n)
        self.assertEqual(read("joint.json", ROOT)["constraints"]["1.0"]["horizon_conflicts"], 2)


class OzoneTests(unittest.TestCase):
    def test_interaction_symmetry(self):
        a,b,c,d = 10., 14., 3., 4.
        result = ozone.split(a,b,c,d)
        self.assertLess(result["light"], 0.)
        self.assertGreater(result["total"], 0.)
        self.assertEqual(result["state"]+result["light"], a-d)
        self.assertEqual(result["interaction"], -3.)
        self.assertEqual(ozone.split(d,c,b,a)["light"], -result["light"])

    def test_shapley_pair_and_null_players(self):
        values = np.array([3*(i & 1)+8*((i & 3) == 3) for i in range(32)])
        np.testing.assert_allclose(factors.allocation(values), [7,4,0,0,0])
        with self.assertRaises(ValueError):
            factors.allocation(values[:-1])

    def test_annual_records(self):
        result = read("ozone.json", ROOT)
        self.assertEqual(result["end"]["changes"][:3], [91,92,93])
        self.assertEqual(result["sign_disagreements"], 3)
        self.assertEqual(result["extended"]["end"]["days"], 456)
        self.assertEqual(len(result["extended"]["end"]["changes"]), 16)
        self.assertEqual(result["extended"]["repeat"]["sign_differences"], 45)
        for key in ("annual", "annual_half", "annual_quarter"):
            case = result["switches"][key]["daily"]
            self.assertLess(case["total"][0], 0.)
            self.assertGreater(case["light"][0], 0.)
        self.assertAlmostEqual(result["daily_mean"]["mean"], .382431418)
        for name, day, sign in (("base",129,1), ("late",257,-1)):
            effects = result["factorial"][str(day)]
            s = result["switches"][name]["daily"]
            self.assertAlmostEqual(sum(x["hourly"][-1] for x in effects.values()), s["total"][0])
            self.assertGreater(sign*s["light"][0], 0.)
            self.assertGreater(s["total"][0], 0.)

    def test_matched_solar_forcing(self):
        from experiments.diurnal.radiation import sun
        from experiments.discrimination.switch import initial
        for kind in flip.KINDS:
            p = initial("inverse", kind, "annual_matched")
            for offset in range(450, 86400, 900):
                original = sun(p.grid, 91*86400+offset, kind, 0.)
                matched = sun(p.grid, p.time+offset, kind, p.day)
                np.testing.assert_allclose(matched, original, atol=1e-10, rtol=0.)

    def test_continuous_and_restarted_paths(self):
        series = window.report()
        cases = flip.report()
        for dt in flip.STEPS:
            for j, d in enumerate(flip.DAYS):
                r = cases[f"{d}-{dt}"]
                self.assertAlmostEqual(sum(r["layer_change"]), r["change"])
                self.assertAlmostEqual(r["inherited_change"]+r["end"]["light"], r["change"])
                if dt == 900 or j == 0:
                    self.assertAlmostEqual(r["end"]["total"], series[str(dt)]["end"][j])
                    self.assertAlmostEqual(r["mean"]["total"], series[str(dt)]["mean"][j])
