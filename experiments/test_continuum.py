"""Numerical invariants, counterexamples and checks on the archived atmospheric runs."""
import unittest
from contextlib import redirect_stdout
from io import StringIO

import numpy as np

from experiments.continuum import (audit, bandwidth, cloud_limits, comparison, constraints,
                                   globe, infrared, inverted, linked, medium, plasma,
                                   projection, sensitivity, view, weather)


class TransportTests(unittest.TestCase):
    def test_inward_path(self):
        from scipy.integrate import quad
        edges = (0., 1.e3, 10.e3, 100.e3)
        np.testing.assert_allclose(inverted.paths(edges, 90.)[0], np.diff(edges))
        lengths = inverted.paths(edges, 35.)
        self.assertTrue(np.all(lengths >= 0))
        for i, h in enumerate(edges[:-1]):
            factor = np.cos(np.deg2rad(35.)) / (inverted.RADIUS - h)
            distance = quad(lambda z: 1 / np.sqrt(1 - (factor * (inverted.RADIUS - z))**2),
                            h, edges[-1])[0]
            self.assertAlmostEqual(lengths[4*i].sum(), distance, places=7)

    def test_other_diagonals(self):
        results = comparison.report()
        self.assertEqual(results, audit.read("comparison.json"))
        self.assertFalse(results["thermal"]["loss"]["passed"])
        self.assertLess(max(map(abs, results["inverted"]["path_effect_relative"])), 6e-6)

    def test_cloud_photolysis(self):
        cases = audit.read("photolysis.json")
        self.assertEqual(len(cases), 7)
        before, after = cases[2:4]
        def jump(key):
            return abs(before[key]["gross_m2_s"] / after[key]["gross_m2_s"] - 1)
        self.assertLess(jump("projected"), jump("original") / 90.)

    def test_registered_diagonals(self):
        results = audit.report()
        self.assertEqual(results, audit.read("report.json"))
        for key in ("original", "first_projected", "all_projected"):
            self.assertFalse(results[key]["loss"]["passed"])
        for key in ("column", "loss"):
            self.assertTrue(results["confirmed"][key]["passed"])
        self.assertLess(results["forecast_relative_error"], 5e-7)
        self.assertLess(max(v["worst_wave"] for v in audit.read("check.json")), 2e-12)

    def test_cancellation(self):
        data = sensitivity.report()
        self.assertEqual(data, audit.read("sensitivity.json"))
        self.assertLess(abs(data["interaction_relative"]), 1.e-7)
        self.assertLess(data["margins"]["height"]["net_over_absolute"], 1.e-4)
        l1 = [v["relative_evolution_L1"] for v in data["native_profile"]]
        self.assertTrue(np.all(np.diff(l1) < 0))
        self.assertGreater(l1[-1], .01)

    def test_action_integral(self):
        nodes = np.array([4., 7., 8., 21.])
        full = np.linspace(4., 21., 199)
        matrix = projection.interpolation(nodes, full)
        weights = np.exp(-full / 9.)
        for slope in (0., .3):
            np.testing.assert_allclose((matrix.T @ weights) @ (2 + slope * nodes),
                                       weights @ (2 + slope * full), rtol=2e-15)
        with self.assertRaises(ValueError):
            projection.interpolation(nodes, full[1:])

    def test_beam(self):
        depth = np.array([[.4, .1], [.2, 1.2]])
        zero = np.zeros_like(depth)
        mu = .65
        beam = np.array([2., 4.])
        actinic, net = linked.two_stream(depth, zero, zero, zero, beam, mu, zero, 0.)
        np.testing.assert_allclose(net[0], mu * beam * np.exp(-depth.sum(0) / mu))
        np.testing.assert_allclose(actinic * depth, np.diff(net, axis=0))

    def test_isothermal_black_surface(self):
        fraction = np.full((2, 256), 1 / 16.)
        source = infrared.planck(280., fraction[0])
        for depth in (0., .5, 1.e3):
            up, down, _ = infrared.solve(np.full_like(fraction, depth), fraction,
                                         np.full(2, 280.), 280., emissivity=1.)
            np.testing.assert_allclose(up[-1], source)
            np.testing.assert_array_equal(down[-1], 0.)
            if depth == 0.:
                np.testing.assert_array_equal(down, 0.)
            if depth > 100.:
                np.testing.assert_allclose(down[0], source)

    def test_reference_fluxes(self):
        with redirect_stdout(StringIO()):
            runs = infrared.compare()
        for row, original in zip(runs, audit.read("longwave.json"), strict=True):
            for key in ("upward", "downward", "bands"):
                np.testing.assert_allclose(row[key], original[key], atol=1e-8)
            if row["scatter"]:
                self.assertLess(row["mae"], 1.)

    def test_coupled_budgets(self):
        cases = audit.read("report.json")["linked"]
        self.assertLess(max(abs(v["residual"]) for v in cases.values()), 1e-6)
        self.assertLess(cases["cloud"]["j_o3_ground"], cases["clear"]["j_o3_ground"])
        linked.paths(np.linspace(0, 100000, 141))


