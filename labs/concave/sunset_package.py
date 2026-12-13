"""Generate the offline explorer and separate compact and raw archives."""
from collections import defaultdict
import csv
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
import sys
import zipfile

import numpy as np

from .sunset_sources import OUT, CACHE, old_sources
from .sunset_check import records

BUILD = Path('build')
HERE = Path(__file__).parent


def raw_archive():
    archived = {k: v for k, v in old_sources() if k.startswith('tbl')}
    sources = json.loads((OUT/'sources.json').read_text())
    with zipfile.ZipFile(BUILD/'sunset-sources.zip', 'w', compression=zipfile.ZIP_DEFLATED,
                         compresslevel=4) as archive:
        archive.write(OUT/'sources.json', 'sources.json')
        for key, info in sources.items():
            if not info['sha256']:
                continue
            data = archived[key] if key in archived else (CACHE/key).read_bytes()
            if hashlib.sha256(data).hexdigest() != info['sha256']:
                raise ValueError(key)
            archive.writestr(str(CACHE/key), data)


def report():
    data = json.loads((OUT/'results.json').read_text())
    series = defaultdict(list)
    with (OUT/'evenings.csv').open() as f:
        dates = {row['local_date_MST'] for row in csv.DictReader(f)}
    for row in records('table_mountain'):
        t = datetime.fromisoformat(row['utc_end'])
        key = (t-timedelta(hours=7, seconds=30)).date().isoformat()
        if key in dates and abs(float(row['h'])) <= 6:
            change = None
            if row['F0_nT'] and row['F1_nT']:
                change = round(abs(float(row['F0_nT'])-float(row['F1_nT'])), 2)
            series[key].append([t.strftime('%H:%M'), round(float(row['h']), 2),
                                float(row['diffuse']) if row['diffuse'] else None, change])
    spectra = defaultdict(list)
    for row in records('spectra'):
        h = float(row['h'])
        if row['trend'] == '-1' and -12 <= h < 12:
            key = row['site']+str(int(h//3)*3)
            spectra[key].append([float(row[str(i)]) for i in range(400, 701)])
    data['curves'] = {k: [float('%.6g' % x) for x in np.median(v, axis=0)] for k, v in spectra.items()}
    data['series'] = series
    page = (HERE/'sunset.html').read_text().replace('/*DATA*/', json.dumps(data, separators=(',', ':'),
                                                                          allow_nan=False))
    BUILD.mkdir(exist_ok=True)
    (BUILD/'sunset-report.html').write_text(page)
    files = sorted(p for p in OUT.iterdir() if p.suffix in ('.csv', '.json', '.gz', '.md'))
    (OUT/'sha256.txt').write_text(''.join(f'{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n'
                                          for p in files))
    with zipfile.ZipFile(BUILD/'sunset-study.zip', 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for path in [*files, OUT/'sha256.txt', *HERE.glob('sunset*.py'), HERE/'test_sunset.py',
                     HERE/'sunset.html', Path('astronomy/ephemeris.py')]:
            archive.write(path, path.resolve().relative_to(Path.cwd()))
        archive.write(BUILD/'sunset-report.html', 'sunset-report.html')


if __name__ == '__main__':
    raw_archive() if '--raw' in sys.argv else report()
