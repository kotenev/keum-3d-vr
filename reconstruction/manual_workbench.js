'use strict';
const $ = id => document.getElementById(id), NS = 'http://www.w3.org/2000/svg';
const identity = [[1, 0, 0], [0, 1, 0], [0, 0, 1]], alignmentMath = globalThis.KeumAlignment;
const checkLabels = {source_provenance: 'Происхождение оригинала', concept_mapping: 'Соответствие концепции изображению',
  topology: 'Топология', text_labels: 'Текстовые подписи', alignment: 'Совмещение и масштаб', geometry: 'Геометрия указанной области'};
const emptyPoints = () => ({reference: [], model: []});
let width = 0, height = 0, points = emptyPoints(), calibration = emptyPoints(), fit = null;
let shapes = [], candidates = [], analysisSize = null, pending = null, history = [];
let sourceArtifact = null, modelArtifact = null, sourceURL = null, modelURL = null, ocr = null, ocrCandidate = null;

for (const [key, label] of Object.entries(checkLabels)) {
  const section = document.createElement('div'); section.className = 'check';
  const title = document.createElement('label'); title.textContent = label;
  const choice = document.createElement('select'); choice.id = 'check_' + key;
  for (const [value, text] of [['pending', 'Не проверено'], ['passed', 'Проверено'], ...(key === 'text_labels' ? [['not_applicable', 'Подписей в области нет']] : [])]) {
    const option = document.createElement('option'); option.value = value; option.textContent = text; choice.append(option);
  }
  const notes = document.createElement('textarea'); notes.id = 'notes_' + key; notes.placeholder = 'Что проверено и на каком основании';
  choice.addEventListener('change', changed); notes.addEventListener('input', changed);
  section.append(title, choice, notes); $('checks').append(section);
}
function el(name, attrs = {}) {
  const element = document.createElementNS(NS, name);
  for (const [key, value] of Object.entries(attrs)) element.setAttribute(key, String(value));
  return element;
}
function changed() { $('status').value = 'draft'; }
function saveHistory() {
  history.push(JSON.stringify({points, calibration, fit, shapes}));
  if (history.length > 100) history.shift();
  changed(); $('validationOnly').checked = false;
}
function clearAnnotation() {
  points = emptyPoints(); calibration = emptyPoints(); fit = null; shapes = []; pending = null; history = [];
  changed();
  for (const key of Object.keys(checkLabels)) { $('check_' + key).value = 'pending'; $('notes_' + key).value = ''; }
  $('validationOnly').checked = false; $('alignmentMethod').value = '';
}
function pixel(event) {
  const rect = $('draw').getBoundingClientRect();
  return [+(Math.max(0, Math.min(width, (event.clientX - rect.left) / rect.width * width))).toFixed(2),
    +(Math.max(0, Math.min(height, (event.clientY - rect.top) / rect.height * height))).toFixed(2)];
}
function displayPoint(side, point) { return side === 'model' && fit ? alignmentMath.transform(fit.matrix, point) : point; }
function metrics() {
  const a = points.reference, b = points.model.map(point => displayPoint('model', point));
  const result = {reference_points: a.length, model_points: b.length, shapes: shapes.length,
    frame: fit ? 'после преобразования model → source' : 'исходные координаты без матрицы',
    calibration_reference_points: calibration.reference.length, calibration_model_points: calibration.model.length};
  if (a.length && a.length === b.length) {
    const measured = alignmentMath.residuals(a, points.model, fit ? fit.matrix : identity);
    result.rmse_px = measured.rmse_px; result.max_error_px = measured.max_error_px;
    result.pair_errors_px = measured.rows.map(row => row.error_px);
    const distance = (point, values) => Math.min(...values.map(other => (point[0] - other[0]) ** 2 + (point[1] - other[1]) ** 2));
    result.chamfer_px2 = a.reduce((sum, point) => sum + distance(point, b), 0) / a.length + b.reduce((sum, point) => sum + distance(point, a), 0) / b.length;
  } else result.metric_status = 'Нужны сопоставленные проверочные пары';
  if (fit) {
    try { alignmentMath.replay(fit, points, [width, height]); result.coordinate_sets_disjoint = true; }
    catch (error) { result.coordinate_sets_disjoint = false; result.validation_blocker = error.message; }
  }
  return result;
}
function table(container, values) {
  const result = document.createElement('table'), header = document.createElement('tr');
  for (const text of ['#', 'Оригинал', 'Модель до преобразования']) { const th = document.createElement('th'); th.textContent = text; header.append(th); }
  result.append(header);
  for (let index = 0; index < Math.max(values.reference.length, values.model.length); index++) {
    const row = document.createElement('tr');
    for (const text of [index + 1, values.reference[index]?.join(', ') || '—', values.model[index]?.join(', ') || '—']) {
      const td = document.createElement('td'); td.textContent = String(text); row.append(td);
    }
    result.append(row);
  }
  $(container).replaceChildren(result);
}
function svgTransform() {
  const matrix = fit.matrix;
  return `matrix(${matrix[0][0]} ${matrix[1][0]} ${matrix[0][1]} ${matrix[1][1]} ${matrix[0][2]} ${matrix[1][2]})`;
}
function positionModelImage() {
  $('modelPreview').style.transformOrigin = '0 0';
  if (!fit || !width || !height) { $('modelPreview').style.transform = ''; return; }
  const sx = $('source').clientWidth / width, sy = $('source').clientHeight / height, m = fit.matrix;
  $('modelPreview').style.transform = `matrix(${m[0][0]},${m[1][0] * sy / sx},${m[0][1] * sx / sy},${m[1][1]},${m[0][2] * sx},${m[1][2] * sy})`;
}
function draw() {
  const svg = $('draw'); svg.replaceChildren();
  if (width && height) svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
  $('modelPreview').hidden = !modelURL || !$('showCandidates').checked; positionModelImage();
  const sx = analysisSize ? width / analysisSize[0] : 1, sy = analysisSize ? height / analysisSize[1] : 1;
  if ($('showCandidates').checked) for (const candidate of candidates) {
    let node;
    if (candidate.type === 'line' && candidate.xyxy) {
      const [x1, y1, x2, y2] = candidate.xyxy;
      node = el('line', {x1: x1 * sx, y1: y1 * sy, x2: x2 * sx, y2: y2 * sy, stroke: '#f6c15b', 'stroke-width': 1, opacity: .5});
    } else if (candidate.type === 'circle') node = el('ellipse', {cx: candidate.cx * sx, cy: candidate.cy * sy, rx: candidate.r * sx, ry: candidate.r * sy, stroke: '#f6c15b', fill: 'none', opacity: .4});
    else if (candidate.type === 'polygon' && Array.isArray(candidate.vertices)) node = el('polygon', {points: candidate.vertices.map(point => [point[0] * sx, point[1] * sy].join(',')).join(' '), stroke: '#b78aff', fill: 'none', opacity: .35});
    if (node) { if (fit) node.setAttribute('transform', svgTransform()); svg.append(node); }
  }
  if (ocr && $('showOcr').checked) for (const word of ocr.words) {
    const [x, y, w, h] = word.bbox_xywh, box = el('rect', {x, y, width: w, height: h, fill: 'none', stroke: '#ffb57d', 'stroke-dasharray': '3 3', 'stroke-width': 1, 'data-ocr': 'candidate'});
    const title = el('title'); title.textContent = `${word.text} · confidence ${word.confidence} · не проверено`; box.append(title); svg.append(box);
  }
  for (const shape of shapes) {
    if (shape.type === 'line') svg.append(el('line', {x1: shape.a[0], y1: shape.a[1], x2: shape.b[0], y2: shape.b[1], stroke: '#b4ff9c', 'stroke-width': 2}));
    if (shape.type === 'circle') svg.append(el('circle', {cx: shape.a[0], cy: shape.a[1], r: Math.hypot(shape.b[0] - shape.a[0], shape.b[1] - shape.a[1]), stroke: '#b4ff9c', 'stroke-width': 2, fill: 'none'}));
  }
  for (const [group, values] of [['V', points], ['C', calibration]]) {
    for (const [side, color] of [['reference', '#37e9fa'], ['model', '#ff77ce']]) {
      if (!$(side === 'reference' ? 'showReference' : 'showModel').checked) continue;
      values[side].forEach((point, index) => {
        const [x, y] = displayPoint(side, point);
        svg.append(el('circle', {cx: x, cy: y, r: group === 'C' ? 7 : 5, stroke: group === 'C' ? color : '#07101c', 'stroke-width': 1.5, fill: group === 'C' ? 'none' : color}));
        const text = el('text', {x: x + 7, y: y - 7, fill: color, 'font-size': 13}); text.textContent = group + (index + 1); svg.append(text);
      });
    }
  }
  $('log').textContent = JSON.stringify(metrics(), null, 2);
  $('bindings').textContent = JSON.stringify({source_sha256: sourceArtifact?.sha256 || null, model_sha256: modelArtifact?.sha256 || null}, null, 2);
  $('fitStatus').textContent = fit ? `Рассчитана матрица ${fit.kind}; статус проверки не повышен.` : 'Матрица не рассчитана. Координаты сравниваются без преобразования.';
  $('fitDiagnostics').textContent = fit ? JSON.stringify({matrix: fit.matrix, ...fit.diagnostics}, null, 2) : '';
  table('records', points); table('calibrationRecords', calibration);
}
async function sha256(file) {
  if (!crypto.subtle) throw Error('Для SHA-256 нужен Web Crypto: современный браузер и локальный файл либо localhost.');
  const buffer = await crypto.subtle.digest('SHA-256', await file.arrayBuffer());
  return [...new Uint8Array(buffer)].map(value => value.toString(16).padStart(2, '0')).join('');
}
function reportError(error) { alert(error.message || String(error)); }
function validPoint(point) { return Array.isArray(point) && point.length === 2 && point.every(Number.isFinite) && point[0] >= 0 && point[0] <= width && point[1] >= 0 && point[1] <= height; }