class DynamicsTests(unittest.TestCase):
    def test_pressure_projection_and_advection(self):
        rng = np.random.default_rng(42)
        spacing = (5., 3., 2.)
        flux = weather.project(rng.normal(size=(3, 5, 8, 8)), spacing)
        self.assertLess(abs(weather.divergence(flux, spacing)).max(), 2e-14)
        rho = np.linspace(1., .5, 5)[:, None, None]
        tracer = weather.tendency(rng.random((5, 8, 8)), flux, rho, spacing)
        self.assertLess(abs((rho * tracer).sum()), 1e-12)

    def test_phase_partition(self):
        t = np.array([245., 267., 285.])
        q = np.array([.001, .004, .011])
        temp, vapor, liquid, ice = weather.partition(t, q, 0., 0., 85000.)
        np.testing.assert_allclose(vapor + liquid + ice, q)
        np.testing.assert_allclose(weather.CP * t + weather.LV * q,
                                  weather.CP * temp + weather.LV * vapor - weather.LF * ice)
        self.assertGreater(ice[0], 0.)
        self.assertGreater(liquid[-1], 0.)

    def test_sphere(self):
        shell = globe.Shell(8)
        for kind in ("outside", "inside", "inverse"):
            flux = shell.sun(965., kind)
            self.assertAlmostEqual(shell.mean(flux), 1361. / 4.)
            self.assertEqual(bool(np.all(flux > 0)), kind == "inside")
        u, v = shell.project(*np.random.default_rng(23).normal(size=(2, 4, 8, 16)))
        div = shell.divergence(u * shell.east, v * shell.north)
        self.assertLess(abs(div.mean(0)).max(), 1.e-17)

    def test_cloud_refinements(self):
        for n, nz in cloud_limits.CASES:
            record = audit.read(f"limits/box_{n}_{nz}.json")
            self.assertAlmostEqual(record["spacing"][0] * nz, 8000.)
            self.assertLess(record["max_cfl"], .85)
            self.assertEqual(record["history"][-1]["time_s"], 1200.)
            for key in ("water_drift", "ozone_drift", "max_divergence"):
                self.assertLess(abs(record[key]), 1.e-10)

    def test_view(self):
        self.assertEqual(view.render(), view.OUTPUT.read_text())

    def test_diffusion_equilibrium(self):
        edges = np.array([0., 1., 3., 7., 12.])
        centres = .5 * (edges[1:] + edges[:-1])
        density = np.exp(-centres / 3.)
        after = plasma.diffuse(density, edges, centres, np.full_like(centres, 3.), 100.)
        np.testing.assert_allclose(after, density, rtol=1e-13)

    def test_ion_budgets(self):
        for case in plasma.CASES:
            r = audit.read(f"plasma/{case}.json")
            self.assertLess(max(r["charge_error"], r["element_drift"]), 1e-12)
            self.assertAlmostEqual(r["secondary_cost_J_m2"],
                                   r["efficiency"] * r["eligible_excess_J_m2"])
            if case == "vertical":
                self.assertLess(r["photon_error"], 1e-12)


class MediumTests(unittest.TestCase):
    def test_material_bound(self):
        for row in bandwidth.run():
            q = audit.read("medium.json")["q"]
            n = medium.N0 / q**2
            minimum = constraints.equivalent_density(n, row["blue_nm"])
            self.assertAlmostEqual(row["source_m3"] / minimum, 1., places=12)
            for pole in (50., 150., 250.):
                self.assertGreater(constraints.equivalent_density(n, pole), minimum)
        with self.assertRaises(ValueError):
            bandwidth.bound(q, 700.)

    def test_inversion_and_loss(self):
        result = medium.run()
        self.assertGreater(result["plasma_ratio"], 1.e16)
        for ray in result["rays"]:
            self.assertLess(ray["red_error_deg"], 1e-7)
            for color in ray["colors"].values():
                self.assertAlmostEqual(color["depth_check"], 1.)

    def test_pressure_and_dispersion(self):
        result = constraints.run()
        self.assertLess(abs(constraints.hydrostatic(result["pressure_zero_m"])["pressure_Pa"]), 1e-7)
        self.assertLess(result["hydrostatic"][-1]["ideal_temperature_K"], 111.)
        for case, saved in zip(result["oscillator"], audit.read("constraints.json")["oscillator"], strict=True):
            self.assertAlmostEqual(case["resonance_nm"], saved["resonance_nm"], places=6)
