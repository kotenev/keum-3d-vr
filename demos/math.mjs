// Numerical illustrations of explicitly declared finite models.
export function rational(value) {
  const parts = String(value).split('/');
  if (parts.length > 2 || parts.some(x => !x.trim())) throw Error('Некорректный коэффициент');
  const result = Number(parts[0]) / (parts.length === 2 ? Number(parts[1]) : 1);
  if (!Number.isFinite(result)) throw Error('Коэффициент должен быть конечным');
  return result;
}

export function diffuse(laplacian, initial, step, iterations) {
  const matrix = laplacian.map(row => row.map(rational));
  const n = matrix.length;
  if (!n || matrix.some(row => row.length !== n) || initial.length !== n ||
      initial.some(x => !Number.isFinite(x) || x < 0) || !Number.isFinite(step) ||
      step < 0 || !Number.isInteger(iterations) || iterations < 0 || iterations > 2000) {
    throw Error('Проверьте размер, неотрицательные массы, шаг и число итераций до 2000');
  }
  for (let i = 0; i < n; i++) {
    if (Math.abs(matrix[i].reduce((a, b) => a + b, 0)) > 1e-10) throw Error('Сумма строки L должна быть нулевой');
    for (let j = 0; j < n; j++) {
      if (matrix[i][j] !== matrix[j][i] || (i !== j && matrix[i][j] > 0)) throw Error('Нужен симметричный лапласиан с неотрицательными весами');
    }
    if (1 - step * matrix[i][i] < 0) throw Error('Шаг превышает 1/d_max: неотрицательность масс не гарантирована');
  }
  const energy = vector => vector.reduce((sum, x, i) => sum + x *
    matrix[i].reduce((s, value, j) => s + value * vector[j], 0), 0);
  const history = [initial.slice()];
  for (let t = 0; t < iterations; t++) {
    const prev = history[history.length - 1];
    history.push(prev.map((x, i) => x - step *
      matrix[i].reduce((sum, value, j) => sum + value * prev[j], 0)));
  }
  const total = initial.reduce((a, b) => a + b, 0);
  return {history, energies: history.map(energy),
    conservation_error: Math.max(...history.map(vector => Math.abs(vector.reduce((a, b) => a + b, 0) - total))),
    minimum_mass: Math.min(...history.flat()), scope: 'floating_point_illustration'};
}

export function phaseLock(deltaOmega, coupling) {
  if (![deltaOmega, coupling].every(Number.isFinite) || coupling < 0) throw Error('Проверьте частоты и K ≥ 0');
  if (coupling === 0) return {regime: deltaOmega === 0 ? 'neutral_continuum' : 'drifting'};
  if (Math.abs(deltaOmega) > coupling) return {regime: 'drifting'};
  if (Math.abs(deltaOmega) === coupling) return {regime: 'critical_semistable',
    critical_phase: Math.sign(deltaOmega) * Math.PI / 2};
  return {regime: 'locked', stable_phase: Math.asin(deltaOmega / coupling)};
}

export function evolvePhase(initial, deltaOmega, coupling, duration, maxStep = .01) {
  const classification = phaseLock(deltaOmega, coupling);
  if (![initial, duration, maxStep].every(Number.isFinite) || duration < 0 || maxStep <= 0 ||
      duration / maxStep > 100000) throw Error('Некорректный интервал интегрирования');
  if (duration === 0) return {history: [initial], classification};
  const count = Math.ceil(duration / maxStep), dt = duration / count, history = [initial];
  const rate = value => deltaOmega - coupling * Math.sin(value);
  for (let i = 0; i < count; i++) {
    const value = history[history.length - 1];
    const a = rate(value), b = rate(value + dt * a / 2), c = rate(value + dt * b / 2), d = rate(value + dt * c);
    const next = value + dt * (a + 2 * b + 2 * c + d) / 6;
    if (!Number.isFinite(next)) throw Error('Переполнение численного решения');
    history.push(next);
  }
  return {history, classification};
}