$('draw').addEventListener('pointerdown', event => {
  if (!sourceArtifact) return;
  try {
    const position = pixel(event), mode = $('mode').value;
    if (mode === 'erase') {
      const all = [['validation', points], ['calibration', calibration]].flatMap(([group, values]) => ['reference', 'model'].flatMap(side => values[side].map((point, index) => {
        const visible = displayPoint(side, point); return {group, side, index, distance: Math.hypot(visible[0] - position[0], visible[1] - position[1])};
      }))).sort((a, b) => a.distance - b.distance);
      if (all.length && all[0].distance < 20) {
        saveHistory(); const chosen = all[0]; (chosen.group === 'calibration' ? calibration : points)[chosen.side].splice(chosen.index, 1);
        if (chosen.group === 'calibration') fit = null;
      }
    } else if (['reference', 'model', 'calibration_reference', 'calibration_model'].includes(mode)) {
      const isCalibration = mode.startsWith('calibration_'), side = mode.endsWith('model') ? 'model' : 'reference';
      const raw = side === 'model' && fit ? alignmentMath.inverse(fit.matrix, position) : position;
      const point = raw.map(value => +value.toFixed(6));
      if (!validPoint(point)) throw Error('Точка модели после обратного преобразования вне её исходного размера.');
      saveHistory(); (isCalibration ? calibration : points)[side].push(point);
      if (isCalibration) fit = null;
    } else {
      saveHistory(); if (pending) { shapes.push({type: mode, a: pending, b: position}); pending = null; } else pending = position;
    }
    draw();
  } catch (error) { reportError(error); }
});
$('mode').onchange = () => { pending = null; };
$('fitAlignment').onclick = () => {
  try {
    if (!sourceArtifact || !modelArtifact) throw Error('Сначала загрузите оригинал и модель.');
    const next = alignmentMath.fit($('fitKind').value, calibration.reference, calibration.model);
    alignmentMath.replay(next, points, [width, height]);
    saveHistory(); fit = next; $('check_alignment').value = 'pending'; $('notes_alignment').value = ''; draw();
  } catch (error) { reportError(error); }
};
$('clearFit').onclick = () => { saveHistory(); fit = null; $('check_alignment').value = 'pending'; draw(); };
$('fitKind').onchange = () => { if (fit) { saveHistory(); fit = null; draw(); } };

