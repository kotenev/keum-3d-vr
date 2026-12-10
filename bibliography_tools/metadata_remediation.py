"""Replay explicitly reviewed metadata decisions without rewriting history.

This overlay never edits references, merges DOI records, counts independent
works, approves a scientific claim, or records a human review.  New or changed
field assertions make a decision stale.  A historical withdrawn decision can
only be replaced through a separately hash-bound supersession ledger.
"""
from __future__ import annotations

import argparse
import copy
import gzip
import hashlib
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

from concept_engine.metadata_conflicts import (
    EVIDENCE_SCHEMA, RESOLUTION_SCHEMA, SCHEMA, digest, doi,
    field_assertions, normalize, verify_resolution, verify_review_evidence,
)

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = "data/bibliography_remediation_2026-12-10/metadata"
DEFAULT_LEDGER = DIRECTORY + "/remediation-ledger.json"
LEDGER_SCHEMA = "keum.bibliography.metadata-remediation-ledger.v1"
AUDIT_SCHEMA = "keum.bibliography.metadata-remediation-audit.v1"
RELATION_OUTCOMES = {
    "documented_version_relation": {"is-version-of", "has-version", "is-new-version-of", "is-previous-version-of"},
    "documented_preprint_relation": {"is-preprint-of", "has-preprint"},
    "documented_part_relation": {"is-part-of", "has-part"},
    "documented_derived_resource": {"is-based-on", "is-basis-for"},
    "documented_platform_identity_relation": {"is-identical-to"},
}


