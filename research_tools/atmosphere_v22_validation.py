"""Numerical estimates and auditable observation statistics, without fitting.

GCI describes a conditional leading-error estimate; it does not prove that the
physical model is correct. Block bootstrap intervals describe variability among
supplied blocks, not instrument calibration uncertainty or universal coverage.
NASA reference: https://www.grc.nasa.gov/www/wind/valid/tutorial/spatconv.html
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from datetime import datetime, timedelta
import hashlib
import math
import numbers
from pathlib import Path
import random
import re
import statistics

SHA256 = re.compile(r"[0-9a-f]{64}\Z")


def _number(value, label):
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"{label}: finite real number required (not boolean)")
    try:
        value = float(value)
    except (ValueError, OverflowError) as exc:
        raise ValueError(f"{label}: finite real number required") from exc
    if not math.isfinite(value):
        raise ValueError(f"{label}: finite real number required")
    return value


def _array(value, label):
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{label}: array required")
    return [_number(v, label) for v in value]


def convergence(h, q, tolerance=0.01):
    """Equally refined spacings, coarse to fine; preserve the three-grid API.

    ``accepted`` means only that this conditional GCI estimate meets tolerance.
    Four or more grids additionally require consistent consecutive orders. Very
    small differences and refinement ratios cannot identify an observed order.
    """
    h, q = _array(h, "spacing"), _array(q, "quantity")
    tolerance = _number(tolerance, "tolerance")
    if len(h) != len(q) or len(h) < 3 or not 0 < tolerance < 1:
        raise ValueError("at least three matching grids and 0 < tolerance < 1 required")
    if h[-1] <= 0 or any(a <= b for a, b in zip(h, h[1:])):
        raise ValueError("positive strictly decreasing spacings required")
    ratios = [math.log(a) - math.log(b) for a, b in zip(h, h[1:])]
    if not all(math.isclose(ratios[0], ratio, rel_tol=1e-8, abs_tol=1e-14) for ratio in ratios):
        raise ValueError("equal refinement ratio required")
    result = {"accepted": False, "order": None, "gci": None, "extrapolated": None,
              "status": "insufficient_evidence", "reason": None,
              "orders": [], "order_consistency_checked": len(h) >= 4,
              "asymptotic_convergence_established": False,
              "observational_validation": False, "rigorous_error_bound": False}
    def insufficient(reason):
        return dict(result, reason=reason)
    if ratios[0] < math.log(1.1):
        return insufficient("refinement_ratio_below_1.1")
    differences = [a-b for a, b in zip(q, q[1:])]
    scale = max(map(abs, q))
    noise = max(64 * math.ulp(scale), 1e-12 * scale)
    result["difference_noise_floor"] = noise
    if any(not math.isfinite(d) for d in differences):
        return insufficient("difference_overflow")
    if any(abs(d) <= noise for d in differences):
        return insufficient("differences_unresolved_above_noise_floor")
    if any(math.copysign(1, d) != math.copysign(1, differences[0]) for d in differences):
        return insufficient("oscillatory_sequence")
    orders = [(math.log(abs(a))-math.log(abs(b)))/ratios[0]
              for a, b in zip(differences, differences[1:])]
    result["orders"] = orders
    if any(not 0.001 <= p <= 10 for p in orders):
        return insufficient("observed_order_outside_declared_range")
    if len(orders) > 1 and (max(orders)-min(orders))/max(orders) > .25:
        return insufficient("inconsistent_observed_orders")
    if abs(q[-1]) <= noise:
        return insufficient("finest_value_too_small_for_relative_gci")
    try:
        correction = -differences[-1]/math.expm1(orders[-1]*ratios[-1])
        extrapolated = q[-1]+correction
        gci = 1.25*abs(correction/q[-1])
    except (OverflowError, ZeroDivisionError):
        return insufficient("ill_conditioned_extrapolation")
    if not all(math.isfinite(v) for v in (correction, extrapolated, gci)):
        return insufficient("nonfinite_extrapolation")
    return dict(result, status="conditional_estimate", reason="conditional_gci_within_tolerance" if gci <= tolerance else "conditional_gci_above_tolerance",
                order=orders[-1], gci=gci, extrapolated=extrapolated,
                accepted=gci <= tolerance,
                acceptance_scope="conditional numerical estimate only; not a physical validation")


def _pairs(pairs):
    try:
        rows = list(pairs)
    except TypeError as exc:
        raise ValueError("observation/prediction pairs required") from exc
    if not rows:
        raise ValueError("nonempty observation/prediction pairs required")
    output = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 2:
            raise ValueError("each pair must have exactly two numbers")
        o, p = (_number(v, "pair") for v in row)
        if not math.isfinite(p-o):
            raise ValueError("residual overflow")
        output.append((o, p))
    return output


def metrics(pairs):
    """Bias, MAE and RMSE in supplied units; no acceptance threshold implied."""
    errors = [p-o for o, p in _pairs(pairs)]
    scale = max(map(abs, errors))
    # Scaling the squared errors avoids an unnecessary overflow at ~1e154.
    rmse = scale*math.sqrt(statistics.fmean((e/scale)**2 for e in errors)) if scale else 0.
    bias = scale*statistics.fmean(e/scale for e in errors) if scale else 0.
    mae = scale*statistics.fmean(abs(e)/scale for e in errors) if scale else 0.
    return {"n": len(errors), "bias": bias,
            "mae": mae, "rmse": rmse,
            "observational_validation": False}


def block_bootstrap(pairs, blocks, *, resamples=2000, confidence=.95, seed=20261209):
    """Resample complete declared blocks; retain within-block correlation.

    Blocks should represent independent sampling units, e.g. a UTC date across
    all stations. Independence between blocks is an assumption, not established
    by this procedure. The estimator is sample-weighted, also with unequal blocks.
    """
    rows = _pairs(pairs)
    if not isinstance(blocks, (list, tuple)) or len(blocks) != len(rows):
        raise ValueError("one explicit block ID per pair required")
    if any(not isinstance(b, str) or not b.strip() for b in blocks):
        raise ValueError("nonempty string block IDs required")
    if type(resamples) is not int or not 100 <= resamples <= 100000:
        raise ValueError("resamples must be an integer in [100, 100000]")
    if type(seed) is not int:
        raise ValueError("seed must be an integer")
    confidence = _number(confidence, "confidence")
    if not .5 < confidence < 1:
        raise ValueError("confidence must be in (.5, 1)")
    grouped = defaultdict(list)
    for row, block in zip(rows, blocks):
        grouped[block].append(row)
    names = sorted(grouped)
    report = {"estimate": metrics(rows), "block_count": len(names),
              "block_sizes": {name: len(grouped[name]) for name in names},
              "confidence": confidence, "resamples": resamples, "seed": seed,
              "method": "whole-block percentile bootstrap; sample-weighted metrics",
              "status": "insufficient_independent_blocks", "intervals": None,
              "block_independence_verified": False,
              "includes_measurement_calibration_uncertainty": False,
              "observational_validation": False}
    if len(names) < 2:
        return report
    rng = random.Random(seed)
    samples = {key: [] for key in ("bias", "mae", "rmse")}
    for _ in range(resamples):
        sample = [row for _ in names for row in grouped[rng.choice(names)]]
        current = metrics(sample)
        for key in samples:
            samples[key].append(current[key])
    def quantile(values, probability):
        values = sorted(values)
        index = probability*(len(values)-1)
        lo = math.floor(index)
        hi = math.ceil(index)
        return values[lo]+(index-lo)*(values[hi]-values[lo])
    alpha = (1-confidence)/2
    report["status"] = "computed_conditional_intervals"
    report["intervals"] = {key: [quantile(values, alpha), quantile(values, 1-alpha)]
                           for key, values in samples.items()}
    report["small_block_count"] = len(names) < 10
    return report


def _utc(value):
    if not isinstance(value, str):
        raise ValueError("explicit UTC timestamp required")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("invalid timestamp") from exc
    if parsed.utcoffset() != timedelta(0):
        raise ValueError("timestamps must explicitly use UTC")
    return parsed


def matched_metrics(records, *, resamples=2000, seed=20261209):
    """Enforce common quantity, units, band, response and observation interval.

    Each record contains observed/model dictionaries with ``value``, ``station``,
    ``start_utc``, ``end_utc``, ``sampling``, ``quantity``, ``units``, ``band_nm``,
    ``response_id`` and ``source_sha256``. A model snapshot cannot masquerade as
    an interval mean. This checks declarations, not the truth of their provenance.
    """
    if not isinstance(records, (list, tuple)) or not records:
        raise ValueError("nonempty matched records required")
    pairs, blocks, identities = [], [], set()
    common = None
    for record in records:
        if not isinstance(record, Mapping) or set(record) != {"observed", "model"}:
            raise ValueError("record needs exactly observed and model")
        sides = [record[k] for k in ("observed", "model")]
        for side in sides:
            if not isinstance(side, Mapping):
                raise ValueError("observation/model objects required")
            for field in ("station", "quantity", "units", "response_id"):
                if not isinstance(side.get(field), str) or not side[field].strip():
                    raise ValueError(f"{field} required")
            if side.get("sampling") != "interval_average":
                raise ValueError("matched intervals require interval_average, not a snapshot")
            start, end = _utc(side.get("start_utc")), _utc(side.get("end_utc"))
            if end <= start:
                raise ValueError("positive observation interval required")
            band = _array(side.get("band_nm"), "band_nm")
            if len(band) != 2 or not 0 < band[0] < band[1]:
                raise ValueError("positive increasing two-edge band required")
            if not isinstance(side.get("source_sha256"), str) or not SHA256.fullmatch(side["source_sha256"]):
                raise ValueError("explicit source SHA-256 required")
        left, right = sides
        for field in ("station", "quantity", "units", "band_nm", "response_id"):
            if left[field] != right[field]:
                raise ValueError(f"observation/model {field} mismatch")
        if any(_utc(left[k]) != _utc(right[k]) for k in ("start_utc", "end_utc")):
            raise ValueError("observation/model averaging interval mismatch")
        signature = tuple(left[k] for k in ("quantity", "units", "response_id"))+(tuple(left["band_nm"]),)
        if common is not None and signature != common:
            raise ValueError("cannot pool unlike quantities, bands, units or responses")
        common = signature
        identity = (left["station"], _utc(left["start_utc"]), _utc(left["end_utc"]))
        if identity in identities:
            raise ValueError("duplicate observation interval")
        identities.add(identity)
        pairs.append((_number(left.get("value"), "observed"), _number(right.get("value"), "model")))
        blocks.append(_utc(left["end_utc"]).date().isoformat())
    previous_end = {}
    for station, start, end in sorted(identities):
        if station in previous_end and start < previous_end[station]:
            raise ValueError("overlapping observation intervals at the same station")
        previous_end[station] = end
    report = block_bootstrap(pairs, blocks, resamples=resamples, seed=seed)
    report.update(quantity=common[0], units=common[1], response_id=common[2], band_nm=list(common[3]),
                  grouping="UTC interval-end date across all stations",
                  declarations_matched=True, independent_input_conditions_verified=False,
                  scientific_gate_passed=None)
    return report


def clear_candidate(dni, dhi, ghi, zenith_deg, qc_ok, *, min_ghi, max_diffuse, max_closure):
    """Predeclared screening thresholds; not proof of cloud-free conditions."""
    min_ghi, max_diffuse, max_closure = (_number(v, "screen threshold") for v in (min_ghi, max_diffuse, max_closure))
    if not (min_ghi > 0 and 0 <= max_diffuse <= 1 and 0 <= max_closure <= 1):
        raise ValueError("invalid screening thresholds")
    if type(qc_ok) is not bool:
        raise ValueError("qc_ok must be an explicit Boolean")
    try:
        dni, dhi, ghi, zenith_deg = (_number(v, "screen measurement") for v in (dni, dhi, ghi, zenith_deg))
    except ValueError:
        return False
    if not qc_ok or min(dni, dhi, ghi) < 0 or ghi < min_ghi or not 0 <= zenith_deg < 90:
        return False
    total = dni*math.cos(math.radians(zenith_deg))+dhi
    return (math.isfinite(total) and total > 0 and dhi/total <= max_diffuse
            and abs(total-ghi)/ghi <= max_closure)


def verify_sha256(path, expected):
    if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
        raise ValueError("64 hexadecimal SHA-256 characters required")
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b""):
            digest.update(chunk)
    return digest.hexdigest() == expected.lower()


def energy_residual(incoming, reflected, transmitted, absorbed):
    values = [_number(v, "flux") for v in (incoming, reflected, transmitted, absorbed)]
    if min(values) < 0 or values[0] == 0:
        raise ValueError("nonnegative finite fluxes and positive input required")
    # Normalize before adding to avoid overflow of otherwise finite balances.
    result = 1.-math.fsum(v/values[0] for v in values[1:])
    if not math.isfinite(result):
        raise ValueError("energy residual overflow")
    return result
