"""Prepare usable passage-review bundles and explicitly import human attestations.

No generated package contains a reviewer identity or completed decision.  Human
identity and independence remain self-attested, even after a valid import.  This
adapter reuses the established editorial validator and append-only ledger while
retaining an explicit independent-human origin, original submission hash and
current input fingerprints.  An automated judge cannot use that origin.
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import datetime
import html
import io
import json
import os
from pathlib import Path
import re

from concept_engine import editorial_review as editorial
from .bibliography_status import encoded, metric, sha, snapshot_identity

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "keum.independent-human-review-packet.v1"
SUBMISSION_SCHEMA = "keum.independent-human-review-submission.v1"
ORIGIN = {"actor_type": "human", "review_method": "independent_human_source_review", "ai_generated_decisions": False}
CODE_PATHS = ("bibliography_tools/bibliography_status.py", "bibliography_tools/human_review_packets.py",
              "concept_engine/editorial_review.py", "concept_engine/page_review.py")


def input_paths(root=ROOT):
    return {name: Path(root) / "data" / filename for name, filename in editorial.INPUT_FILES.items()}


def build_packet(inputs, snapshot, code_root=ROOT):
    identity = snapshot_identity(snapshot)
    if identity["observed_at"] is None or identity["source_commit"] is None:
        raise ValueError("new_human_packet_requires_recorded_date_and_base_commit")
    base = editorial.build_packet(inputs, identity["observed_at"])
    passages = [item for item in base["items"] if item["kind"] == "passage_attribution"]
    bindings = base["input_manifest"]
    pairs = {(item["concept"]["id"], item["reference"]["id"]) for item in passages}
    values = {"passage_tasks": (len(passages), "attribution_row"), "located_pairs": (len(pairs), "concept_reference_pair"),
              "reference_ids": (len({item["reference"]["id"] for item in passages}), "bibliographic_reference_id"),
              "pending_claim_tasks": (base["summary"]["pending_claim_tasks"], "normalized_claim"),
              "human_decisions_created": (0, "review_event"), "authenticated_reviewers": (0, "person")}
    packet = {"schema": SCHEMA, "snapshot": identity,
              "editorial_packet": base, "editorial_packet_sha256": sha(encoded(base)),
              "code_manifest": {path: {"sha256": sha((Path(code_root) / path).read_bytes())} for path in CODE_PATHS},
              "metrics": [metric(name, value, unit, identity, "current_passage_review_package", bindings)
                          for name, (value, unit) in values.items()],
              "review_policy": {
                  "accepted_origin": ORIGIN, "identity_authenticated": False,
                  "independence_authenticated": False, "canonical_promotion_permitted": False,
                  "actual_source_access": "Reviewer self-attestation; import does not fetch or authenticate source bytes.",
                  "human_identity_limit": "Explicit actor and method checks reject declared AI/automatic decisions; software cannot detect a person lying about identity or source access.",
                  "blank_decisions_are_not_reviews": True,
                  "additions": "Regenerate from current registries; added, removed or modified inputs invalidate old packet imports."}}
    packet["packet_id"] = "independent-review-" + sha(encoded(packet))
    return packet


def validate_packet(packet, inputs, code_root=ROOT, now=None):
    if not isinstance(packet, dict) or packet.get("schema") != SCHEMA:
        raise ValueError("unsupported_independent_review_packet")
    editorial.validate_packet(packet.get("editorial_packet"), inputs, now)
    if packet != build_packet(inputs, packet.get("snapshot"), code_root):
        raise ValueError("independent_packet_stale_or_modified")
    return packet


def decision_template(packet, packet_sha256):
    return {"schema": SUBMISSION_SCHEMA, "review_packet_sha256": packet_sha256,
            "review_origin": {key: None for key in ORIGIN},
            "editorial_decisions": editorial.decision_template(packet["editorial_packet"], packet["editorial_packet_sha256"])}


def _known_machine_identity(value):
    folded = value.strip().casefold()
    return folded in {"ai", "chatgpt", "openai", "claude", "gemini", "assistant", "llm", "bot", "codex"} or bool(
        re.match(r"(?:ai|llm|model|bot|assistant|agent|chatgpt)[:/_-]", folded))


def validate_submission(document, packet, packet_sha256, now=None):
    if not isinstance(document, dict) or set(document) != {"schema", "review_packet_sha256", "review_origin", "editorial_decisions"} or document.get("schema") != SUBMISSION_SCHEMA:
        raise ValueError("unsupported_human_submission")
    if document.get("review_packet_sha256") != packet_sha256:
        raise ValueError("submission_packet_binding_mismatch")
    origin = document.get("review_origin")
    if not isinstance(origin, dict) or set(origin) != set(ORIGIN) or origin != ORIGIN or type(origin["ai_generated_decisions"]) is not bool:
        raise ValueError("independent_human_origin_required_not_ai_or_automatic_judge")
    reviewer, decisions = editorial.validate_decisions(document["editorial_decisions"], packet["editorial_packet"],
                                                       packet["editorial_packet_sha256"], now)
    if reviewer["independence_self_attested"] is not True:
        raise ValueError("independence_attestation_required")
    if any(_known_machine_identity(reviewer[key]) for key in ("reviewer_id", "display_name")):
        raise ValueError("declared_machine_identity_cannot_be_human_review")
    by_id = {item["item_id"]: item for item in packet["editorial_packet"]["items"]}
    identity = {reviewer[key].strip().casefold() for key in ("reviewer_id", "display_name")}
    for row in decisions:
        prior_reviewers = {source.get("reviewer", "").strip().casefold()
                           for source in by_id[row["decision"]["item_id"]]["sources"]}
        if identity & prior_reviewers:
            raise ValueError("original_attributor_cannot_self_attest_independent_review")
    return reviewer, decisions


def append_submission(ledger_path, packet_raw, submission_raw, inputs, *, code_root=ROOT,
                      protected_paths=(), now=None, expected_ledger_sha256=None):
    """Append one wholly validated batch, preserving explicit origin on every entry."""
    now = now or editorial._now()
    packet, packet_sha256 = editorial._document_bytes(packet_raw, "packet")
    submission, submission_sha256 = editorial._document_bytes(submission_raw, "submission")
    validate_packet(packet, inputs, code_root, now)
    reviewer, decisions = validate_submission(submission, packet, packet_sha256, now)
    editorial.lock_backend()
    path = editorial._protected(ledger_path, inputs, protected_paths, ledger=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_RDWR | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    descriptor = os.open(path, flags, 0o600)
    with os.fdopen(descriptor, "a+b", buffering=0) as stream, editorial.ledger_lock(stream):
        stat = os.fstat(stream.fileno())
        for source in [entry["path"] for entry in inputs.values()] + [Path(path) for path in protected_paths]:
            source_stat = source.stat()
            if (source_stat.st_dev, source_stat.st_ino) == (stat.st_dev, stat.st_ino):
                raise ValueError("open_ledger_aliases_protected_input")
        stream.seek(0)
        original = stream.read()
        if expected_ledger_sha256 is not None and sha(original) != expected_ledger_sha256:
            raise ValueError("ledger_changed_since_expected_hash")
        existing = editorial.read_ledger(original)
        latest = {(entry["packet_sha256"], entry["decision"]["item_id"], entry["reviewer"]["reviewer_id"]):
                  entry["entry_sha256"] for entry in existing}
        appended, previous = [], existing[-1]["entry_sha256"] if existing else None
        for reviewed in decisions:
            decision = reviewed["decision"]
            key = (packet["editorial_packet_sha256"], decision["item_id"], reviewer["reviewer_id"])
            if decision["supersedes_entry_sha256"] != latest.get(key):
                raise ValueError("duplicate_review_requires_explicit_latest_supersession")
            entry = {"schema": editorial.ENTRY_SCHEMA, "sequence": len(existing) + len(appended) + 1,
                     "previous_entry_sha256": previous, "packet_id": packet["editorial_packet"]["packet_id"],
                     "packet_sha256": packet["editorial_packet_sha256"],
                     "decision_document_sha256": sha(encoded(submission["editorial_decisions"])),
                     "input_manifest": packet["editorial_packet"]["input_manifest"], "reviewer": reviewer, **reviewed,
                     "imported_at": now.isoformat(), "identity_authenticated": False, "source_bytes_revalidated": False,
                     "human_and_independence_status": "reviewer_self_attested_only", "canonical_records_changed": 0,
                     "human_review_origin": dict(ORIGIN), "independent_packet_sha256": packet_sha256,
                     "original_submission_sha256": submission_sha256}
            entry["entry_sha256"] = editorial.digest(entry)
            appended.append(entry)
            previous = entry["entry_sha256"]
            latest[key] = previous
        payload = b"".join((json.dumps(entry, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()
                           for entry in appended)
        # Validate all inputs again under the ledger lock before any byte is appended.
        validate_packet(packet, inputs, code_root, now)
        try:
            remaining = memoryview(payload)
            while remaining:
                written = stream.write(remaining)
                if not written:
                    raise OSError("ledger append made no progress")
                remaining = remaining[written:]
            os.fsync(stream.fileno())
        except OSError:
            os.ftruncate(stream.fileno(), len(original))
            os.fsync(stream.fileno())
            raise
    return {"schema": "keum.independent-human-review-import.v1", "ledger": str(path),
            "ledger_sha256": sha(original + payload), "entries_appended": len(appended),
            "original_submission_sha256": submission_sha256, "entry_sha256": [row["entry_sha256"] for row in appended],
            "identity_authenticated": False, "independence_authenticated": False,
            "source_bytes_revalidated": False, "canonical_records_changed": 0}


def check_packet(packet_raw, inputs, ledger_raw=b"", code_root=ROOT, now=None):
    packet, packet_sha256 = editorial._document_bytes(packet_raw, "packet")
    validate_packet(packet, inputs, code_root, now)
    base = packet["editorial_packet"]
    entries = editorial.read_ledger(ledger_raw)
    latest, stale = {}, []
    for entry in entries:
        # A later legacy editorial decision may supersede an independent one.
        # Preserve its precedence, but do not count it as an explicit independent
        # import. Filtering first would silently resurrect the earlier verdict.
        if entry["packet_sha256"] == packet["editorial_packet_sha256"]:
            key = (entry["decision"]["item_id"], entry["reviewer"]["reviewer_id"])
            latest[key] = None
        if "human_review_origin" not in entry:
            continue
        if entry["human_review_origin"] != ORIGIN or entry["reviewer"]["independence_self_attested"] is not True:
            raise ValueError("invalid_independent_origin_in_ledger")
        if not editorial._sha(entry.get("independent_packet_sha256")) or not editorial._sha(entry.get("original_submission_sha256")):
            raise ValueError("independent_submission_provenance_missing")
        if entry["independent_packet_sha256"] != packet_sha256 or entry["packet_sha256"] != packet["editorial_packet_sha256"]:
            stale.append(entry["entry_sha256"])
            continue
        document = {"schema": SUBMISSION_SCHEMA, "review_packet_sha256": packet_sha256, "review_origin": entry["human_review_origin"],
                    "editorial_decisions": {"schema": editorial.DECISION_SCHEMA, "packet_id": base["packet_id"],
                                            "packet_sha256": packet["editorial_packet_sha256"], "reviewer": entry["reviewer"],
                                            "decisions": [entry["decision"]]}}
        _, reviewed = validate_submission(document, packet, packet_sha256, editorial._stamp(entry["imported_at"]))
        if entry.get("source_version_bindings") != reviewed[0]["source_version_bindings"]:
            raise ValueError("ledger_source_bindings_disagree_with_attestation")
        latest[(entry["decision"]["item_id"], entry["reviewer"]["reviewer_id"])] = entry
    latest = {key: value for key, value in latest.items() if value is not None}
    completed = [entry for entry in latest.values() if entry["decision"]["decision"] != "defer"]
    passage_ids = {item["item_id"] for item in base["items"] if item["kind"] == "passage_attribution"}
    reviewed_ids = {entry["decision"]["item_id"] for entry in completed} & passage_ids
    bindings = {**base["input_manifest"], "packet": {"sha256": packet_sha256}, "ledger": {"sha256": sha(ledger_raw)}}
    values = {"current_independent_self_attested_decisions": len(latest),
              "current_non_deferred_independent_decisions": len(completed),
              "passage_items_with_independent_self_attested_review": len(reviewed_ids),
              "passage_items_awaiting_independent_review": len(passage_ids - reviewed_ids),
              "stale_packet_entries_excluded": len(stale), "authenticated_reviewers": 0}
    return {"schema": "keum.independent-human-review-check.v1", "packet_id": packet["packet_id"],
            "metrics": [metric(name, count, "review_event" if "decisions" in name or "entries" in name else
                               "person" if name == "authenticated_reviewers" else "attribution_row", packet["snapshot"],
                               "current_packet_and_explicit_imported_ledger", bindings) for name, count in values.items()],
            "outcomes": dict(sorted(Counter(entry["decision"]["decision"] for entry in latest.values()).items())),
            "reviewed_passage_ids": sorted(reviewed_ids), "stale_entry_sha256": stale,
            "identity_authenticated": False, "scientific_claims_approved": 0, "source_bytes_revalidated": False}


def render_csv(packet):
    stream = io.StringIO(newline="")
    fields = ("item_id", "concept_id", "concept", "reference_id", "title", "source_url", "edition",
              "locator", "statement", "limitations", "relation", "source_sha256", "source_row_sha256",
              "item_sha256", "source_snapshot", "snapshot_date", "source_commit", "decision", "reviewer_id", "rationale")
    writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for item in packet["editorial_packet"]["items"]:
        if item["kind"] != "passage_attribution":
            continue
        source = item["sources"][0]
        row = {"item_id": item["item_id"], "concept_id": item["concept"]["id"], "concept": item["concept"]["name"],
               "reference_id": item["reference"]["id"], "title": item["reference"]["title"], "source_url": source["source_url"],
               "edition": source["edition"], "locator": json.dumps(source["locator"], ensure_ascii=False, sort_keys=True),
               "statement": item["statement"], "limitations": item["scope"], "relation": item["relation"],
               "source_sha256": source.get("source_sha256", ""), "source_row_sha256": item["source_row_sha256"],
               "item_sha256": item["item_sha256"], "source_snapshot": packet["snapshot"]["id"],
               "snapshot_date": packet["snapshot"]["observed_at"], "source_commit": packet["snapshot"]["source_commit"],
               "decision": "", "reviewer_id": "", "rationale": ""}
        # Spreadsheet programs must treat user/source text as text, never formulas.
        writer.writerow({key: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value
                         for key, value in row.items()})
    return stream.getvalue()


def render_html(packet, template):
    def safe_json(value):
        return json.dumps(value, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c").replace("&", "\\u0026")

    items = [item for item in packet["editorial_packet"]["items"] if item["kind"] == "passage_attribution"]
    snapshot = packet["snapshot"]
    heading = html.escape(snapshot["id"])
    return """<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Независимая проверка библиографии KEUM</title>
