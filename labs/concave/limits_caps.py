"""Simultaneous-station test and an explicit anisotropic ray-metric counterexample."""
import csv
from functools import lru_cache
import gzip
from itertools import combinations
import json
import math
from collections import defaultdict

import numpy as np
from .limits_geometry import OUT, R, A, interval

AU = 149597870.7
L = math.log(R/A)
DEPTH = R-A
K = (AU-R-DEPTH)/DEPTH**2


def virtual_radius(x):
    return R+x+K*x*x


def inverse_depth(rho):
    return 2*(rho-R)/(1+np.sqrt(1+4*K*(rho-R)))


def projected_ceiling(phi, min_ratio):
    return np.sqrt(1-min_ratio**2*phi**2/(L**2+phi**2))


@lru_cache(maxsize=None)
def upper_sum(separation, slack_deg=0., horizon_deg=0.):
    # Both terms are decreasing. On every interval evaluate each at its own
    # favourable endpoint; this is an upper bound, not a sampled maximum.
    beta = max(0., separation-math.radians(slack_deg))
    m = math.cos(math.radians(horizon_deg))
    grid = np.linspace(0, beta, 16385)
    v = projected_ceiling(grid[:-1], m)
    return float((v+v[::-1]).max())+1.e-10


def make_groups():
    groups = defaultdict(list)
    margins = []
    with gzip.open(OUT/'blocks.csv.gz', 'rt') as f:
        for r in csv.DictReader(f):
            lat, lon = map(math.radians, [float(r['lat']), float(r['lon'])])
            axis = np.array([math.cos(lat)*math.cos(lon), math.cos(lat)*math.sin(lon), math.sin(lat)])
            w = np.array([float(r['d'+str(i)]) for i in range(1,6)])
            g, d = float(r['ghi']), float(r['dhi'])
            bounds = [interval(g,d,w.mean(),s) for s in (1., 1.5)]
            groups[r['utc']].append((r['site'], axis, w/w.sum(), bounds[0][0], bounds[1][0]))
            ref = float(r['reference'])
            margins.append(min(ref-bounds[0][0],bounds[0][1]-ref))
    return groups, np.array(margins)


def calculate():
    groups, margins = make_groups()
    all_pairs = []
    for stamp, rows in groups.items():
        for a,b in combinations(rows,2):
            sep = math.acos(np.clip(a[1]@b[1],-1,1))
            tv = float(abs(a[2]-b[2]).sum()/2)
            cap = upper_sum(sep)
            # If sin elevations add to <= C, unequal weights can add
            # at most 2*TV from the parts outside their common mass.
            limit = (1-tv)*cap+2*tv
            relaxed = (1-tv)*upper_sum(sep, 1., 1.) + 2*tv
            low = a[3]+b[3]
            all_pairs.append([stamp,a[0],b[0],math.degrees(sep),a[3],b[3],tv,limit,low-limit,
                              low-relaxed,a[4]+b[4]-limit])
    all_pairs.sort(key=lambda t:-t[8])
    violations = [row for row in all_pairs if row[8] > 1e-8]
    with (OUT/'caps.csv').open('w') as stream:
        writer=csv.writer(stream, lineterminator='\n')
        writer.writerow(['utc','site1','site2','sep_deg','min1','min2','tv','cap','excess','relaxed','wider_errors'])
        writer.writerows(violations)
    parallax_bound = 2*R/(AU-R)
    return dict(pairs=len(all_pairs), violations=len(violations),
                timestamps=len(set(v[0] for v in violations)), largest=all_pairs[0],
                relaxed=sum(int(v[9]>1e-8) for v in all_pairs),
                wider=sum(int(v[10]>1e-8) for v in all_pairs),
                mapping=dict(depth=DEPTH, k=K, radial=1+2*K*DEPTH, transverse=AU/A,
                             radial_9km=1+2*K*9, radial_mean=(AU-R)/DEPTH, parallax_bound=parallax_bound,
                             margin=float(margins.min()), certified=int((margins>=parallax_bound+1e-8).sum())))


if __name__ == '__main__':
    report = calculate()
    print(report)
    (OUT/'caps.json').write_text(json.dumps(report,indent=2)+'\n')
