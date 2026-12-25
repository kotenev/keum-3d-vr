"""Offline unit tests and optional full JPL replay via KEUM_JPL_KERNELS."""
from __future__ import annotations

import csv
import gzip
import math
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from importlib.util import find_spec
from pathlib import Path
from statistics import mean

from experiments.lunar import jpl


UTC = timezone.utc
EPOCH = datetime(2017, 7, 4, 6, 49, 5, tzinfo=UTC)
KERNELS = os.environ.get('KEUM_JPL_KERNELS')


class InputsAndPhysics(unittest.TestCase):
    def test_strict_files_and_epochs(self):
        with tempfile.TemporaryDirectory() as work:
            for t, target, code in [(EPOCH.replace(tzinfo=None), 3, 'APOL'),
                                   (EPOCH.replace(year=1990), 2, 'APOL'),
                                   (EPOCH, -1, 'APOL'), (EPOCH, True, 'APOL'),
                                   (EPOCH, 5, 'APOL'), (EPOCH, 2, 'XXXX')]:
                with self.assertRaises(ValueError):
                    jpl.predict_many([t], [target], [code], work)
            with self.assertRaises(ValueError):
                jpl.predict_many([EPOCH], [2], [], work)
            with self.assertRaises(ValueError):
                jpl.predict_many([EPOCH], [2], ['APOL'], work, version='de441')
            with self.assertRaises(ValueError):
                jpl.predict_many([EPOCH], [2], ['APOL'], work, pressure_hpa=[])
            with self.assertRaises(FileNotFoundError):
                jpl.predict_many([EPOCH], [2], ['APOL'], work, version='de440')
            (Path(work) / 'de440s.bsp').write_bytes(b'wrong')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                jpl.orbit_xyz([EPOCH], work)

    def test_optical_delay(self):
        # IERS FCUL_A.F reference test: 300.15 K at McDonald Observatory.
        self.assertAlmostEqual(jpl._mapping(30.67166667, 2075., 27., 15.), 3.800243667312344, places=12)
        self.assertAlmostEqual(jpl._mapping(30., 0., 0., 90.), 1.)
        opt = jpl.optical_delay_m
        basic = opt(32.78, 2786., 90., 725., 532.)
        self.assertTrue(1.7 < basic < 1.8)
        self.assertAlmostEqual(opt(32.78, 2786., 90., 362.5, 532.), basic/2)
        self.assertGreater(opt(32.78, 2786., 12., 725., 532.), 4*basic)
        self.assertGreater(opt(32.78, 2786., 90., 725., 532., 15., 30.), basic)
        self.assertLess(opt(32.78, 2786., 90., 725., 1064.), basic)
        for alt, pres, wl in [(2., 725., 532.), (45., 100000., 532.), (45., 725., .532)]:
            with self.assertRaises(ValueError):
                opt(32.78, 2786., alt, pres, wl)

    @unittest.skipUnless(find_spec('numpy'), 'Numerical tide check requires NumPy')
    def test_degree_two_and_three(self):
        # At a pole with the two perturbing bodies on the same axis the
        # horizontal tide vanishes. Reversing both directions changes only P3.
        import numpy as np
        axis = np.array([[0.], [0.], [1.]])
        sun, moon, earth = 149597870.7, 384400., 6378.1366
        a, b = [jpl._tide_displacement_m(earth*axis, s*sun*axis, s*moon*axis, 1.)[:, 0]
                for s in (1., -1.)]
        masses = [(132712440041.27942, sun), (4902.800118, moon)]
        d2 = sum(gm/398600.435507 * earth**4/r**3 for gm, r in masses)
        d3 = sum(gm/398600.435507 * earth**5/r**4 for gm, r in masses)
        self.assertAlmostEqual((a[2]+b[2])/2, .6072*d2*1000)
        self.assertAlmostEqual((a[2]-b[2])/2, .292*d3*1000)
        self.assertEqual(list(a[:2]), [0., 0.])
        self.assertEqual(list(b[:2]), [0., 0.])

    def test_signed_corrections_are_separate(self):
        row = jpl.Prediction(1.24, 1.26, 380000., (1., 0., 0.), (2., 0., 0.),
                             (3., 0., 0.), 25., 7.7, -.1, 3.0, -.2)
        self.assertEqual(row.round_trip_s, 2.5)
        self.assertAlmostEqual(row.corrected_range_km, row.range_km+.0106)
        self.assertAlmostEqual(row.corrected_round_trip_s-row.round_trip_s, .0212/jpl.C)
        self.assertEqual(row.solid_tide_m, -.2)


