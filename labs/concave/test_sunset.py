import csv
import hashlib
import json
import math
import unittest

import numpy as np

from .sunset_check import OUT, evaluate, physics, records, straight


class SunsetStudy(unittest.TestCase):
    def test_hashes(self):
        for line in (OUT/'sha256.txt').read_text().splitlines():
            digest, name = line.split()
            self.assertEqual(hashlib.sha256((OUT/name).read_bytes()).hexdigest(), digest, name)

    def test_paired_samples(self):
        n = 0
        for row in records('table_mountain'):
            if abs(float(row['h'])) <= 6 and row['diffuse'] and row['F0_nT'] and row['F1_nT']:
                self.assertLess(max(abs(float(row[k])) for k in ('F0_nT', 'F1_nT')), 99990)
                n += 1
        self.assertEqual(n, 71305)
        results = json.loads((OUT/'results.json').read_text())
        self.assertEqual(n, results['colorado']['paired'])
        self.assertEqual(results['sail']['below'], 4)

    def test_geometry(self):
        self.assertGreater(physics()['minimum_chord'], 37.5)
        for t in range(0, 86400, 300):
            self.assertGreaterEqual(straight(40.125, -105.237, t), physics()['minimum_chord'])
        self.assertTrue(math.isclose(physics()['line300_Wm2'], 2.365e-7, rel_tol=.001))
        with (OUT/'edmonton.csv').open() as f:
            self.assertEqual(sum(int(v['n']) for v in csv.DictReader(f)), 124)

    def test_test_data_excluded_from_fit(self):
        x = np.arange(6.)
        days = np.array(['a', 'a', 'b', 'b', 'c', 'c'])
        y = x.copy()
        y[-2:] += 10
        result = evaluate(days, y, [np.ones(6)], [x], 'c', x >= 0)
        self.assertEqual(result['extended'], 10)
        self.assertEqual(result['test_days'], 1)
        self.assertEqual(result['low'], result['high'])

    def test_spectral_match(self):
        with (OUT/'bands.csv').open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 1563)
        self.assertTrue(all(math.isfinite(float(r['FRD_abs_dF_nT'])) for r in rows))
        cssp = [float(r['h']) - float(r['h_source']) for r in rows if r['site'] == 'CSSP']
        self.assertAlmostEqual(np.median(cssp), 2.60, places=2)
