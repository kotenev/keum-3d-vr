"""Rebuild inputs for the emission tests from the NOAA station archives."""
from collections import Counter
import csv
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
import shutil
import zipfile
import numpy as np
from astronomy.ephemeris import horizontal, sun_equatorial

ROOT = Path('data/emission')
RAW = Path('build/emission')
STATIONS = {'PAL': 'Palmer', 'MCM': 'McMurdo', 'SPO': 'SPole'}
VOLUME = 'https://gml.noaa.gov/grad/antuvdata/products/ver2/vol_30/'
IGRA = 'https://www.ncei.noaa.gov/pub/data/igra/'


def sources():
    for path in sorted(RAW.iterdir()):
        key = path.name
        if key.startswith('CIE_'):
            url = 'https://files.cie.co.at/Publications-datasets/'+key
        elif key.startswith('ASTMG'):
            url = 'https://raw.githubusercontent.com/pvlib/pvlib-python/v0.11.1/pvlib/data/'+key
        elif key.startswith('angeo-'):
            url = 'https://angeo.copernicus.org/articles/30/885/2012/'+key
        elif key.startswith('igra'):
            url = IGRA + ('data/' if 'format' in key else '') + key
        elif key.endswith('data.txt.zip'):
            url = IGRA+'data/data-por/'+key
        elif key[:3] in STATIONS and '_v30.2_' in key:
            url = VOLUME+STATIONS[key[:3]]+('/Spectra/' if key.endswith('.zip') else '/DataProducts/')+key
        else:
            continue
        yield key, path, url
    spectral = json.loads(Path('data/sunset/sources.json').read_text())
    for site in ('CSSP','DRL'):
        key = site+'_spectra.csv'
        path = Path('build/sunset')/key
        if hashlib.sha256(path.read_bytes()).hexdigest() != spectral[key]['sha256']:
            raise ValueError(key)
        yield 'sunset_raw/'+key, path, spectral[key]['url']
    yield ('spectra_si.xlsx', Path('build/observations/spectra_si.xlsx'),
           'https://zenodo.org/records/7328594/files/spectra_si.xlsx?download=1')
    for key in ('angles.csv', 'sources.json'):
        yield 'sunset/'+key, Path('data/sunset')/key, 'data/sunset/'+key


def igramatches(key, block):
    # Height above the local surface by dry hypsometry, down to 250 hPa.
    p0 = t0 = z0 = prev = None
    depth = 0.
    for text in block:
        p = int(text[9:15])
        t = int(text[22:27])/10
        if not (25000 <= p <= 110000 and -100 <= t <= 60):
            continue
        z = int(text[16:21])
        if prev is None:
            if text[1:2] != b'1' or p <= 25000:
                continue
            p0, t0, z0 = p, t, z
        else:
            if p >= prev[0]:
                continue
            step = math.log(prev[0]/p)
            if step > .31:
                return None
            depth += 287.05/9.80665*(273.15+(prev[1]+t)/2)*step
        prev = (p, t)
        if p == 25000:
            return [*key, p0, t0, t, round(depth, 2), z-z0 if min(z, z0) > -1000 else '']
    return None


def sondes(count):
    for path in sorted(RAW.glob('*-data.txt.zip')):
        with zipfile.ZipFile(path) as archive, archive.open(archive.namelist()[0]) as stream:
            for header in stream:
                if not header.startswith(b'#'):
                    continue
                year = int(header[13:17])
                if 1990 <= year <= 2024:
                    site = header[1:12].decode()
                    count[site+'_total'] += 1
                    block = [next(stream) for _ in range(int(header[32:36]))]
                    key = [site, header[13:26].decode().replace(' ', '-')]
                    row = igramatches(key, block)
                    if row:
                        count[site+'_used'] += 1
                        yield row


