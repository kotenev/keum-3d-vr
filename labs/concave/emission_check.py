"""Offline, paired optical and geometric tests. No changes to the orbit or observation tables."""
from collections import defaultdict
import csv
import gzip
import json
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d

ROOT = Path('data/emission')
R = 6370.998
A = 6371 * 23 / 29
LINES = (427.8, 557.7, 630., 636.4)
EXTENDED = (*LINES, 589., 589.6, 648.2, 661.1)
V = np.loadtxt(ROOT/'CIE_sle_photopic.csv', delimiter=',')
AM0 = np.loadtxt(ROOT/'ASTMG173.csv', skiprows=2, delimiter=',')


def stats(v):
    return [float(f'{x:.7g}') for x in np.percentile(v, [5, 50, 95])]


def n_air(p, t):
    # First-order dry density scaling at 633 nm from the NIST table (20 C).
    return 1 + .0002718*(p/101325)*(293.15/(t+273.15))


def required_n(h, radius, n0):
    return n0*R*np.cos(np.deg2rad(h))/radius


def profile_test():
    with gzip.open(ROOT/'soundings.csv.gz', 'rt') as f:
        rows = list(csv.reader(f))[1:]
    sites = np.array([a[0] for a in rows])
    p, t, t250, dz, recorded = np.array([[float(v or 'nan') for v in a[2:]] for a in rows]).T
    n0 = n_air(p, t)
    n250 = n_air(25000, t250)
    needed = required_n(0, R-dz/1000, n0)
    angle = np.rad2deg(np.arccos(n250/needed))
    if not (np.all(dz > 0) and np.isfinite(angle).all()):
        raise ValueError('bad sounding')
    def describe(m):
        return dict(n=int(m.sum()), dz=stats(dz[m]), n0=stats(n0[m]), n250=stats(n250[m]),
                    need=stats(needed[m]), min_angle=stats(angle[m]),
                    horizon_possible=int((n250[m] >= needed[m]).sum()),
                    solar_need=stats(required_n(0, A, n0[m])))
    result = {site: describe(sites == site) for site in np.unique(sites)}
    result['all'] = describe(sites != '')
    ok = np.isfinite(recorded) & (recorded > 0)
    result['measured'] = dict(n=int(ok.sum()), height_diff=stats(dz[ok]-recorded[ok]),
                              possible=int((n250[ok] >= required_n(0, R-recorded[ok]/1000, n0[ok])).sum()))
    result['ideal'] = dict(height=float(np.degrees(np.arccos(A/R))), required=R/A)
    with open('data/sunset/angles.csv') as f:
        angles = [row for row in csv.DictReader(f) if row['utc_end'] >= '2024']
    h = np.array([float(v['height_flux']) for v in angles])
    result['beam'] = dict(n=len(h), need_ratio=stats(required_n(h, A, 1.)),
                          bend=stats([float(v['bend_required']) for v in angles]))
    return result


def near(wave, centers, width):
    return np.min(abs(wave[:, None]-np.array(centers)), axis=1) <= width


def weighted(wave, values):
    w = np.interp(wave, *V.T)
    w[[0, -1]] *= .5
    return values*w*683


def photometry(wave, values):
    """Trapezoid rule on a 1 nm grid. Overlapping windows counted once."""
    flux = weighted(wave, values)
    total = flux.sum(axis=1)
    def part(centers, width):
        return flux[:, near(wave, centers, width)].sum(axis=1)/total
    return total, part(LINES, 5), part(LINES, 10), part(EXTENDED, 5)


def solar_pattern(values):
    # The common 400–600 nm interval. Do not select points for their agreement.
    y = values[..., :201]
    return gaussian_filter1d(y, 1, axis=-1)/gaussian_filter1d(y, 6, axis=-1)-1


def pattern_test(values, daylight):
    w = np.arange(400, 601)
    use = (w >= 410) & (w <= 580) & ~near(w, LINES, 6)
    template = solar_pattern(np.interp(w, AM0[:, 0], AM0[:, 1]))
    def centered(a):
        return a-a.mean(axis=-1, keepdims=True)
    ref = centered(template[use])
    ref2 = ref @ ref
    def coefficient(y):
        return (y*ref).sum(axis=1)/ref2
    day = centered(solar_pattern(daylight)[:, use])
    norm = np.median(coefficient(day))
    night = centered(solar_pattern(values)[:, use])
    other = centered(np.roll(template, 10)[use])
    corr = (night*ref).sum(axis=1)/(np.linalg.norm(night, axis=1)*np.linalg.norm(ref))
    control = (night*other).sum(axis=1)/(np.linalg.norm(night, axis=1)*np.linalg.norm(other))
    # Positive control: replace half of the 400–600 nm irradiance with a
    # smooth version of that same daylight scan, preserving integrated power.
    smooth = gaussian_filter1d(daylight[:, :201], 6, axis=-1)
    smooth *= np.trapezoid(daylight[:, :201], axis=1)[:, None]/np.trapezoid(smooth, axis=1)[:, None]
    mix = (daylight[:, :201]+smooth)/2
    half = coefficient(centered(solar_pattern(mix)[:, use]))/norm
    return corr, control, coefficient(night)/norm, stats(half)


