"""Regression and invariance tests for the joint atmosphere experiments."""
from pathlib import Path
import unittest

import numpy as np

from experiments.continuum import linked, globe, weather
from experiments.coupled import (audit, confirmation, kinetics, light, limited, mesh, ordinates,
                                 pairs, planet, read, tiles, upper, view)


class RadiationTests(unittest.TestCase):
    def test_quadrature_moments(self):
        for kind in ("quadratic", "split"):
            for n in range(6, 14):
                x, w = ordinates.nodes(n, kind)
                for k in range(5):
                    self.assertAlmostEqual((w/2) @ (((x+1)/2)**k), 1/(k+1), places=13)

    @unittest.skipUnless(light.LIB.exists(), "Build the angular kernel first")
    def test_adding_matches_original_two_stream(self):
        rng = np.random.default_rng(42)
        tau = rng.uniform(.002, 2., (40, 35))
        scatter = tau*rng.uniform(0., .999, tau.shape)
        zero = 0.*tau
        beam, source = rng.random(35), rng.random(tau.shape)
        check = light.solve(tau, scatter, zero, beam, .6, source, .3, 1, 2)
        reference = linked.two_stream(tau, scatter, zero, zero, beam, .6, source, .3)
        for actual, expected in zip(check, reference):
            np.testing.assert_allclose(actual, expected, rtol=2e-12, atol=1e-13)

    @unittest.skipUnless(light.LIB.exists(), "Build the angular kernel first")
    def test_layer_conservation(self):
        tau = np.geomspace(1.e-6, 10., 44).reshape(11, 4)
        beam = np.array([0., .2, 1., 5.])
        for order in (3, 7, 12):
            _, net = light.solve(tau, tau, .7*tau, beam, .43, tau*0., .25, order, 2)
            np.testing.assert_allclose(np.diff(net, axis=0), 0., atol=1e-12)
            _, net = light.solve(tau, tau*0., tau*0., beam, .43, tau*0., 0., order, 1)
            np.testing.assert_allclose(net[0], .43*beam*np.exp(-tau.sum(0)/.43), atol=1.e-14)
        with self.assertRaises(ValueError):
            light.solve(tau, tau, tau, beam, 0., tau, .2, 4, 1)

    @unittest.skipUnless(confirmation.LARGE.exists() and light.LIB.exists(), "Build both kernels")
    def test_extended_kernel(self):
        tau = np.geomspace(.01, 3., 220).reshape(22, 10)
        values = (tau, .95*tau, .5*tau, np.ones(10), .55, tau*.02, .1, 12, 1)
        for x, y in zip(confirmation.solve(*values), ordinates.transport("quadratic")(*values)):
            np.testing.assert_allclose(x, y, atol=1.e-12)

    def test_action_and_species_reference(self):
        row = read("controls.json")
        self.assertLess(max(row["action_error"].values()), 1.e-8)
        self.assertLess(row["species_relative_l1"]["O3"], 1.e-10)
        self.assertLess(max(row["species_relative_l1"].values()), 1.e-5)

    def test_rates_vectorization(self):
        t = tiles.T0[::4]
        values = np.column_stack([tiles.REF[k][::4] for k in kinetics.MECH.species])
        rates = {k: np.full_like(t, .003) for k in light.photodata.PHOTOLYSIS_CHANNELS}
        model = kinetics.Blocks(t, rates)
        actual = model.rates(values)
        jac = model.jacobian(values)
        for i, layer in enumerate(model.layers):
            expected, derivative = layer.evaluate(values[i], True)
            np.testing.assert_allclose(actual[i], expected, rtol=2.e-14)
            ix = slice(i*kinetics.NS, (i+1)*kinetics.NS)
            np.testing.assert_allclose(jac[ix, ix].toarray(), kinetics.MECH.stoichiometry @ derivative)

    def test_all_sequences(self):
        self.assertEqual(audit.report(), read("report.json"))
        for k, v in read("report.json")["thermal"].items():
            self.assertEqual(v["primary"]["all_passed"], k == "horizon")
        extra = confirmation.check()
        self.assertEqual(extra, read("extra.json")["confirmation"])
        self.assertTrue(extra["all_passed"])
        self.assertLess(extra["prediction_relative_error"]["loss"], 4e-6)
        self.assertLess(extra["evolution_l1"][-1], .01)


