"""Upper envelopes and non-identifiability of additive light on the detector grid."""
import csv
import json

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import linprog

from .emission_check import LINES, load, near, weighted
from .limits_geometry import OUT

WAVE = np.arange(400, 701)
WEIGHT = weighted(WAVE, np.ones(301))
# For radiance in R/nm the conversion assumes a uniformly radiating hemisphere.
TO_POWER = 1e10/4 * 6.62607015e-34 * 299792458 / 1e-9


def envelope(y, k):
    """Greatest nonnegative additive spectrum with absolute log-slope <= k per nm."""
    x = k*np.arange(y.shape[-1])
    logy = np.log(y)
    left = x + np.minimum.accumulate(logy-x, axis=-1)
    right = np.minimum.accumulate((logy+x)[..., ::-1], axis=-1)[..., ::-1]-x
    return np.minimum(y, np.exp(np.minimum(left, right)))


def library():
    with np.load(OUT/'nightglow.npz') as data:
        w = data['wave']
        a = np.maximum(0., data['milli_R_nm']*.001)
    # Interpolate across the two missing integer wavelengths before convolution.
    grid = np.arange(395, 705.1, .5)
    interpolated = np.array([np.interp(grid, w, col) for col in a.T])
    power = interpolated*TO_POWER/grid
    return gaussian_filter1d(power, 2., axis=1)[:, 10:-10:2]


def palace(sigma):
    with np.load(OUT/'palace.npz') as data:
        w = data['wave']
        a = data['R_nm'].T*TO_POWER/w
        labels = data['labels'].tolist()
    filtered = gaussian_filter1d(a, sigma*10, axis=1)
    result = np.array([np.interp(WAVE, w, col) for col in filtered])
    return labels, result


def scaled_shape(y, model):
    # Unit photopic integral for both y and model.
    return 1/(model/y).max(axis=-1)


def best_library(y, templates):
    # Evaluate all independent single-template choices without the full 3D array.
    normalized = (templates/(templates @ WEIGHT)[:, None]).T.copy()
    scores, ids = [], []
    for chunk in np.array_split(y, 160):
        values = np.zeros((len(chunk), len(templates)))
        temp = np.empty_like(values)
        for ref, col in zip(normalized, (1/chunk).T, strict=True):
            np.multiply(ref, col[:, None], out=temp)
            np.maximum(values, temp, out=values)
        idx = np.argmin(values, axis=1)
        scores.extend(1/values[np.arange(len(chunk)), idx])
        ids.extend(idx+1)
    return np.array(scores), ids


def mix_upper(y, matrix):
    """Maximise additive light for freely rescaled nonnegative PALACE species.

    The dual supplies an independently testable upper bound, the primal a
    constructive decomposition. Rescale outward for rounding in the solver.
    """
    constraint = matrix/y[:, None]
    res = linprog(-np.ones(matrix.shape[1]), A_ub=constraint, b_ub=np.ones(len(y)), method='highs')
    if not res.success:
        raise ValueError(res.message)
    x = np.maximum(res.x, 0)
    x /= max(1., (constraint@x).max())
    dual = np.maximum(-res.ineqlin.marginals, 0)
    dual /= min(1., (constraint.T@dual).min())
    if not (0 <= dual.sum()-x.sum()+1e-10 <= 1e-6):
        raise ValueError('dual gap')
    return x, dual


def quantile(z):
    return [float(v) for v in np.percentile(z, [0, 5, 50, 95, 100])]


def main():
    wave, groups = load(False)
    assert np.array_equal(wave, WAVE)
    sample = [(s, row) for s, group in groups.items() for row in group if not row[2]]
    values = np.array([row[4] for s, row in sample])
    lux = values @ WEIGHT
    y = values/lux[:, None]
    masks = {
        'all': np.ones(len(sample), bool),
        'pa_after': np.array([row[3] < 0 for s, row in sample]),
        'pa_before': np.array([row[3] >= 0 for s, row in sample]),
        'delft': np.array([s.startswith('Delft') for s, row in sample])
    }
    # Limits for the four lines allowing incomplete capture and differential gain error.
    windows = near(wave, LINES, 10)
    fraction = y[:, windows] @ WEIGHT[windows]
    series = {'windows': fraction, 'error20': 1.2*fraction/(1.2*fraction+.8*(1-fraction))}
    for k in (0., .002, .005, .01, .02, .05):
        series[f'k{k:g}'] = envelope(y, k)@WEIGHT
    library_obs = library()
    sky_lux = library_obs@WEIGHT
    report = dict(templates=len(library_obs), uniform_lux=quantile(sky_lux))
    series['strongest_absolute'] = sky_lux.max()/lux
    series['best_shape'], ids = best_library(y, library_obs)
    print('Template comparisons complete', flush=True)
    for sigma in (1, 3, 6):
        labels, model = palace(sigma)
        total = model@WEIGHT
        active = np.where(total[1:] > 1e-16)[0]+1
        matrix = (model[active]/total[active, None]).T
        series[f'fixed{sigma}'] = scaled_shape(y, model[0]/total[0])
        x, dual = zip(*(mix_upper(v, matrix) for v in y))
        series[f'mix{sigma}'] = np.array(dual).sum(axis=1)
        np.savez_compressed(OUT/f'proofs{sigma}.npz', basis=matrix, labels=np.array(labels)[active],
                            coefficients=x, dual=dual)
        if sigma == 1:
            report.update(palace_lux=float(total[0]), active=[labels[i] for i in active])
    for key, m in masks.items():
        report[key] = dict(n=int(m.sum()), lux=quantile(lux[m]),
                           tests={k:dict(stats=quantile(a[m]), possible=int((a[m] >= .5).sum()))
                                  for k,a in series.items()})
    with (OUT/'spectra.csv').open('w') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(['site','key','date','h','lux','shape_column', *series])
        for i, (site, row) in enumerate(sample):
            writer.writerow([site, row[0], row[1], row[3] if np.isfinite(row[3]) else '', lux[i],
                             ids[i], *[a[i] for a in series.values()]])
    # Store every witness for the smoothness-only model and the complete observed inputs.
    np.savez_compressed(OUT/'observed.npz', wave=WAVE, values=values, weights=WEIGHT,
                        example=envelope(values, .01), sky_lux=sky_lux)
    (OUT/'spectral.json').write_text(json.dumps(report, allow_nan=False, indent=2)+'\n')


if __name__ == '__main__':
    main()
