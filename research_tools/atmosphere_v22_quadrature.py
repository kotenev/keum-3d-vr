"""Exact products of two piecewise-linear spectra on their merged native knots.

The quadratic product is integrated analytically. Unresolved data structure,
transport errors and measurement uncertainty remain outside this operation.
"""
from bisect import bisect_right
from math import isfinite, fsum
import numbers


def _vector(values, name):
    try:
        result = list(values)
    except TypeError as exc:
        raise ValueError(name + ' must be a numeric vector') from exc
    if len(result) < 2 or any(isinstance(v, bool) or not isinstance(v, numbers.Real)
                              or not isfinite(v) for v in result):
        raise ValueError(name + ' must contain finite real numbers, not booleans')
    return result


def integrate_product(x, a, y, b, *, interval=None):
    """Integrate on common support, or require complete coverage of an interval.

    Partial overlap is disclosed in the result. Supplying ``interval=(lo,hi)``
    requires both spectra to cover the full requested band; no extrapolation or
    zero filling is performed. This is exact only for linear input functions.
    """
    x, a, y, b = [_vector(v, name) for v, name in
                  ((x, 'first grid'), (a, 'first spectrum'), (y, 'second grid'), (b, 'second spectrum'))]
    for grid, values in ((x, a), (y, b)):
        if len(grid) != len(values):
            raise ValueError('Grid and spectrum shapes differ')
        if any(v < 0 for v in values) or any(t <= s for s, t in zip(grid, grid[1:])):
            raise ValueError('Spectra must be nonnegative and grids strictly increasing')
    lo, hi = max(x[0], y[0]), min(x[-1], y[-1])
    if interval is not None:
        band = _vector(interval, 'interval')
        if len(band) != 2 or not band[0] < band[1]:
            raise ValueError('Interval must contain exactly two ascending endpoints')
        if lo > band[0] or hi < band[1]:
            raise ValueError('Both spectra must cover the complete requested interval')
        lo, hi = band
    if hi <= lo:
        raise ValueError('No overlapping support')
    knots = sorted({lo, hi} | {v for v in (*x, *y) if lo < v < hi})

    def interp(g, v, t):
        i = min(len(g)-2, bisect_right(g, t)-1)
        fraction = (t-g[i])/(g[i+1]-g[i])
        return (1-fraction)*v[i] + fraction*v[i+1]

    terms = []
    for left, right in zip(knots, knots[1:]):
        al, ar = interp(x, a, left), interp(x, a, right)
        bl, br = interp(y, b, left), interp(y, b, right)
        term = (right-left)*(al*bl/3 + al*br/6 + ar*bl/6 + ar*br/3)
        if not isfinite(term):
            raise ValueError('Spectral product exceeds finite floating-point range')
        terms.append(term)
    try:
        integral = fsum(terms)
    except OverflowError as exc:
        raise ValueError('Integrated spectrum exceeds finite floating-point range') from exc
    return {'integral': integral, 'intervals': len(terms), 'support': [lo, hi],
            'input_supports': [[x[0], x[-1]], [y[0], y[-1]]],
            'full_input_support_matched': x[0] == y[0] and x[-1] == y[-1],
            'requested_interval_complete': interval is not None,
            'representation': 'piecewise_linear', 'coupled_solver_validated': False}