$('image').onchange = async event => {
  try {
    const file = event.target.files[0]; if (!file) return;
    if (sourceArtifact && (points.reference.length || points.model.length || calibration.reference.length || calibration.model.length)
      && !confirm('Смена оригинала очистит разметку и привязку модели. Продолжить?')) { event.target.value = ''; return; }
    const digest = await sha256(file), url = URL.createObjectURL(file);
    await new Promise((resolve, reject) => { $('source').onload = resolve; $('source').onerror = () => reject(Error('Не удалось прочитать изображение')); $('source').src = url; });
    if (sourceURL) URL.revokeObjectURL(sourceURL); sourceURL = url;
    width = $('source').naturalWidth; height = $('source').naturalHeight; clearAnnotation();
    sourceArtifact = {sha256: digest}; $('sourcePath').value = file.name; $('right').value = width; $('bottom').value = height;
    modelArtifact = null; candidates = []; analysisSize = null; $('modelFile').value = ''; $('modelPath').value = '';
    if (modelURL) URL.revokeObjectURL(modelURL); modelURL = null; $('modelPreview').removeAttribute('src');
    ocr = ocrCandidate = null; $('ocrFile').value = ''; $('ocrTsv').value = ''; $('ocrWords').replaceChildren(); $('ocrStatus').textContent = 'OCR не загружен.';
    draw();
  } catch (error) { reportError(error); }
};
$('modelFile').onchange = async event => {
  try {
    const file = event.target.files[0]; if (!file) return;
    if (!sourceArtifact) throw Error('Сначала загрузите оригинал.');
    const digest = await sha256(file), isSvg = file.name.toLowerCase().endsWith('.svg');
    const parsed = isSvg ? null : JSON.parse(await file.text());
    if (parsed?.schema === 'keum.reconstruction.v1' && (parsed.sha256 !== sourceArtifact.sha256 || JSON.stringify(parsed.original_size) !== JSON.stringify([width, height]))) throw Error('Кандидаты принадлежат другим исходным байтам или размерам.');
    clearAnnotation(); if (modelURL) URL.revokeObjectURL(modelURL); modelURL = null;
    modelArtifact = {sha256: digest}; $('modelPath').value = file.name; $('modelKind').value = isSvg ? 'svg' : parsed?.schema === 'keum.reconstruction.v1' ? 'candidates_json' : 'model_json';
    candidates = []; analysisSize = null;
    if (isSvg) { modelURL = URL.createObjectURL(file); $('modelPreview').src = modelURL; }
    else {
      const geometry = parsed.geometry || parsed.primitives || parsed.candidates || {};
      candidates = Array.isArray(geometry) ? geometry : [...(geometry.lines || []).map(value => ({...value, type: 'line'})), ...(geometry.circles || []).map(value => ({...value, type: 'circle'})), ...(geometry.polygons || []).map(value => ({...value, type: 'polygon'}))];
      if (Array.isArray(parsed.analysis_size) && parsed.analysis_size.length === 2 && parsed.analysis_size.every(value => Number.isFinite(value) && value > 0)) analysisSize = parsed.analysis_size;
    }
    draw();
  } catch (error) { reportError(error); }
};

