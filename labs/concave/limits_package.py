"""Portable, independently re-runnable optical constraints package."""
import csv
import json
from pathlib import Path
import sys
import zipfile

import numpy as np

from .limits_prepare import OUT, RAW, sources, sha

BUILD = Path('build')
HERE = Path('labs/concave')


def raw():
    # Keep the solar irradiance records in a separate container in source order.
    temp = BUILD/'limits-solar.zip'
    with zipfile.ZipFile(temp,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=3) as z:
        for name, _, digest, buf in sources():
            assert sha(buf) == digest
            z.writestr(name,buf)
    with zipfile.ZipFile(BUILD/'limits-raw.zip','w') as archive:
        archive.write(temp, RAW/'surfrad.zip')
        archive.write(OUT/'sources.json', RAW/'index.json')
        for key in ('continuum.json','palace.json','nightglow.zip','PMD.zip'):
            archive.write(RAW/key)


def display_data():
    report = {key:json.loads((OUT/(key+'.json')).read_text()) for key in ('geometry','caps','spectral','joint')}
    with (OUT/'spectra.csv').open() as f, (OUT/'boost.csv').open() as b:
        rows = list(csv.DictReader(f))
        boosts = list(csv.DictReader(b))
    obs = np.load(OUT/'observed.npz')
    proofs = np.load(OUT/'proofs1.npz')
    report['basis'] = proofs['basis'].tolist()
    report['labels'] = [v[1:] for v in proofs['labels']]
    report['scans'] = []
    for i, (row, gain) in enumerate(zip(rows, boosts, strict=True)):
        assert row['key']==gain['key'] and row['site']==gain['site']
        info = {k:row[k] for k in ('site','key','date','h')}
        info.update({k:float(row[k]) for k in ['lux','windows','fixed1','mix1','k0.01']})
        info.update(gain=float(gain['minimum_max_factor'] or 0),
                    curve=[float(f'{v:.6g}') for v in obs['values'][i]],
                    x=proofs['coefficients'][i].tolist())
        report['scans'].append(info)
    with (OUT/'polarization.csv').open() as f:
        report['pol'] = list(csv.DictReader(f))
    return report


def main():
    report = display_data()
    page = (HERE/'limits.html').read_text().replace('/*DATA*/',json.dumps(report, separators=(',',':'), allow_nan=False))
    BUILD.mkdir(exist_ok=True)
    (BUILD/'limits-report.html').write_text(page)
    files = sorted(p for p in OUT.iterdir() if p.suffix in ('.csv','.json','.gz','.md','.npz'))
    files.extend([*sorted(HERE.glob('limits*.py')), HERE/'test_limits.py', HERE/'limits.html',
                  HERE/'sunset_sources.py', HERE/'emission_check.py', Path('astronomy/ephemeris.py'),
                  Path('data/sunset/angles.csv')])
    files.extend(Path('data/emission')/k for k in ('broadband.csv.gz','antarctic.csv.gz','soundings.csv.gz',
                                                   'CIE_sle_photopic.csv','CIE_sle_photopic.csv_metadata.json',
                                                   'ASTMG173.csv','source_index.json'))
    (OUT/'sha256.txt').write_text(''.join(f'{sha(p.read_bytes())}  {p}\n' for p in files))
    with zipfile.ZipFile(BUILD/'limits-study.zip','w',compression=zipfile.ZIP_DEFLATED) as archive:
        for p in files+[OUT/'sha256.txt']:
            archive.write(p)
        archive.write(BUILD/'limits-report.html','limits-report.html')


if __name__ == '__main__':
    raw() if '--raw' in sys.argv else main()
