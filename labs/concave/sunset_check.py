"""Reproduce the sunset tables offline with NumPy. Dates are the sampling units."""
from datetime import datetime, timedelta
import csv
import gzip
import json
import math

import numpy as np

from .sunset_sources import OUT

PHASE = 2.1223
BEND = 33.071


def records(name):
    with gzip.open(OUT/(name+'.csv.gz'), 'rt') as f:
        yield from csv.DictReader(f)


def number(x):
    return float(x) if x else np.nan


def straight(lat, lon, seconds):
    """Direction of chord relative to the inward zenith convention, in degrees above horizon."""
    p = math.radians(PHASE+seconds/240)
    lat, lon = map(math.radians, [lat, lon])
    u = (math.cos(lat)*math.cos(lon)*math.cos(p) +
         (math.sin(lat)*math.sin(.08)-math.cos(lat)*math.sin(lon)*math.cos(.08))*math.sin(p))
    a = 6371*23/29
    return math.degrees(math.atan2(6370.998-a*u, a*math.sqrt(max(0, 1-u*u))))


def r(x):
    return round(float(x), 6)


def evaluate(days, target, base, extra, split, mask, raw=None):
    """Paired MAE on the same held-out minutes. Bootstrap complete test days."""
    x = np.column_stack(base)
    z = np.column_stack([x, *extra])
    valid = mask & np.isfinite(target) & np.isfinite(z).all(axis=1)
    train, test = valid & (days < split), valid & (days >= split)
    unique, inverse = np.unique(days[test], return_inverse=True)
    if not train.any() or not len(unique):
        raise ValueError('empty training or test set')
    def fit(mat):
        coef = np.linalg.lstsq(mat[train], target[train], rcond=None)[0]
        return abs(target[test]-mat[test] @ coef)
    a, b = fit(x), fit(z)
    gains = np.bincount(inverse, weights=a-b)
    counts = np.bincount(inverse)
    idx = np.random.default_rng(20261213).integers(len(unique), size=(3000, len(unique)))
    interval = np.percentile(gains[idx].sum(1)/counts[idx].sum(1), [2.5, 97.5])
    result = dict(train=int(train.sum()), train_days=len(np.unique(days[train])), test=int(test.sum()),
                  test_days=len(unique), baseline=r(a.mean()), extended=r(b.mean()), gain=r((a-b).mean()),
                  low=r(interval[0]), high=r(interval[1]))
    if raw is not None:
        result['fixed_mae'] = r(abs(target[test]-raw).mean())
    return result


def sail():
    rows = list(records('sail'))
    days = np.array([v['utc'][:10] for v in rows])
    h, az, light, vis, e1, e2, selected = [
        np.array([number(v[k]) for v in rows])
        for k in ('h', 'az', 'in_Wm2', 'visibility_m', 'E1_Vm', 'E2_Vm', 'selected')]
    evening = az > 180
    paired = evening & np.isfinite(light+e1) & (abs(h) <= 6)
    result = dict(paired=int(paired.sum()), below=int((paired & (h < 0)).sum()))
    for label, mask in [('evening', evening), ('selected', evening & (selected == 1)), ('morning', ~evening)]:
        use = mask & (h >= 0) & (h <= 6) & (vis > 0) & np.isfinite(e1+e2)
        base = [np.ones_like(h), h, h*h, np.log(vis), h*np.log(vis)]
        result[label] = {sensor: evaluate(days, light, base, [field], '2020-04-01', use)
                         for sensor, field in [('E1', e1), ('E2', e2)]}
    return result


