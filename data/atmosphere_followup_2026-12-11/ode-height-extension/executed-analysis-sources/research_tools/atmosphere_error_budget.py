"""Read-only signed error diagnostics for nested atmospheric grids.

These are measured differences, not error bounds or acceptance criteria. All
columns are independently integrated from stored O3 fields with ``math.fsum``.
No solver, interpolation, normalization, or historical result is changed.
"""
from __future__ import annotations

from collections.abc import Mapping
import math
import numbers


SCHEMA = "keum.atmosphere-error-budget.v1"


def _number(value, name, *, nonnegative=True):
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(name + " must be a finite real number")
    try:
        value = float(value)
    except (ValueError, OverflowError) as exc:
        raise ValueError(name + " must be a finite real number") from exc
    if not math.isfinite(value) or (nonnegative and value < 0):
        raise ValueError(name + " must be finite" + (" and nonnegative" if nonnegative else ""))
    return value


def _vector(value, name, length=None):
    if not isinstance(value, (list, tuple)) or (length is not None and len(value) != length):
        raise ValueError(name + " must be a list or tuple of the expected length")
    return [_number(item, name + f"[{i}]") for i, item in enumerate(value)]


def _edges(value, name):
    edges = _vector(value, name)
    if len(edges) < 2 or any(a >= b for a, b in zip(edges, edges[1:])):
        raise ValueError(name + " must contain at least two strictly increasing nonnegative edges")
    return edges


def _sum(values, name):
    try:
        value = math.fsum(values)
    except (ValueError, OverflowError) as exc:
        raise ValueError(name + " overflows or contains a nonfinite contribution") from exc
    if not math.isfinite(value):
        raise ValueError(name + " overflows or contains a nonfinite contribution")
    return value


def _quotient(numerator, denominator, name):
    if denominator == 0:
        return None
    value = numerator / denominator
    if not math.isfinite(value):
        raise ValueError(name + " is not representable as a finite number")
    return value


def _read_result(result, label):
    if not isinstance(result, Mapping) or not isinstance(result.get("grid"), Mapping):
        raise ValueError(label + " must provide grid.z_edges_m")
    edges = _edges(result["grid"].get("z_edges_m"), label + ".grid.z_edges_m")
    fields = {}
    for output, field in (("initial", "initial_concentrations_m3"),
                          ("final", "concentrations_m3")):
        if not isinstance(result.get(field), Mapping):
            raise ValueError(label + " must provide " + field + ".O3")
        fields[output] = _vector(result[field].get("O3"), label + "." + field + ".O3",
                                 len(edges) - 1)
    fields["change_from_initial"] = [final - initial for initial, final in
                                     zip(fields["initial"], fields["final"])]
    return edges, fields


def _cell_terms(edges, density, common_edges):
    positions = {edge: i for i, edge in enumerate(edges)}
    groups = []
    for left, right in zip(common_edges, common_edges[1:]):
        contributions = []
        for i in range(positions[left], positions[right]):
            term = density[i] * (edges[i + 1] - edges[i])
            if not math.isfinite(term):
                raise ValueError("An integrated O3 column contribution is nonfinite")
            contributions.append(term)
        groups.append(contributions)
    return groups


def _budget(coarse_terms, fine_terms):
    coarse_columns = [_sum(cell, "Coarse O3 cell column") for cell in coarse_terms]
    fine_columns = [_sum(cell, "Fine O3 cell column") for cell in fine_terms]
    # Sum signed layer contributions directly: subtracting two separately rounded
    # large cell integrals can erase a small, resolved inter-grid difference.
    differences = [_sum([*coarse, *(-v for v in fine)], "Signed O3 cell difference")
                   for coarse, fine in zip(coarse_terms, fine_terms)]
    net = _sum(differences, "Net O3 column difference")
    l1 = _sum((abs(value) for value in differences), "L1 O3 cell difference")
    absolute_net = abs(net)
    return {
        "coarse_cell_columns_m2": coarse_columns,
        "fine_cell_columns_m2": fine_columns,
        "signed_coarse_minus_fine_m2": differences,
        "net_signed_difference_m2": net,
        "absolute_net_difference_m2": absolute_net,
        "l1_cell_difference_m2": l1,
        "cancellation_ratio_l1_over_abs_net": _quotient(l1, absolute_net, "Cancellation ratio"),
        "retained_fraction_abs_net_over_l1": _quotient(absolute_net, l1, "Retained fraction"),
    }


