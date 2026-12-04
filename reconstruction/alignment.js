/* Local, deterministic calibration math. Mirrors alignment.py; never approves reviews. */
(() => {
  'use strict';
  const tolerance = 1e-6;
  const minimumEigenRatio = 1e-10;
  function points(values, label, size) {
    if (!Array.isArray(values)) throw Error(`${label}: ожидается список точек.`);
    for (const point of values) {
      if (!Array.isArray(point) || point.length !== 2 || !point.every(Number.isFinite)) throw Error(`${label}: некорректная точка.`);
      if (size && (point[0] < 0 || point[1] < 0 || point[0] > size[0] || point[1] > size[1])) throw Error(`${label}: точка вне изображения.`);
    }
  }
  function distinct(values, label) {
    values.forEach((point, index) => {
      if (values.slice(0, index).some(old => Math.hypot(point[0] - old[0], point[1] - old[1]) <= tolerance)) throw Error(`${label}: совпадающие точки.`);
    });
  }
  function transform(matrix, point) {
    return [matrix[0][0] * point[0] + matrix[0][1] * point[1] + matrix[0][2],
      matrix[1][0] * point[0] + matrix[1][1] * point[1] + matrix[1][2]];
  }
  function inverse(matrix, point) {
    const [a, b, tx] = matrix[0], [c, d, ty] = matrix[1], determinant = a * d - b * c;
    if (!Number.isFinite(determinant) || determinant === 0) throw Error('Матрица необратима.');
    const x = point[0] - tx, y = point[1] - ty;
    return [(d * x - b * y) / determinant, (a * y - c * x) / determinant];
  }
  function residuals(reference, model, matrix) {
    if (reference.length !== model.length) throw Error('Требуются сопоставленные пары точек.');
    const rows = reference.map((point, index) => {
      const predicted = transform(matrix, model[index]), delta = [predicted[0] - point[0], predicted[1] - point[1]];
      return {pair: index + 1, reference: point, model: model[index], transformed_model: predicted,
        residual_xy: delta, error_px: Math.hypot(...delta)};
    });
    return {count: rows.length, rows,
      rmse_px: rows.length ? Math.sqrt(rows.reduce((sum, row) => sum + row.error_px ** 2, 0) / rows.length) : null,
      max_error_px: rows.length ? Math.max(...rows.map(row => row.error_px)) : null};
  }
  function fit(kind, reference, model) {
    if (!['similarity', 'affine'].includes(kind)) throw Error('Выберите similarity или affine.');
    points(reference, 'Калибровка оригинала'); points(model, 'Калибровка модели');
    const minimum = kind === 'similarity' ? 2 : 3;
    if (reference.length !== model.length || model.length < minimum) throw Error(`Для ${kind} нужно минимум ${minimum} калибровочных пар.`);
    distinct(reference, 'Калибровка оригинала'); distinct(model, 'Калибровка модели');
    const count = model.length, center = values => [0, 1].map(axis => values.reduce((sum, point) => sum + point[axis], 0) / count);
    const mc = center(model), rc = center(reference);
    const centered = (values, c) => values.map(point => [point[0] - c[0], point[1] - c[1]]);
    const cm = centered(model, mc), cr = centered(reference, rc);
    const xx = cm.reduce((sum, point) => sum + point[0] ** 2, 0);
    const xy = cm.reduce((sum, point) => sum + point[0] * point[1], 0);
    const yy = cm.reduce((sum, point) => sum + point[1] ** 2, 0), trace = xx + yy;
    if (!Number.isFinite(trace) || trace <= tolerance ** 2) throw Error('Вырожденная калибровка: недостаточный разброс.');
    const discriminant = Math.hypot(xx - yy, 2 * xy);
    const ratio = Math.max(0, (trace - discriminant) / 2) / ((trace + discriminant) / 2);
    let linear;
    if (kind === 'similarity') {
      const a = cm.reduce((sum, m, index) => sum + m[0] * cr[index][0] + m[1] * cr[index][1], 0) / trace;
      const b = cm.reduce((sum, m, index) => sum + m[0] * cr[index][1] - m[1] * cr[index][0], 0) / trace;
      linear = [[a, -b], [b, a]];
    } else {
      if (ratio <= minimumEigenRatio) throw Error('Affine: калибровка коллинеарна или плохо обусловлена.');
      const determinant = xx * yy - xy * xy;
      linear = [0, 1].map(axis => {
        const crossX = cm.reduce((sum, m, index) => sum + m[0] * cr[index][axis], 0);
        const crossY = cm.reduce((sum, m, index) => sum + m[1] * cr[index][axis], 0);
        return [(crossX * yy - crossY * xy) / determinant, (crossY * xx - crossX * xy) / determinant];
      });
    }
    const determinant = linear[0][0] * linear[1][1] - linear[0][1] * linear[1][0];
    const norm2 = linear.flat().reduce((sum, value) => sum + value ** 2, 0);
    if (!Number.isFinite(norm2) || norm2 <= 0 || Math.abs(determinant) / norm2 <= minimumEigenRatio) throw Error('Вырожденная или плохо обусловленная матрица.');
    const matrix = linear.map((row, axis) => [...row, rc[axis] - row[0] * mc[0] - row[1] * mc[1]]);
    matrix.push([0, 0, 1]);
    if (!matrix.flat().every(Number.isFinite)) throw Error('Матрица содержит нечисловое значение.');
    const measured = residuals(reference, model, matrix);
    return {schema: 'keum.geometry-alignment.v1', kind, coordinate_system: 'source-image-pixels',
      direction: 'model_to_source', fit_method: 'least_squares',
      calibration: {reference: structuredClone(reference), model: structuredClone(model)}, matrix,
      diagnostics: {calibration_count: count, model_covariance_eigen_ratio: ratio,
        linear_determinant: determinant, calibration_rmse_px: measured.rmse_px,
        calibration_max_error_px: measured.max_error_px}};
  }
  function replay(alignment, validation, size) {
    const fields = ['schema', 'kind', 'coordinate_system', 'direction', 'fit_method', 'calibration', 'matrix', 'diagnostics'].sort();
    if (!alignment || JSON.stringify(Object.keys(alignment).sort()) !== JSON.stringify(fields)
      || alignment.schema !== 'keum.geometry-alignment.v1' || alignment.direction !== 'model_to_source'
      || alignment.coordinate_system !== 'source-image-pixels' || alignment.fit_method !== 'least_squares') throw Error('Неподдерживаемая схема совмещения.');
    for (const collection of [alignment.calibration, validation]) {
      if (!collection || JSON.stringify(Object.keys(collection).sort()) !== JSON.stringify(['model', 'reference'])) throw Error('Укажите отдельные пары калибровки и проверки.');
    }
    for (const side of ['reference', 'model']) {
      points(alignment.calibration[side], 'Калибровка', size); points(validation[side], 'Проверка', size);
      distinct(validation[side], 'Проверка');
      if (validation[side].some(point => alignment.calibration[side].some(old => Math.hypot(point[0] - old[0], point[1] - old[1]) <= tolerance))) throw Error('Точки калибровки и проверки пересекаются.');
    }
    const expected = fit(alignment.kind, alignment.calibration.reference, alignment.calibration.model);
    const close = (actual, wanted) => Number.isFinite(actual) && Math.abs(actual - wanted) <= Math.max(1e-8, 1e-9 * Math.max(Math.abs(actual), Math.abs(wanted)));
    if (!Array.isArray(alignment.matrix) || alignment.matrix.length !== 3 || alignment.matrix.some((row, i) => !Array.isArray(row) || row.length !== 3 || row.some((value, j) => !close(value, expected.matrix[i][j])))) throw Error('Матрица не соответствует повторному расчёту.');
    if (!alignment.diagnostics || JSON.stringify(Object.keys(alignment.diagnostics).sort()) !== JSON.stringify(Object.keys(expected.diagnostics).sort())
      || Object.keys(expected.diagnostics).some(key => !close(alignment.diagnostics[key], expected.diagnostics[key]))) throw Error('Диагностика не соответствует повторному расчёту.');
    return expected;
  }
  function draft(value, size) {
    if (!value || JSON.stringify(Object.keys(value).sort()) !== JSON.stringify(['calibration', 'coordinate_system', 'kind', 'schema'])
      || value.schema !== 'keum.geometry-alignment-draft.v1' || value.coordinate_system !== 'source-image-pixels'
      || !['similarity', 'affine'].includes(value.kind) || !value.calibration
      || JSON.stringify(Object.keys(value.calibration).sort()) !== JSON.stringify(['model', 'reference'])) throw Error('Неверный черновик калибровки.');
    for (const side of ['reference', 'model']) points(value.calibration[side], 'Черновик калибровки', size);
    return structuredClone(value);
  }
  const api = {fit, replay, draft, transform, inverse, residuals};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else globalThis.KeumAlignment = api;
})();