def colorado():
    rows = list(records('table_mountain'))
    day = []
    time = []
    geom = []
    for row in rows:
        t = datetime.fromisoformat(row['utc_end']) - timedelta(seconds=30)
        day.append((t-timedelta(hours=7)).date().isoformat())
        seconds = t.hour*3600+t.minute*60+t.second
        time.append((t-datetime(2022, 1, 1)).total_seconds())
        geom.append(straight(float(row['lat']), float(row['lon']), seconds))
    days = np.array(day)
    time = np.array(time)
    geom = np.array(geom)
    h, light, temp, rh, wind, pressure, f0, f1, ghi, dni = [
        np.array([number(v[k]) for v in rows])
        for k in ('h', 'diffuse', 'T_C', 'RH', 'wind', 'pressure', 'F0_nT', 'F1_nT', 'ghi', 'dni')]
    df = abs(f1-f0)
    twilight = abs(h) <= 6
    one = np.ones_like(h)
    basic = [one, h, h*h]
    phase = time*2*np.pi/(365.2425*86400)
    weather = basic + [h**3, np.sin(phase), np.cos(phase), temp, rh, pressure, wind, h*rh]
    extended = [df, (f0+f1)/2-51000]
    split = '2024-01-01'
    optical = twilight & np.isfinite(light)
    valid = optical & np.isfinite(df)
    result = dict(optical=int(optical.sum()), paired=int(valid.sum()), days=len(np.unique(days[valid])),
                  simple=evaluate(days, light, basic, [df], split, twilight),
                  weather=evaluate(days, light, weather, extended, split, twilight),
                  after=evaluate(days, light, weather, extended, split, twilight & (h < 0)))
    # Require direct beam stability and contiguous observations on both sides.
    stable = np.ones(len(dni), dtype=bool)
    for lag in (-1, 1):
        stable &= (time-np.roll(time, lag) == lag*60) & (abs(dni-np.roll(dni, lag)) <= .05*dni)
    ratio = (ghi-light)/np.where(dni >= 300, dni, np.nan)
    angle = np.degrees(np.arcsin(np.where(abs(ratio) <= 1, ratio, np.nan)))
    bend = geom-angle
    use = stable & (h >= 3) & (h <= 12) & np.isfinite(bend+df)
    result['bend'] = evaluate(days, bend, [one], extended, split, use, BEND)
    result['bend_weather'] = evaluate(days, bend, weather, extended, split, use)
    test = use & (days >= split)
    result['bend'].update(percentiles=[r(v) for v in np.percentile(bend[test], [5, 50, 95])],
                          ephemeris_mae=r(abs(angle[test]-h[test]).mean()))
    with (OUT/'angles.csv').open('w') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(['utc_end', 'height_flux', 'height_chord', 'bend_required', 'abs_dF_nT'])
        for i in np.flatnonzero(use):
            writer.writerow([rows[i]['utc_end'], r(angle[i]), r(geom[i]), r(bend[i]), r(df[i])])
    daily = []
    ids = np.flatnonzero(valid)
    for group in np.split(ids, np.flatnonzero(days[ids[1:]] != days[ids[:-1]])+1):
        near = group[abs(h[group]) <= 1]
        if len(near) >= 6 and len(group) >= 45:
            daily.append([days[group[0]], len(group), r(np.mean(df[group])), r(max(df[group])),
                          r(np.mean(light[near])), r(np.mean(geom[near]))])
    with (OUT/'evenings.csv').open('w') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(['local_date_MST', 'n', 'mean_abs_dF_nT', 'max_abs_dF_nT', 'diffuse_pm1deg', 'chord_pm1deg'])
        writer.writerows(daily)
    threshold = np.percentile([x[2] for x in daily if x[0] < split], 90)
    result['threshold'] = r(threshold)
    result['top'] = sorted(daily, key=lambda x: -x[2])[:10]
    for label, disturbed in [('active', True), ('quiet', False)]:
        subset = [x[4] for x in daily if (x[2] >= threshold) == disturbed and x[0] >= split]
        result[label] = dict(days=len(subset), median=r(np.median(subset)))
    result['by_height'] = [[k+.5, int(mask.sum()), r(np.mean(light[mask]))] for k in range(-6, 6)
                           if np.any(mask := valid & (days >= split) & (h >= k) & (h < k+1))]
    return result


