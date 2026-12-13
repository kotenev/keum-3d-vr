"""One fixed orbit per body. Recompute held-out tests from local, hashed tables."""
import argparse
from collections import defaultdict
import csv
from datetime import datetime
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
import zipfile

import numpy as np
from scipy.optimize import least_squares

from astronomy.ephemeris import horizontal, sun_equatorial
from experiments.concavity.acquire import ROOT
from research_tools.atmosphere_surfrad import parse_surfrad
from .lunar_check import C, OBSERVER, ORBIT, calculate, round_trip
from .prepare_observations import TARGET, laser_inputs, laser_time

OUTPUT = Path('demos/joint-data.mjs')
SUN = 6371 * 23 / 29
SPLIT = 2016
MOON_DAY = 24 + 50/60  # model period, hours, deliberately rounded


def table(name):
    raw = gzip.decompress((TARGET / name).read_bytes())
    if hashlib.sha256(raw).hexdigest() != json.loads((TARGET / "hashes.json").read_bytes())[name]:
        raise ValueError(name)
    return list(csv.reader(io.StringIO(raw.decode())))[1:]


def verify(folder):
    hashes = json.loads((ROOT / "manifest.json").read_bytes())
    for name in ('blocks.csv', 'sources.json', 'design.json', 'surfrad.zip'):
        path = folder / name
        if hashlib.sha256(path.read_bytes()).hexdigest() != hashes[str(path)]:
            raise ValueError(path)


def coefficients(lat, lon, tilt):
    # Three.SphereGeometry: Greenwich on +X, east toward -Z, north on +Y.
    lat, lon = np.radians(lat), np.radians(lon)
    return (np.cos(lat)*np.cos(lon),
            np.sin(lat)*np.sin(tilt) - np.cos(lat)*np.sin(lon)*np.cos(tilt))


class Day:
    def __init__(self, folder):
        verify(folder)
        with (folder / 'blocks.csv').open() as f:
            self.rows = list(csv.DictReader(f))
        def values(key):
            return np.array([float(r[key]) for r in self.rows])
        self.observed = values('observed')
        self.reference = values('exterior')
        self.lower, self.upper = values('lower'), values('upper')
        self.dni = values('dni')
        self.epochs = [r['utc'][:19] for r in self.rows]
        time = np.array([datetime.fromisoformat(r['utc']).timestamp() % 86400 for r in self.rows])
        self.phase = time / 86400 * 360
        phase = np.radians(self.phase[:, None] + np.arange(-2, 3) / 4)
        a, b = coefficients(values('lat')[:, None], values('lon')[:, None], .08)
        self.x = a*np.cos(phase) + b*np.sin(phase)
        self.y = b*np.cos(phase) - a*np.sin(phase)
        with zipfile.ZipFile(folder / 'surfrad.zip') as archive:
            daily = {name: archive.read(name).splitlines() for name in archive.namelist()}
        self.weights = np.array([[float(daily[r['file']][int(r['first_line'])-1+j].split()[12])
                                  for j in range(5)] for r in self.rows])
        if not np.allclose(self.weights.mean(1), self.dni):
            raise ValueError('Mismatch with raw five-minute windows')
        self.weights /= self.weights.sum(1, keepdims=True)

    def predict(self, params):
        phase, bend = map(np.radians, params)
        dot = self.x*np.cos(phase) + self.y*np.sin(phase)
        h = np.arctan2(OBSERVER - SUN*dot, SUN*np.sqrt(np.maximum(0, 1-dot*dot)))
        return (np.maximum(0, np.sin(h-bend))*self.weights).sum(1)

    def permissible_bends(self, phase):
        # The weighted direct signal is monotone in the bend. Store interval
        # endpoints for the browser so changing the slider never refits a phase.
        def crossing(threshold, lower):
            left, right = np.full(len(self.rows), -1.), np.full(len(self.rows), 61.)
            for _ in range(32):
                mid = (left + right) / 2
                value = self.predict((phase, mid[:, None]))
                above = value > threshold if lower else value >= threshold
                left, right = np.where(above, mid, left), np.where(above, right, mid)
            return (left + right) / 2
        return np.column_stack((crossing(self.upper, True), crossing(self.lower, False))).round(7).tolist()

    def error(self, params):
        return self.dni*(self.predict(params) - self.observed)

    def score(self, params):
        prediction = self.predict(params)
        rejected = (prediction < self.lower) | (prediction > self.upper)
        error = abs(self.error(params))
        ref = abs(self.dni*(self.reference-self.observed))
        sites = np.array([r['site'] for r in self.rows])
        def stats(mask):
            return dict(n=int(mask.sum()), rejected=int(rejected[mask].sum()),
                        mae=round(float(error[mask].mean()), 3), reference=round(float(ref[mask].mean()), 3))
        return dict(all=stats(sites != ''), sites={k: stats(sites == k) for k in sorted(set(sites))})


