import {
  DEFAULTS, normalizeParameters, evaluateModel, createModelContext, sampleSky,
  sphereInversion, excitationWithQuenching, emissionLine
} from './concave-physics.mjs';

const $ = id => document.getElementById(id);
const SCHEMA = 'keum.concave-atmosphere.v1';
const DEG = Math.PI / 180;
const DISPLAY_DEFAULTS = Object.freeze({ exposure: 12, emissionGainLog: 0,
  viewAzimuthDeg: 0, viewElevationDeg: 25, quality: 'preview' });
const GAS_DEFAULTS = Object.freeze({ gasColumnDensity: 1e12, gasLifetime: 1,
  gasWavelength: 557.7, gasProduction: 1e11, gasTime: 5, gasInitial: 0, gasQuenchingRate: 0 });
const PRESETS = Object.freeze({
  clear: { parameters: { geometry: 'exterior', sunElevationDeg: 35, cloudOpticalDepth: 0, cloudCoverage: 0, aerosolScale: .7, airglowRayleigh: 0 } },
  overcast: { parameters: { geometry: 'exterior', sunElevationDeg: 35, cloudOpticalDepth: 12, cloudCoverage: 1, aerosolScale: .7, airglowRayleigh: 0 } },
  rays: { parameters: { geometry: 'exterior', sunElevationDeg: 8, cloudOpticalDepth: 12, cloudCoverage: .6, cloudGapKm: 3.2, cloudOffsetKm: 0, aerosolScale: 2, airglowRayleigh: 0 }, display: { viewElevationDeg: 13, exposure: 18 } },
  sunset: { parameters: { geometry: 'exterior', sunElevationDeg: 1.5, cloudOpticalDepth: 0, cloudCoverage: 0, aerosolScale: 1.5, airglowRayleigh: 0 }, display: { viewElevationDeg: 15, exposure: 18 } },
  twilight: { parameters: { geometry: 'exterior', sunElevationDeg: -3, cloudOpticalDepth: 0, cloudCoverage: 0, aerosolScale: .7, airglowRayleigh: 100 }, display: { viewElevationDeg: 15, exposure: 18 } },
  night: { parameters: { geometry: 'exterior', sunElevationDeg: -18, cloudOpticalDepth: 0, cloudCoverage: 0, airglowRayleigh: 0 }, display: { viewElevationDeg: 25, exposure: 12 } },
  concave: { parameters: { geometry: 'concave', orbitalPhaseDeg: 20, cloudOpticalDepth: 0, cloudCoverage: 0, airglowRayleigh: 0, occultor: false }, display: { viewElevationDeg: 55, exposure: 12 } },
  screen: { parameters: { geometry: 'concave', orbitalPhaseDeg: 20, cloudOpticalDepth: 0, cloudCoverage: 0, airglowRayleigh: 0, occultor: true, occultorWidthDeg: 90, occultorPhaseDeg: 0, occultorTransmission: 0 }, display: { viewElevationDeg: 55, exposure: 12 } },
  airglow: { parameters: { geometry: 'exterior', sunEnabled: false, sunElevationDeg: -18, cloudOpticalDepth: 0, cloudCoverage: 0, airglowRayleigh: 300 }, display: { viewElevationDeg: 35, exposure: 12, emissionGainLog: 9 } }
});

let state = { parameters: normalizeParameters({ ...DEFAULTS, ...PRESETS.clear.parameters }),
  display: { ...DISPLAY_DEFAULTS }, gas: { ...GAS_DEFAULTS } };
let result;
let renderRevision = 0;
let renderingPromise = Promise.resolve();
let skySamples = [];
let resizeTimer;
const SVG_NS = 'http://www.w3.org/2000/svg';
const norm = v => Math.hypot(...v);
const unit = v => { const n = norm(v); return v.map(x => x / (n || 1)); };
const dot = (a, b) => a.reduce((s, x, i) => s + x * b[i], 0);
const add = (a, b) => a.map((x, i) => x + b[i]);
const mul = (a, s) => a.map(x => x * s);
const finite = (n, name) => { if (!Number.isFinite(n)) throw new Error(`Параметр «${name}» должен быть конечным числом.`); return n; };
const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));
const fmt = (n, digits = 3) => !Number.isFinite(n) ? '—' : Math.abs(n) > 0 && Math.abs(n) < .001 ? n.toExponential(2) : n.toLocaleString('ru-RU', { maximumFractionDigits: digits });
function setText(id, text) { if ($(id)) $(id).textContent = text; }
function showError(error) { $('error').hidden = !error; $('error').textContent = error ? String(error.message || error) : ''; }

