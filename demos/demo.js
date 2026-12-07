import {diffuse, evolvePhase, rational} from './math.mjs';
const $ = id => document.getElementById(id);
let examples, latest;
function guarded(action) {
  try { action(); $('error').hidden = true; }
  catch (error) { $('error').textContent = error.message; $('error').hidden = false; }
}
function chart(id, series, label) {
  const svg = $(id), ns = 'http://www.w3.org/2000/svg';
  svg.replaceChildren();
  const low = Math.min(...series), high = Math.max(...series), span = high - low || 1;
  const line = document.createElementNS(ns, 'polyline');
  line.setAttribute('points', series.map((y, i) => (35 + 700 * i / Math.max(1, series.length - 1)) + ',' + (185 - 150 * (y - low) / span)).join(' '));
  line.setAttribute('fill', 'none'); line.setAttribute('stroke', '#79e5ce'); line.setAttribute('stroke-width', '2');
  const text = document.createElementNS(ns, 'text');
  text.setAttribute('x', '16'); text.setAttribute('y', '22'); text.setAttribute('fill', '#d2e8ff');
  text.textContent = label + ' · min ' + low.toPrecision(5) + ' · max ' + high.toPrecision(5);
  svg.append(line, text);
}
function runDiffusion() {
  const selected = examples.diffusion[Number($('graph').value)], c = selected.certificate;
  const initial = JSON.parse($('initial').value), step = Number($('step').value), iterations = Number($('iterations').value);
  latest = {...diffuse(c.laplacian, initial, step, iterations), initial, step, iterations,
    graph: selected.label, model: 'x_next=(I-hL)x', laplacian: c.laplacian,
    mathematical_scope_only: true, physical_validity_established: false};
  $('diffusion-metrics').textContent = 'Ошибка сохранения суммы: ' + latest.conservation_error.toExponential(3) +
    '; минимальная масса: ' + latest.minimum_mass.toPrecision(5);
  $('diffusion-metrics').dataset.conservationError = String(latest.conservation_error);
  chart('diffusion-chart', latest.energies, 'Энергия xᵀLx по шагам');
}
function chooseGraph() {
  const c = examples.diffusion[Number($('graph').value)].certificate;
  $('initial').value = JSON.stringify(c.node_ids.map((_, i) => i === 0 ? 1 : 0));
  $('step').value = rational(c.euler.step);
  $('diffusion-bound').textContent = 'Допустимый шаг ≤ ' + c.euler.positivity_step_upper_bound +
    '. Узлов: ' + c.node_ids.length + ', компонент: ' + c.components.length +
    ', ранг L: ' + c.rank_certificate.rank + '.';
  $('matrix').textContent = JSON.stringify({L: c.laplacian, rank: c.rank_certificate.rank,
    kernel_basis: c.rank_certificate.kernel_basis, exact_factorization: c.factorization_verified}, null, 2);
  runDiffusion();
}
function projection() {
  const lambda = Number($('hidden-coordinate').value);
  $('projection-result').textContent = 'x = (1, 2, 3, ' + lambda.toFixed(1) + ', 0, …, 0); Px = (1, 2, 3). Наблюдение не изменилось.';
}
function phase() {
  const result = evolvePhase(Number($('phase').value), Number($('omega').value), Number($('coupling').value), 12);
  const labels = {locked: 'Устойчивая относительная фаза', drifting: 'Дрейф фаз',
    critical_semistable: 'Критическая полуустойчивость', neutral_continuum: 'Нейтральное семейство фаз'};
  $('phase-regime').textContent = labels[result.classification.regime] +
    (result.classification.stable_phase === undefined ? '' : ': ' + result.classification.stable_phase.toFixed(6));
  $('phase-regime').dataset.finalPhase = String(result.history[result.history.length - 1]);
  chart('phase-chart', result.history, 'δ(t)');
}
$('graph').onchange = () => guarded(chooseGraph);
$('diffuse').onclick = () => guarded(runDiffusion);
$('hidden-coordinate').oninput = projection;
$('evolve').onclick = () => guarded(phase);
$('export-diffusion').onclick = () => guarded(() => {
  runDiffusion();
  const url = URL.createObjectURL(new Blob([JSON.stringify(latest, null, 2) + '\n'], {type: 'application/json'}));
  const link = document.createElement('a'); link.href = url; link.download = 'keum-diffusion-illustration.json'; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
fetch('./examples.json').then(response => {if (!response.ok) throw Error('Примеры не загружены'); return response.json();})
  .then(value => {
    examples = value;
    for (const [i, example] of examples.diffusion.entries()) {
      const option = document.createElement('option'); option.value = i; option.textContent = example.label; $('graph').append(option);
    }
    guarded(() => { chooseGraph(); projection(); phase(); document.body.dataset.ready = 'true'; });
  }).catch(error => { $('error').textContent = error.message; $('error').hidden = false; });
