"""Offline regression and integration checks for the lunar evidence packet."""
import csv
import io
import json
import math
import unittest
from collections import Counter
from dataclasses import replace
from datetime import datetime
from statistics import fmean, median
from unittest.mock import patch

from . import evaluate, observations as obs, optics, radial


class Observations(unittest.TestCase):
    def test_field_units_and_partition(self):
        points = obs.points()
        ids = {p.uid: p for p in points}
        self.assertEqual(len(ids), 4388)
        self.assertEqual(Counter((p.subset, p.station) for p in points), {
            ('early', 'APOL'): 2766, ('late', 'APOL'): 1530,
            ('edc', 'GRSM'): 69, ('edc', 'MATM'): 2,
            ('flagged', 'WETL'): 7, ('flagged', 'APOL'): 14})
        self.assertEqual({p.target for p in points if p.subset == 'edc'}, set(range(5)))
        self.assertTrue(all(bool(p.note) == (p.subset == 'flagged') for p in points))
        a = ids['NP-1']
        self.assertEqual(a.utc.isoformat(), '2006-04-07T06:26:30+00:00')
        self.assertEqual((a.target, a.tof), (3, '2.6494326499837'))
        self.assertEqual((a.pressure, a.temperature, a.humidity, a.wavelength),
                         (721.6, .8, 33, 532.))
        g = ids['EDC-1193696-1']
        self.assertEqual(g.utc.isoformat(), '2026-08-10T10:03:16.769857+00:00')
        self.assertAlmostEqual(g.km, 355771.903778, places=6)
        self.assertAlmostEqual(g.temperature, 27.4)
        self.assertEqual((g.pressure, g.humidity, g.wavelength), (879.55, 34, 1064.2))

    def test_crd_quality_and_time_checks(self):
        block = json.loads(obs.content(obs.EDC))[0]
        self.assertEqual(len(list(obs.european([block]))), 5)
        for tag, idx, bad in [('H2', 2, '0'), ('H4', 20, '1'),
                              ('11', 4, '1'), ('11', 1, '0.00')]:
            with self.subTest(tag=tag, index=idx):
                lines = list(block['records'])
                pos = next(i for i, line in enumerate(lines) if line.startswith(tag+' '))
                fields = lines[pos].split()
                fields[idx] = bad
                lines[pos] = ' '.join(fields)
                with self.assertRaises(ValueError):
                    list(obs.european([dict(block, records=lines)]))
        missing = [v for v in block['records'] if not v.startswith('20 ')]
        with self.assertRaises(ValueError):
            list(obs.european([dict(block, records=missing)]))

    def test_bad_checkpoint_digest_fails_closed(self):
        with patch.dict(obs.DIGESTS, {evaluate.PRED: '0' * 64}):
            with self.assertRaisesRegex(ValueError, 'integrity'):
                obs.content(evaluate.PRED)