function validateDisplay(value = {}) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('Некорректные параметры изображения.');
  const out = { ...DISPLAY_DEFAULTS };
  const ranges = { exposure: [1, 300], emissionGainLog: [0, 9], viewAzimuthDeg: [-180, 180], viewElevationDeg: [0, 80] };
  for (const [k, [lo, hi]] of Object.entries(ranges)) if (k in value) {
    if (typeof value[k] !== 'number') throw new Error(`Некорректный тип ${k}.`);
    const n = finite(value[k], k);
    if (n < lo || n > hi) throw new Error(`Параметр ${k} вне диапазона ${lo}…${hi}.`);
    out[k] = n;
  }
  if ('quality' in value && !['preview', 'fine'].includes(value.quality)) throw new Error('Неизвестное качество изображения.');
  out.quality = value.quality || out.quality;
  return out;
}
function validateGas(value = {}) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('Некорректные параметры газа.');
  const out = { ...GAS_DEFAULTS };
  for (const k of Object.keys(out)) if (k in value) {
    if (typeof value[k] !== 'number' || !Number.isFinite(value[k]) || value[k] < 0 || value[k] > 1e25) throw new Error(`Некорректное значение ${k}.`);
    out[k] = value[k];
  }
  if (out.gasLifetime <= 0 || out.gasWavelength < 100 || out.gasWavelength > 2000) throw new Error('Время жизни должно быть положительным, длина волны — 100…2000 нм.');
  if (out.gasQuenchingRate > 1e6) throw new Error('Частота тушения Q превышает 10⁶ с⁻¹.');
  return out;
}

function fillControls() {
  for (const [key, value] of Object.entries({ ...state.parameters, ...state.display, ...state.gas })) {
    const node = $(key);
    if (node) { if (node.type === 'checkbox') node.checked = Boolean(value); else node.value = String(value); }
    setText(`${key}-value`, key === 'emissionGainLog' ? `×${fmt(10 ** value, 0)}` : fmt(Number(value)) + (key.endsWith('Deg') ? '°' : ''));
  }
  if ($('render-quality')) $('render-quality').value = state.display.quality;
  document.querySelectorAll('[data-concave-only]').forEach(node => { node.hidden = state.parameters.geometry !== 'concave'; });
  document.querySelectorAll('[data-exterior-only]').forEach(node => { node.hidden = state.parameters.geometry === 'concave'; });
  const gain = 10 ** state.display.emissionGainLog;
  setText('emission-gain-note', gain === 1 ? 'Собственное свечение показано без отдельного усиления.' : `Собственное свечение на изображении усилено ×${fmt(gain, 0)}. Расчётные значения не изменены.`);
  $('emission-gain-note').hidden = gain === 1;
}

function explain(model) {
  const p = state.parameters;
  if (!p.sunEnabled) return 'Солнечный источник выключен: прямой и рассеянный солнечный свет исчезают. Остаётся только включённая эмиссия атмосферы.';
  if (p.geometry === 'concave') {
    if (p.occultor) return 'У внутреннего источника включён дополнительный угловой экран. Ослабление рассчитывается на путях к наблюдателю и к рассеивающему воздуху.';
    return 'Солнце движется между звёздным глобусом и стенкой полости. Оно всегда выше местного горизонта. Простая полая оболочка не создаёт ночную сторону; положение источника и плотность среды определяют освещение.';
  }
  if (model.sun.elevationDeg < -12) return 'Земля закрывает прямое Солнце. В этой модели однократное рассеяние становится очень слабым; включённое собственное свечение считается отдельно.';
  if (model.sun.elevationDeg < 0) return 'Земля закрывает солнечный диск, но часть верхней атмосферы ещё освещена и рассеивает свет к наблюдателю.';
  if (p.cloudCoverage > .95 && p.cloudOpticalDepth > 5) return 'Облачный слой сильно подавляет прямой диск. Двухпоточное приближение сохраняет диффузный солнечный свет под облаками.';
  if (p.cloudCoverage > .1 && p.cloudCoverage < .95 && p.cloudOpticalDepth > 2) return 'Просветы и плотные участки облаков создают освещённые объёмы и тени. Их яркость видна благодаря рассеянию в атмосфере.';
  if (model.sun.elevationDeg < 5) return 'Длинный путь солнечного света через воздух сильнее ослабляет короткие длины волн. Цвет заката рассчитывается через оптическую толщину.';
  return 'Прямой солнечный свет и рассеянный свет неба вычисляются отдельно. Рэлеевское рассеяние сильнее для коротких длин волн.';
}

