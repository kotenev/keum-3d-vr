"""Sensitivity of the 50% claim to a constrained residual and a power budget."""
import csv
import json
from collections import defaultdict

import numpy as np
from scipy.optimize import linprog

from .emission_check import load, weighted
from .limits_spectra import OUT, WEIGHT, palace


def minimum_boost(y, matrix, reference):
    # x is a vector of fractional lux contributions, b limits x relative to
    # normalised PALACE. Scaling b by observed/reference lux gives the gain.
    p = reference/reference.sum()
    n = len(p)
    a = np.vstack((np.c_[matrix/y[:, None], np.zeros(len(y))], np.c_[np.eye(n), -p]))
    res = linprog(np.r_[np.zeros(n), 1.], A_ub=a, b_ub=np.r_[np.ones(len(y)), np.zeros(n)],
                  A_eq=[np.r_[np.ones(n), 0.]], b_eq=[.5], method='highs')
    if res.status == 2:
        return None
    if not res.success:
        raise ValueError(res.message)
    assert np.max(matrix@res.x[:n]/y) < 1.000001 and abs(sum(res.x[:n])-.5) < 1e-6
    return res.x[-1]/reference.sum()


def linear_hats(w, spacing):
    knots = np.arange(w[0], w[-1]+spacing, spacing)
    return np.maximum(0, 1-abs(w[:, None]-knots)/spacing)


def target_error(y, sun, extra, weight):
    # Minimise the worst relative per-channel mismatch, optionally requiring
    # at least half the modelled photopic response in the additive component.
    mat = np.column_stack((sun, extra))
    mat /= (weight@mat)[None, :]
    u = mat/y[:, None]
    a = np.c_[np.vstack((u, -u)), -np.ones(2*len(y))]
    b = np.r_[np.ones(len(y)), -np.ones(len(y))]
    cost = np.r_[np.zeros(mat.shape[1]), 1.]
    split = np.r_[np.ones(sun.shape[1]), -np.ones(extra.shape[1]), 0.]
    ans = linprog(cost, A_ub=np.vstack((a, split)), b_ub=np.r_[b, 0.], method='highs')
    if not ans.success:
        raise ValueError(ans.message)
    return ans.fun


def no_extra(y, sun, weight):
    u = (sun/(weight@sun)[None, :])/y[:, None]
    a = np.c_[np.vstack((u, -u)), -np.ones(2*len(y))]
    b = np.r_[np.ones(len(y)), -np.ones(len(y))]
    ans = linprog(np.r_[np.zeros(sun.shape[1]), 1.], A_ub=a, b_ub=b, method='highs')
    if not ans.success:
        raise ValueError(ans.message)
    return ans.fun


def selected(polar):
    wave, groups = load(polar)
    weight = weighted(wave, np.ones(len(wave)))
    for site, data in groups.items():
        if site.startswith('Delft'):
            continue  # no exposure timestamps to select by elevation
        samples = defaultdict(list)
        for key, date, is_day, h, v, device in data:
            if not is_day and h < 0:
                samples[date if site != 'SPO' else 'annual'].append((h, key, v, device))
        # One scan nearest -2 degrees per UTC date, or local date in Pennsylvania.
        # The South Pole series is a single seasonal sunset.
        for date, rows in samples.items():
            h, key, v, device = min(rows, key=lambda a: (abs(a[0]+2), a[1]))
            yield site, device, key, h, wave, weight, v/(v@weight), data


def daylight(data, device, weight):
    d = np.array([v[4] for v in data if v[2] and v[5] == device])
    return np.median(d/(d@weight)[:, None], axis=0)


def run():
    labels, model = palace(1)
    reference = (model@WEIGHT)[1:]
    reference = reference[reference > 1e-16]
    matrix = np.load(OUT/'proofs1.npz')['basis']
    measured = np.load(OUT/'observed.npz')['values']
    with (OUT/'spectra.csv').open() as f:
        rows = list(csv.DictReader(f))
    gains = []
    with (OUT/'boost.csv').open('w') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(['site','key','minimum_max_factor'])
        for row, y in zip(rows, measured, strict=True):
            lux = y@WEIGHT
            boost = minimum_boost(y/lux, matrix, reference)
            factor = None if boost is None else float(boost*lux)
            writer.writerow([row['site'], row['key'], factor])
            if row['h'] and float(row['h']) < 0 and factor is not None:
                gains.append(factor)
    print('Minimum multipliers', len(gains), np.percentile(gains, [0,50,100]), flush=True)
    stats = defaultdict(list)
    cache = {}
    with (OUT/'joint.csv').open('w') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(['site','key','h','spacing_nm','solar_error','half_smooth_error','half_palace_error'])
        for polar in (False, True):
            for site, device, key, h, w, weight, y, data in selected(polar):
                if (site, device) not in cache:
                    cache[site, device] = daylight(data, device, weight)
                shape = cache[site, device]
                species = matrix[:len(w)]
                species = species[:, species.max(0)>1e-12]
                for step in (20, 50):
                    basis = linear_hats(w, step)
                    sun = shape[:, None]*basis
                    errs = [no_extra(y, sun, weight), target_error(y, sun, basis, weight),
                            target_error(y, sun, species, weight)]
                    writer.writerow([site, key, h, step, *errs])
                    stats[site+str(step)].append(errs)
    report = dict(gain_count=len(gains), gain_percentiles=np.percentile(gains, [0,5,50,95,100]).tolist(), fit={})
    for key, vals in stats.items():
        a = np.array(vals)
        report['fit'][key] = dict(n=len(vals), median=np.median(a, axis=0).tolist(),
                                  within5=(a<=.05).sum(axis=0).tolist(),
                                  within10=(a<=.10).sum(axis=0).tolist(),
                                  within20=(a<=.20).sum(axis=0).tolist())
    (OUT/'joint.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')


if __name__ == '__main__':
    run()