class Evaluation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Capture forward states once so the validation perturbation tests
        # can exercise the exact radial fit used for the reported metrics.
        with patch.object(radial, 'compare', wraps=radial.compare) as traced:
            cls.rows, cls.pairs, cls.s = evaluate.run()
            cls.pts, cls.states = traced.call_args.args

    def test_radial_training_ignores_validation_ranges(self):
        perturbed = [p if p.subset == 'early' else replace(p, tof='2.9999999999999')
                     for p in self.pts]
        params, fixed, ellipse = radial.compare(perturbed, self.states)
        self.assertEqual(params['n'], 2766)
        self.assertAlmostEqual(params['period_days'], 27.55566049, places=5)
        self.assertAlmostEqual(params['eccentricity'], .05269306, places=5)
        for k, v in params.items():
            if isinstance(v, float):
                self.assertAlmostEqual(v, self.s['radial_fit'][k], delta=1e-8 * max(1., abs(v)))
            else:
                self.assertEqual(v, self.s['radial_fit'][k])
        for name, result in [('fixed_m', fixed), ('ellipse_m', ellipse)]:
            max_error_km = max(abs(r['range_km']-r[name]/1000 - prediction)
                               for r, prediction in zip(self.rows, result, strict=True))
            self.assertLess(max_error_km, .001)
        perturbed[-1] = replace(perturbed[-1], subset='early')
        with self.assertRaisesRegex(ValueError, 'Temporal split'):
            radial.compare(perturbed, self.states)

    def test_holdout_and_external_scores(self):
        residuals = self.s['residuals']
        for subset, n in [('early', 2766), ('late', 1530), ('apollo', 4296),
                          ('edc', 71), ('flagged', 21)]:
            group = residuals[subset]
            self.assertEqual(group['excluded_arc60'], n)
            self.assertEqual(group['de421']['n'], n)
            self.assertEqual(group['de440']['n'], n)
            self.assertEqual('legacy421' in group, subset in ('early', 'late', 'apollo'))
        self.assertAlmostEqual(residuals['apollo']['legacy421']['mae'], 12.276465, places=5)
        for subset, expected in [('late', (.096818, .321333)), ('edc', (.147759, .216503))]:
            for model, value in zip(['de421', 'de440'], expected):
                raw = [abs(float(r['observed_s']) - r[model + '_corrected_s']) * obs.C * 500
                       for r in self.rows if r['subset'] == subset]
                self.assertAlmostEqual(fmean(raw), residuals[subset][model]['mae'], places=6)
                self.assertAlmostEqual(fmean(raw), value, delta=.0001)
        self.assertEqual(self.s['sky']['apparent_km']['n'], 8784)
        self.assertLess(self.s['sky']['sky_arcsec']['mae'], 3.)
        self.assertLess(self.s['replay']['max_m'], .001)
        self.assertEqual(self.s['replay']['epochs'], 4296)

    def test_oc_sign_and_two_way_factor(self):
        for r in self.rows:
            straight = (r['out_s'] + r['back_s']) * obs.C * 500
            light = straight + r['shapiro_m'] + r['clock_m'] + r['atmosphere_m']
            self.assertAlmostEqual(r['range_km']*1000 - light, r['de421_light_m'], delta=1e-6)
            self.assertAlmostEqual(r['de421_m'], r['de421_light_m'] - r['solid_tide_m'], places=8)
            self.assertAlmostEqual(r['de421_corrected_s'],
                (light + r['solid_tide_m']) / (obs.C * 500), places=12)

    def test_real_legs_in_display_coordinates(self):
        self.assertTrue(self.s['chart']['between_sun_and_crystal'])
        self.assertLess(self.s['real_map_max_m'], .001)
        selected = self.rows[::97] + self.rows[4296:]
        self.assertEqual({r['station'] for r in selected}, {'GRSM', 'MATM', 'WETL', 'APOL'})
        for r in selected:
            vectors = [tuple(r[prefix + '_' + k] for k in 'xyz') for prefix in ('tx', 'target', 'rx')]
            out, back = optics.mapped_legs(*vectors, quadrature=True)
            for i, (actual, expected) in enumerate([(out, r['out_s']), (back, r['back_s'])]):
                self.assertLess(abs(actual - expected) * obs.C * 1000, .001)
                self.assertLess(abs(math.dist(vectors[i], vectors[i+1]) - actual * obs.C), 1e-6)

    def test_repeat_pairs_and_public_exports(self):
        keyed = {r['uid']: r for r in self.rows}
        self.assertEqual(len(self.pairs), 32)
        self.assertEqual(len({p[k] for p in self.pairs for k in ('a', 'b')}), 64)
        for p in self.pairs:
            a, b = [keyed[p[k]] for k in ('a', 'b')]
            self.assertTrue(a['subset'] == b['subset'] == 'late')
            self.assertEqual(a['target'], b['target'])
            dt = datetime.fromisoformat(b['utc']) - datetime.fromisoformat(a['utc'])
            self.assertEqual(dt.total_seconds(), p['cycles']*89400)
        largest = self.pairs[0]
        self.assertEqual((largest['a'], largest['b'], largest['cycles']), ('NP-3258', 'NP-3733', 547))
        self.assertAlmostEqual(largest['delta_obs_km'], 50268.071119, places=6)
        self.assertLess(abs(largest['de421_delta_oc_m']), .3)
        self.assertAlmostEqual(median(abs(p['delta_obs_km']) for p in self.pairs),
                               self.s['pairs']['median_abs_obs_km'])
        self.assertEqual(json.loads(json.dumps(self.s, allow_nan=False))['pairs']['largest'], largest)
        exported = list(csv.DictReader(io.StringIO(evaluate.csv_text(self.rows))))
        self.assertEqual([r['uid'] for r in exported], list(keyed))
        self.assertEqual([r['observed_s'] for r in exported], [p.tof for p in self.pts])


if __name__ == '__main__':
    unittest.main()
