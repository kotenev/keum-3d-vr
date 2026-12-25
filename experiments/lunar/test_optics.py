"""Regression tests of old bounds and the new reversible display transform."""
import gzip
from math import cos, dist, hypot, inf, nan, radians, sin
from pathlib import Path
import random
import unittest

from . import optics as op


DATA = Path(__file__).resolve().parents[2] / "data" / "lunar"


class Limits(unittest.TestCase):
    def test_legacy_and_measured_times(self):
        bounds = op.legacy_bounds()
        self.assertAlmostEqual(bounds["direct_s"], .07204377455032, places=12)
        self.assertAlmostEqual(bounds["arc33_s"], .0762052340567, places=12)
        self.assertAlmostEqual(bounds["arc60_s"], .0871153016509, places=12)
        self.assertAlmostEqual(bounds["monotone_min_s"], 997.967064948645)
        self.assertAlmostEqual(bounds["quadratic_min_s"], 2168.19828640478)
        raw = (DATA / "APOLLO_2006_2020.np").read_text(encoding="ascii").splitlines()
        times = [int(r[23:37]) * 1e-13 for r in raw]
        self.assertEqual(len(times), 4296)
        for key in ["direct_s", "arc33_s", "arc60_s", "any_direct_s"]:
            self.assertLess(bounds[key], min(times))
        for key in ["monotone_min_s", "quadratic_min_s"]:
            self.assertGreater(bounds[key], max(times))
        for refl in "01234":
            tofs = [t for t, r in zip(times, raw) if r[37] == refl]
            self.assertGreater((max(tofs) - min(tofs)) * op.C / 2,
                               bounds["fixed_radius_span_km"])

    def test_bend_domain(self):
        self.assertEqual(op.arc_factor(0), 1)
        self.assertTrue(all(op.arc_factor(i) < op.arc_factor(i+1) for i in range(60)))
        for bad in [nan, -1, 60.1]:
            with self.assertRaises(ValueError):
                op.arc_factor(bad)


class CoordinateMap(unittest.TestCase):
    def test_solar_anchor_and_nasa_hourly_radii(self):
        self.assertEqual(op.scene_radius(op.R), op.R)
        self.assertAlmostEqual(op.scene_radius(op.AU), op.SUN, places=10)
        self.assertAlmostEqual(op.L, 92.17953202599242, places=10)
        self.assertEqual(op.metric(op.R), (1., 1.))
        with gzip.open(DATA / "mooninfo_2020.txt.gz", "rt", encoding="ascii") as f:
            distances = [float(row.split()[8]) for row in f.readlines()[1:-1]]
        snapshot = op.audit(distances)
        self.assertEqual(snapshot["count"], 8784)
        self.assertEqual(snapshot["geocentric_km"], [356909., 406694.])
        self.assertTrue(snapshot["between_sun_and_crystal"])
        self.assertAlmostEqual(snapshot["moon_units"][0], 25.485298261)
        self.assertAlmostEqual(snapshot["moon_units"][1], 25.541007157)
        self.assertLess(snapshot["max_inverse_error_m"], .00001)
        self.assertLess(snapshot["max_quadrature_error_m"], .01)
        self.assertFalse(op.audit([1.1 * op.R])["between_sun_and_crystal"])

    def test_inversion_and_strict_decrease(self):
        radii = [6280., 6357., op.R, op.R+1e-3, 390000., op.AU, 2*op.AU]
        vals = [op.scene_radius(rho) for rho in radii]
        self.assertTrue(all(a > b for a, b in zip(vals, vals[1:])))
        for rho, r in zip(radii, vals):
            self.assertAlmostEqual(op.virtual_radius(r) / rho, 1, places=12)
            v = (.6*rho, 0., -.8*rho)
            self.assertLess(dist(op.unmap_point(op.map_point(v)), v) / rho, 1e-12)

    def test_bad_coordinates(self):
        for x in (0., -1., nan, inf, op.MAX_RHO):
            with self.assertRaises(ValueError):
                op.scene_radius(x)
        for x in (0., 2*op.R, inf, nan, -10.):
            with self.assertRaises(ValueError):
                op.virtual_radius(x)
        for bad in [(0., 0., 0.), (0., nan, 0.), (1., 2.), (1., 2., 3., 4.)]:
            with self.assertRaises(ValueError):
                op.map_point(bad)
        for bad in [[], [inf], [nan], [op.R]]:
            with self.assertRaises(ValueError):
                op.audit(bad)

    def test_signed_jacobian_by_numerical_differentiation(self):
        # Oblique unit vectors test both radial reversal and positive transverse scaling.
        for rho in [6330., 6500., 384400., op.AU]:
            r = op.scene_radius(rho)
            p = (.6*r, 0., .8*r)
            matrix = op.jacobian(p)
            a, b = op.metric(r)
            for direction, eigenvalue in [((.6, 0., .8), -a), ((-.8, 0., .6), b),
                                          ((0., 1., 0.), b)]:
                w = tuple(sum(x*y for x, y in zip(row, direction)) for row in matrix)
                self.assertLess(dist(w, [v*eigenvalue for v in direction]), 1e-10*a)
            step = 1e-3
            for j in range(3):
                left = op.unmap_point([x-step*(j==k) for k, x in enumerate(p)])
                right = op.unmap_point([x+step*(j==k) for k, x in enumerate(p)])
                numeric = [(y-x)/(2*step) for x, y in zip(left, right)]
                self.assertLess(dist(numeric, [row[j] for row in matrix]), 1e-8*max(a,b))


