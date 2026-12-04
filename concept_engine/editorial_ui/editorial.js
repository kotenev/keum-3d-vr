"use strict";
const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="review-token"]').content;
let state = null, draft = null, selected = null, validation = null, validatedText = null, artifact = null;
const attestationLabels = {
  scope_acknowledged: "Принимаю указанную область задания",
  no_scientific_promotion: "Решение не является научным одобрением теории",
  source_examined_at_declared_locator: "Я прочитал(а) источник в указанном месте",
  statement_and_limits_checked: "Я проверил(а) формулировку и ограничения"
};
for (const [key, text] of Object.entries(attestationLabels)) {
  const label = document.createElement("label"); label.textContent = text;
  const select = document.createElement("select"); select.id = "attest-" + key;
  for (const [value, name] of [["", "Не указано"], ["true", "Да"], ["false", "Нет"]]) {
    const option = document.createElement("option"); option.value = value; option.textContent = name; select.append(option);
  }
  label.append(select); $("attestations").append(label);
}
function valueBool(id) { return $(id).value === "" ? null : $(id).value === "true"; }
function fillBool(id, value) { $(id).value = value === null || value === undefined ? "" : String(value); }
function message(text, error = false) { $("message").textContent = text; $("message").className = "message" + (error ? " error" : ""); }
function invalidate() { validation = null; validatedText = null; $("append").disabled = true; $("confirm-append").checked = false; }
async function api(action, body) {
  const headers = {"X-Review-Token": token};
  const options = {headers};
  if (body !== undefined) { options.method = "POST"; headers["Content-Type"] = "application/json"; options.body = JSON.stringify(body); }
  const response = await fetch("/api/" + action, options); const data = await response.json();
  if (!response.ok) throw Error(data.reason || data.status || "Ошибка локального сервиса");
  return data;
}
async function perform(operation) { try { await operation(); } catch (error) { invalidate(); message("Действие остановлено: " + error.message, true); } }
function download(name, text) { const url = URL.createObjectURL(new Blob([text], {type: "application/json"})); const link = document.createElement("a"); link.href = url; link.download = name; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); }
function saveArtifact(value) { artifact = value; $("artifact").textContent = JSON.stringify(value, null, 2); $("artifact-panel").hidden = false; $("artifact-panel").open = true; }
function capture() {
  if (!draft) return;
  draft.reviewer = {reviewer_id: $("reviewer-id").value, display_name: $("reviewer-name").value,
    human_self_attested: valueBool("human"), independence_self_attested: valueBool("independence"),
    independence_statement: $("independence-note").value, identity_authenticated: false};
  if (!selected) return;
  const row = draft.decisions.find(value => value.item_id === selected);
  row.decision = $("outcome").value || null; row.reviewed_at = $("reviewed-at").value || null;
  row.rationale = $("rationale").value; row.supersedes_entry_sha256 = $("supersedes").value || null;
  for (const key of Object.keys(attestationLabels)) row.attestation[key] = valueBool("attest-" + key);
  row.attestation.source_versions = [];
  const item = state.packet.items.find(value => value.item_id === selected);
  item.sources.forEach((source, i) => { if ($("source-use-" + i).checked) row.attestation.source_versions.push({passage_id: source.id, source_url: source.source_url, source_sha256: $("source-hash-" + i).value}); });
}
function renderReviewer() {
  const reviewer = draft.reviewer; $("reviewer-id").value = reviewer.reviewer_id; $("reviewer-name").value = reviewer.display_name;
  fillBool("human", reviewer.human_self_attested); fillBool("independence", reviewer.independence_self_attested); $("independence-note").value = reviewer.independence_statement;
}
function textNode(parent, tag, content) { const node = document.createElement(tag); node.textContent = content; parent.append(node); return node; }
function choose(identifier, save = true) {
  if (save) capture(); selected = identifier; renderTasks();
  const item = state.packet.items.find(value => value.item_id === identifier);
  const row = draft.decisions.find(value => value.item_id === identifier);
  $("empty").hidden = true; $("item").hidden = false;
  $("item-title").textContent = item.item_id; $("item-scope").textContent = "Область: " + item.scope;
  $("statement").textContent = item.statement; $("concept").textContent = "Концепция " + item.concept.id + ": " + item.concept.name + ". " + (item.concept.description || "");
  $("reference").textContent = "Источник: " + [item.reference.author, item.reference.title, item.reference.year, item.reference.doi].filter(Boolean).join(" · ");
  $("item-json").textContent = JSON.stringify(item, null, 2); $("sources").replaceChildren();
  item.sources.forEach((source, i) => {
    const box = document.createElement("div"); box.className = "source"; textNode(box, "h3", "Локатор " + source.id);
    const url = new URL(source.source_url); if (url.protocol !== "https:") throw Error("Источник должен использовать HTTPS");
    const link = textNode(box, "a", source.source_url); link.href = source.source_url; link.target = "_blank"; link.rel = "noopener noreferrer";
    textNode(box, "p", "Издание: " + source.edition); textNode(box, "p", source.source_identity_note);
    textNode(box, "pre", JSON.stringify({locator: source.locator, excerpt: source.excerpt, excerpt_digest: source.excerpt_digest, scope_note: source.scope_note}, null, 2));
    textNode(box, "small", source.source_sha256 ? "SHA в задании: " + source.source_sha256 : "Версия HTML заранее не закреплена; введённый SHA останется самоотчётом.");
    const used = row.attestation.source_versions.find(value => value.passage_id === source.id);
    const label = document.createElement("label"), checkbox = document.createElement("input"); checkbox.type = "checkbox"; checkbox.id = "source-use-" + i; checkbox.checked = Boolean(used);
    label.append(checkbox, document.createTextNode(" Указываю эту версию среди фактически использованных источников")); box.append(label);
    const hashLabel = textNode(box, "label", "SHA-256 использованных байтов"); const input = document.createElement("input"); input.id = "source-hash-" + i; input.value = used ? used.source_sha256 : ""; hashLabel.append(input);
    if (source.source_sha256) { const copy = textNode(box, "button", "Подставить закреплённый SHA"); copy.type = "button"; copy.onclick = () => { input.value = source.source_sha256; invalidate(); capture(); }; }
    $("sources").append(box);
  });
  $("outcome").value = row.decision || ""; $("reviewed-at").value = row.reviewed_at || ""; $("rationale").value = row.rationale;
  $("supersedes").value = row.supersedes_entry_sha256 || "";
  for (const key of Object.keys(attestationLabels)) fillBool("attest-" + key, row.attestation[key]);
}
function renderTasks() {
  $("tasks").replaceChildren(); if (!state || !state.packet) return;
  const query = $("filter").value.toLocaleLowerCase(), kind = $("kind").value;
  for (const item of state.packet.items) {
    if (kind && item.kind !== kind || query && ![item.item_id, item.statement, item.concept.name, item.reference.title].join(" ").toLocaleLowerCase().includes(query)) continue;
    const button = textNode($("tasks"), "button", item.concept.id + " · " + item.concept.name + "\n" + item.item_id);
    button.className = "task"; button.setAttribute("aria-current", String(item.item_id === selected)); button.onclick = () => choose(item.item_id);
  }
}
function adopt(next, keepReviewer = false) {
  const reviewer = keepReviewer && draft ? structuredClone(draft.reviewer) : null;
  state = next; draft = next.template ? structuredClone(next.template) : null; selected = null; invalidate();
  const active = Boolean(draft); for (const id of ["packet-export", "draft-export", "validate"]) $(id).disabled = !active;
  $("stage").disabled = !active || !next.report.current_packet_self_attested_decisions;
  $("counts").textContent = active ? `${next.packet.summary.total_tasks} заданий: ${next.packet.summary.passage_tasks} атрибуций, ${next.packet.summary.pending_claim_tasks} ожидающих утверждений. Сохранённых самоотчётов для этого пакета: ${next.report.current_packet_self_attested_decisions}.` : "Пакет ещё не подготовлен.";
  $("ledger").textContent = JSON.stringify({ledger: next.ledger_label, ledger_sha256: next.ledger_sha256, report: next.report, entries: next.current_entries}, null, 2);
  if (draft) { if (reviewer) draft.reviewer = reviewer; renderReviewer(); renderTasks(); if (next.packet.items.length) choose(next.packet.items[0].item_id, false); }
  else { $("tasks").replaceChildren(); $("item").hidden = true; $("empty").hidden = false; }
}
document.addEventListener("input", event => { if (["filter", "kind", "confirm-append"].includes(event.target.id) || event.target.type === "file") return; invalidate(); capture(); });
document.addEventListener("change", event => { if (["filter", "kind", "confirm-append"].includes(event.target.id) || event.target.type === "file") return; invalidate(); capture(); });
$("filter").oninput = renderTasks; $("kind").onchange = renderTasks;
$("prepare").onclick = () => perform(async () => { if (draft && !confirm("Подготовить пакет? Сначала скачайте текущий черновик, если хотите его сохранить.")) return; adopt(await api("prepare", {refresh: $("refresh").checked})); message("Пакет подготовлен. Решения и подтверждения остаются пустыми."); });
$("packet-file").onchange = event => perform(async () => { const file = event.target.files[0]; if (!file) return; if (draft && !confirm("Загрузка заменит текущий черновик. Продолжить?")) return; adopt(await api("load", {packet_text: await file.text()})); message("Пакет проверен по текущим исходным файлам."); });
$("packet-export").onclick = () => download("editorial-packet.json", state.packet_text);
$("draft-export").onclick = () => { capture(); download("editorial-decisions-draft.json", JSON.stringify(draft, null, 2) + "\n"); message("Скачан черновик. Он не добавлен в журнал и может быть незавершённым."); };
$("draft-file").onchange = event => perform(async () => {
  if (!draft) throw Error("Сначала загрузите пакет"); const file = event.target.files[0]; if (!file) return; const imported = JSON.parse(await file.text());
  if (imported.schema !== draft.schema || imported.packet_id !== draft.packet_id || imported.packet_sha256 !== draft.packet_sha256 || !Array.isArray(imported.decisions) || !imported.reviewer) throw Error("Черновик относится к другому пакету или имеет неверный формат");
  const blank = structuredClone(state.template), seen = new Set();
  for (const row of imported.decisions) { const original = blank.decisions.find(value => value.item_id === row.item_id); if (!original || seen.has(row.item_id) || ["item_sha256", "source_row_sha256", "scope"].some(key => row[key] !== original[key])) throw Error("Изменены привязки или повторяются задания"); seen.add(row.item_id); blank.decisions[blank.decisions.indexOf(original)] = row; }
  blank.reviewer = imported.reviewer; draft = blank; invalidate(); renderReviewer(); choose(selected || state.packet.items[0].item_id, false); message("Черновик загружен. Самоотчёты показаны как введённые данные; перед добавлением обязательна серверная проверка.");
});
$("old-packet").onchange = event => perform(async () => { const file = event.target.files[0]; if (!file) return; saveArtifact(await api("diff", {old_packet_text: await file.text()})); message("Пакеты сопоставлены. Прежние решения показаны только как история; одобрения не переносились."); });
$("now").onclick = () => { $("reviewed-at").value = new Date().toISOString(); invalidate(); capture(); };
$("validate").onclick = () => perform(async () => { capture(); validatedText = JSON.stringify(draft, null, 2) + "\n"; const result = await api("validate", {decisions_text: validatedText}); validation = result.validation_ticket; $("confirm-append").checked = false; $("append").disabled = true; message(`Проверено решений: ${result.completed_decisions}. Ничего не добавлено. Для сохранения подтвердите отдельное действие ниже.`); });
$("confirm-append").onchange = () => { $("append").disabled = !validation || !$("confirm-append").checked; };
$("append").onclick = () => perform(async () => {
  if (!validation || !$("confirm-append").checked) return;
  const result = await api("append", {decisions_text: validatedText, validation_ticket: validation, confirm_append: true});
  invalidate();
  if (result.state) {
    adopt(result.state, true);
    message(`Добавлено самоотчётов: ${result.append.entries_appended}. Канонические записи не менялись. Сохранённые решения находятся в журнале; новый черновик пуст.`);
  } else {
    adopt({packet: null, template: null, report: null, current_entries: [],
      ledger_label: result.append.ledger, ledger_sha256: result.append.ledger_sha256});
    saveArtifact({schema: "keum.editorial-append-receipt.v1", ...result});
    message(`Добавлено самоотчётов: ${result.append.entries_appended}. Сохранение завершено; повторять добавление не нужно. Обновить представление не удалось: ${result.state_error}. Квитанция и SHA журнала доступны для скачивания. Подготовьте или загрузите актуальный пакет перед дальнейшей работой.`);
  }
});
$("stage").onclick = () => perform(async () => { const next = await api("state"); state.ledger_sha256 = next.ledger_sha256; saveArtifact(await api("stage", {expected_ledger_sha256: state.ledger_sha256})); message("Подготовлены отдельные заявления из последних решений этого пакета. Они не применены к канонике и не меняют научные статусы."); });
$("artifact-export").onclick = () => { if (artifact) download(artifact.schema + ".json", JSON.stringify(artifact, null, 2) + "\n"); };
perform(async () => adopt(await api("state")));