def load(polar):
    stations = defaultdict(list)
    path = 'antarctic.csv.gz' if polar else 'broadband.csv.gz'
    n = 9 if polar else 7
    with gzip.open(ROOT/path, 'rt') as f:
        reader = csv.reader(f)
        wave = np.array(next(reader)[n:], dtype=int)
        assert np.array_equal(wave, np.arange(400, 601 if polar else 701))
        for a in reader:
            if polar:
                site, key, d, setting, h, h1, h2 = a[:7]
                h = float(h)
                day, late = h >= 15, setting == '1' and -6 <= h <= 6
                device = site
            else:
                site, key, d, axis, group, h, _ = a[:7]
                if site == 'Delft':
                    site += '_'+axis
                h = float(h or 'nan')
                device = group[-1] if site in ('CSSP', 'DRL') else site
                day = group.startswith('day') and (device != 'A' or h <= 12)
                late = group.startswith('late') and (np.isnan(h) or abs(h) <= 6)
            if day or late:
                v = np.array(a[n:], dtype=float)
                if np.isfinite(v).all() and (v > 0).all():
                    stations[site].append((key, d, day, h, v*.01 if polar else v, device))
    return wave, stations


def spectral_test():
    results = {}
    curves = {}
    with (ROOT/'scan_metrics.csv').open('w') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(['site', 'key', 'date', 'h', 'device', 'band_max_nm', 'lux_band', 'fraction5',
                         'fraction10', 'expanded5', 'corr', 'shift10', 'relative_depth'])
        for polar in (False, True):
            wave, stations = load(polar)
            for site, data in stations.items():
                group = [v for v in data if not v[2]]
                dates = np.array([v[1] for v in group])
                h = np.array([v[3] for v in group])
                values = np.array([v[4] for v in group])
                flux, f5, f10, plus = photometry(wave, values)
                instruments = np.array([v[5] for v in group])
                corr, control, amp = np.empty((3, len(group)))
                reference = {}
                for device in np.unique(instruments):
                    idx = instruments == device
                    day = np.array([v[4] for v in data if v[2] and v[5] == device])
                    corr[idx], control[idx], amp[idx], half = pattern_test(values[idx], day)
                    reference[device] = dict(day=len(day), half=half, n=int(idx.sum()),
                                             after=int((idx & (h < 0)).sum()))
                for i, v in enumerate(group):
                    writer.writerow([site, v[0], v[1], h[i] if np.isfinite(h[i]) else '', instruments[i], wave[-1],
                                     *(f'{x[i]:.8g}' for x in [flux, f5, f10, plus, corr, control, amp])])
                def describe(m):
                    return dict(n=int(m.sum()), dates=len(set(dates[m])), lux=stats(flux[m]), f5=stats(f5[m]), f10=stats(f10[m]),
                                max5=float(max(f5[m])), max10=float(max(f10[m])), extended=stats(plus[m]),
                                over5=int((f5[m] >= .5).sum()), over10=int((f10[m] >= .5).sum()),
                                over_extended=int((plus[m] >= .5).sum()), corr=stats(corr[m]),
                                shifted=stats(control[m]), amplitude=stats(amp[m]))
                item = dict(reference=reference, all=describe(np.ones(len(h), bool)))
                if np.isfinite(h).all():
                    item.update(after=describe(h < 0), before=describe(h >= 0))
                results[site] = item
                mask = (h < 0) if np.isfinite(h).all() else np.ones(len(h), bool)
                curves[site] = [float(f'{x:.6g}') for x in np.median(values[mask], axis=0)]
    (ROOT/'curves.json').write_text(json.dumps(curves, separators=(',', ':'))+'\n')
    return results


def rayleigh_to_lux(wave, intensity):
    # Assumption: constant radiance over the entire upper hemisphere.
    return 683*np.interp(wave, *V.T)*intensity*1e10/4*6.62607015e-34*299792458/(wave*1e-9)


def main():
    report = dict(spectra=spectral_test(), geometry=profile_test())
    with (ROOT/'experiments.csv').open() as stream:
        obs = list(csv.DictReader(stream))
    report['experiment_lux'] = {str(w): float(rayleigh_to_lux(w, max(
        float(v['reported_R']) for v in obs if float(v['wavelength_nm']) == w)))
        for w in (630., 557.7, 427.8)}
    with (ROOT/'scan_metrics.csv').open() as stream:
        sample = list(csv.DictReader(stream))
    pa = [v for v in sample if v['site'] in ('CSSP','DRL') and float(v['h']) < 0]
    median = float(np.median([float(v['lux_band']) for v in pa]))
    report['pa'] = dict(n=len(pa), dates=len(set(v['date'] for v in pa)), median_lux=median,
                        required_R630=float(.5*median/rayleigh_to_lux(630., 1)))
    report['bands'] = {}
    for limit in (600, 700):
        rows = [v for v in sample if int(v['band_max_nm']) == limit]
        report['bands'][limit] = dict(n=len(rows), maximum={k:max(float(v[k]) for v in rows)
            for k in ('fraction5', 'fraction10', 'expanded5')})
    (ROOT/'results.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')


if __name__ == '__main__':
    main()