@unittest.skipUnless(KERNELS, 'Set KEUM_JPL_KERNELS to run the pinned kernel replay')
class KernelIntegration(unittest.TestCase):
    def test_legacy_rebuild_both_legs(self):
        from experiments.lunar.observations import apache, CACHE
        rows = list(apache())
        predictions = jpl.predict_many([x.utc for x in rows], [x.target for x in rows],
                                       ['APOL']*len(rows), KERNELS, legacy=True)
        self.assertEqual(len(predictions), 4296)
        with gzip.open(CACHE, 'rt', encoding='ascii') as f:
            for point, old in zip(predictions, csv.DictReader(f), strict=True):
                self.assertAlmostEqual(point.out_s, float(old['out_s']), delta=2e-12)
                self.assertAlmostEqual(point.back_s, float(old['back_s']), delta=2e-12)
                self.assertIsNone(point.atmosphere_m)

    def test_event_vectors_and_orbit(self):
        times = [EPOCH, EPOCH + timedelta(seconds=547*89400)]
        for version in ('de421', 'de440'):
            pred = jpl.predict_many(times, [2, 2], ['APOL']*2, KERNELS, version=version)
            track = jpl.orbit_xyz(times, KERNELS, version=version)
            for row, xyz in zip(pred, track, strict=True):
                self.assertAlmostEqual(math.hypot(*xyz), row.geocentric_km, places=7)
                self.assertAlmostEqual(math.dist(row.tx_km, row.target_km), row.out_s*jpl.C, places=6)
                self.assertAlmostEqual(math.dist(row.rx_km, row.target_km), row.back_s*jpl.C, places=6)
                self.assertGreater(math.dist(row.rx_km, row.tx_km), 50)
                self.assertLess(abs(row.solid_tide_m), .5)
            self.assertAlmostEqual(pred[0].range_km - pred[1].range_km, 50268.071119, delta=.02)

    def test_apollo_and_edc(self):
        from experiments.lunar.observations import points
        rows = points()
        for version in ('de421', 'de440'):
            predicted = jpl.predict_many([x.utc for x in rows], [x.target for x in rows],
                [x.station for x in rows], KERNELS, version=version,
                pressure_hpa=[x.pressure for x in rows], wavelength_nm=[x.wavelength for x in rows],
                temperature_c=[x.temperature for x in rows], humidity_pct=[x.humidity for x in rows])
            residuals = {k: [] for k in ('early', 'late', 'edc', 'flagged')}
            for actual, point in zip(rows, predicted, strict=True):
                self.assertTrue(6. < point.shapiro_m < 9.5)
                self.assertTrue(1. < point.atmosphere_m < 15.)
                self.assertLess(abs(point.solid_tide_m), .5)
                residuals[actual.subset].append(1000*(actual.km-point.corrected_range_km)-point.solid_tide_m)
            self.assertEqual(len(residuals['late']), 1530)
            self.assertEqual(len(residuals['edc']), 71)
            self.assertEqual(len(residuals['flagged']), 21)
            for subset in ('early', 'late', 'edc'):
                self.assertLess(mean(map(abs, residuals[subset])), .5)


if __name__ == '__main__':
    unittest.main()