function updateMetrics() {
  const illum = result.illumination;
  const direct = Number(illum.directFraction || 0);
  const diffuse = Number(illum.diffuseFraction || 0);
  const emission = result.diagnostics.airglow.verticalRadianceWm2Sr;
  if (![direct, diffuse, emission].every(Number.isFinite)) throw new Error('Расчёт дал нечисловой результат.');
  $('metrics').dataset.direct = String(direct);
  $('metrics').dataset.diffuse = String(diffuse);
  $('metrics').dataset.emission = String(emission);
  $('metrics').dataset.ready = 'true';
  setText('direct-value', `${fmt(direct * 100, 4)} %`);
  setText('diffuse-value', `${fmt(diffuse * 100, 4)} %`);
  setText('emission-value', `${fmt(emission)} Вт/(м²·ср)`);
  setText('explanation', explain(result));
  const p = state.parameters;
  const diagnostics = result.diagnostics;
  const r = p.earthRadiusKm;
  const omega = 2 * Math.PI / ((p.rotationPeriodHours || 23.9345) * 3600);
  const latitude = (p.latitudeDeg ?? 55.75) * DEG;
  const acf = omega * omega * r * 1000 * Math.cos(latitude);
  const rows = [
    ['Высота источника', `${fmt(result.sun.elevationDeg, 2)}°`],
    ['Прямой геометрический путь', result.sun.visible ? 'открыт' : 'перекрыт / источник выключен'],
    ['Облучённость прямым пучком / E₀', fmt(illum.directBeamMean, 6)],
    ['Яркость неба в зените / E₀', `${illum.diffuseRGB.map(v => fmt(v, 5)).join(' · ')} ср⁻¹ (RGB)`],
    ['Собственное поле симметричной оболочки', '0 м/с² в её пустой полости'],
    ['Центробежное ускорение', `${fmt(acf, 5)} м/с², от оси вращения`],
    ['Звёздный глобус', `полуугол ${fmt(diagnostics.starCapHalfAngleDeg, 2)}° с внутренней позиции`],
    ...(p.geometry === 'concave' ? [
      ['Диаметр Солнца в полости', `${fmt(2 * result.sun.diskRadiusKm, 2)} км`],
      ['Угловой диаметр', `${fmt(2 * result.sun.angularRadiusRad / DEG, 5)}°`],
      ['Радиус солнечной орбиты', `${fmt(diagnostics.orbitRadiusKm, 1)} км`],
      ['Нижняя граница высоты при любом наклоне', `${fmt(diagnostics.concaveSunMinimumElevationDeg, 2)}°`]
    ] : []),
    ['Оптика изображения', 'однократное рассеяние + приближение диффузного облачного слоя'],
    ['Отсчёты спектра', '680, 550, 440 нм; приближённый цвет'],
    ['Инверсия', p.geometry === 'inversion' ? 'физика рассчитана в исходных координатах; карта лучей преобразована' : 'не применяется']
  ];
  const container = $('diagnostics');
  container.replaceChildren();
  for (const [name, value] of rows) {
    const row = document.createElement('div'); row.className = 'diagnostic-row';
    const term = document.createElement('dt'); term.textContent = name;
    const desc = document.createElement('dd'); desc.textContent = value;
    row.append(term, desc); container.append(row);
  }
  const warnings = result.warnings || [];
  $('model-warnings').replaceChildren();
  for (const warning of warnings) { const li = document.createElement('li'); li.textContent = warning; $('model-warnings').append(li); }
  if (diagnostics && typeof diagnostics !== 'object') throw new Error('Некорректная диагностика.');
  const cf = diagnostics.centrifugal;
  setText('gravity-result', `Поле оболочки в полости: ${fmt(diagnostics.shellGravityMps2)} м/с². Центробежное ускорение: ${fmt(cf.magnitudeMps2, 5)} м/с²; радиальная составляющая ${fmt(cf.radialOutwardMps2, 5)} м/с². На полюсах — 0. Для 9,80665 м/с² на экваторе нужен период ${fmt(cf.periodForOneGMinutes, 2)} мин; это не создаёт одинаковую тяжесть по всей сфере.`);
  updateGas();
}