def common_grid_ozone_budget(coarse_result, fine_result, *, common_edges_m=None):
    """Integrate initial/final/O3-change differences on common nested cells.

    Inputs are decoded experiment JSON mappings with ``grid.z_edges_m`` and
    initial/final O3 concentration arrays. The fine grid must contain every
    coarse edge exactly; both grids must span the same domain. Optional common
    edges must be an exact subset of the coarse edges spanning that domain.
    Without them, the coarse grid is the common grid. Exact nesting avoids
    silently treating nearly coincident interfaces as identical.

    ``change_from_initial`` integrates each layer's final-minus-initial density
    before spatial aggregation. Every signed difference is coarse minus fine.
    A null ratio means its denominator is zero; it is not a convergence pass.
    Cancellation measures depend on the declared common-cell partition.
    """
    coarse_edges, coarse_fields = _read_result(coarse_result, "coarse_result")
    fine_edges, fine_fields = _read_result(fine_result, "fine_result")
    if (coarse_edges[0], coarse_edges[-1]) != (fine_edges[0], fine_edges[-1]):
        raise ValueError("Coarse and fine grids must span exactly the same domain")
    if not set(coarse_edges).issubset(fine_edges):
        raise ValueError("Fine grid must contain every coarse edge exactly")
    common = coarse_edges if common_edges_m is None else _edges(common_edges_m, "common_edges_m")
    if (common[0], common[-1]) != (coarse_edges[0], coarse_edges[-1]):
        raise ValueError("Common grid must span exactly the same domain")
    if not set(common).issubset(coarse_edges):
        raise ValueError("Every common edge must be an exact coarse-grid edge")
    report = {
        "schema": SCHEMA,
        "species": "O3",
        "comparison": "coarse minus fine",
        "difference_method": "math.fsum of signed layer column contributions in each common cell",
        "common_edges_m": list(common),
        "coarse_layers": len(coarse_edges) - 1,
        "fine_layers": len(fine_edges) - 1,
        "common_cells": len(common) - 1,
        "rigorous_error_bound": False,
        "convergence_established": False,
    }
    for field in ("initial", "final", "change_from_initial"):
        report[field] = _budget(_cell_terms(coarse_edges, coarse_fields[field], common),
                                _cell_terms(fine_edges, fine_fields[field], common))
    return report


def differential_temporal_change(coarse_grid_at_coarse_dt, fine_grid_at_coarse_dt,
                                 coarse_grid_at_fine_dt, fine_grid_at_fine_dt):
    """Separate common temporal shifts from change of the signed spatial gap.

    Four finite nonnegative scalar metric values are required. Temporal shifts
    are fine-dt minus coarse-dt; spatial gaps are coarse-grid minus fine-grid.
    No timestep, order, error bound, or tolerance is inferred from four values.
    The two algebraically equivalent difference-of-differences forms can differ
    by floating-point rounding; the residual and compensated four-term sum are
    therefore retained explicitly rather than forced to equality.
    """
    a, b, c, d = [_number(value, name) for name, value in (
        ("coarse_grid_at_coarse_dt", coarse_grid_at_coarse_dt),
        ("fine_grid_at_coarse_dt", fine_grid_at_coarse_dt),
        ("coarse_grid_at_fine_dt", coarse_grid_at_fine_dt),
        ("fine_grid_at_fine_dt", fine_grid_at_fine_dt))]
    gap_coarse = _sum((a, -b), "Coarse-dt spatial gap")
    gap_fine = _sum((c, -d), "Fine-dt spatial gap")
    shift_coarse = _sum((c, -a), "Coarse-grid temporal change")
    shift_fine = _sum((d, -b), "Fine-grid temporal change")
    differential = _sum((gap_fine, -gap_coarse), "Difference of differences")
    shift_difference = _sum((shift_coarse, -shift_fine), "Difference of temporal shifts")
    return {
        "signed_gap_at_coarse_dt": gap_coarse,
        "signed_gap_at_fine_dt": gap_fine,
        "coarse_grid_temporal_change": shift_coarse,
        "fine_grid_temporal_change": shift_fine,
        "difference_of_differences": differential,
        "grid_shift_difference": shift_difference,
        "absolute_differential_change": abs(differential),
        "compensated_four_value_difference": _sum((c, -d, -a, b), "Four-value difference"),
        "floating_point_identity_residual": _sum((differential, -shift_difference), "Identity residual"),
        "rigorous_error_bound": False,
    }