def solar_test():
    train, test = Day(ROOT), Day(ROOT / 'holdout')
    # Fit on 2024 only. Multiple starts address the periodic phase coordinate.
    fits = [least_squares(train.error, [p, 25], bounds=([-np.inf, 0], [np.inf, 60]))
            for p in range(0, 360, 30)]
    phase, bend = min(fits, key=lambda fit: fit.cost).x
    params = round(float(phase % 360), 4), round(float(bend), 4)
    predicted = test.predict(params)
    by_time = defaultdict(list)
    for i, row in enumerate(test.rows):
        by_time[test.epochs[i]].append([row['site'], round(float(test.dni[i]*test.observed[i]), 2),
            round(float(test.dni[i]*predicted[i]), 2), round(float(test.dni[i]*test.reference[i]), 2),
            int(test.lower[i] <= predicted[i] <= test.upper[i])])
    groups = [[utc, sorted(by_time[utc])] for utc in sorted(by_time)]
    multi = [v for _, v in groups if len(v) > 1]
    # Same station and clock on different days. Bound the full effect of
    # unequal direct-flux weights over +/- two one-minute samples.
    guard = SUN/(OBSERVER-SUN)*math.radians(.5)
    times = defaultdict(list)
    for row in test.rows:
        times[row['site'], row['utc'][11:19]].append((float(row['lower'])-guard, float(row['upper'])+guard))
    repeat = [v for v in times.values() if len(v)>1]
    conflict = sum(max(a for a, _ in v) > min(b for _, b in v) for v in repeat)
    return dict(repeated=len(repeat), conflicts=conflict, phase=params[0], bend=params[1], train=train.score(params), test=test.score(params),
                simultaneous=len(multi), failed=sum(any(not row[4] for row in group) for group in multi),
                ranges=test.permissible_bends(params[0]), frames=groups)


def lunar_test(bend):
    records = laser_inputs()
    de = table('de421.csv.gz')
    if len(records) != len(de) or any(row[2:23] != v[0] or row[37] != v[1] for row, v in zip(records, de)):
        raise ValueError('Laser time or reflector mismatch')
    direct = np.array([round_trip(r) for r in records])
    reference = np.array([float(a)+float(b) for _, _, a, b in de])
    error = (reference-direct)*C*500
    years = np.array([int(r[2:6]) for r in records])
    ids = np.array([int(r[37]) for r in records])
    train = years < SPLIT
    # Deliberately generous alternative: a constant multiplier for ALL delays,
    # including a free phase of the lunar circle. Both frozen before 2016.
    epoch = datetime.fromisoformat('2000-01-01T00:00:00+00:00')
    f = np.array([(laser_time(r)-epoch).total_seconds() + int(r[14:23])%10**7/1e7
                  for r in records]) * 2*np.pi / (MOON_DAY*3600)
    a, b = coefficients(32.7804, -105.8204, .34)
    delta = math.radians(bend)
    factor = delta/math.sin(delta) if delta else 1
    def times(params):
        p, multiplier = params
        u = a*np.cos(f+p)+b*np.sin(f+p)
        d = np.sqrt(OBSERVER**2+ORBIT**2-2*OBSERVER*ORBIT*u)
        return 2*d/C*factor*multiplier
    fits = [least_squares(lambda x: (times(x)-direct)[train], [p, 45], bounds=([-np.inf, 1], np.inf))
            for p in np.arange(0, 2*np.pi, np.pi/4)]
    best = min(fits, key=lambda fit: fit.cost).x
    corrected = times(best)
    raw_limit = calculate()['apollo']['directLimit']*factor
    def stats(mask):
        return dict(n=int(mask.sum()), maeM=round(float(abs(error[mask]).mean()), 3),
                    p95M=round(float(np.percentile(abs(error[mask]), 95)), 3),
                    delayMaeMs=round(float(abs(corrected[mask]-direct[mask]).mean()*1000), 3))
    return dict(periodHours=MOON_DAY, all=stats(years > 0), train=stats(train), test=stats(~train),
                reflectors=[stats(ids == j) for j in range(5)], limit=round(raw_limit, 7),
                spread=round(float(np.ptp(direct)), 7), excluded=int((direct > raw_limit).sum()), multiplier=round(float(best[1]), 6),
                minFactor=round(float(direct.min()/raw_limit), 3),
                phase=round(math.degrees(float(best[0])) % 360, 6),
                year=[[int(y), *stats(years == y).values()] for y in sorted(set(years))])


