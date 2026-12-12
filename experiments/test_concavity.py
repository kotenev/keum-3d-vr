"""Regression tests for the solar comparison and the coupled numerical experiments."""
import csv
import json
import math
from pathlib import Path
import tempfile
import unittest
import zipfile

import numpy as np
from scipy.constants import sigma
from experiments.concavity import geometry, report, holdout, trajectory, energy, broadband, visual, review, refraction, impact
from experiments.concavity.acquire import ROOT, sha, design


def load(path):
    return json.loads((ROOT/path).read_bytes())


class SolarTests(unittest.TestCase):
    def test_plan_and_sources(self):
        for folder, expected in ((ROOT, design()), (holdout.FOLDER, holdout.corpus())):
            self.assertEqual(json.loads((folder/"design.json").read_bytes()), expected)
            with zipfile.ZipFile(folder/"surfrad.zip") as arc:
                digests = {k: sha(arc.read(k)) for k in arc.namelist()}
                self.assertEqual(sorted(arc.namelist()), sorted(expected["sources"]))
                self.assertEqual(digests, json.loads((folder/"sources.json").read_bytes()))

    def test_sharp_orbit_bound(self):
        u = np.array([[0., 0., 1.]])
        for q in (0., .33, .85, .99999):
            p = np.array([q*math.sqrt(1-q*q), 0, q*q])
            self.assertAlmostEqual(geometry.bound(q), trajectory.straight(u, p)[0], places=11)
        with self.assertRaises(ValueError):
            geometry.bound(1.1)

    def test_unclipped_and_signed(self):
        obs, lo, hi = geometry.measurement(700, 20, 500, design())
        self.assertGreater(obs, 1)
        self.assertLess(lo, obs)
        self.assertGreater(hi, obs)
        self.assertLess(geometry.measurement(10, 100, 500, design())[2], 0.)

    def test_box_classification(self):
        u = np.array([[0.,0.,1.],[0.,0.,-1.]])
        self.assertEqual(geometry.test_ball(u, .3, .4)[0], "excluded")
        self.assertEqual(geometry.test_ball(u, .3, .4, depth=0)[0], "unresolved")
        np.testing.assert_array_equal(geometry.test_ball(u, .9, 1.1)[1], np.zeros(3))

    def test_witnesses(self):
        with (ROOT/"blocks.csv").open() as f:
            data = {(r["utc"], r["site"]): r for r in csv.DictReader(f)}
        seen = set()
        with (ROOT/"groups.csv").open() as f:
            for g in csv.DictReader(f):
                seen.add(g["utc"])
                p = np.array(json.loads(g["stress_xyz"]))
                self.assertLess(np.linalg.norm(p), 1)
                for site in g["sites"].split():
                    row = data[g["utc"],site]
                    phi, lam = np.radians([float(row["lat"]),float(row["lon"])])
                    u = np.array([np.cos(phi)*np.cos(lam),np.cos(phi)*np.sin(lam),np.sin(phi)])
                    s = np.dot(u, u-p)/np.linalg.norm(u-p)
                    self.assertLessEqual(float(row["lower"]), s)
                    self.assertLessEqual(s, float(row["upper"]))
        self.assertEqual(len(seen), 311)

    def test_central_medium(self):
        for theta, k, q in ((.8, .25, .1), (1.3, 1., .02178), (1., .6, .2)):
            error, predicted = impact.trace(theta, k, q)
            self.assertLess(error, 1.e-9)
            self.assertAlmostEqual(predicted, trajectory.bent(math.cos(theta), k, q), places=9)
        result = load("impact.json")
        self.assertEqual(result["training"]["below_orbit"], load("geometry.json")["all"]["below_orbit"])
        self.assertEqual(result["holdout"]["blocks"], load("holdout/scores.json")["blocks"])
        self.assertEqual(result["holdout"]["impossible"]["1.0"], result["holdout"]["below_orbit"])

    def test_inversion_equivalence(self):
        x = np.linspace(.05, 1., 90)
        for q in (.01, .33, .9):
            exterior = (x-q)/np.sqrt(1+q*q-2*q*x)
            np.testing.assert_allclose(trajectory.bent(x, 1., q), exterior, atol=1e-13)

    def test_frozen_fit_and_independent_audit(self):
        fit = holdout.verified_fit()
        for key in ("kq", "affine", "offset", "quadratic"):
            np.testing.assert_allclose(fit[key], holdout.train()[key], atol=1e-7)
        numbers = load("geometry.json")["all"]
        proof = (ROOT/"lean.txt").read_text()
        self.assertIn(f"blocks={numbers['blocks']} below={numbers['below_orbit']}", proof)
        self.assertIn(sha(Path("experiments/lean/Orbit.lean").read_bytes()), proof)
        self.assertNotIn("sorryAx", proof)

    def test_masked_metrics(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            review.run(path)
            self.assertEqual((path/"key.json").read_bytes(), (ROOT/"review/key.json").read_bytes())
            with (path/"masked.csv").open() as f:
                rows = list(csv.DictReader(f))
            scores = load("holdout/scores.json")
            self.assertEqual(len(rows), scores["blocks"])
            for label, name in load("review/key.json")["labels"].items():
                error = np.mean([abs(float(r["GHI"])-float(r["DHI"])-float(r["DNI"])*float(r[label]))
                                 for r in rows])
                self.assertAlmostEqual(error, scores["all"][name]["mae_W_m2"])

    def test_viewer_data(self):
        self.assertIn(visual.data(), Path("mkdocs/assets/concavity-2026-12-12.html").read_text())


class PhysicsTests(unittest.TestCase):
    def test_exact_moments(self):
        for rule in report.RULES.values():
            for n in rule.LEVELS:
                mu, w = rule.nodes(n)
                self.assertTrue((np.diff(mu) > 0).all() and (w > 0).all())
                np.testing.assert_allclose(mu, -mu[::-1])
                self.assertAlmostEqual(sum(w), 2.)
                self.assertAlmostEqual(abs(mu)@w, 1.)

    def test_air_index(self):
        self.assertIsNone(refraction.index(80, -1, 50))
        self.assertIsNone(refraction.index(80, 20, 999))
        self.assertAlmostEqual(refraction.index(101.325, 20., 50.), 1.0002714, places=6)
        with (ROOT/"index.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), load("index.json")["accepted"])
        self.assertTrue(all(float(r["air_ppm"]) < 0 < float(r["min_family_ppm"]) for r in rows))

    def test_longwave_endpoints(self):
        temp = np.full(5, 270.)
        power = sigma*270**4
        np.testing.assert_allclose(energy.longwave(temp, 270., np.zeros(5)), -power)
        flux = energy.longwave(temp, 270., np.full(5, 100.))
        self.assertAlmostEqual(flux[0], 0.)
        self.assertAlmostEqual(flux[-1], -power)

    def test_solar_band(self):
        np.testing.assert_allclose(broadband.band(600, .5, np.zeros(4), .2), 240.)
        flux = broadband.band(600, .5, np.ones(4), .2)
        self.assertTrue(np.all(np.diff(flux)>0))
        self.assertLess(flux[-1], 300.)
        with self.assertRaises(ValueError):
            broadband.band(600, .5, -np.ones(4), .2)

    def test_all_runs(self):
        result = report.report()
        self.assertEqual(result, load("numerics.json"))
        self.assertFalse(result["full_hybrid"]["loss"]["passed"])
        self.assertFalse(result["extended_hybrid"]["column"]["passed"])
        self.assertTrue(result["extended_hybrid"]["loss"]["passed"])
        self.assertLess(result["extended_hybrid"]["loss"]["gci_relative"], 3.42e-5)