function updateGas() {
  const g = state.gas;
  // Both the analytic population evolution and line conversion live in the numerical module.
  const kinetics = excitationWithQuenching(g.gasInitial, g.gasProduction, 1 / g.gasLifetime, g.gasQuenchingRate, g.gasTime);
  const column = kinetics.population;
  const line = emissionLine(g.gasColumnDensity, g.gasLifetime, g.gasWavelength);
  const dynamicLine = emissionLine(column, g.gasLifetime, g.gasWavelength);
  const watts = g.gasColumnDensity / g.gasLifetime * 6.62607015e-34 * 299792458 / (g.gasWavelength * 1e-9) / (4 * Math.PI);
  const rayleigh = g.gasColumnDensity / g.gasLifetime / 1e10;
  const steady = g.gasProduction / (1 / g.gasLifetime + g.gasQuenchingRate);
  setText('gas-result', `При заданной столбовой концентрации: ${fmt(rayleigh)} R; ${fmt(watts)} Вт/(м²·ср). После ${fmt(g.gasTime)} с: N* = ${fmt(column)} м⁻², яркость ${fmt(dynamicLine.rayleigh)} R. Стационарное значение P/(A + Q) = ${fmt(steady)} м⁻². Радиационный выход A/(A + Q) = ${fmt(1 / (1 + g.gasLifetime * g.gasQuenchingRate))}. Столкновительное тушение не добавляет фотоны; химическая сеть не моделируется.`);
  $('gas-result').dataset.population = String(column);
  $('gas-result').dataset.radiance = String(watts);
  $('gas-result').dataset.line = JSON.stringify({ line, dynamicLine });
}