<style>
:root{font-family:system-ui,-apple-system,Segoe UI,sans-serif;color:#142536;background:#f2f5f8;line-height:1.55}*{box-sizing:border-box}body{margin:0}header{background:#12354c;color:white;padding:2rem max(1rem,calc((100vw - 1100px)/2))}h1{font-size:clamp(1.6rem,4vw,2.4rem);line-height:1.2;margin:.2rem 0 1rem}main{max-width:1100px;margin:auto;padding:1rem}section,.card{background:white;border:1px solid #d5dfe6;border-radius:12px;padding:1.2rem;margin:1rem 0}.meta{font-size:.88rem;color:#516576}.pill{display:inline-block;background:#e6f0f5;padding:.2rem .6rem;border-radius:20px;margin-right:.5rem}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:1rem}input:not([type=checkbox]),textarea,select{width:100%;padding:.7rem;border:1px solid #aebfcb;border-radius:6px;background:white;font:inherit}label{display:block;margin:.5rem 0}textarea{min-height:90px}button{padding:.75rem 1rem;background:#16577b;color:white;border:0;border-radius:6px;font:inherit;cursor:pointer}button.secondary{background:#e8eff4;color:#163b50}a{color:#175b85}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:.8rem;background:#f4f7f9;padding:.8rem;border-radius:6px}.locator{font-weight:600}.scope{border-left:4px solid #c79942;padding:.5rem .9rem;background:#fff9ee}.toolbar{display:flex;gap:.6rem;flex-wrap:wrap;align-items:center}.toolbar input{flex:1;min-width:220px}.hidden{display:none}.check{display:flex;gap:.65rem;align-items:flex-start}.check input{margin-top:.4rem}#message{font-weight:600;white-space:pre-wrap}footer{margin:2rem 0;font-size:.9rem;color:#516576}
/* Source identifiers and edition hashes must remain readable on narrow screens. */
body{overflow-wrap:anywhere}
.grid{grid-template-columns:repeat(auto-fit,minmax(min(230px,100%),1fr))}
.grid>*,.toolbar>*{min-width:0}
input:not([type=checkbox]),textarea,select,button{max-width:100%}
.toolbar input{flex:1 1 220px;min-width:0}
.check input{flex:0 0 auto}
</style></head><body><header><p>KEUM · проверка источников</p><h1>Проверить смысл и границы атрибуций</h1><p>Срез <strong>""" + heading + """</strong>. Пакет подготовлен автоматически; все решения оставлены пустыми.</p></header>
<main><section><div id="stats"></div><p>Откройте точную версию источника, сопоставьте указанный отрывок, пересказ и ограничения. Решение относится к конкретной атрибуции. Прочтение фрагмента не означает проверки всего произведения или научного подтверждения концепции.</p><details><summary>Происхождение и границы</summary><pre id="provenance"></pre><p>Личность, независимость и доступ к источнику сообщаются самим рецензентом. Импорт проверяет согласованность полей и отпечатков; он не удостоверяет личность. Автоматический судья и ИИ не могут обозначить свой результат как человеческую проверку.</p></details></section>
<section><h2>Рецензент</h2><div class="grid"><label>Ваш идентификатор<input id="reviewer-id" autocomplete="off"></label><label>Имя<input id="reviewer-name" autocomplete="off"></label></div><label>Почему проверка независима; возможные конфликты интересов<textarea id="independence"></textarea></label><label class="check"><input type="checkbox" id="human">Я человек и лично выполняю эту проверку.</label><label class="check"><input type="checkbox" id="independent">Я независимо проверяю исходную разметку и не являюсь её автором.</label><label class="check"><input type="checkbox" id="not-ai">Экспортируемые решения приняты мной; это не автоматические решения модели.</label></section>
<section><div class="toolbar"><input id="search" type="search" placeholder="Поиск по источнику, концепции или отрывку"><button id="export">Скачать заполненные решения</button></div><p class="meta">Экспорт создаёт локальный JSON для явного импорта. Сохраните его до закрытия страницы. Решения не передаются по сети и не меняют реестр.</p><p id="message" role="status" aria-live="polite"></p></section><div id="items"></div>
<footer>CSV содержит те же атрибуции и пустые редакторские поля; импортируется только подписанная отпечатками JSON-структура. Пакет JSON сохраняет также отдельные задания для нормализованных утверждений.</footer></main>
<script id="packet-data" type="application/json">""" + safe_json({"items": items, "snapshot": snapshot, "inputs": packet["editorial_packet"]["input_manifest"], "metrics": packet["metrics"]}) + """</script>
<script id="template-data" type="application/json">""" + safe_json(template) + """</script>
<script>
"use strict";
const data=JSON.parse(document.getElementById('packet-data').textContent);
const initial=JSON.parse(document.getElementById('template-data').textContent);
const entries=new Map();const $=id=>document.getElementById(id);
function node(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;}
function field(title,input){const label=node('label',title);label.append(input);return label;}
const total=data.items.length;const sources=new Set(data.items.map(x=>x.reference.id)).size;
$('stats').append(node('span',`${total} атрибуций`,'pill'),node('span',`${sources} библиографических источников`,'pill'),node('span','0 подготовленных решений','pill'));
$('provenance').textContent=JSON.stringify({snapshot:data.snapshot,input_manifest:data.inputs},null,2);
for(const item of data.items){const s=item.sources[0],card=node('article',undefined,'card');card.dataset.search=JSON.stringify(item).toLocaleLowerCase();card.append(node('p',item.item_id,'meta'),node('h2',item.concept.name),node('p',item.reference.title));
const link=node('a','Открыть источник');link.href=s.source_url;link.target='_blank';link.rel='noopener noreferrer';card.append(link);
const l=s.locator;const locator=l.kind==='pdf_page'?`Печатная страница: ${l.printed_page}; страница PDF: ${l.pdf_page_index+1} из ${l.pdf_page_count}. ${l.section}`:l.kind==='jats_table'?`${l.table_label} (${l.table_id})`:`Раздел: ${l.section}. ${l.paragraph_hint||''}`;
card.append(node('p',locator,'locator'),node('p',`Издание: ${s.edition}`),node('h3','Проверяемый пересказ'),node('p',item.statement),node('p',item.scope,'scope'),node('p',`Отношение: ${item.relation}. Исходный метод: ${s.review_method}.`,'meta'));
const detail=node('details');detail.append(node('summary','Текстовый якорь и отпечатки'),node('pre',JSON.stringify({excerpt:s.excerpt,excerpt_digest:s.excerpt_digest,source_sha256:s.source_sha256,locator:s.locator,item_sha256:item.item_sha256,source_row_sha256:item.source_row_sha256},null,2)));card.append(detail);
const outcome=node('select');for(const [v,t] of [['','Решение не принято'],['accept_as_scoped','Принять в указанных границах'],['request_changes','Запросить изменения'],['reject','Отклонить атрибуцию'],['defer','Отложить с объяснением']]){const opt=node('option',t);opt.value=v;outcome.append(opt);}
const rationale=node('textarea');const hash=node('input');hash.value=s.source_sha256||'';hash.placeholder='SHA-256 действительно просмотренной версии';const reviewed=node('input');reviewed.placeholder='ISO 8601 с часовым поясом';
const examined=node('input');examined.type='checkbox';const checked=node('input');checked.type='checkbox';
outcome.addEventListener('change',()=>{if(outcome.value&&!reviewed.value)reviewed.value=new Date().toISOString();});
card.append(field('Решение',outcome),field('Обоснование; найденные ошибки и ограничения',rationale),field('SHA-256 просмотренной версии источника',hash),field('Время решения',reviewed),field(' Я лично проверил источник по указанному локатору',examined),field(' Я проверил пересказ, связь с концепцией и границы вывода',checked));
$('items').append(card);entries.set(item.item_id,{item,outcome,rationale,hash,reviewed,examined,checked});}
$('search').addEventListener('input',()=>{const q=$('search').value.toLocaleLowerCase().trim();for(const el of document.querySelectorAll('.card'))el.classList.toggle('hidden',!el.dataset.search.includes(q));});
$('export').addEventListener('click',()=>{try{if(!['human','independent','not-ai'].every(x=>$(x).checked))throw Error('Нужны три явных подтверждения рецензента.');const result=structuredClone(initial),r=result.editorial_decisions.reviewer;r.reviewer_id=$('reviewer-id').value.trim();r.display_name=$('reviewer-name').value.trim();r.independence_statement=$('independence').value.trim();if(!r.reviewer_id||!r.display_name||!r.independence_statement)throw Error('Заполните идентификатор, имя и объяснение независимости.');r.human_self_attested=true;r.independence_self_attested=true;result.review_origin={actor_type:'human',review_method:'independent_human_source_review',ai_generated_decisions:false};const selected=[];
for(const blank of result.editorial_decisions.decisions){const e=entries.get(blank.item_id);if(!e||!e.outcome.value)continue;const d=structuredClone(blank),s=e.item.sources[0];d.decision=e.outcome.value;d.rationale=e.rationale.value.trim();d.reviewed_at=e.reviewed.value.trim();if(!d.rationale||!d.reviewed_at)throw Error(`${d.item_id}: нужны обоснование и время.`);if(d.decision!=='defer'&&(!e.examined.checked||!e.checked.checked))throw Error(`${d.item_id}: подтвердите личную проверку источника и смысла.`);d.attestation={scope_acknowledged:true,no_scientific_promotion:true,source_examined_at_declared_locator:e.examined.checked,statement_and_limits_checked:e.checked.checked,source_versions:[]};if(e.examined.checked||d.decision!=='defer'){if(!/^[a-f0-9]{64}$/.test(e.hash.value.trim()))throw Error(`${d.item_id}: нужен SHA-256 просмотренного источника.`);d.attestation.source_versions=[{passage_id:s.id,source_url:s.source_url,source_sha256:e.hash.value.trim()}];}selected.push(d);}
if(!selected.length)throw Error('Нет заполненных решений для экспорта.');result.editorial_decisions.decisions=selected;const blob=new Blob([JSON.stringify(result,null,2)+String.fromCharCode(10)],{type:'application/json'}),url=URL.createObjectURL(blob),a=node('a');a.href=url;a.download='human-review-submission.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);$('message').textContent=`Экспортировано решений: ${selected.length}. Выполните явный импорт с проверкой актуальности входов.`;}catch(e){$('message').textContent=e.message;}});
</script></body></html>"""


def prepare(inputs, snapshot, output_dir, code_root=ROOT):
    packet = build_packet(inputs, snapshot, code_root)
    packet_raw = encoded(packet)
    template = decision_template(packet, sha(packet_raw))
    output = Path(output_dir)
    if output.exists():
        raise ValueError("review_output_directory_already_exists")
    # Never overwrite canonical files or follow an output symlink.
    if output.is_symlink() or any(output.resolve() == row["path"].resolve() for row in inputs.values()):
        raise ValueError("invalid_review_output_directory")
    documents = {"packet.json": packet_raw, "decisions-template.json": encoded(template),
                 "passages.csv": render_csv(packet).encode("utf-8-sig"),
                 "index.html": render_html(packet, template).encode("utf-8"),
                 "review-check.json": encoded(check_packet(packet_raw, inputs, code_root=code_root))}
    count = next(row["value"] for row in packet["metrics"] if row["name"] == "passage_tasks")
    readme = f"""# Пакет независимой проверки библиографии

Срез `{snapshot['id']}` от {snapshot['observed_at']}; базовый коммит `{snapshot['source_commit']}`.
Пакет содержит {count} реально зарегистрированных атрибуций. Откройте `index.html`, проверьте источники и экспортируйте заполненные решения. CSV и JSON воспроизводят тот же набор. Идентификатор рецензента, решения и подтверждения оставлены пустыми.

Для генерации нового пакета используйте актуальные входные файлы. Старый пакет сохраните: изменение любой из четырёх привязок или кода пакета делает импорт из него недействительным.

```bash
python -m bibliography_tools.human_review_packets check --packet PATH/packet.json
python -m bibliography_tools.human_review_packets import --packet PATH/packet.json --submission PATH/human-review-submission.json --ledger data/editorial_review_decisions_independent.jsonl
```

Импорт проверяет текущие отпечатки, уникальность и область решения, время, версию источника, метод и явную независимость. Повторное решение требует ссылки `supersedes_entry_sha256` на последнее решение того же рецензента по тому же элементу. История сохраняется. Решение `defer` не засчитывается как выполненная содержательная проверка.

Личность и независимость остаются самодекларацией. Программа не может удостоверить личность или распознать ложь о просмотре источника. Явно заявленные ИИ/автоматические решения отклоняются. Ни генерация, ни импорт не меняют канонические атрибуции и не повышают научный статус утверждений.

Список файлов и контрольные суммы находятся в `manifest.json`. Подпись SHA-256 фиксирует байты, а не научную достоверность.
"""
    documents["README.md"] = readme.encode("utf-8")
    manifest = {"schema": "keum.independent-review-bundle.v1", "snapshot": packet["snapshot"],
                "packet_sha256": sha(packet_raw), "input_manifest": packet["editorial_packet"]["input_manifest"],
                "code_manifest": packet["code_manifest"], "files": [
                    {"path": name, "sha256": sha(raw), "bytes": len(raw)} for name, raw in sorted(documents.items())],
                "human_decisions_created": 0, "identity_authenticated": False}
    documents["manifest.json"] = encoded(manifest)
    editorial._validate_inputs(inputs)
    output.mkdir(parents=True)
    for name, raw in documents.items():
        (output / name).write_bytes(raw)
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("prepare", "check", "import"):
        child = sub.add_parser(name)
        child.add_argument("--root", type=Path, default=ROOT)
        if name == "prepare":
            child.add_argument("--snapshot-id", required=True)
            child.add_argument("--observed-at", required=True)
            child.add_argument("--source-commit", required=True)
            child.add_argument("--source-state", choices=["committed_snapshot", "working_tree_bytes", "archived_ci_artifact"], default="working_tree_bytes")
            child.add_argument("--output-dir", type=Path, required=True)
        else:
            child.add_argument("--packet", type=Path, required=True)
            child.add_argument("--ledger", type=Path, required=name == "import")
        if name == "import":
            child.add_argument("--submission", type=Path, required=True)
            child.add_argument("--expected-ledger-sha256")
    args = parser.parse_args(argv)
    try:
        inputs = editorial.read_inputs(input_paths(args.root))
        if args.command == "prepare":
            result = prepare(inputs, {"id": args.snapshot_id, "observed_at": args.observed_at,
                                     "source_commit": args.source_commit, "source_state": args.source_state}, args.output_dir)
        elif args.command == "check":
            result = check_packet(args.packet.read_bytes(), inputs, editorial.ledger_snapshot(args.ledger) if args.ledger else b"")
        else:
            result = append_submission(args.ledger, args.packet.read_bytes(), args.submission.read_bytes(), inputs,
                                       protected_paths=(args.packet, args.submission), expected_ledger_sha256=args.expected_ledger_sha256)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) and re.fullmatch(r"[a-z_]+", str(exc)) else type(exc).__name__
        parser.exit(2, json.dumps({"status": "blocked", "reason": reason}) + "\n")
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