class Clouds(unittest.TestCase):
    def test_saturated_and_dry(self):
        t = np.linspace(240., 300., 76)
        q = np.linspace(.001, .020, 76)
        p = np.full_like(q, 90000.)
        args = t, q, q*.01, q*.001, p
        for fast, base in zip(mesh.partition(*args), weather.partition(*args)):
            np.testing.assert_allclose(fast, base, atol=1.e-12)

    def test_block_mass(self):
        x = np.random.default_rng(123).random((3, 32, 48, 48))
        block = mesh.coarse(x, 4)
        self.assertEqual(block.shape, (3, 8, 12, 12))
        np.testing.assert_allclose(x.mean(axis=(1, 2, 3)), block.mean(axis=(1, 2, 3)))

    @unittest.skipUnless(Path("build/coupled-transport.so").exists(), "Build transport first")
    def test_tracer_flux(self):
        rng = np.random.default_rng(123)
        spacing = (200.,)*3
        flux = weather.project(rng.normal(size=(3, 6, 8, 8)), spacing)
        rho = np.linspace(1., .5, 6)[:, None, None]
        q = rng.uniform(0., .01, flux[0].shape)
        q[3:] = 0.
        derivative = limited.tendency(q, flux, rho, spacing)
        self.assertGreaterEqual((q+derivative).min(), -1e-15)
        self.assertLess(abs((rho*derivative).sum()), 1.e-13)
        const = limited.tendency(np.ones_like(q), flux, rho, spacing)
        np.testing.assert_allclose(const, 0., atol=1.e-14)

    def test_cloud_limitations_retained(self):
        groups = read("report.json")["clouds"]
        self.assertFalse(any(g["passed"] for g in groups.values()))
        self.assertTrue(groups["mixed"]["metrics"]["fallout"]["passed"])
        self.assertTrue(groups["mixed"]["metrics"]["rain"]["passed"])
        for x, y in zip(groups["limited"]["relative_l1"], groups["mesh"]["relative_l1"]):
            self.assertTrue(np.all(np.array(x) < y))


class PlanetTests(unittest.TestCase):
    def test_upper_exchange(self):
        gas = {k: v.copy() for k, v in tiles.REF.items()}
        plasma = upper.initial()

        def total(k):
            return gas[k][-1]*tiles.DZ[-1] + plasma[k][0]*upper.DZ[0]

        before = {k: total(k) for k in gas.keys() & plasma.keys()}
        moved = upper.exchange(gas, plasma, tiles.DZ[-1], 20.)
        self.assertGreater(moved["O"], 0.)
        for k, v in before.items():
            np.testing.assert_allclose(total(k), v, rtol=1.e-14)

    def test_darkness_and_normalization(self):
        grid = globe.Shell(6)
        for kind in ("outside", "inside", "inverse"):
            mu, scale = planet.sunlight(grid, 20., kind)
            self.assertAlmostEqual(grid.mean(mu*scale), .25)
            self.assertEqual(bool(np.all(mu > 0)), kind == "inside")

    def test_rotating_mass_budget(self):
        grid = globe.Shell(4)
        state, ions, t, _, water, u, v = planet.initialize(grid)
        ground = np.zeros_like(u[0])
        before = planet.inventory(grid, state, ions, water, ground)
        _, _, _, state, water, w, cfl, lid = planet.dynamics(grid, u, v, t, state, water, 20.)
        self.assertGreater(abs(w).max(), 0.)
        self.assertLess(cfl, .8)
        self.assertLess(lid, 1e-10)
        for k, v in planet.inventory(grid, state, ions, water, ground).items():
            self.assertAlmostEqual(v/before[k], 1., places=12)

    def test_matching_experiments(self):
        self.assertEqual(pairs.check(), read("extra.json")["pairs"])
        cases = read("report.json")["planet"]
        self.assertGreater(cases["inverse"]["glow_photons"], 0.)
        self.assertEqual(cases["isolated"]["glow_photons"], 0.)
        self.assertEqual(cases["isolated"]["O_from_above"], 0.)

    def test_view_matches_fields(self):
        self.assertEqual(view.render(), view.OUTPUT.read_text())
