"""Bounded source-aware UV transport grids for the pinned solar composite.

Each accepted segment is a line through native solar ordinates. The sum of
trapezoids of the absolute native-node error bounds the L1 energy error for
that piecewise-linear data representation. Greedy splitting is deterministic;
the bound is checked separately in every fixed photochemical band. This is
not a bound on atmospheric transfer, absorption, or photolysis errors.
"""
from __future__ import annotations

import hashlib
import heapq
import math
from functools import lru_cache

import numpy as np

from . import photodata

BAND_EDGES_NM = (120.5, 181., 200., 240., 280., 300., 340., 400.)
BREAKPOINTS_NM = (121.35, 122., 130., 135., 139., 145., 175.4, 177.7,
                  178.6, 180.2, 183., 185.06, 193., 195.06, 242.3, 260.,
                  305., 328., 340., 345.1, 350., 398.)
MAX_POINTS = 6000


def _numeric_vector(value, name, *, nonnegative=False):
    obj = np.asarray(value, dtype=object)
    if (obj.ndim != 1 or len(obj) < 2 or any(isinstance(v, (bool, np.bool_))
            or not isinstance(v, (int, float, np.number)) for v in obj)):
        raise ValueError(name + " must be a numeric vector")
    arr = np.asarray(value, float)
    if not np.isfinite(arr).all() or (nonnegative and np.any(arr < 0)):
        raise ValueError(name + " must be finite" + (" and nonnegative" if nonnegative else ""))
    return arr


