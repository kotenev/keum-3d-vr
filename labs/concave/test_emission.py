import csv
import hashlib
import json
from pathlib import Path
import unittest

import numpy as np

from .emission_check import ROOT, A, R, n_air, near, photometry, rayleigh_to_lux, required_n


class EmissionStudy(unittest.TestCase):
    def test_hashes(self):
        for line in (ROOT/'sha256.txt').read_text().splitlines():
            sha, key = line.split('  ')
            self.assertEqual(hashlib.sha256(Path(key).read_bytes()).hexdigest(), sha, key)
        self.assertEqual(hashlib.md5((ROOT/'CIE_sle_photopic.csv').read_bytes()).hexdigest(),
                         'f389958555461a7d9a7562145e8ca9c0')

    def test_window_union_and_positive_control(self):
        w = np.arange(400, 701)
        mask = near(w, (630, 636.4), 5)
        self.assertEqual(mask.sum(), 17)
        flux = np.zeros((2, len(w)))
        flux[0, 233] = 1.
        flux[1, 150] = 1.
        _, narrow, broad, _ = photometry(w, flux)
        np.testing.assert_allclose(narrow, [1., 0.])
        np.testing.assert_allclose(broad, [1., 1.])

    def test_scale_and_invariant(self):
        self.assertAlmostEqual(n_air(101325, 20), 1.0002718)
        self.assertAlmostEqual(rayleigh_to_lux(630., 420), .000059923, places=9)
        self.assertAlmostEqual(required_n(0, A, 1.), R/A)
        self.assertAlmostEqual(required_n(np.degrees(np.arccos(A/R)), A, 1.), 1.)
        self.assertLess(required_n(40, A, 1.), 1.)

    def test_coverage(self):
        results = json.loads((ROOT/'results.json').read_text())
        self.assertEqual(results['geometry']['all']['n'], 84116)
        self.assertEqual(results['geometry']['measured']['possible'], 0)
        self.assertEqual(results['geometry']['all']['horizon_possible'], 0)
        self.assertEqual(results['pa']['n'], 430)
        self.assertEqual(results['pa']['dates'], 12)
        with (ROOT/'scan_metrics.csv').open() as f:
            a = list(csv.DictReader(f))
        self.assertEqual(len(a), 7432)
        self.assertEqual(sum(r['band_max_nm']=='700' for r in a), 961)
        for r in a:
            self.assertLessEqual(float(r['fraction5']), float(r['fraction10']))
            self.assertLess(float(r['fraction10']), .27)
            if r['site'] in ('CSSP','DRL') and float(r['h']) < 0:
                self.assertEqual(r['device'], 'A')

    def test_noaa_quality(self):
        data = json.loads((ROOT/'coverage.json').read_text())
        for s in ('PAL', 'MCM', 'SPO'):
            self.assertEqual(data[s+'_total'], data[s+'_valid']+data[s+'_flagged'])
        for site in ('PAL', 'MCM', 'SPO'):
            s = json.loads((ROOT/'results.json').read_text())['spectra'][site]
            self.assertEqual(len(s['after']['f10']), 3)
            self.assertGreater(s['after']['amplitude'][0], s['reference'][site]['half'][2])
