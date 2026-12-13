"""Numerical witnesses, including independent checks of optimisation certificates."""
import csv
import gzip
import json
from pathlib import Path
import unittest

import numpy as np

from .limits_prepare import OUT, sha
from .limits_geometry import A, R, interval, drift, power_angle
from .limits_caps import inverse_depth, virtual_radius, AU, L, upper_sum, projected_ceiling
from .limits_spectra import envelope, WEIGHT
from .limits_joint import minimum_boost, target_error, no_extra
from .limits_package import display_data


class OpticalLimits(unittest.TestCase):
    def test_plotted_spectra(self):
        display = display_data()
        basis = np.array(display['basis'])
        self.assertEqual(basis.shape, (301, 8))
        self.assertEqual(len(display['scans']), 961)
        for scan in display['scans']:
            component = basis @ scan['x'] * scan['lux']
            self.assertTrue(np.all(component <= np.array(scan['curve']) * 1.00001))
            self.assertAlmostEqual(component @ WEIGHT / scan['lux'], scan['mix1'])

    def test_hashes(self):
        for line in (OUT/'sha256.txt').read_text().splitlines():
            digest, key = line.split('  ')
            self.assertEqual(sha(Path(key).read_bytes()),digest,key)

    def test_envelope(self):
        y = np.array([3., 1., 2., 4., 1.2])
        for k in (0., .01, .5):
            g = envelope(y, k)
            expected = [min(v*np.exp(k*abs(i-j)) for j,v in enumerate(y)) for i in range(len(y))]
            np.testing.assert_allclose(g, expected)
        with np.load(OUT/'observed.npz') as data:
            self.assertEqual(data['values'].shape,(961,301))
            g = data['example']
            self.assertTrue(np.all(g <= data['values']))
            self.assertLessEqual(np.abs(np.diff(np.log(g),axis=1)).max(), .01000001)

    def test_duality_for_every_scan(self):
        y = np.load(OUT/'observed.npz')['values']
        y /= (y@WEIGHT)[:,None]
        for width in (1,3,6):
            with np.load(OUT/f'proofs{width}.npz') as data:
                m, x, dual = (data[key] for key in ('basis','coefficients','dual'))
                np.testing.assert_allclose(WEIGHT@m, 1.)
                self.assertGreaterEqual(min(x.min(), dual.min()),0.)
                self.assertLessEqual(((x@m.T)/y).max(),1+1e-8)
                self.assertGreaterEqual(((dual/y)@m).min(),1-1e-8)
                np.testing.assert_allclose(x.sum(1),dual.sum(1),atol=1e-6)
                self.assertTrue(np.array_equal(x.sum(1)>=.5,dual.sum(1)>=.5))

    def test_mixture_controls(self):
        y = np.array([.5,.5])
        self.assertAlmostEqual(minimum_boost(y,np.eye(2),np.array([.1,.1])),2.5)
        sun, gas = np.array([[.9],[.1]]), np.array([[.1],[.9]])
        self.assertAlmostEqual(target_error(y,sun,gas,np.ones(2)),0.)
        self.assertGreater(no_extra(y,sun,np.ones(2)),.5)

    def test_all_disjoint_pairs(self):
        records = {}
        with gzip.open(OUT/'blocks.csv.gz','rt') as f:
            for r in csv.DictReader(f):
                w = np.array([float(r['d'+str(i)]) for i in range(1,6)])
                key = r['site'], r['utc']
                self.assertNotIn(key, records)
                records[key] = (*interval(float(r['ghi']),float(r['dhi']),w.mean()),w/w.sum())
        self.assertEqual(len(records), 86267)
        with (OUT/'conflicts.csv').open() as f:
            for r in csv.DictReader(f):
                high, low = [records.pop((r['site'],r[k]+'T'+r['time_utc'])) for k in ('date_high','date_low')]
                shared = np.minimum(high[2],low[2]).sum()
                self.assertGreater(high[0]-low[1],1-shared)
                self.assertAlmostEqual(drift(high[0]-low[1],1-shared),float(r['min_projection_change']))
        self.assertEqual(len(records),86267-2*16742)

    def test_cap_and_mapping(self):
        angles = np.linspace(0,1.3,40)
        for t in angles:
            h = np.arcsin(projected_ceiling(t,1.))
            self.assertAlmostEqual(power_angle(1.,np.degrees(h)),t)
        self.assertAlmostEqual(power_angle(2.,0),np.arccos(A/R))
        beta = np.radians(29.784688)
        points = np.linspace(0,beta,100001)
        v = projected_ceiling(points,1.)
        self.assertLessEqual((v+v[::-1]).max(),upper_sum(beta))
        self.assertLess(upper_sum(beta),1.421)
        x = np.linspace(0,R-A,2001)
        np.testing.assert_allclose(inverse_depth(virtual_radius(x)),x,atol=1e-9)
        self.assertAlmostEqual(virtual_radius(R-A),AU,places=5)
        caps = json.loads((OUT/'caps.json').read_text())
        self.assertEqual(caps['mapping']['certified'],86267)