def read_json(path: Path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def bound_bytes(binding, root=ROOT):
    if not isinstance(binding, dict) or not isinstance(binding.get("path"), str):
        raise ValueError("binding_missing")
    root = Path(root).resolve()
    path = (root / binding["path"]).resolve()
    if not path.is_relative_to(root):
        raise ValueError("binding_outside_repository")
    raw = path.read_bytes()
    if binding.get("decompressed"):
        raw = gzip.decompress(raw)
    if hashlib.sha256(raw).hexdigest() != binding.get("sha256"):
        raise ValueError("binding_hash_mismatch")
    return raw


def _review_scope(decision, finding):
    if decision.get("reviewer_kind") != "ai_assisted_metadata_review":
        raise ValueError("reviewer_kind_must_be_explicit")
    for key in ("reviewer", "reviewed_at", "rationale"):
        if not isinstance(decision.get(key), str) or not decision[key].strip():
            raise ValueError("missing_resolution_provenance")
    datetime.fromisoformat(decision["reviewed_at"].replace("Z", "+00:00"))
    assertions = decision.get("reviewed_field_assertions")
    if not isinstance(assertions, list) or digest(assertions) != decision.get("evidence_sha256"):
        raise ValueError("reviewed_field_assertions_digest_mismatch")
    if not {digest(x) for x in field_assertions(finding["observed_values"])} <= {digest(x) for x in assertions}:
        raise ValueError("field_observations_changed")
    if decision.get("subject") != finding["subject"] or decision.get("field") != finding["field"]:
        raise ValueError("decision_subject_or_field_mismatch")


def _snapshot_pair(decision, finding, checked):
    proof = decision["verification"]
    path = proof.get("snapshot")
    if path not in checked:
        raise ValueError("doi_identity_snapshot_not_bound")
    snapshot = json.loads(checked[path])
    expected = {subject.removeprefix("doi:") for subject in finding.get("subjects", [])}
    claims = proof.get("doi_records", [])
    if (finding["classification"] != "identity_review" or finding["field"] != "doi"
            or len(expected) != 2 or len(claims) != 2
            or {claim.get("doi") for claim in claims} != expected
            or decision.get("selected_value") is not None
            or decision.get("merge_permitted") is not False):
        raise ValueError("doi_identity_scope_invalid")
    messages = {}
    for claim in claims:
        identifier = claim["doi"]
        if claim.get("provider") == "datacite":
            alternate_path = proof.get("alternate_snapshot")
            if alternate_path not in checked:
                raise ValueError("datacite_snapshot_not_bound")
            alternate = json.loads(checked[alternate_path]).get("snapshots", {}).get(identifier, {})
            data = alternate.get("data", {}).get("data", {})
            attributes = data.get("attributes", {})
            if (alternate.get("error") or data.get("type") != "dois"
                    or doi(data.get("id")) != identifier or doi(attributes.get("doi")) != identifier
                    or claim.get("attributes_sha256") != digest(attributes)
                    or alternate.get("metadata_source") != "https://api.datacite.org/dois/" + identifier
                    or not alternate.get("response_sha256") or not attributes.get("titles")):
                raise ValueError("datacite_snapshot_identity_or_digest_invalid")
            relations = {}
            for entry in attributes.get("relatedIdentifiers", []):
                if entry.get("relatedIdentifierType") != "DOI":
                    continue
                relation = re.sub(r"(?<!^)([A-Z])", r"-\1", entry.get("relationType", "")).lower()
                relations.setdefault(relation, []).append({"id-type": "doi", "id": entry.get("relatedIdentifier"),
                                                           "asserted-by": "depositor", "original_relation_type": entry["relationType"]})
            messages[identifier] = {"DOI": identifier, "title": [x["title"] for x in attributes["titles"]],
                                    "publisher": attributes.get("publisher"), "relation": relations,
                                    "type": attributes.get("types", {}).get("resourceTypeGeneral"),
                                    "registration_agency": "DataCite"}
            continue
        entry = snapshot.get("snapshots", {}).get(identifier, {})
        message = entry.get("message", {})
        if (entry.get("error") or entry.get("_error") or doi(message.get("DOI")) != identifier
                or doi(entry.get("doi")) != identifier
                or entry.get("message_sha256") != digest(message)
                or claim.get("message_sha256") != digest(message)
                or not entry.get("response_sha256")
                or not entry.get("metadata_source", "").startswith("https://api.crossref.org/works/")
                or not message.get("title")):
            raise ValueError("doi_identity_snapshot_invalid")
        messages[identifier] = message
    return messages


def verify_identity_resolution(decision, finding, root=ROOT):
    """Verify publisher-deposited explicit relations, never title similarity."""
    _review_scope(decision, finding)
    checked = {b["path"]: bound_bytes(b, root) for b in decision.get("required_bindings", [])}
    if not checked:
        raise ValueError("resolution_has_no_hashed_evidence")
    messages = _snapshot_pair(decision, finding, checked)
    outcome = decision["verification"].get("outcome")
    pairs = list(messages)
    matched = []
    if outcome in RELATION_OUTCOMES:
        for identifier, message in messages.items():
            other = next(x for x in pairs if x != identifier)
            for relation in sorted(RELATION_OUTCOMES[outcome]):
                for entry in message.get("relation", {}).get(relation, []):
                    if entry.get("id-type") == "doi" and doi(entry.get("id")) == other:
                        matched.append({"doi": identifier, "relation": relation, "target": other,
                                        **({"original_relation_type": entry["original_relation_type"]} if entry.get("original_relation_type") else {})})
        if not matched:
            raise ValueError("explicit_doi_relation_missing")
    elif outcome == "distinct_peer_review_rounds":
        rounds, targets, roles = [], [], []
        for message in messages.values():
            review = message.get("review", {})
            round_number = review.get("revision-round")
            target = {doi(x.get("id")) for x in message.get("relation", {}).get("is-review-of", [])
                      if x.get("id-type") == "doi"}
            if (message.get("type") != "peer-review" or not str(round_number or "").isdigit()
                    or not review.get("running-number") or not target or None in target):
                raise ValueError("peer_review_round_not_explicit")
            rounds.append(int(round_number)); targets.append(target); roles.append(review.get("type"))
        if rounds[0] == rounds[1] or targets[0] != targets[1] or roles[0] != roles[1]:
            raise ValueError("peer_review_round_relation_invalid")
        matched = [{"review_target": sorted(targets[0]), "rounds": rounds, "type": roles[0]}]
    elif outcome == "documented_cochrane_citation_versions":
        policy_path = decision["verification"].get("publisher_policy")
        if policy_path not in checked:
            raise ValueError("publisher_version_policy_not_bound")
        policy = json.loads(checked[policy_path])
        if (policy.get("schema") != "keum.publisher-version-policy.v1"
                or policy.get("source_url") != "https://documentation.cochrane.org/pages/viewpage.action?pageId=117380274"
                or policy.get("publisher") != "Cochrane"
                or policy.get("rule") != "pub_suffix_identifies_citation_version"
                or not policy.get("retrieval_reference")):
            raise ValueError("publisher_version_policy_invalid")
        parts = [re.fullmatch(r"10\.1002/14651858\.(cd\d+)(?:\.pub(\d+))?", d) for d in pairs]
        if (not all(parts) or parts[0][1] != parts[1][1]
                or parts[0][2] == parts[1][2]
                or any(m.get("publisher") not in {"John Wiley & Sons, Ltd", "Wiley"} for m in messages.values())):
            raise ValueError("cochrane_citation_version_identity_invalid")
        matched = [{"review_id": parts[0][1], "citation_versions": [x[2] or "initial_unsuffixed" for x in parts],
                    "withdrawal_status_requires_separate_review": True}]
    elif outcome in {"distinct_container_editions", "distinct_publisher_titles"}:
        evidence_path = decision["verification"].get("primary_evidence")
        if evidence_path not in checked:
            raise ValueError("container_primary_evidence_not_bound")
        primary = json.loads(checked[evidence_path])
        if primary.get("schema") != EVIDENCE_SCHEMA:
            raise ValueError("container_primary_evidence_schema_invalid")
        record_map = {x["evidence_id"]: x for x in primary.get("records", [])}
        reviewed = decision["verification"].get("primary_records", [])
        if len(reviewed) != 2 or {x.get("doi") for x in reviewed} != set(pairs):
            raise ValueError("container_primary_records_invalid")
        values = []
        for item in reviewed:
            entry = record_map.get(item.get("evidence_id"))
            if entry is None:
                raise ValueError("container_primary_record_missing")
            verify_review_evidence(entry, root, "pinned_metadata_extraction")
            if outcome == "distinct_container_editions":
                parent = item.get("parent_doi")
                links = {doi(x.get("id")) for x in messages[item["doi"]].get("relation", {}).get("is-part-of", [])
                         if x.get("id-type") == "doi"}
                if parent not in links or doi(entry["doi"]) != parent:
                    raise ValueError("chapter_container_relation_missing")
                editions = {normalize(str(x["value"])) for x in entry["assertions"] if x["field"] == "edition"}
                if not editions:
                    raise ValueError("container_explicit_edition_missing")
                values.append(editions)
            else:
                if doi(entry["doi"]) != item["doi"]:
                    raise ValueError("publisher_title_identity_mismatch")
                title_claims = [x for x in entry["assertions"] if x["field"] == "title"]
                fuller = [x for x in title_claims if x.get("qualifier") == "title_with_subtitle"]
                titles = {normalize(x["value"]) for x in (fuller or title_claims)}
                if not titles:
                    raise ValueError("publisher_title_assertion_missing")
                values.append(titles)
        if not values[0].isdisjoint(values[1]):
            raise ValueError("primary_distinction_not_established")
        matched = [{"primary_records": reviewed, "distinguishing_values": [sorted(x) for x in values]}]
    else:
        raise ValueError("identity_outcome_unsupported")
    return {"type": "publisher_deposited_identity_review", "outcome": outcome,
            "relations": matched, "raw_source_revalidated": False,
            "provider_snapshot_replayed": True, "merge_permitted": False,
            "independent_work_count": None,
            "scope": "Explicit deposited relation or review round; preserve DOI manifestations, no author identity or scientific review"}


def verify_editorial_note(decision, finding, root=ROOT):
    """Bind editorial judgment to the exact reviewed dossier row."""
    proof = decision.get("verification", {})
    path = proof.get("notes")
    bindings = [b for b in decision.get("required_bindings", []) if b.get("path") == path]
    if len(bindings) != 1:
        raise ValueError("editorial_note_not_hash_bound")
    document = json.loads(bound_bytes(bindings[0], root))
    if document.get("schema") != "keum.metadata-remediation.conflict-review.v1":
        raise ValueError("editorial_note_schema_invalid")
    records = document.get("records", [])
    ids = [row.get("conflict_id") for row in records]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate_editorial_note")
    cid = proof.get("note_conflict_id")
    rows = [row for row in records if row.get("conflict_id") == cid]
    if len(rows) != 1 or cid != finding["conflict_id"]:
        raise ValueError("editorial_note_identity_mismatch")
    note = rows[0]
    if (finding["subject"] != "doi:" + str(doi(note.get("doi")))
            or note.get("field") != finding["field"]
            or note.get("selected_value") != decision.get("selected_value")
            or note.get("status") != "reviewed" or note.get("blocker") is not None
            or note.get("rationale") != decision.get("rationale")
            or note.get("reviewer_kind") != decision.get("reviewer_kind")
            or note.get("reviewer") != decision.get("reviewer")
            or note.get("reviewed_at") != decision.get("reviewed_at")
            or not isinstance(note.get("sources"), list) or not note["sources"]
            or any(not isinstance(url, str) or not url.startswith("https://") for url in note["sources"])):
        raise ValueError("editorial_note_decision_mismatch")
    return {"editorial_note_bound": True, "note_path": path, "note_conflict_id": cid,
            "note_sha256": digest(note), "source_urls": note["sources"]}


def load_ledger(root=ROOT, ledger_path=DEFAULT_LEDGER):
    ledger = read_json(Path(root) / ledger_path)
    if ledger.get("schema") != LEDGER_SCHEMA:
        raise ValueError("remediation_ledger_schema_invalid")
    # Bind the original full report once, not once per field decision.
    bound_bytes(ledger["baseline"], root)
    registry = json.loads(bound_bytes(ledger["active_registry"], root))
    if registry.get("schema") != RESOLUTION_SCHEMA or not isinstance(registry.get("decisions"), list):
        raise ValueError("active_registry_schema_invalid")
    decisions = registry["decisions"]
    by_id = {d.get("conflict_id"): d for d in decisions}
    if len(by_id) != len(decisions) or None in by_id:
        raise ValueError("duplicate_active_decision")
    history = {}
    for binding in ledger.get("historical_registries", []):
        history[binding["path"]] = json.loads(bound_bytes(binding, root))
    supersessions = {}
    for row in ledger.get("supersessions", []):
        cid = row.get("conflict_id")
        if cid in supersessions or cid not in by_id:
            raise ValueError("supersession_duplicate_or_new_decision_missing")
        old_doc = history.get(row.get("old_registry"), {})
        withdrawal_doc = history.get(row.get("withdrawal_registry"), {})
        old = [d for d in old_doc.get("decisions", []) if d.get("conflict_id") == cid]
        withdrawn = [w for w in withdrawal_doc.get("withdrawals", []) if w.get("conflict_id") == cid]
        if len(old) != 1 or len(withdrawn) != 1:
            raise ValueError("supersession_historical_target_missing")
        old, withdrawn = old[0], withdrawn[0]
        new = by_id[cid]
        if (digest(old) != row.get("old_decision_sha256")
                or digest(withdrawn) != row.get("withdrawal_sha256")
                or digest(new) != row.get("new_decision_sha256")
                or withdrawn.get("decision_sha256") != digest(old)
                or withdrawn.get("field_evidence_sha256") != old.get("evidence_sha256")
                or withdrawn.get("resolution_id") != old.get("resolution_id")
                or row.get("subject") != withdrawn.get("subject")
                or row.get("field") != withdrawn.get("field")
                or new.get("subject") != row.get("subject")
                or new.get("field") != row.get("field")
                or new.get("resolution_id") == old.get("resolution_id")
                or not row.get("rationale") or not row.get("reviewer")):
            raise ValueError("supersession_hash_or_identity_mismatch")
        datetime.fromisoformat(row["reviewed_at"].replace("Z", "+00:00"))
        supersessions[cid] = {**row, "historical_decision": old, "historical_withdrawal": withdrawn}
    # Every active finding with a historical withdrawn decision needs a ledger row.
    historical_withdrawals = {w.get("conflict_id") for doc in history.values() for w in doc.get("withdrawals", [])}
    if historical_withdrawals.intersection(by_id) != set(supersessions):
        raise ValueError("supersession_missing_for_withdrawn_decision")
    return ledger, decisions, supersessions


def apply_remediation(report, root=ROOT, ledger_path=DEFAULT_LEDGER):
    if report.get("schema") != SCHEMA:
        raise ValueError("metadata_report_schema_invalid")
    ledger, decisions, supersessions = load_ledger(root, ledger_path)
    result = copy.deepcopy(report)
    findings = {f["conflict_id"]: f for f in result["findings"]}
    audits = []
    for decision in decisions:
        cid = decision["conflict_id"]
        finding = findings.get(cid)
        if finding is None:
            audits.append({"conflict_id": cid, "status": "not_observed_in_this_input"})
            continue
        if finding.get("status") == "resolution_stale":
            audits.append({"conflict_id": cid, "status": "existing_stale_preserved"})
            continue
        previous = copy.deepcopy(finding.get("resolution"))
        try:
            _review_scope(decision, finding)
            if previous and previous.get("status") == "withdrawn" and cid not in supersessions:
                raise ValueError("withdrawn_decision_requires_supersession")
            if cid in supersessions:
                row = supersessions[cid]
                # Withdrawal can be absent only when the current audit has no
                # old registry; its historical hashes remain independently bound.
                if previous and previous.get("status") == "withdrawn" and digest(previous.get("withdrawal")) != row["withdrawal_sha256"]:
                    raise ValueError("current_withdrawal_disagrees_with_supersession")
            if decision.get("verification", {}).get("type") == "publisher_deposited_identity_review":
                validation = verify_identity_resolution(decision, finding, root)
            else:
                editorial = (verify_editorial_note(decision, finding, root)
                             if decision.get("verification", {}).get("type") == "explicit_editorial_review" else {})
                validation = verify_resolution(decision, finding, root, "pinned_metadata_extraction")
                validation.update(editorial)
        except (ValueError, KeyError, TypeError, OSError, StopIteration, json.JSONDecodeError) as exc:
            reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
            finding["status"] = "resolution_stale"
            finding["selected_value"] = None
            finding["resolution"] = {"resolution_id": decision.get("resolution_id"), "status": "stale", "reason": reason}
            audits.append({"conflict_id": cid, "status": "stale", "reason": reason})
            continue
        finding["status"] = "resolved"
        finding["selected_value"] = decision.get("selected_value")
        finding["resolution"] = {"resolution_id": decision["resolution_id"], "status": "verified",
                                 "rationale": decision["rationale"], "reviewer": decision["reviewer"],
                                 "reviewer_kind": decision["reviewer_kind"], "reviewed_at": decision["reviewed_at"],
                                 "validation": validation, "required_bindings": decision["required_bindings"]}
        if cid in supersessions:
            finding["resolution"]["supersession"] = supersessions[cid]
        audits.append({"conflict_id": cid, "status": "resolved", "previous_resolution": previous,
                       "subject": finding["subject"], "field": finding["field"],
                       "evidence_sha256": decision["evidence_sha256"],
                       "reviewed_field_assertions": decision["reviewed_field_assertions"],
                       "classification": finding["classification"], "supersedes_withdrawal": cid in supersessions})
    unresolved = [f for f in findings.values() if f["status"] in {"unresolved", "resolution_stale"}]
    summary = result["summary"]
    summary["statuses"] = dict(sorted(Counter(f["status"] for f in findings.values()).items()))
    summary["unresolved_findings"] = len(unresolved)
    summary["unresolved_contradictions"] = sum(f["classification"] in {"conflict", "invalid_value"} for f in unresolved)
    summary["stale_resolutions"] = max(report["summary"].get("stale_resolutions", 0), sum(f["status"] == "resolution_stale" for f in findings.values()))
    summary["withdrawn_resolutions"] = sum(f.get("resolution", {}).get("status") == "withdrawn" for f in findings.values())
    summary["canonical_records_changed"] = 0
    summary["claims_promoted"] = 0
    summary["independent_work_count"] = None
    summary["human_reviews_added"] = 0
    for candidate in result.get("original_flagged_candidates", []):
        relevant = [findings[cid] for cid in candidate.get("finding_ids", []) if cid in findings]
        pending = [f for f in relevant if f["status"] in {"unresolved", "resolution_stale"}]
        candidate["status"] = ("unresolved_contradiction" if any(f["classification"] in {"conflict", "invalid_value"} for f in pending)
                               else "variant_review_required" if pending
                               else "explicit_resolution_verified" if relevant and all(f["status"] == "resolved" for f in relevant)
                               else "documented_variants_only" if relevant else "original_flag_not_reproduced_in_current_inputs")
    summary["original_flagged_candidate_review"] = dict(sorted(Counter(c["status"] for c in result.get("original_flagged_candidates", [])).items()))
    audit = {"schema": AUDIT_SCHEMA, "reviewed_at": ledger["reviewed_at"],
             "input_summary": report["summary"], "output_summary": summary,
             "decisions": audits, "active_registry": ledger["active_registry"],
             "historical_registries": ledger.get("historical_registries", []),
             "supersessions": list(supersessions.values()),
             "reviewer_kind": "ai_assisted_metadata_review", "human_reviews_added": 0,
             "canonical_records_changed": 0, "claims_promoted": 0, "doi_merges": 0,
             "scope": "Field metadata and DOI manifestations only; original observations and resolution history retained"}
    audit["counts"] = {"before": report["summary"]["unresolved_findings"],
                       "after": summary["unresolved_findings"],
                       "applied": sum(x["status"] == "resolved" for x in audits),
                       "stale": summary["stale_resolutions"],
                       "reopened": sum(x["status"] == "stale" for x in audits),
                       "blocked": summary["unresolved_findings"]}
    result["metadata_remediation"] = audit
    return result, audit


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--ledger", default=DEFAULT_LEDGER)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--fail-on-stale-resolutions", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = read_json(args.input)
        ledger, decisions, _ = load_ledger(args.root, args.ledger)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.error("input_or_ledger_invalid: " + str(exc))
    protected = [args.input, args.root / args.ledger]
    protected += [args.root / b["path"] for b in [ledger["active_registry"], ledger["baseline"], *ledger.get("historical_registries", [])]]
    protected += [args.root / b["path"] for d in decisions for b in d.get("required_bindings", [])]
    protected += [args.root / b["document"] for b in report.get("input_manifest", []) if isinstance(b.get("document"), str)]
    outputs = [p for p in (args.output, args.report) if p is not None]
    def aliases(left, right):
        return left.resolve() == right.resolve() or (left.exists() and right.exists() and left.samefile(right))
    if any(aliases(out, src) for out in outputs for src in protected):
        parser.error("output_must_not_overwrite_input_or_hash_bound_evidence")
    if len(outputs) == 2 and aliases(outputs[0], outputs[1]):
        parser.error("output_and_report_must_be_distinct_paths")
    try:
        result, audit = apply_remediation(report, args.root, args.ledger)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.error("input_or_ledger_invalid: " + str(exc))
    for path, value in [(args.output, result), (args.report, audit)]:
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            raw = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()
            path.write_bytes(gzip.compress(raw, mtime=0) if path.suffix == ".gz" else raw)
    print(json.dumps({"summary": result["summary"], "decisions": dict(Counter(x["status"] for x in audit["decisions"]))}, ensure_ascii=False))
    return 2 if result.get("input_errors") or result["summary"]["stale_resolutions"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