function svgNode(tag, attrs, parent) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, value] of Object.entries(attrs || {})) node.setAttribute(k, String(value));
  parent.append(node); return node;
}
function drawWorld() {
  const svg = $('world-view');
  const width = Math.max(280, Math.round(svg.getBoundingClientRect().width || 500));
  const height = Math.max(300, Math.min(390, width * .78));
  const center = [width / 2, height * .54];
  const radius = Math.min(width * .29, height * .31);
  const p = state.parameters;
  const R = p.earthRadiusKm;
  const inverse = p.geometry === 'inversion';
  const concave = p.geometry === 'concave';
  const projection = point => {
    let v = point;
    if (inverse && norm(v) > 1e-9) v = sphereInversion(v, R);
    return [center[0] + v[0] / R * radius, center[1] - v[1] / R * radius];
  };
  svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
  svg.setAttribute('height', height);
  svg.replaceChildren();
  const title = svgNode('title', {}, svg); title.textContent = 'Геометрия источника, поверхности и наблюдателя';
  const desc = svgNode('desc', {}, svg); desc.textContent = 'Диагностические линии показывают пути света. Геометрия инверсии преобразует исходные пути; она сохраняет физические результаты внешней модели.';
  const defs = svgNode('defs', {}, svg);
  const clip = svgNode('clipPath', { id: 'world-clip' }, defs);
  svgNode('rect', { x: 1, y: 30, width: width - 2, height: height - 60 }, clip);
  const group = svgNode('g', { 'clip-path': 'url(#world-clip)' }, svg);
  const label = (text, x, y, anchor = 'middle', parent = svg) => { const node = svgNode('text', { x, y, 'text-anchor': anchor, fill: 'var(--ink)', 'font-size': 12 }, parent); node.textContent = text; return node; };
  const circle = (rad, attrs) => svgNode('circle', { cx: center[0], cy: center[1], r: rad, ...attrs }, group);
  const ground = concave || inverse ? 'none' : 'var(--earth-color)';
  circle(radius, { fill: ground, 'fill-opacity': .25, stroke: 'var(--earth-color)', 'stroke-width': 2 });
  const atmosphereRadius = concave ? radius * (1 - p.atmosphereHeightKm / R) : inverse ? radius / (1 + p.atmosphereHeightKm / R) : radius * (1 + p.atmosphereHeightKm / R);
  circle(atmosphereRadius, { fill: 'none', stroke: 'var(--scatter-color)', 'stroke-width': 3, 'stroke-opacity': .65 });
  if (concave) circle(radius * result.diagnostics.starRadiusKm / R, { fill: 'none', stroke: 'var(--star-color)', 'stroke-width': 1, 'stroke-dasharray': '2 5' });
  const observer = [0, concave ? R - p.observerAltitudeKm : R + p.observerAltitudeKm, 0];
  const po = projection(observer);
  svgNode('circle', { cx: po[0], cy: po[1], r: 4, fill: 'var(--ink)' }, group);
  label('наблюдатель', po[0] + 9, po[1] - 10, 'start');
  const h = result.sun.elevationDeg * DEG;
  const sourcePos = result.sun.position;
  let source;
  if (concave && sourcePos) {
    const horizontal = Math.hypot(sourcePos[0], sourcePos[2]);
    source = [horizontal, sourcePos[1], 0];
  } else source = add(observer, mul([Math.cos(h), Math.sin(h), 0], R * 2.4));
  const sourceDirection = unit(source.map((x, i) => x - observer[i]));
  const points = [];
  for (let i = 0; i <= 90; i++) {
    const distance = R * 2.2 * (i / 90);
    const point = concave ? add(observer, mul(source.map((v, k) => v - observer[k]), i / 90)) : add(observer, mul(sourceDirection, distance));
    // The Earth blocks the reference ray: stop its drawn incident segment at the first ground crossing.
    if (!concave && i > 0 && norm(point) < R - .001) break;
    points.push(projection(point));
  }
  if (points.length > 1) svgNode('path', { d: points.map((v, i) => `${i ? 'L' : 'M'}${v[0].toFixed(3)},${v[1].toFixed(3)}`).join(' '), fill: 'none', stroke: 'var(--sun-color)', 'stroke-width': 2, 'stroke-dasharray': '5 4' }, group);
  // Parallel reference rays or divergent finite-source rays, transformed point by point in inversion mode.
  for (const theta of [-1.0, -.5, .5, 1.0]) {
    const target = [R * Math.sin(theta), R * Math.cos(theta), 0];
    const toSource = concave ? unit(source.map((v, k) => v - target[k])) : sourceDirection;
    const normal = concave ? mul(target, -1 / R) : mul(target, 1 / R);
    if (dot(normal, toSource) <= 0) continue;
    const length = concave ? norm(source.map((v, k) => v - target[k])) : R * 2;
    const path = Array.from({ length: 65 }, (_, i) => projection(add(target, mul(toSource, length * i / 64))));
    svgNode('path', { d: path.map((v, i) => `${i ? 'L' : 'M'}${v[0].toFixed(3)},${v[1].toFixed(3)}`).join(' '), fill: 'none', stroke: 'var(--sun-color)', 'stroke-width': 1, 'stroke-opacity': .35, 'stroke-dasharray': '3 6' }, group);
  }
  if (concave) {
    const ps = projection(source);
    svgNode('circle', { cx: ps[0], cy: ps[1], r: 6, fill: p.sunEnabled ? 'var(--sun-color)' : 'none', stroke: 'var(--sun-color)', 'stroke-width': 2 }, group);
    label('внутренний источник', center[0], height - 35);
    if (p.occultor) {
      const r = 18, a = (p.occultorPhaseDeg - 90) * DEG, half = p.occultorWidthDeg * DEG / 2;
      const A = [ps[0] + r * Math.cos(a - half), ps[1] + r * Math.sin(a - half)];
      const B = [ps[0] + r * Math.cos(a + half), ps[1] + r * Math.sin(a + half)];
      svgNode('path', { d: `M${A} A${r} ${r} 0 ${half > Math.PI / 2 ? 1 : 0} 1 ${B}`, fill: 'none', stroke: 'var(--ink)', 'stroke-width': 4 }, group);
      label('добавлен экран', center[0], 24);
    } else label('прозрачная полость · без экрана', center[0], 24);
  } else if (inverse) {
    svgNode('circle', { cx: center[0], cy: center[1], r: 3, fill: 'var(--star-color)' }, group);
    label('r → ∞', center[0], center[1] + 19);
    label('ρ = R²/r · карта исходных лучей', center[0], 24);
    label('центр карты — предел бесконечности', center[0], height - 35);
  } else {
    label('удалённый источник · параллельный свет', center[0], 24);
    label(result.sun.aboveHorizon ? 'прямой путь над горизонтом' : 'Земля перекрывает прямой путь', center[0], height - 35);
  }
  label('синий контур: граница атмосферы', center[0], height - 14);
  setText('world-caption', 'Линии — диагностические трассы. Толщина атмосферы показана в масштабе; облачные слои исследуются в виде неба.');
}