def adaptive_nodes(native_wavelengths, native_energy, seed_nodes, *, relative_tolerance,
                   band_edges=BAND_EDGES_NM, max_points=MAX_POINTS):
    """Return source-protected nodes and an independently evaluable error bound.

    ``seed_nodes`` are always retained, protecting transport spacing and physics
    boundaries. Non-overlapping source coverage is rejected, never extrapolated.
    A zero-energy band is represented exactly. Reaching the point budget raises
    an error rather than returning an under-resolved grid with a success flag.
    """
    x = _numeric_vector(native_wavelengths, "source wavelengths")
    y = _numeric_vector(native_energy, "source energy", nonnegative=True)
    seeds = _numeric_vector(seed_nodes, "seed nodes")
    bands = _numeric_vector(band_edges, "band edges")
    for arr in (x, seeds, bands):
        if np.any(np.diff(arr) <= 0):
            raise ValueError("Source, seed and band grids must be strictly increasing")
    if y.shape != x.shape:
        raise ValueError("Source wavelengths and values must have equal shape")
    if (isinstance(relative_tolerance, bool) or not isinstance(relative_tolerance, (int, float))
            or not math.isfinite(relative_tolerance) or not 0 < relative_tolerance < 1):
        raise ValueError("Source tolerance must lie strictly between zero and one")
    if isinstance(max_points, bool) or not isinstance(max_points, int) or max_points < 2:
        raise ValueError("max_points must be an integer >= 2")
    if (bands[0] < x[0] or bands[-1] > x[-1] or seeds[0] > bands[0]
            or seeds[-1] < bands[-1]):
        raise ValueError("Source and seed grids must cover all requested bands")
    retained = set(seeds.tolist()) | set(bands.tolist())
    if len(retained) > max_points:
        raise ValueError("Seed grid exceeds source-adaptive resource bound")
    reports = []
    for lo, hi in zip(bands[:-1], bands[1:]):
        inside = sorted(v for v in retained if lo <= v <= hi)
        mesh = np.unique(np.r_[x[(x > lo) & (x < hi)], inside])
        energy = np.interp(mesh, x, y)
        reference = float(np.trapezoid(energy, mesh))

        def segment(i, j):
            if j == i + 1:
                return (0., i, j, None)
            xx = mesh[i:j+1]
            linear = energy[i] + (energy[j]-energy[i])*(xx-mesh[i])/(mesh[j]-mesh[i])
            deviation = np.abs(energy[i:j+1]-linear)
            # Both functions are linear on native cells; trapezoid(abs(error))
            # is exact without a sign crossing, conservative with a crossing.
            error = float(np.trapezoid(deviation, xx))
            widths = (xx[2:]-xx[:-2])/2
            split = i+1+int(np.argmax(deviation[1:-1]*widths))
            return (-error, i, j, split)

        index = [int(np.searchsorted(mesh, v)) for v in inside]
        heap = [segment(i, j) for i, j in zip(index[:-1], index[1:])]
        heapq.heapify(heap)
        limit = relative_tolerance*reference
        error = math.fsum(-item[0] for item in heap)
        while error > limit:
            minus_error, i, j, split = heapq.heappop(heap)
            if split is None or minus_error == 0:
                raise ArithmeticError("Source grid cannot meet its declared error budget")
            retained.add(float(mesh[split]))
            if len(retained) > max_points:
                raise ValueError("Source-adaptive grid exceeds resource bound; loosen source tolerance")
            left, right = segment(i, split), segment(split, j)
            heapq.heappush(heap, left)
            heapq.heappush(heap, right)
            # Summation from active intervals avoids accumulating cancellation
            # error across thousands of accepted/rejected splits.
            error = math.fsum(-item[0] for item in heap)
        # Re-evaluate the bound from the returned representation, independently
        # of queue book-keeping, and include all native knots in this check.
        selected = np.array(sorted(v for v in retained if lo <= v <= hi))
        restored = np.interp(mesh, selected, np.interp(selected, x, y))
        bound = float(np.trapezoid(np.abs(restored-energy), mesh))
        if bound > limit + 64*np.finfo(float).eps*max(reference, 1e-300):
            raise ArithmeticError("Returned source grid failed independent L1 verification")
        reports.append({"interval_nm": [float(lo), float(hi)],
                        "reference_energy_W_m2": reference,
                        "error_upper_bound_W_m2": bound,
                        "relative_error_upper_bound": 0. if reference == 0 else bound/reference,
                        "native_and_seed_points": len(mesh), "retained_points": len(selected)})
    return np.array(sorted(retained)), {
        "method": "greedy native-node splitting with per-band L1 energy bound",
        "relative_tolerance": relative_tolerance,
        "bands": reports,
        "point_count": len(retained), "point_limit": max_points,
        "all_source_band_bounds_passed": True,
        "error_scope": "Pinned piecewise-linear incident solar energy only; not atmospheric or photolysis convergence",
        "atmospheric_convergence_established": False,
    }


@lru_cache(maxsize=24)
def _protected_cached(seed_tuple, relative_tolerance):
    path = photodata.DATA/"solar_reference.json"
    raw = photodata._read("solar_reference.json")
    boundaries = np.array(BREAKPOINTS_NM)
    sides = np.r_[np.nextafter(boundaries, -np.inf), boundaries,
                  np.nextafter(boundaries, np.inf)]
    sides = sides[(sides >= BAND_EDGES_NM[0]) & (sides <= BAND_EDGES_NM[-1])]
    seeds = np.unique(np.r_[seed_tuple, sides, BAND_EDGES_NM])
    nodes, report = adaptive_nodes(raw["wavelengths_nm"], raw["solar_irradiance_W_m2_nm"],
                                  seeds, relative_tolerance=relative_tolerance)
    report["source_file_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    report["physics_boundaries_nm"] = list(BREAKPOINTS_NM)
    report["one_sided_physics_boundaries"] = True
    return nodes, report


def protected_solar_grid(seed_nodes, relative_tolerance):
    """Return independent copies; callers cannot mutate the cached evidence."""
    from copy import deepcopy
    nodes, report = _protected_cached(tuple(np.asarray(seed_nodes, float)), float(relative_tolerance))
    return nodes.copy(), deepcopy(report)