function validateOcrRecord(record) {
  if (!sourceArtifact || record?.schema !== 'keum.ocr-candidates.v1' || record.status !== 'unverified-ocr-candidates'
    || record.source_sha256 !== sourceArtifact.sha256 || JSON.stringify(record.image_size) !== JSON.stringify([width, height])
    || record.coordinate_system !== 'source-image-pixels' || record.transcription_verified !== false || record.scientific_claim_verified !== false
    || !/^[0-9a-f]{64}$/.test(record.tsv_sha256) || !Array.isArray(record.words)) throw Error('OCR не соответствует исходным байтам, размерам или статусу кандидатов.');
}
async function loadOcr() {
  const file = $('ocrFile').files[0], tsv = $('ocrTsv').files[0];
  ocr = null; $('ocrWords').replaceChildren(); changed(); $('check_text_labels').value = 'pending'; $('notes_text_labels').value = '';
  if (!file) { $('ocrStatus').textContent = 'Загрузите ocr-candidates.json.'; draw(); return; }
  ocrCandidate = JSON.parse(await file.text()); validateOcrRecord(ocrCandidate);
  if (!tsv) { $('ocrStatus').textContent = 'Исходник совпал; загрузите ocr.tsv для проверки точных строк.'; draw(); return; }
  if (await sha256(tsv) !== ocrCandidate.tsv_sha256) throw Error('SHA-256 исходного OCR TSV не совпадает.');
  const lines = (await tsv.text()).replace(/^\uFEFF/, '').split(/\r?\n/);
  const fields = ['level', 'page_num', 'block_num', 'par_num', 'line_num', 'word_num', 'left', 'top', 'width', 'height', 'conf', 'text'];
  if (lines[0] !== fields.join('\t')) throw Error('Неверный заголовок OCR TSV.');
  const words = [], seen = new Set();
  lines.slice(1).forEach((line, index) => {
    if (!line) return;
    const values = line.split('\t'); if (values.length !== 12) throw Error('Неверное число полей OCR TSV.');
    const numbers = values.slice(0, 10).map(Number), confidence = Number(values[10]);
    if (!numbers.every(Number.isInteger) || !numbers.every(value => value >= 0) || numbers[0] < 1 || numbers[0] > 5 || !Number.isFinite(confidence) || confidence < -1 || confidence > 100) throw Error('Некорректные числовые поля OCR TSV.');
    if (numbers[0] !== 5 || !values[11].trim()) return;
    const [left, top, w, h] = numbers.slice(6, 10), key = numbers.slice(1, 6).join('/');
    if (numbers[1] !== 1 || w <= 0 || h <= 0 || left + w > width || top + h > height || seen.has(key)) throw Error('Некорректная рамка или повтор OCR locator.');
    seen.add(key);
    words.push({text: values[11], bbox_xywh: [left, top, w, h], confidence, tsv_line: index + 2,
      locator: Object.fromEntries(fields.slice(1, 6).map((field, i) => [field, numbers[i + 1]])),
      status: 'unverified-ocr-candidate', transcription_verified: false});
  });
  if (words.length !== ocrCandidate.words.length || words.some((word, i) => Object.keys(word).some(key => JSON.stringify(word[key]) !== JSON.stringify(ocrCandidate.words[i][key])))) throw Error('OCR JSON не воспроизводится из точных строк TSV.');
  ocr = {...ocrCandidate, words}; $('ocrStatus').textContent = `Привязки оригинала и TSV совпали; слов-кандидатов: ${words.length}. Текст не проверен.`;
  for (const word of words) { const row = document.createElement('p'); row.textContent = `${word.text} · confidence ${word.confidence} · bbox ${word.bbox_xywh.join(', ')} · TSV ${word.tsv_line}`; $('ocrWords').append(row); }
  draw();
}
for (const id of ['ocrFile', 'ocrTsv']) $(id).onchange = () => loadOcr().catch(error => { $('ocrStatus').textContent = 'OCR заблокирован: ' + error.message; draw(); reportError(error); });