function viewDirection(x, y, aspect) {
  const azimuth = (result.sun.azimuthDeg + state.display.viewAzimuthDeg) * DEG;
  const elevation = state.display.viewElevationDeg * DEG;
  const forward = [Math.cos(elevation) * Math.sin(azimuth), Math.sin(elevation), Math.cos(elevation) * Math.cos(azimuth)];
  const right = [Math.cos(azimuth), 0, -Math.sin(azimuth)];
  const up = [-Math.sin(elevation) * Math.sin(azimuth), Math.cos(elevation), -Math.sin(elevation) * Math.cos(azimuth)];
  const f = Math.tan(36 * DEG);
  return unit(add(add(forward, mul(right, x * f * aspect)), mul(up, y * f)));
}
function tone(value) {
  const mapped = 1 - Math.exp(-Math.max(0, value) * state.display.exposure);
  const srgb = mapped <= .0031308 ? 12.92 * mapped : 1.055 * Math.pow(mapped, 1 / 2.4) - .055;
  return Math.round(clamp(srgb, 0, 1) * 255);
}
async function renderSky(revision) {
  const canvas = $('sky-view');
  const ctx = canvas.getContext('2d', { alpha: false });
  const fine = state.display.quality === 'fine';
  const rect = canvas.getBoundingClientRect();
  const aspect = rect.width > 0 && rect.height > 0 ? rect.width / rect.height : 16 / 9;
  const width = fine ? 160 : 96, height = Math.round(width / aspect);
  canvas.width = width; canvas.height = height;
  const pixels = ctx.createImageData(width, height);
  const context = createModelContext(state.parameters);
  const gain = 10 ** state.display.emissionGainLog;
  const sunRadius = context.source.angularRadiusRad;
  const sunCosine = Math.cos(sunRadius);
  const sunSolidAngle = 2 * Math.PI * (1 - sunCosine);
  const diskRadiance = result.illumination.directRGB.map(v => v / sunSolidAngle);
  const pixelRadius = Math.atan(2 * Math.tan(36 * DEG) / height) * 1.5;
  const quality = fine ? { viewSteps: 32, sunSteps: 16 } : { viewSteps: 20, sunSteps: 10 };
  const samples = new Array(width * height);
  const begun = performance.now();
  for (let y = 0; y < height; y++) {
    if (revision !== renderRevision) return;
    for (let x = 0; x < width; x++) {
      const direction = viewDirection(2 * (x + .5) / width - 1, 1 - 2 * (y + .5) / height, width / height);
      const sample = sampleSky(direction, context, quality);
      samples[y * width + x] = sample;
      const values = sample.rgb.map((v, i) => v + (gain - 1) * sample.emission[i]);
      // Integrate the sub-pixel solar disc rather than losing it between ray centres.
      // Only nearby pixels need 8×8 angular coverage samples; transfer is the same
      // finite-disc proxy used by the kernel, with the centre-ray transmittance.
      if (state.parameters.sunEnabled && dot(direction, context.source.direction) > Math.cos(sunRadius + pixelRadius)) {
        let hits = 0;
        for (let sy = 0; sy < 8; sy++) for (let sx = 0; sx < 8; sx++) {
          const sub = viewDirection(2 * (x + (sx + .5) / 8) / width - 1,
            1 - 2 * (y + (sy + .5) / 8) / height, width / height);
          if (dot(sub, context.source.direction) >= sunCosine) hits++;
        }
        for (let c = 0; c < 3; c++) values[c] += diskRadiance[c] * hits / 64 - sample.direct[c];
      }
      if (!values.every(Number.isFinite)) throw new Error('Неопределённая яркость луча.');
      const j = (y * width + x) * 4;
      pixels.data[j] = tone(values[0]); pixels.data[j + 1] = tone(values[1]); pixels.data[j + 2] = tone(values[2]); pixels.data[j + 3] = 255;
    }
    if (y % 4 === 3) { ctx.putImageData(pixels, 0, 0); await new Promise(resolve => requestAnimationFrame(resolve)); }
  }
  if (revision !== renderRevision) return;
  ctx.putImageData(pixels, 0, 0); skySamples = samples;
  canvas.dataset.sampleWidth = String(width); canvas.dataset.sampleHeight = String(height);
  canvas.dataset.samplesFinite = 'true'; canvas.dataset.elapsedMs = String(Math.round(performance.now() - begun));
  setText('render-status', `${width} × ${height} лучей · ${quality.viewSteps}/${quality.sunSteps} шагов · ${fmt((performance.now() - begun) / 1000, 1)} с`);
  setText('sky-caption', `Линейная яркость нормирована на опорную солнечную облучённость (ср⁻¹). Фиксированная экспозиция ×${fmt(state.display.exposure)}; цвет — трёхканальное приближение.`);
}

