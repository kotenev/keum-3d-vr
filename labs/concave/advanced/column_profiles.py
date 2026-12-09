"""Conservative projections of prescribed vertical number-density profiles.

These are integrations of the declared interpolants, not additional atmospheric
observations or an equilibrium calculation. The molecular/chemical solver still
uses one prescribed temperature at each cell centre.
"""
from __future__ import annotations

import math

import numpy as np


def _ascending_vector(value, name):
    result = np.asarray(value, dtype=float)
    if (result.ndim != 1 or len(result) < 2 or not np.isfinite(result).all()
            or not np.isfinite(np.diff(result)).all() or np.any(np.diff(result) <= 0)):
        raise ValueError(name + " must be a finite strictly increasing vector")
    return result


def log_linear_cell_means(native_heights_m, native_values, z_edges_m):
    """Average a positive, piecewise log-linear profile over every target cell.

    All native knots inside each cell participate. On a segment, the integral
    is its width times the logarithmic mean of its endpoint values. Evaluating
    the mean from the larger log value and ``-expm1(-abs(delta_log))`` is stable
    both near a constant profile and across large positive density contrasts.
    No values are extrapolated outside the supplied native support.
    """
    native = _ascending_vector(native_heights_m, "native_heights_m")
    edges = _ascending_vector(z_edges_m, "z_edges_m")
    values = np.asarray(native_values, dtype=float)
    if (values.shape != native.shape or not np.isfinite(values).all()
            or np.any(values <= 0)):
        raise ValueError("native_values must be positive finite values on the native grid")
    if edges[0] < native[0] or edges[-1] > native[-1]:
        raise ValueError("Target cells must lie within the native profile support")
    logs = np.log(values)
    means = []
    for lower, upper in zip(edges[:-1], edges[1:]):
        knots = np.r_[lower, native[(native > lower) & (native < upper)], upper]
        sampled_logs = np.interp(knots, native, logs)
        difference = np.abs(np.diff(sampled_logs))
        factor = np.ones_like(difference)
        np.divide(-np.expm1(-difference), difference, out=factor, where=difference > 0)
        segment_mean = np.exp(np.maximum(sampled_logs[:-1], sampled_logs[1:])) * factor
        # Dimensionless widths avoid an unnecessary overflow in a large
        # absolute integral when its finite cell mean remains representable.
        fractions = np.diff(knots) / (upper - lower)
        means.append(math.fsum(float(a * b) for a, b in zip(fractions, segment_mean)))
    result = np.asarray(means)
    if not np.isfinite(result).all() or np.any(result <= 0):
        raise ValueError("The averaged profile is outside the positive finite numerical domain")
    return result


def normalized_exponential_cell_means(z_edges_m, scale_height_m):
    """Return cell means of exp(-z/H) normalized to unit column integral.

    The normalization is over exactly the requested lower/upper boundaries.
    Subtracting the lower boundary before evaluating the exponential cancels
    its common factor and avoids overflow for an offset coordinate system.
    """
    edges = _ascending_vector(z_edges_m, "z_edges_m")
    scale = float(scale_height_m)
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("scale_height_m must be positive and finite")
    thickness = np.diff(edges)
    span = edges[-1] - edges[0]
    if not math.isfinite(float(span)):
        raise ValueError("The profile domain must have a finite span")
    normalization = -np.expm1(-span / scale)
    if normalization <= 0:
        raise ValueError("The profile domain is unresolved at the supplied scale height")
    column_fractions = (np.exp(-(edges[:-1] - edges[0]) / scale)
                        * (-np.expm1(-thickness / scale)) / normalization)
    result = column_fractions / thickness
    if not np.isfinite(result).all():
        raise ValueError("The normalized profile exceeds the finite numerical domain")
    return result