def noaa(count):
    expected = [str(w).encode()+b'.0' for w in range(400, 601)]
    for site in STATIONS:
        with (RAW/f'{site}_v30.2_flags.csv').open() as f:
            flags = {v['Filename']: v for v in csv.DictReader(f)}
        seen = set()
        for path in sorted(RAW.glob(f'{site}*zip')):
            with zipfile.ZipFile(path) as archive:
                for key in sorted(archive.namelist()):
                    count[site+'_total'] += 1
                    name = key[0]+'C'+key[2:]
                    if name in seen:
                        raise ValueError(key)
                    seen.add(name)
                    if name not in flags or flags[name]['Flags'].strip():
                        count[site+'_flagged'] += 1
                        continue
                    rows = [r.split(b',') for r in archive.read(key).splitlines()[-201:]]
                    if [v[0] for v in rows] != expected or not all(v[1] for v in rows):
                        count[site+'_missing'] += 1
                        continue
                    start, mid, stop = rows[0], rows[100], rows[-1]
                    if not (start[8] and mid[8] and stop[8] and mid[9]):
                        count[site+'_missing'] += 1
                        continue
                    h = 90-float(mid[8])
                    az = float(mid[9])
                    if site == 'SPO':
                        # The Antarctic pole has an annual, not daily, sunset.
                        setting = key[2:4] == '21'
                    else:
                        setting = az > 180
                    count[site+'_valid'] += 1
                    meas = [float(v[1]) for v in rows]
                    if not all(math.isfinite(x) and x > 0 for x in meas):
                        count[site+'_nonpositive'] += 1
                        continue
                    # Keep all twilight and adjacent daylight. Use a median
                    # reference from the original scans above 15 degrees separately.
                    if abs(h) <= 6 or h >= 15:
                        dt = datetime.strptime(key[2:4]+key[-3:], '%y%j')
                        yield [site, key, dt.date().isoformat(), int(setting), round(h, 3),
                               round(90-float(start[8]), 3), round(90-float(stop[8]), 3),
                               az, float(mid[7]), *[v[1].decode() for v in rows]]
        if seen != set(flags):
            raise ValueError((site, len(seen), len(flags)))


def store(name, columns, rows):
    with (ROOT/name).open('wb') as buf, gzip.GzipFile(filename='', fileobj=buf, mode='wb',
                                                     compresslevel=5, mtime=0) as gz:
        with io.TextIOWrapper(gz, encoding='ascii') as f:
            w = csv.writer(f, lineterminator='\n')
            w.writerow(columns.split())
            w.writerows(rows)


def broadband():
    import openpyxl
    book = openpyxl.load_workbook('build/observations/spectra_si.xlsx', read_only=True, data_only=True)
    for weather, n, d in [('sunny', 165, '2021-09-22'), ('cloudy', 124, '2021-12-08')]:
        sheet = list(book[weather+'360_780'].values)
        if len(sheet) != n*6:
            raise ValueError(weather)
        for i, row in enumerate(sheet):
            axis = ('z+', 'z-', 'x+', 'x-', 'y+', 'y-')[i % 6]
            group = 'late' if i//6 >= n-12 else 'day' if n//4 <= i//6 < n*3//4 else 'other'
            yield ['Delft', weather+str(i//6), d, axis, group, '', '', *row[40:341]]
    for site, lat, lon in [('CSSP', 41.6646, -77.8125), ('DRL', 39.95, -75.19)]:
        with open('build/sunset/'+site+'_spectra.csv') as f:
            times = next(f).strip().rstrip(',').split(',')
            values = np.loadtxt(f, delimiter=',', usecols=None)
        for i, time in enumerate(times):
            t = datetime.strptime(time, '%d-%b-%Y %H:%M:%S')
            utc = (t + timedelta(hours=4)).replace(tzinfo=timezone.utc)
            h, az = horizontal(*sun_equatorial(utc), utc, lat, lon)
            # A and B have different wavelength ranges. Preserve a same-instrument
            # reference for twilight, using availability of the 340 nm channel.
            suffix = 'A' if np.isfinite(values[64, i]) else 'B'
            group = ('day' if h > 6 else 'late' if az > 180 else 'morning') + suffix
            yield [site, utc.isoformat()[:19], t.date().isoformat(), 'z+', group, round(h, 6),
                   values[1, i], *values[124:425, i]]


def main():
    ROOT.mkdir(exist_ok=True, parents=True)
    table = {}
    for key, path, url in sources():
        with path.open('rb') as f:
            table[key] = dict(url=url, size=path.stat().st_size, sha256=hashlib.file_digest(f, 'sha256').hexdigest())
    (ROOT/'source_index.json').write_text(json.dumps(table, indent=2)+'\n')
    for key in ('CIE_sle_photopic.csv', 'CIE_sle_photopic.csv_metadata.json', 'ASTMG173.csv'):
        shutil.copyfile(RAW/key, ROOT/key)
    store('broadband.csv.gz', 'site key date axis group h h_source '+
          ' '.join(map(str, range(400, 701))), broadband())
    count = Counter()
    store('soundings.csv.gz', 'site nominal_YMDH P0_Pa T0_C T250_C dry_height_m reported_diff_m', sondes(count))
    print(count, flush=True)
    store('antarctic.csv.gz', 'site key date setting h500 h400 h600 az500 utc_hour500 '+
          ' '.join(map(str, range(400, 601))), noaa(count))
    print(count)
    (ROOT/'coverage.json').write_text(json.dumps(count, indent=2)+'\n')


if __name__ == '__main__':
    main()
