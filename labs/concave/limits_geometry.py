"""Bounds for a scalar medium and a separate test of any repeatable daily response."""
from collections import defaultdict
import csv
import gzip
import json
import math
from pathlib import Path

import numpy as np

from .emission_check import R, A, n_air, required_n

OUT = Path('data/optical_limits')


def interval(g, d, direct, factor=1.):
    # All three instruments may independently differ from the reading. For each
    # sub-minute projection in [0,1] the direct measurement error enters at most once.
    e = factor*(60 + .05*(abs(g)+abs(d)+direct))
    delta = math.sin(math.radians(factor))
    return max(0., (g-d-e)/direct-delta), min(1., (g-d+e)/direct+delta)


def drift(gap, tv):
    """Minimum change of at least one of the five projections, after reweighting."""
    return np.maximum(0., gap-tv)/(1-tv)


def repeat(groups, factor, output=None):
    counts = defaultdict(int)
    by_site = defaultdict(lambda: defaultdict(int))
    largest = []
    for (site, clock), group in groups.items():
        n = len(group)
        counts['blocks'] += n
        counts['reference_outside'] += sum(not (r[1] <= r[4] <= r[2]) for r in group)
        if n < 2:
            continue
        counts['groups'] += 1
        counts['pairs'] += n*(n-1)//2
        by_site[site]['groups'] += 1
        lo, hi = np.array([(r[1], r[2]) for r in group]).T
        weights = np.array([r[3] for r in group])
        # Each pair occurs in one order only, with the larger lower limit first.
        i, j = np.nonzero(lo[:, None] > hi[None, :])
        if not len(i):
            continue
        tv = np.abs(weights[i]-weights[j]).sum(axis=1)/2
        gap = lo[i]-hi[j]
        change = drift(gap, tv)
        active = np.flatnonzero(change > 1e-10)
        if not len(active):
            continue
        counts['conflict_groups'] += 1
        counts['conflict_pairs'] += len(active)
        by_site[site]['conflict_groups'] += 1
        # A greedy disjoint subset certifies a lower bound. No claim of optimality.
        used = set()
        for k in active[np.argsort(-change[active], kind='stable')]:
            a, b = i[k], j[k]
            if a in used or b in used:
                continue
            used.update([a, b])
            angle = math.degrees(math.asin(min(1., change[k])))
            row = [site, clock, group[a][0], group[b][0], *[round(float(x), 9) for x in
                   (lo[a], hi[b], tv[k], change[k], angle)]]
            if len(used) == 2:
                largest.append(row)
            counts['disjoint'] += 1
            by_site[site]['disjoint'] += 1
            if output:
                output.writerow(row)
    result = dict(counts)
    result.update(factor=factor, sites={s:dict(x) for s,x in by_site.items()},
                  largest=sorted(largest, key=lambda row: -row[-1])[:5])
    return result


def repeat_test():
    groups = {scale:defaultdict(list) for scale in (1., 1.5, 2.)}
    years = defaultdict(int)
    with gzip.open(OUT/'blocks.csv.gz', 'rt') as f:
        for row in csv.DictReader(f):
            w = np.array([float(row['d'+str(j)]) for j in range(1, 6)])
            key = row['site'], row['utc'][11:]
            years[row['utc'][:4]] += 1
            for scale, bins in groups.items():
                low, high = interval(float(row['ghi']), float(row['dhi']), w.mean(), scale)
                if low > high:
                    raise ValueError(row)
                bins[key].append((row['utc'][:10], low, high, w/w.sum(), float(row['reference'])))
    with (OUT/'conflicts.csv').open('w') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(['site', 'time_utc', 'date_high', 'date_low', 'lower_high', 'upper_low',
                         'weight_tv', 'min_projection_change', 'min_angle_change_deg'])
        base = repeat(groups[1.], 1., writer)
    control = {k:[v for v in group if v[0].startswith('2025') and v[0] != '2025-01-01'] for k, group in groups[1.].items()}
    return dict(years=dict(years), base=base, holdout=repeat(control, 1.),
                sensitivity=[repeat(groups[f], f) for f in (1.5, 2.)])


def power_angle(p, h):
    # n/n0 = (R/r)^p throughout the cavity. Only monotonic inward propagation.
    q, length = p-1, math.log(R/A)
    angle = math.radians(h)
    if q == 0:
        return length/math.tan(angle) if h else math.inf
    return (math.acos(math.cos(angle)*math.exp(-q*length))-angle)/q


def atmosphere():
    with gzip.open('data/emission/soundings.csv.gz', 'rt') as f:
        values = list(csv.reader(f))[1:]
    p, t, t250, dz = np.array([v[2:6] for v in values], float).T
    n0, high = n_air(p, t), n_air(25000, t250)
    r = R-dz/1000
    need = required_n(0, r, n0)
    # Sensitivity: shorten layer by 20%, reduce surface refractivity by half,
    # triple upper refractivity, all in the direction favourable to passage.
    generous = required_n(0, R-.8*dz/1000, 1+(n0-1)/2) - (1+3*(high-1))
    with Path('data/sunset/angles.csv').open() as f:
        beams = [v for v in csv.DictReader(f) if v['utc_end'] >= '2024']
    angles = np.array([float(v['bend_required']) for v in beams])
    rays = np.array([float(v['height_flux']) for v in beams])
    # For isotropic n, d(n r x T)/ds = r x grad n. A path within radius R
    # must change angular momentum even for an arbitrary nonradial gradient.
    torque = np.cos(np.radians(rays))-A/R
    def pct(a):
        return [float(x) for x in np.percentile(a, [5, 50, 95])]
    return dict(n=len(n0), missing_min=float((need-high).min()),
                missing_median=float(np.median(need-high)), necessary_n=float(np.median(need)),
                favourable_min=float(generous.min()), favourable_pass=int(np.sum(generous<=0)),
                finite={str(h):int(np.sum(need*math.cos(math.radians(h)) <= high))
                        for h in (0, .27, 1, 2, 3, 4)},
                gradient_per_km=1/R, ratio=R/A, nrays=len(beams), angular_momentum=pct(torque),
                turning_rad=pct(np.minimum(np.pi/2, np.radians(angles))), angles=pct(angles),
                examples=[dict(p=p, orbit_n_ratio=(R/A)**p, span=math.degrees(power_angle(p, 0)))
                          for p in (1.1, 1.25, 1.5, 2., 3.)])


if __name__ == '__main__':
    report = dict(repeats=repeat_test(), air=atmosphere())
    (OUT/'geometry.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
