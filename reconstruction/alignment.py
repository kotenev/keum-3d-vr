"""Replayable 2D least-squares alignment with separate validation points.

Pure Python arithmetic is mirrored by alignment.js for the local workbench.
Calibration points determine the model-to-source matrix. Validation points never
enter the fit. Passing these checks does not establish human review independence.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math

SCHEMA = 'keum.geometry-alignment.v1'
MIN_EIGEN_RATIO = 1e-10
DISJOINT_TOLERANCE_PX = 1e-6
FIELDS = {'schema', 'kind', 'coordinate_system', 'direction', 'fit_method', 'calibration', 'matrix', 'diagnostics'}


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _points(points, label, size=None):
    if not isinstance(points, list):
        raise ValueError(f'{label} must be a point list')
    for point in points:
        if not isinstance(point, list) or len(point) != 2 or not all(_number(v) for v in point):
            raise ValueError(f'{label} has an invalid finite 2D point')
        if size is not None and not (0 <= point[0] <= size[0] and 0 <= point[1] <= size[1]):
            raise ValueError(f'{label} point outside source-image coordinate frame')
    return points


def transform_point(matrix, point):
    return [matrix[0][0] * point[0] + matrix[0][1] * point[1] + matrix[0][2],
            matrix[1][0] * point[0] + matrix[1][1] * point[1] + matrix[1][2]]


def residuals(reference, model, matrix):
    if len(reference) != len(model):
        raise ValueError('residuals require matched point pairs')
    rows = []
    for index, (ref, point) in enumerate(zip(reference, model), 1):
        predicted = transform_point(matrix, point)
        delta = [predicted[0] - ref[0], predicted[1] - ref[1]]
        rows.append({'pair': index, 'reference': ref, 'model': point, 'transformed_model': predicted,
                     'residual_xy': delta, 'error_px': math.hypot(*delta)})
    return {'count': len(rows), 'rows': rows,
            'rmse_px': math.sqrt(sum(row['error_px'] ** 2 for row in rows) / len(rows)) if rows else None,
            'max_error_px': max(row['error_px'] for row in rows) if rows else None}


def _distinct(points, label):
    for i, point in enumerate(points):
        if any(math.dist(point, old) <= DISJOINT_TOLERANCE_PX for old in points[:i]):
            raise ValueError(f'{label} has duplicate or indistinguishable points')


def validate_calibration_draft(value, *, image_size=None):
    """Retain incomplete calibration in drafts without pretending a fit exists."""
    if (not isinstance(value, dict)
            or set(value) != {'schema', 'kind', 'coordinate_system', 'calibration'}
            or value.get('schema') != 'keum.geometry-alignment-draft.v1'
            or value.get('kind') not in ('similarity', 'affine')
            or value.get('coordinate_system') != 'source-image-pixels'
            or not isinstance(value.get('calibration'), dict)
            or set(value['calibration']) != {'reference', 'model'}):
        raise ValueError('unsupported calibration draft')
    for side in ('reference', 'model'):
        _points(value['calibration'][side], 'calibration draft ' + side, image_size)
    return copy.deepcopy(value)


def fit_alignment(kind, reference, model):
    """Fit orientation-preserving similarity or nonsingular affine transform."""
    if kind not in ('similarity', 'affine'):
        raise ValueError('alignment kind must be similarity or affine')
    _points(reference, 'calibration reference')
    _points(model, 'calibration model')
    minimum = 2 if kind == 'similarity' else 3
    if len(reference) != len(model) or len(reference) < minimum:
        raise ValueError(f'{kind} alignment requires at least {minimum} matched calibration pairs')
    _distinct(reference, 'calibration reference')
    _distinct(model, 'calibration model')
    count = len(model)
    mc = [sum(p[j] for p in model) / count for j in (0, 1)]
    rc = [sum(p[j] for p in reference) / count for j in (0, 1)]
    centered_m = [[p[0] - mc[0], p[1] - mc[1]] for p in model]
    centered_r = [[p[0] - rc[0], p[1] - rc[1]] for p in reference]
    xx = sum(p[0] ** 2 for p in centered_m)
    xy = sum(p[0] * p[1] for p in centered_m)
    yy = sum(p[1] ** 2 for p in centered_m)
    trace = xx + yy
    if not math.isfinite(trace) or trace <= DISJOINT_TOLERANCE_PX ** 2:
        raise ValueError('degenerate calibration spread')
    discriminant = math.hypot(xx - yy, 2 * xy)
    largest = (trace + discriminant) / 2
    smallest = max(0.0, (trace - discriminant) / 2)
    eigen_ratio = smallest / largest
    if kind == 'similarity':
        a = sum(m[0] * r[0] + m[1] * r[1] for m, r in zip(centered_m, centered_r)) / trace
        b = sum(m[0] * r[1] - m[1] * r[0] for m, r in zip(centered_m, centered_r)) / trace
        linear = [[a, -b], [b, a]]
    else:
        if eigen_ratio <= MIN_EIGEN_RATIO:
            raise ValueError('affine calibration is collinear or ill-conditioned')
        determinant = xx * yy - xy * xy
        linear = []
        for axis in (0, 1):
            cross_x = sum(m[0] * r[axis] for m, r in zip(centered_m, centered_r))
            cross_y = sum(m[1] * r[axis] for m, r in zip(centered_m, centered_r))
            linear.append([(cross_x * yy - cross_y * xy) / determinant,
                           (cross_y * xx - cross_x * xy) / determinant])
    determinant = linear[0][0] * linear[1][1] - linear[0][1] * linear[1][0]
    norm2 = sum(v * v for row in linear for v in row)
    if not math.isfinite(norm2) or norm2 <= 0 or abs(determinant) / norm2 <= MIN_EIGEN_RATIO:
        raise ValueError('fitted transformation is collapsed or ill-conditioned')
    matrix = [[*row, rc[axis] - row[0] * mc[0] - row[1] * mc[1]] for axis, row in enumerate(linear)]
    matrix.append([0, 0, 1])
    if not all(_number(value) for row in matrix for value in row):
        raise ValueError('fitted matrix is not finite')
    measured = residuals(reference, model, matrix)
    diagnostics = {'calibration_count': count, 'model_covariance_eigen_ratio': eigen_ratio,
                   'linear_determinant': determinant, 'calibration_rmse_px': measured['rmse_px'],
                   'calibration_max_error_px': measured['max_error_px']}
    return {'schema': SCHEMA, 'kind': kind, 'coordinate_system': 'source-image-pixels',
            'direction': 'model_to_source', 'fit_method': 'least_squares',
            'calibration': {'reference': copy.deepcopy(reference), 'model': copy.deepcopy(model)},
            'matrix': matrix, 'diagnostics': diagnostics}


def _same_numeric(actual, expected, label):
    if not _number(actual) or not math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-8):
        raise ValueError(f'alignment {label} does not match replayed calibration fit')


def replay_alignment(alignment, validation, *, image_size=None):
    """Validate complete fit inputs and recompute every transformation value."""
    if (not isinstance(alignment, dict) or set(alignment) != FIELDS
            or alignment.get('schema') != SCHEMA or alignment.get('direction') != 'model_to_source'
            or alignment.get('coordinate_system') != 'source-image-pixels'
            or alignment.get('fit_method') != 'least_squares'):
        raise ValueError('unsupported alignment schema, fields or coordinate mapping')
    calibration = alignment.get('calibration')
    if not isinstance(calibration, dict) or set(calibration) != {'reference', 'model'}:
        raise ValueError('alignment needs explicit reference/model calibration sets')
    if not isinstance(validation, dict) or set(validation) != {'reference', 'model'}:
        raise ValueError('alignment needs explicit separate validation sets')
    for side in ('reference', 'model'):
        _points(calibration[side], f'calibration {side}', image_size)
        _points(validation[side], f'validation {side}', image_size)
        _distinct(validation[side], f'validation {side}')
        if any(math.dist(point, fitted) <= DISJOINT_TOLERANCE_PX
               for point in validation[side] for fitted in calibration[side]):
            raise ValueError('calibration and validation points overlap; held-out evaluation is required')
    expected = fit_alignment(alignment['kind'], calibration['reference'], calibration['model'])
    matrix = alignment.get('matrix')
    if not isinstance(matrix, list) or len(matrix) != 3 or any(not isinstance(row, list) or len(row) != 3 for row in matrix):
        raise ValueError('alignment matrix must be 3 by 3')
    for actual_row, expected_row in zip(matrix, expected['matrix']):
        for actual, wanted in zip(actual_row, expected_row):
            _same_numeric(actual, wanted, 'matrix')
    diagnostics = alignment.get('diagnostics')
    if not isinstance(diagnostics, dict) or set(diagnostics) != set(expected['diagnostics']):
        raise ValueError('alignment diagnostics are incomplete')
    for key, wanted in expected['diagnostics'].items():
        _same_numeric(diagnostics[key], wanted, key)
    evaluated = (residuals(validation['reference'], validation['model'], expected['matrix'])
                 if len(validation['reference']) == len(validation['model']) else None)
    binding = hashlib.sha256(json.dumps(calibration, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()
    return {'schema': 'keum.geometry-alignment-result.v1', 'kind': alignment['kind'],
            'matrix': expected['matrix'], 'diagnostics': expected['diagnostics'],
            'calibration_sha256': binding,
            'calibration_residuals': residuals(calibration['reference'], calibration['model'], expected['matrix']),
            'validation_residuals': evaluated, 'matrix_replayed': True,
            'fit_uses_validation_points': False, 'coordinate_sets_disjoint': True,
            'disjoint_tolerance_px': DISJOINT_TOLERANCE_PX,
            'independent_expert_review_established': False, 'scientific_claim_verified': False}