$('load').onclick = () => $('review').click();
$('review').onchange = async event => {
  try {
    const file = event.target.files[0]; if (!file) return;
    if (!sourceArtifact) throw Error('Загрузите оригинал перед импортом разметки.');
    const data = JSON.parse(await file.text());
    if (!['keum.manual-review.v1', 'keum.manual-review.v2'].includes(data.schema)) throw Error('Неверная схема разметки.');
    if (JSON.stringify(data.image_size) !== JSON.stringify([width, height])) throw Error('Размеры загруженного оригинала не совпадают с разметкой.');
    if (data.source && data.source.sha256 !== sourceArtifact.sha256) throw Error('SHA-256 оригинала не совпадает.');
    if (data.model && (!modelArtifact || data.model.sha256 !== modelArtifact.sha256)) throw Error('Загрузите именно модель, указанную в разметке.');
    if (!data.points || !['reference', 'model'].every(key => Array.isArray(data.points[key]) && data.points[key].every(validPoint))) throw Error('Недопустимые проверочные точки.');
    const importedFit = data.alignment ? alignmentMath.replay(data.alignment, data.points, [width, height]) : null;
    const importedDraft = data.alignment_draft ? alignmentMath.draft(data.alignment_draft, [width, height]) : null;
    if (importedDraft && (importedFit || data.status !== 'draft')) throw Error('Незавершённая калибровка допустима только в черновике без рассчитанной матрицы.');
    if (importedFit && data.schema !== 'keum.manual-review.v2') throw Error('Для матрицы нужна схема v2.');
    clearAnnotation(); points = data.points; fit = importedFit;
    if (fit) { calibration = structuredClone(fit.calibration); $('fitKind').value = fit.kind; }
    if (importedDraft) { calibration = importedDraft.calibration; $('fitKind').value = importedDraft.kind; }
    shapes = Array.isArray(data.shapes) ? data.shapes.filter(shape => ['line', 'circle'].includes(shape.type) && validPoint(shape.a) && validPoint(shape.b)) : [];
    $('imageId').value = data.image_id; $('conceptId').value = data.concept_id; $('reviewer').value = data.reviewer || ''; $('notes').value = data.notes || '';
    $('scope').value = data.scope?.kind || 'full_image';
    if (data.scope?.kind === 'region') for (const [i, key] of ['left', 'top', 'right', 'bottom'].entries()) $(key).value = data.scope.bounds[i];
    $('regionFields').hidden = $('scope').value !== 'region';
    if (data.source) $('sourcePath').value = data.source.path;
    if (data.model) { $('modelPath').value = data.model.path; $('modelKind').value = data.model.kind; }
    for (const key of Object.keys(checkLabels)) { $('check_' + key).value = data.checks?.[key]?.status || 'pending'; $('notes_' + key).value = data.checks?.[key]?.notes || ''; }
    $('alignmentMethod').value = data.alignment_method || ''; $('validationOnly').checked = false;
    $('rmseLimit').value = data.acceptance?.rmse_px ?? ''; $('maxLimit').value = data.acceptance?.max_error_px ?? ''; $('acceptanceBasis').value = data.acceptance?.basis || '';
    $('status').value = 'draft'; draw();
    alert('Разметка импортирована как черновик. Матрица пересчитана, если указана. Повторно проверьте область, независимость точек и решения.');
  } catch (error) { reportError(error); } finally { event.target.value = ''; }
};
$('undo').onclick = () => { if (!history.length) return; ({points, calibration, fit, shapes} = JSON.parse(history.pop())); pending = null; changed(); $('validationOnly').checked = false; draw(); };
$('clear').onclick = () => { saveHistory(); points = emptyPoints(); calibration = emptyPoints(); fit = null; shapes = []; pending = null; draw(); };
for (const key of ['showCandidates', 'showReference', 'showModel', 'showOcr']) $(key).onchange = draw;
$('scope').onchange = () => { $('regionFields').hidden = $('scope').value !== 'region'; changed(); };
for (const key of ['imageId', 'conceptId', 'left', 'top', 'right', 'bottom', 'sourcePath', 'modelPath', 'modelKind', 'alignmentMethod', 'validationOnly', 'rmseLimit', 'maxLimit', 'acceptanceBasis', 'reviewer', 'notes']) $(key).addEventListener('change', changed);
window.addEventListener('resize', positionModelImage);

