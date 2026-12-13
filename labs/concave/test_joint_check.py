"""Independently verify solar simultaneity, laser timing and missing-value handling."""
import json
import math
import unittest
from collections import Counter
import numpy as np

from labs.concave import joint_check as joint


class JointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(joint.OUTPUT.read_text().split(' = ', 1)[1].strip()[:-1])

    def test_one_sun_per_instant(self):
        day = joint.Day(joint.ROOT / 'holdout')
        sun = self.report['solar']
        fit = sun['phase'], sun['bend']
        frames = dict(sun['frames'])
        self.assertEqual(len(frames), 1691)
        self.assertEqual(len(day.rows), 4539)
        self.assertEqual(sum(len(s) for s in frames.values()), len(day.rows))
        self.assertEqual(sum(len(s) > 1 for s in frames.values()), sun['simultaneous'])
        for i in range(0, len(day.rows), 43):
            row = day.rows[i]
            lat, lon = map(math.radians, [float(row['lat']), float(row['lon'])])
            normal = np.array([math.cos(lat)*math.cos(lon), math.sin(lat), -math.cos(lat)*math.sin(lon)])
            flux = 0.
            for j in range(5):
                f = math.radians(day.phase[i]+fit[0]+(j-2)*.25)
                p = joint.SUN*np.array([math.cos(f), math.sin(f)*math.sin(.08), math.sin(f)*math.cos(.08)])
                v = p - normal*joint.OBSERVER
                angle = math.asin(-v @ normal / np.linalg.norm(v))
                flux += day.weights[i, j]*day.dni[i]*max(0., math.sin(angle-math.radians(fit[1])))
            cells = next(c for c in frames[day.epochs[i]] if c[0] == row['site'])
            self.assertAlmostEqual(cells[2], flux, delta=.00501)

    def test_solar_slider_replays_fixed_orbit(self):
        day = joint.Day(joint.ROOT / 'holdout')
        sun = self.report['solar']
        for angle in [0, 15, sun['bend'], 49.83, 60]:
            p = day.predict((sun['phase'], angle))
            self.assertEqual([not (lo <= angle <= hi) for lo, hi in sun['ranges']],
                             ((p < day.lower) | (p > day.upper)).tolist())
        self.assertEqual((sun['repeated'], sun['conflicts']), (925, 591))
        self.assertGreater(sun['test']['all']['mae'], sun['test']['all']['reference'])

    def test_laser_residuals(self):
        data = self.report['laser']
        times = joint.table('de421.csv.gz')
        records = joint.laser_inputs()
        self.assertEqual(Counter(int(v[1]) for v in times), Counter(int(r[37]) for r in records))
        residuals = []
        for raw, (stamp, reflector, out, back) in zip(records, times, strict=True):
            self.assertEqual(raw[2:38], stamp+raw[23:37]+reflector)
            observed = joint.round_trip(raw)
            self.assertGreater(observed, data['limit'])
            residuals.append(abs(float(out)+float(back)-observed)*joint.C*500)
        self.assertAlmostEqual(data['all']['maeM'], np.mean(residuals), places=3)
        self.assertEqual(data['test']['n'], 1530)
        self.assertGreater(data['spread'], data['limit'])
        self.assertGreater(data['test']['delayMaeMs'], 900)

    def test_magnetic_and_spectral_samples(self):
        data = self.report['magnetic']
        self.assertEqual(data['electric'], 0)
        self.assertTrue(all(50000 < r[3] < 53000 for r in data['samples']))
        self.assertEqual(data['train'] + data['test'], len(data['samples']))
        test = [r for r in data['samples'] if r[0].startswith('2025')]
        self.assertEqual(len(test), 133)
        for i, key in [(5, 'baseline'), (6, 'magnetic')]:
            self.assertAlmostEqual(np.mean([abs(r[i]-r[2]) for r in test]), data[key], delta=.001)
        for k, v in self.report['spectra'].items():
            records = [r[2:] for r in joint.table('zenith.csv.gz') if r[0] == k]
            self.assertEqual(len(records), v['n'])
            observed = np.array(records[-12:], float).mean(0)
            self.assertEqual(len(observed), 421)
            np.testing.assert_allclose(observed, v['late']['spectrum'], rtol=1e-6)