def spectral():
    rows = list(records('spectra'))
    result = {}
    matched = []
    with (OUT/'bands.csv').open('w') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(['site', 'time_source', 'session', 'h', 'red_Wm2', 'blue_Wm2',
                         'contrast558', 'contrast630', 'contrast636', 'utc', 'FRD_abs_dF_nT', 'h_source'])
        for site in ('CSSP', 'DRL'):
            evening = [v for v in rows if v['site'] == site and v['trend'] == '-1']
            for start in range(-12, 12, 3):
                group = [v for v in evening if start <= float(v['h']) < start+3]
                bands = []
                for v in group:
                    y = np.array([number(v[str(i)]) for i in range(400, 701)])
                    if not np.isfinite(y).all():
                        continue
                    red, blue = (np.sum((a[1:]+a[:-1])/2) for a in (y[200:], y[:101]))
                    if min(red, blue) <= 0:
                        continue
                    contrast = []
                    for line in (558, 630, 636):
                        i = line-400
                        continuum = (y[i-3:i-1].mean()+y[i+2:i+4].mean())/2
                        contrast.append(y[i]/continuum-1 if continuum > 0 else np.nan)
                    bands.append([red, blue, *contrast])
                    df = abs(number(v['FRD1_nT'])-number(v['FRD0_nT']))
                    matched.append([site, v['time_source'][:11], float(v['h']), float(v['h_source']), df,
                                    red, blue, *contrast])
                    writer.writerow([site, v['time_source'], v['session'], v['h'], red, blue, *contrast,
                                     v['utc'], r(df), v['h_source']])
                if bands:
                    medians = np.nanmedian(bands, axis=0)
                    result.setdefault(site, []).append([start, len(bands), *map(float, medians)])
    result['regional'] = {}
    for site in ('CSSP', 'DRL'):
        sample = [v for v in matched if v[0] == site]
        h, hs, df, red, blue, *contrasts = np.array([v[2:] for v in sample]).T
        date = np.array([v[1] for v in sample])
        mask = (h >= -6) & (h < 0) & np.isfinite(df)
        stats = dict(scans=len(sample), paired=int(np.isfinite(df).sum()),
                     offset=r(np.median(h-hs)), twilight=int(mask.sum()), dates=len(np.unique(date[mask])),
                     red_median=r(np.median(red[mask])),
                     red_source=r(np.median(red[(hs >= -6) & (hs < 0)])))
        # Exploratory partial correlations after removing a separate linear trend per evening.
        correlations = []
        shift_p = []
        signs = []
        for y in contrasts:
            parts = []
            for d in np.unique(date[mask]):
                use = mask & (date == d) & np.isfinite(y)
                if use.sum() < 5:
                    continue
                x = np.column_stack([np.ones(use.sum()), h[use]])
                z = np.column_stack([y[use], df[use]])
                parts.append(z-x@np.linalg.lstsq(x, z, rcond=None)[0])
            pairs = np.vstack(parts)
            correlations.append(r(np.corrcoef(pairs.T)[0, 1]))
            # Rotate the geomagnetic sequence within each evening, preserving serial structure.
            draws = np.zeros(9999)
            rng = np.random.default_rng(20261213)
            for block in parts:
                cross = [block[:, 0] @ np.roll(block[:, 1], j) for j in range(len(block))]
                draws += rng.choice(cross, len(draws))
            signs.append(sum(int(b[:, 0] @ b[:, 1] < 0) for b in parts))
            obs = pairs[:, 0] @ pairs[:, 1]
            shift_p.append((1+int(np.sum(abs(draws) >= abs(obs)-1e-14)))/10000)
        stats.update(corr=correlations, shift_p=shift_p, negative_days=signs, usable_days=len(parts))
        result['regional'][site] = stats
    return result


def physics():
    # Uniform brightness over a hemisphere, single emission line, no extinction.
    line = 300*1e10/4*6.62607015e-34*299792458/(630e-9)
    # Cold plasma, weak dispersion. Avoid evaluating 1 - sqrt(1 - x) by subtraction.
    scenario = []
    for mhz in (2, 3, 8, 10, 20):
        x = (mhz*1e6*630e-9/299792458)**2
        dn = x/(1+math.sqrt(1-x))
        scenario.append([mhz, dn, math.degrees(dn*10000)])
    return dict(line300_Wm2=line, plasma=scenario,
                minimum_chord=math.degrees(math.acos((6371*23/29)/6370.998)))


def main():
    report = dict(sail=sail(), colorado=colorado(), spectra=spectral(), physics=physics())
    (OUT/'results.json').write_text(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2)+'\n')


if __name__ == '__main__':
    main()