$('export').onclick = () => {
  try {
    if (!sourceArtifact) throw Error('Загрузите оригинал.');
    const status = $('status').value, reviewer = $('reviewer').value.trim(), notes = $('notes').value.trim(), scope = {kind: $('scope').value};
    if (scope.kind === 'region') {
      scope.bounds = ['left', 'top', 'right', 'bottom'].map(key => +$(key).value);
      const [l, t, r, b] = scope.bounds;
      if (!scope.bounds.every(Number.isFinite) || l < 0 || t < 0 || r > width || b > height || r <= l || b <= t) throw Error('Проверьте границы области.');
    }
    if (fit) alignmentMath.replay(fit, points, [width, height]);
    const hasUnfinishedCalibration = !fit && (calibration.reference.length || calibration.model.length);
    if (status !== 'draft' && hasUnfinishedCalibration) throw Error('Сначала рассчитайте матрицу: незавершённая калибровка сохраняется только как черновик.');
    const checks = Object.fromEntries(Object.keys(checkLabels).map(key => [key, {status: $('check_' + key).value, notes: $('notes_' + key).value.trim()}]));
    const acceptance = {rmse_px: $('rmseLimit').value === '' ? null : +$('rmseLimit').value, max_error_px: $('maxLimit').value === '' ? null : +$('maxLimit').value, basis: $('acceptanceBasis').value.trim()};
    if (status !== 'draft' && (!reviewer || !notes)) throw Error('Укажите проверяющего и обоснование.');
    if (status === 'verified') {
      if (!modelArtifact) throw Error('Загрузите проверенную модель SVG или JSON.');
      if (points.reference.length < 3 || points.reference.length !== points.model.length || ['reference', 'model'].some(key => new Set(points[key].map(point => JSON.stringify(point))).size !== points[key].length)) throw Error('Нужны минимум три разные сопоставленные проверочные пары.');
      if (!$('validationOnly').checked || !$('alignmentMethod').value.trim()) throw Error('Укажите метод совмещения и подтвердите отдельные контрольные точки.');
      if (Object.values(checks).some(check => check.status === 'pending' || !check.notes)) throw Error('Завершите все решения и их обоснования.');
      if (!acceptance.basis || !['rmse_px', 'max_error_px'].every(key => Number.isFinite(acceptance[key]) && acceptance[key] >= 0)) throw Error('Задайте допустимые ошибки и основание пределов.');
      const measured = metrics();
      if (measured.rmse_px > acceptance.rmse_px || measured.max_error_px > acceptance.max_error_px) throw Error('Измеренная ошибка превышает указанные пределы.');
    }
    const bounds = scope.bounds || [0, 0, width, height], epsilon = fit ? 1e-8 * Math.max(width, height) : 0;
    if ([...points.reference, ...points.model.map(point => displayPoint('model', point))].some(([x, y]) => x < bounds[0] - epsilon || x > bounds[2] + epsilon || y < bounds[1] - epsilon || y > bounds[3] + epsilon)) throw Error('Проверочные точки после преобразования выходят за область проверки.');
    const imageId = +$('imageId').value, conceptId = +$('conceptId').value;
    if (!Number.isInteger(imageId) || imageId < 1 || !Number.isInteger(conceptId) || conceptId < 1) throw Error('ID должны быть положительными целыми числами.');
    const sourcePath = $('sourcePath').value.trim(), modelPath = $('modelPath').value.trim();
    if (!sourcePath || (modelArtifact && !modelPath)) throw Error('Укажите относительные пути загруженных файлов.');
    const data = {schema: 'keum.manual-review.v2', image_id: imageId, concept_id: conceptId, status, reviewer, notes,
      reviewed_at: status === 'draft' ? null : new Date().toISOString(), coordinate_system: 'source-image-pixels', image_size: [width, height],
      source: {path: sourcePath, sha256: sourceArtifact.sha256}, scope, points, shapes, checks, acceptance,
      point_usage: $('validationOnly').checked ? 'validation_only' : 'unconfirmed', alignment_method: $('alignmentMethod').value.trim(),
      claim: 'Scoped geometry declaration only; no scientific validation'};
    if (modelArtifact) data.model = {path: modelPath, sha256: modelArtifact.sha256, kind: $('modelKind').value};
    if (fit) data.alignment = fit;
    if (hasUnfinishedCalibration) data.alignment_draft = {schema: 'keum.geometry-alignment-draft.v1',
      kind: $('fitKind').value, coordinate_system: 'source-image-pixels', calibration};
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2) + '\n'], {type: 'application/json'}));
    const link = document.createElement('a'); link.href = url; link.download = `keum-review-${imageId}-${conceptId}-v2.json`; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) { reportError(error); }
};
draw();