class Rays(unittest.TestCase):
    def test_non_radial_out_and_back(self):
        rng = random.Random(33171)
        for _ in range(60):
            tx = (op.R, 0., 0.)
            rx = (op.R*cos(.00015), op.R*sin(.00015), 0.)
            elevation = radians(rng.uniform(1, 89))
            angle = radians(rng.uniform(0, 360))
            d = rng.uniform(340000., 410000.)
            q = (op.R + d*sin(elevation), d*cos(elevation)*cos(angle),
                 d*cos(elevation)*sin(angle))
            for quadrature in (False, True):
                out, back = op.mapped_legs(tx, q, rx, quadrature=quadrature, earth_km=op.R)
                self.assertLess(abs(out*op.C - d), 1e-7)
                self.assertLess(abs(back*op.C - dist(rx, q)), 1e-7)
                self.assertLess(abs(back*op.C - d), dist(tx, rx) + 1e-8)

    def test_grazing_blocked_and_finite_legs(self):
        p = op.map_point((op.R, 0., 0.))
        target = op.map_point((op.R, 380000., 0.))
        self.assertAlmostEqual(op.leg_time(p, target, True)*op.C, 380000., places=6)
        self.assertAlmostEqual(op.leg_time(target, p, True), op.leg_time(p, target))
        blocked = op.map_point((op.R - 500., 380000., 0.))
        with self.assertRaisesRegex(ValueError, "blocked"):
            op.leg_time(p, blocked)
        with self.assertRaisesRegex(ValueError, "singular"):
            op.leg_time(p, (-op.R, 0., 0.), earth_km=None)
        with self.assertRaises(ValueError):
            op.leg_time(p, target, earth_km=nan)
        # The infinite continuation would hit Earth; the actual finite ray does not.
        self.assertAlmostEqual(op.leg_time(p, op.map_point((op.AU, 0., 0.)), True),
                               (op.AU - op.R)/op.C, places=10)
        self.assertEqual(op.leg_time(p, p, True), 0.)
        # An exterior finite straight ray may have an interior closest approach.
        a, b = (op.R, -310000., 0.), (op.R, 100000., 0.)
        self.assertAlmostEqual(op.leg_time(op.map_point(a), op.map_point(b), True),
                               dist(a, b)/op.C, places=11)

    def test_launch_origin_motion_is_not_a_stationary_mask(self):
        tx, q, rx = (6378., 0., 0.), (388000., 8000., 0.), (6298., 2., 0.)
        with self.assertRaisesRegex(ValueError, "blocked"):
            op.mapped_legs(tx, q, rx, earth_km=op.R)
        a, b = op.mapped_legs(tx, q, rx, quadrature=True)
        self.assertAlmostEqual(a*op.C, dist(tx, q), places=6)
        self.assertAlmostEqual(b*op.C, dist(rx, q), places=6)
        self.assertLess(hypot(*op.map_point(q)), op.R)
        self.assertGreater(hypot(*op.map_point(rx)), op.R)


if __name__ == "__main__":
    unittest.main()