def field_test():
    from datetime import timedelta
    data = table('bou.csv.gz')
    field = {datetime.fromisoformat(r[0] + '+00:00'): float(r[1]) for r in data if r[1]}
    electric = sum(int(r[4]) for r in data)
    pairs = []
    attempted = 0
    for folder in (ROOT, ROOT/'holdout'):
        sources = json.loads((folder/'design.json').read_text())['sources']
        hashes = json.loads((folder/'sources.json').read_text())
        with zipfile.ZipFile(folder/'surfrad.zip') as archive:
            for name, src in sorted(sources.items()):
                if src['site'] != 'tbl':
                    continue
                day = parse_surfrad(archive.read(name), source_uri=src['url'], expected_sha256=hashes[name])
                for row in day['records']:
                    flux = row['values']['diffuse']
                    if row['qc']['diffuse'] or flux is None:
                        continue
                    t = datetime.fromisoformat(row['time']['midpoint_utc'])
                    h, az = horizontal(*sun_equatorial(t), t, 40.125, -105.237)
                    if az <= 180 or abs(h) > 6:
                        continue
                    attempted += 1
                    start, end = t - timedelta(seconds=30), t + timedelta(seconds=30)
                    if start in field and end in field:
                        bands = [row['values'][k] if row['qc'][k] == 0 else None for k in ('par', 'uvb')]
                        pairs.append((t.isoformat()[:19], h, flux, field[end], abs(field[end]-field[start]), *bands))
    h, y, b, change = np.array([row[1:5] for row in pairs]).T
    train = np.array([row[0].startswith('2024') for row in pairs])
    if train.all() or not train.any():
        raise ValueError('No matched holdout or calibration data')
    def predict(columns):
        x = np.column_stack(columns)
        return x @ np.linalg.lstsq(x[train], y[train], rcond=None)[0]
    baseline = [np.ones_like(h), h, h*h]
    simple, extended = predict(baseline), predict(baseline + [change])
    def mae(pred):
        return round(float(np.mean(abs(pred[~train]-y[~train]))), 4)
    bands = {}
    for i, key in enumerate(('par','uvb'), start=5):
        signal = np.array([p[i] for p in pairs], dtype=float)
        ok = np.isfinite(signal)
        def band_error(cols):
            x = np.column_stack(cols)
            coef = np.linalg.lstsq(x[train & ok], signal[train & ok], rcond=None)[0]
            use = ok & ~train
            return round(float(np.mean(abs(signal[use] - x[use] @ coef))), 6) if use.any() and (train & ok).any() else None
        bands[key] = dict(train=int((train & ok).sum()), test=int((~train & ok).sum()),
                          baseline=band_error(baseline), magnetic=band_error(baseline+[change]))
    return dict(bands=bands, attempted=attempted, paired=len(pairs), electric=electric,
                train=int(train.sum()), test=int((~train).sum()), low=float(b.min()), high=float(b.max()),
                dates=sorted({p[0][:10] for p in pairs}), baseline=mae(simple), magnetic=mae(extended),
                samples=[[stamp, round(alt, 4), flux, f, round(df, 2), round(float(a), 3), round(float(c), 3), par, uvb]
                         for (stamp, alt, flux, f, df, par, uvb), a, c in zip(pairs, simple, extended)])


def spectra_test():
    rows = table('zenith.csv.gz')
    results = {}
    for sky in ('sunny', 'cloudy'):
        series = np.array([r[2:] for r in rows if r[0] == sky], dtype=float)
        # Z+ from the last 12 five-minute scans. Combine before taking ratios.
        def describe(block):
            mean = np.mean(block, axis=0)
            def contrast(nm):
                i = nm - 360
                base = (mean[i-7:i-4].mean()+mean[i+5:i+8].mean())/2
                return round(100*float(mean[i-1:i+2].mean()/base-1), 3)
            return dict(green=contrast(558), red=contrast(630),
                        spectrum=[float(f'{v:.7g}') for v in mean])
        mid = len(series)//2
        results[sky] = dict(n=len(series), middle=describe(series[mid-6:mid+6]), late=describe(series[-12:]))
    return results


def module():
    solar = solar_test()
    laser, magnetic, spectra = lunar_test(solar['bend']), field_test(), spectra_test()
    print('Solar', solar['repeated'], solar['conflicts'], solar['phase'], solar['bend'], solar['test']['all'], solar['failed'])
    print('Laser', laser['test'], laser['limit'], laser['multiplier'])
    print('Fields', {k: v for k, v in magnetic.items() if k != 'samples'})
    print('Spectra', [(name, d['late']['green'], d['late']['red']) for name, d in spectra.items()])
    output = dict(solar=solar, laser=laser, magnetic=magnetic, spectra=spectra)
    return '// python -m labs.concave.joint_check\nexport const checks = ' + json.dumps(
        output, allow_nan=False, separators=(',', ':')) + ';\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    if parser.parse_args().check:
        if OUTPUT.read_text() != module():
            raise SystemExit('Rebuild joint-data.mjs')
    else:
        OUTPUT.write_text(module())
