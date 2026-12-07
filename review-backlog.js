const $ = id => document.getElementById(id);
const labels = {passage: 'Найти отрывок', editorial_passage: 'Рецензия атрибуции',
  editorial_claim: 'Рецензия утверждения', metadata: 'Проверка метаданных',
  image_concept: 'Изображение и концепция', empirical_readiness: 'Условия эксперимента'};
let report, limit = 50, selected;
function render() {
  const query = $('filter').value.toLowerCase(), kind = $('kind').value;
  const matches = report.tasks.filter(task => (!kind || task.kind === kind) &&
    (!query || JSON.stringify([task.title, task.id, task.context]).toLowerCase().includes(query)));
  $('tasks').replaceChildren();
  for (const task of matches.slice(0, limit)) {
    const row = document.createElement('tr');
    for (const value of [task.title, labels[task.kind] || task.kind]) {
      const cell = document.createElement('td'); cell.textContent = value; row.append(cell);
    }
    const cell = document.createElement('td'), button = document.createElement('button');
    button.textContent = 'Открыть'; button.onclick = () => show(task); cell.append(button); row.append(cell);
    $('tasks').append(row);
  }
  $('count').textContent = 'Показано ' + Math.min(limit, matches.length) + ' из ' + matches.length + ' задач выбранного вида.';
  $('more').hidden = limit >= matches.length;
}
function show(task) {
  selected = task; $('selected').hidden = false; $('selected-title').textContent = task.title;
  $('requirements').replaceChildren();
  for (const text of task.required_evidence) {
    const item = document.createElement('li'); item.textContent = text; $('requirements').append(item);
  }
  $('detail').textContent = JSON.stringify(task.context, null, 2);
}
$('more').onclick = () => {limit += 50; render();};
for (const name of ['kind', 'filter']) $(name).oninput = () => {limit = 50; render();};
$('download').onclick = () => {
  if (!selected) return;
  const packet = {schema: 'keum.review-backlog-task.v1', task: selected,
    input_manifest: report.input_manifest, queue_sha256: report.queue_sha256,
    decision: null, canonical_promotion_permitted: false};
  const url = URL.createObjectURL(new Blob([JSON.stringify(packet, null, 2) + '\n'], {type: 'application/json'}));
  const link = document.createElement('a'); link.href = url; link.download = selected.id.replace(':', '-') + '.json'; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
fetch('./backlog.json').then(response => {if (!response.ok) throw Error('Очередь недоступна или её аудит устарел.'); return response.json();})
  .then(value => {
    report = value;
    for (const [kind, count] of Object.entries(report.summary.tasks_by_kind)) {
      const option = document.createElement('option'); option.value = kind; option.textContent = (labels[kind] || kind) + ': ' + count; $('kind').append(option);
    }
    for (const [key, title] of [['reference_records', 'записей'], ['normalized_doi_count', 'DOI'],
      ['located_pairs', 'пар с отрывком'], ['pending_passage_pairs', 'пар без отрывка'],
      ['metadata_unresolved_contradictions', 'противоречий']]) {
      const metric = document.createElement('div'); metric.className = 'metric'; metric.textContent = report.summary[key] + ' ' + title; $('summary').append(metric);
    }
    render(); document.body.dataset.ready = 'true';
  }).catch(error => {$('error').textContent = error.message; $('error').hidden = false;});
