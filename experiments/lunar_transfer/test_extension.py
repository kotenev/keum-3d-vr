"""Reproduce the supplemental statistics and verify their scope using Python 3.10+."""
import unittest
from pathlib import Path
from statistics import mean
import json
from tempfile import TemporaryDirectory
import contextlib
import io
import analyse
import paired

BASE=Path(__file__).resolve().parent

class Transfer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows=analyse.read(BASE/'residuals.csv')
        cls.extra=analyse.read(BASE/'extra_predictions.csv')
        cls.centres=analyse.read(BASE/'centre.csv')

    def test_all_arrival_bounds(self):
        rows=self.rows+self.extra
        self.assertEqual(len(rows),5103)
        self.assertEqual(sum(not r['flag'] for r in rows),4989)
        self.assertGreater(min(float(r['observed_s']) for r in rows),26.7*.08712)

    def test_new_stations_and_dates(self):
        primary=[r for r in self.extra if not r['flag']]
        self.assertEqual({r['station'] for r in primary},{'GRSM'})
        self.assertEqual(len(primary),622)
        self.assertEqual(len({r['utc'][:10] for r in primary}),67)
        self.assertEqual(sum(r['utc'].startswith('2025') for r in primary),616)

    def test_manifest(self):
        import hashlib
        self.assertEqual(len(analyse.read(BASE/'manifest.csv')),407)
        self.assertEqual(len(analyse.read(BASE/'sessions.csv')),258)
        for name,digest in [('extra.json','5a6eb91ef98a8bf6abf017f0605cd42f4a01f35af4768c0754e0d686df2998f9'),
                            ('flagged.json','5d5bbc9808715b9fd894d143bbc85073091b523bba40c6ccfe82377b2dad6519')]:
            self.assertEqual(hashlib.sha256((BASE/name).read_bytes()).hexdigest(),digest)

    def test_effects(self):
        rows=analyse.read(BASE/'paired_bootstrap.csv')
        self.assertEqual(len(rows),18)
        for r in rows:
            if r['subset']=='extra' and r['first']=='target' and r['second']=='raw':
                self.assertLess(float(r['p025_m']),0)
                if r['version']=='de440':
                    self.assertLess(float(r['p975_m']),-.12)
                else:
                    self.assertGreater(float(r['p975_m']),0)

    def test_summary_replay(self):
        with TemporaryDirectory() as td,contextlib.redirect_stdout(io.StringIO()):
            target=Path(td)
            analyse.analyse(self.rows+self.extra,self.centres,target)
            for name in ['diagnostics.csv','difference.csv','offsets.json','scores.csv']:
                self.assertEqual((target/name).read_bytes(),(BASE/name).read_bytes(),name)

    def test_no_external_fit(self):
        modified=[dict(r,observed_s='0',de421_m=0,de440_m=-10000.) if r['subset']!='early' else r
                  for r in self.rows+self.extra]
        self.assertEqual(analyse.learn(modified),analyse.learn(self.rows))

    def test_utc_join(self):
        data=self.rows+self.extra
        self.assertEqual(len(data),len(set((r['utc'],r['target'],r['station']) for r in data)))
        self.assertTrue(all(2024<=int(r['utc'][:4])<=2025 for r in self.extra))
        self.assertTrue(all(r['subset']=='extra' or r['flag'] for r in self.extra))

    def test_source_rows(self):
        raw={}
        for name in ('extra.json','flagged.json'):
            for block in json.loads((BASE/name).read_text()):
                session=block['url'].rstrip('/').split('/')[-1]
                for i,x in enumerate((v.split() for v in block['records'] if v.startswith('11 ')),1):
                    uid=f'EDC-{session}-{i}'
                    self.assertNotIn(uid,raw)
                    raw[uid]=x
        duplicate=json.loads((BASE/'duplicates.json').read_text())
        for item in duplicate:
            a,b=raw[item['kept']],raw[item['skipped']]
            self.assertEqual(a[2],b[2])
            self.assertEqual(a[6],b[6])
            self.assertLess(abs(float(a[1])-float(b[1])),1e-6)
        for row in self.extra:
            self.assertEqual(raw[row['uid']][2],row['observed_s'])
        self.assertEqual(set(raw),{r['uid'] for r in self.extra}|{r['skipped'] for r in duplicate})

    def test_pairing(self):
        with TemporaryDirectory() as td,contextlib.redirect_stdout(io.StringIO()):
            paired.analyze(BASE/'residuals.csv',Path(td))
            self.assertEqual((Path(td)/'paired.csv').read_bytes(),(BASE/'paired/paired.csv').read_bytes())
        pairs=[r for r in analyse.read(BASE/'paired/paired.csv') if r['selected']=='1']
        ids=[r[k] for r in pairs for k in ('first','second')]
        self.assertEqual(len(set(ids)),len(ids))
        self.assertTrue(all(0<float(p['gap_s'])<600 and p['target_a']!=p['target_b'] for p in pairs))
        self.assertEqual(len(pairs),1594)

    def test_target_closure_and_geometric_sign(self):
        m=[x for x in self.centres if x['subset']=='late']
        self.assertAlmostEqual(mean(float(r['total_m']) for r in m),.3639955,places=6)
        self.assertAlmostEqual(mean(float(r['centre_m']) for r in m),-.2199197,places=6)
        clipped=[dict(self.centres[0],surface_increment_m='1.0'),*self.centres[1:]]
        with TemporaryDirectory() as td,self.assertRaisesRegex(ValueError,'Signed closure'):
            analyse.analyse(self.rows+self.extra,clipped,Path(td))

if __name__=='__main__':
    unittest.main()