function update() {
  document.body.dataset.rendering = 'true';
  const revision = ++renderRevision;
  showError(null);
  try {
    fillControls();
    result = evaluateModel(state.parameters);
    updateMetrics(); drawWorld();
    setText('render-status', 'Расчёт лучей…');
    renderingPromise = renderSky(revision).then(() => {
      if (revision === renderRevision) { document.body.dataset.rendering = 'false'; document.body.dataset.ready = 'true'; }
    }).catch(error => { if (revision === renderRevision) { document.body.dataset.rendering = 'false'; showError(error); } });
  } catch (error) { document.body.dataset.rendering = 'false'; showError(error); }
  return renderingPromise;
}

function setPreset(name) {
  const preset = PRESETS[name]; if (!preset) return;
  state = { parameters: normalizeParameters({ ...DEFAULTS, sunEnabled: true, occultor: false, ...preset.parameters }),
    display: { ...DISPLAY_DEFAULTS, ...preset.display }, gas: { ...GAS_DEFAULTS } };
  $('scenario').value = name; update();
}
function markCustom() { $('scenario').value = 'custom'; }

function snapshot() {
  return { schema: SCHEMA, parameters: { ...state.parameters }, display: { ...state.display }, gas: { ...state.gas },
    results: result, assumptions: ['single-scattering atmosphere', 'two-stream cloud approximation', 'three spectral samples', 'prescribed airglow source'],
    observational_validation: false };
}
function exportState() {
  const blob = new Blob([JSON.stringify(snapshot(), null, 2) + '\n'], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a'); link.href = url; link.download = 'keum-concave-atmosphere.json'; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
async function importState(file) {
  if (!file) return;
  document.body.dataset.rendering = 'true';
  try {
    if (file.size > 200000) throw new Error('Размер файла превышает 200 КБ.');
    const value = JSON.parse(await file.text());
    if (!value || value.schema !== SCHEMA) throw new Error('Неизвестная схема файла. Ожидается keum.concave-atmosphere.v1.');
    if (!value.parameters || typeof value.parameters !== 'object' || Array.isArray(value.parameters)) throw new Error('В файле отсутствуют параметры модели.');
    for (const [key, expected] of Object.entries(DEFAULTS)) {
      if (!(key in value.parameters)) throw new Error(`В файле отсутствует параметр ${key}.`);
      const actual = value.parameters[key];
      if (typeof actual !== typeof expected || (typeof actual === 'number' && !Number.isFinite(actual))) throw new Error(`Некорректный тип параметра ${key}.`);
      const field = $(key);
      if (field && typeof actual === 'number') {
        if ((field.min !== '' && actual < Number(field.min)) || (field.max !== '' && actual > Number(field.max))) throw new Error(`Параметр ${key} вне диапазона интерфейса.`);
      }
    }
    if (!['exterior', 'concave', 'inversion'].includes(value.parameters.geometry)) throw new Error('Неизвестная геометрия.');
    const candidate = { parameters: normalizeParameters(value.parameters), display: validateDisplay(value.display), gas: validateGas(value.gas) };
    for (const key of Object.keys(DEFAULTS)) if (candidate.parameters[key] !== value.parameters[key]) throw new Error(`Параметр ${key} вне допустимой области; файл не изменил модель.`);
    state = candidate; markCustom(); await update();
    if (state.parameters.geometry === 'concave' &&
        value.results?.sun?.orbitRadiusKm !== result.sun.orbitRadiusKm) {
      setText('explanation', 'Условия пересчитаны для новой орбиты за пределами звёздного глобуса. ' + explain(result));
    }
  } catch (error) { document.body.dataset.rendering = 'false'; showError(error); }
}

function compareGeometries() {
  try {
    const exterior = { ...state.parameters, geometry: 'exterior', occultor: false };
    const inverse = { ...exterior, geometry: 'inversion' };
    const a = evaluateModel(exterior), b = evaluateModel(inverse);
    const ca = createModelContext(exterior), cb = createModelContext(inverse);
    const directions = [[0, 1, 0], unit([0, .1, 1]), unit([.5, .5, .5]), unit([-.4, .2, .8])];
    let error = Math.abs(a.illumination.directFraction - b.illumination.directFraction);
    for (const dir of directions) {
      const sa = sampleSky(dir, ca), sb = sampleSky(dir, cb);
      sa.rgb.forEach((v, i) => { error = Math.max(error, Math.abs(v - sb.rgb[i])); });
    }
    $('comparison').dataset.error = String(error);
    $('comparison').dataset.equivalent = String(error <= 1e-10);
    $('comparison').textContent = `Внешняя модель и её инверсионная карта: максимальная разность прямого потока и четырёх направлений яркости ${fmt(error)}. Оптические расчёты одинаковы; меняется отображение координат. Буквальная внутренняя оболочка — отдельная модель.`;
  } catch (error) { showError(error); }
}

const customOption = document.createElement('option'); customOption.value = 'custom'; customOption.textContent = 'Свои параметры'; $('scenario').append(customOption);
for (const key of Object.keys(DEFAULTS)) {
  if (key in DISPLAY_DEFAULTS) continue;
  const node = $(key); if (!node) continue;
  node.addEventListener(node.type === 'range' ? 'input' : 'change', () => {
    try { const raw = node.type === 'checkbox' ? node.checked : node.tagName === 'SELECT' ? node.value : finite(Number(node.value), key);
      state.parameters = normalizeParameters({ ...state.parameters, [key]: raw }); markCustom(); update();
    } catch (error) { showError(error); }
  });
}
for (const key of Object.keys(DISPLAY_DEFAULTS)) {
  if (key === 'quality') continue;
  const node = $(key); if (!node) continue;
  node.addEventListener(node.type === 'range' ? 'input' : 'change', () => {
    try { state.display = validateDisplay({ ...state.display, [key]: Number(node.value) }); markCustom(); update(); }
    catch (error) { showError(error); }
  });
}
for (const key of Object.keys(GAS_DEFAULTS)) {
  $(key)?.addEventListener('change', () => {
    try { state.gas = validateGas({ ...state.gas, [key]: Number($(key).value) }); updateGas(); showError(null); }
    catch (error) { showError(error); }
  });
}
$('scenario').addEventListener('change', event => setPreset(event.target.value));
$('render-quality').addEventListener('change', event => { state.display.quality = event.target.value; update(); });
$('reset').addEventListener('click', () => setPreset('clear'));
$('export-state').addEventListener('click', exportState);
$('import-state').addEventListener('change', event => importState(event.target.files[0]));
$('compare')?.addEventListener('click', compareGeometries);
$('look-at-sun')?.addEventListener('click', () => { state.display.viewAzimuthDeg = 0; state.display.viewElevationDeg = clamp(result.sun.elevationDeg, 0, 80); update(); });
window.addEventListener('resize', () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(drawWorld, 80); });
window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', drawWorld);
$('sky-view').addEventListener('pointermove', event => {
  const rect = event.currentTarget.getBoundingClientRect();
  const x = Math.floor((event.clientX - rect.left) / rect.width * event.currentTarget.width);
  const y = Math.floor((event.clientY - rect.top) / rect.height * event.currentTarget.height);
  const sample = skySamples[y * event.currentTarget.width + x];
  if (sample && $('pixel-readout')) setText('pixel-readout', `Яркость луча RGB/E₀: ${sample.rgb.map(v => fmt(v, 5)).join(' · ')} ср⁻¹, до экспозиции и усиления.`);
});
setPreset('clear');
