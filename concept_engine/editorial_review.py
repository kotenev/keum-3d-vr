"""Prepare bounded human-review tasks and append explicit, self-attested decisions.

This module never approves canonical claims or rewrites passage attributions.
Hashes bind the reviewed material; they do not authenticate a person's identity,
independence, source access, or the truth of a bibliographic/scientific statement.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import threading
import time

try:
    import fcntl
except ImportError:  # Windows has the CRT byte-range lock instead.
    fcntl = None
try:
    import msvcrt
except ImportError:
    msvcrt = None

from .page_review import validate_reviews

ROOT = Path(__file__).resolve().parents[1]
PACKET_SCHEMA = "keum.editorial-review-packet.v1"
DECISION_SCHEMA = "keum.editorial-review-decisions.v1"
ENTRY_SCHEMA = "keum.editorial-review-ledger-entry.v1"
REPORT_SCHEMA = "keum.editorial-review-check.v1"
OUTCOMES = {"accept_as_scoped", "request_changes", "reject", "defer"}
INPUT_FILES = {"catalog": "catalog.json", "references": "references.json",
               "passages": "page_attributions.json", "claims": "knowledge_claims.json"}
REVIEWER_KEYS = {"reviewer_id", "display_name", "human_self_attested",
                 "independence_self_attested", "independence_statement", "identity_authenticated"}
DECISION_KEYS = {"item_id", "item_sha256", "source_row_sha256", "scope", "decision",
                 "reviewed_at", "rationale", "attestation", "supersedes_entry_sha256"}
ATTESTATION_KEYS = {"scope_acknowledged", "no_scientific_promotion",
                    "source_examined_at_declared_locator", "statement_and_limits_checked", "source_versions"}
_LOCAL_LEDGER_LOCK = threading.RLock()


def lock_backend():
    """Return a real supported OS lock; never fall back to an unlocked append."""
    if os.name == "posix" and fcntl is not None:
        return "posix_flock"
    if os.name == "nt" and msvcrt is not None:
        return "windows_byte_range"
    raise ValueError("unsupported_ledger_lock_platform")


@contextmanager
def ledger_lock(stream, timeout=10.0):
    """Serialize the entire read/validate/append transaction on one open file.

    Windows permits locking the first byte even on an empty file. No sentinel
    bytes enter the JSONL ledger. The same range is used for every read/write.
    A process-local mutex supplements the OS lock for multiple service threads.
    """
    backend = lock_backend()
    if not _LOCAL_LEDGER_LOCK.acquire(timeout=timeout):
        raise ValueError("ledger_lock_timeout")
    locked = False
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                stream.seek(0)
                if backend == "posix_flock":
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                else:
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                locked = True
                break
            except OSError as exc:
                if exc.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                    raise ValueError("ledger_lock_unavailable") from exc
                if time.monotonic() >= deadline:
                    raise ValueError("ledger_lock_timeout") from exc
                time.sleep(min(0.05, max(0, deadline - time.monotonic())))
        yield
    finally:
        try:
            if locked:
                stream.seek(0)
                if backend == "posix_flock":
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
                else:
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        finally:
            _LOCAL_LEDGER_LOCK.release()


def ledger_snapshot(path):
    """Read a complete ledger under the same lock used by cooperative writers."""
    lock_backend()
    path = Path(path)
    if not path.exists():
        return b""
    with path.open("rb", buffering=0) as stream, ledger_lock(stream):
        stream.seek(0)
        return stream.read()


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def raw_digest(value):
    return hashlib.sha256(value).hexdigest()


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key] = value
    return result


def parse(raw):
    return json.loads(raw, object_pairs_hook=_object)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _sha(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _stamp(value):
    if not _text(value):
        raise ValueError("timezone_aware_timestamp_required")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("timezone_aware_timestamp_required")
    return result.astimezone(timezone.utc)


def _now():
    return datetime.now(timezone.utc)


def _label(path):
    path = Path(path).resolve()
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


def read_inputs(paths=None):
    paths = paths or {name: ROOT / "data" / filename for name, filename in INPUT_FILES.items()}
    if set(paths) != set(INPUT_FILES):
        raise ValueError("all_four_review_inputs_required")
    result = {}
    for name, path in paths.items():
        raw = Path(path).read_bytes()
        result[name] = {"path": Path(path).resolve(), "label": _label(path),
                        "sha256": raw_digest(raw), "data": parse(raw)}
    return result


def _validate_inputs(inputs):
    """Re-read bindings; a caller's cached digest or mutated object is not proof."""
    if not isinstance(inputs, dict) or set(inputs) != set(INPUT_FILES):
        raise ValueError("all_four_review_inputs_required")
    for entry in inputs.values():
        if not isinstance(entry, dict) or set(entry) != {"path", "label", "sha256", "data"}:
            raise ValueError("invalid_bound_review_input")
        raw = Path(entry["path"]).read_bytes()
        if raw_digest(raw) != entry["sha256"] or parse(raw) != entry["data"] or _label(entry["path"]) != entry["label"]:
            raise ValueError("review_input_bytes_hash_or_parsed_value_changed")


def _document_bytes(raw, name):
    if not isinstance(raw, bytes):
        raise ValueError("original_" + name + "_bytes_required")
    return parse(raw), raw_digest(raw)


def _unique(rows, name):
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("invalid_" + name + "_rows")
    result = {}
    for row in rows:
        identifier = row.get("id")
        if (type(identifier) is not int and not _text(identifier)) or identifier in result:
            raise ValueError("missing_or_duplicate_" + name + "_id")
        result[identifier] = row
    return result


def _reference_context(row):
    fields = ("id", "author", "title", "year", "url", "doi", "publication_type", "source_type", "scope", "verification")
    return {"record_sha256": digest(row), **{key: row[key] for key in fields if key in row}}


def _source_context(row):
    fields = ("id", "reference_id", "concept_id", "doi", "edition", "source_url", "source_sha256",
              "source_identity_note", "locator", "excerpt", "excerpt_digest", "statement", "relation",
              "scope_note", "status", "review_method", "reviewer", "reviewed_at", "evidence_scope",
              "scientific_support_for_concept", "whole_work_reviewed")
    return {"row_sha256": digest(row), **{key: row[key] for key in fields if key in row}}


def build_packet(inputs, generated_at=None):
    """Create review tasks; all decisions remain absent until a person supplies them."""
    _validate_inputs(inputs)
    generated_at = generated_at or _now().isoformat()
    _stamp(generated_at)
    catalog = inputs["catalog"]["data"]
    refdoc, pages, claimsdoc = (inputs[name]["data"] for name in ("references", "passages", "claims"))
    if not isinstance(refdoc, dict) or not isinstance(pages, dict) or not isinstance(claimsdoc, dict):
        raise ValueError("invalid_review_input_document")
    if pages.get("schema") != "keum.page-attributions.v1" or claimsdoc.get("schema") != "keum.claims.v2":
        raise ValueError("unsupported_review_input_schema")
    concepts, refs = _unique(catalog, "concept"), _unique(refdoc.get("records"), "reference")
    passages = _unique(pages.get("reviews"), "passage")
    claims = _unique(claimsdoc.get("claims"), "claim")
    if len(validate_reviews(list(passages.values()), catalog, refdoc)) != len(passages):
        raise ValueError("packet_requires_located_passage_rows")
    items = []

    def item(kind, row, source_rows, concept_id, reference_id, pointer):
        concept, reference = concepts.get(concept_id), refs.get(reference_id)
        if not concept or not reference or reference_id not in concept.get("bibliography", {}).get("reference_ids", []):
            raise ValueError("review_item_has_unknown_or_unlinked_identity")
        claim = kind == "normalized_claim"
        source_name = "claims" if claim else "passages"
        result = {"item_id": ("claim:" if claim else "passage:") + row["id"], "kind": kind,
            "source_row_id": row["id"], "source_row_sha256": digest(row),
            "source_binding": {"input": source_name, "document_sha256": inputs[source_name]["sha256"], "pointer": pointer},
            "review_scope": "normalized_source_statement" if claim else "located_passage_attribution",
            "statement": row["raw_text"] if claim else row["statement"],
            "scope": row["scope"] if claim else row["scope_note"],
            "concept": {"id": concept["id"], "name": concept["name"], "description": concept.get("description"),
                "record_sha256": digest(concept), "existing_bibliographic_relation": concept["bibliography"].get("relation"),
                "existing_scientific_evidence_for_claim": concept["bibliography"].get("scientific_evidence_for_claim")},
            "reference": _reference_context(reference), "sources": [_source_context(value) for value in source_rows],
            "current_status": row["review_status"] if claim else row["status"],
            "checks_requested": ["Read the exact source version at the declared locator.",
                "Check attribution, wording, qualifications and the declared scope.",
                "Distinguish a source author's claim, a mathematical result and empirical evidence.",
                "Record limitations and conflicts of interest; do not extend the conclusion to a whole work or KEUM theory."],
            "canonical_promotion_permitted": False}
        if claim:
            result["normalized_claim"] = deepcopy(row)
        else:
            result["relation"] = row["relation"]
        result["item_sha256"] = digest(result)
        return result

    for index, row in enumerate(pages["reviews"]):
        if not _text(row.get("id")):
            raise ValueError("passage_id_must_be_text")
        if row.get("source_sha256") is not None and not _sha(row["source_sha256"]):
            raise ValueError("invalid_prebound_source_hash")
        items.append(item("passage_attribution", row, [row], row["concept_id"], row["reference_id"], f"/reviews/{index}"))
    for index, row in enumerate(claimsdoc["claims"]):
        if row.get("review_status") not in {"pending", "approved", "rejected"}:
            raise ValueError("unknown_claim_review_status")
        if row["review_status"] != "pending":
            continue
        if type(row.get("concept_id")) is not int or row["concept_id"] <= 0 or row.get("claim_kind") != "source_statement" or not all(_text(row.get(key)) for key in
                ("id", "subject", "predicate", "object", "scope", "raw_text", "source_id")) or row.get("polarity") not in {"affirm", "deny"}:
            raise ValueError("invalid_pending_source_statement")
        evidence = row.get("evidence_ids")
        if not isinstance(evidence, list) or not evidence or not all(_text(value) for value in evidence) or len(set(evidence)) != len(evidence):
            raise ValueError("invalid_claim_evidence_ids")
        source_rows = [passages.get(value) for value in evidence]
        if any(value is None or value["reference_id"] != row["source_id"] or value["concept_id"] != row.get("concept_id") for value in source_rows):
            raise ValueError("claim_evidence_identity_mismatch")
        items.append(item("normalized_claim", row, source_rows, row["concept_id"], row["source_id"], f"/claims/{index}"))
    items.sort(key=lambda value: value["item_id"])
    packet = {"schema": PACKET_SCHEMA, "generated_at": generated_at,
        "input_manifest": {name: {"path": entry["label"], "sha256": entry["sha256"]} for name, entry in sorted(inputs.items())},
        "summary": {"passage_tasks": len(passages), "pending_claim_tasks": sum(value["kind"] == "normalized_claim" for value in items),
            "total_tasks": len(items), "decisions_completed_by_generation": 0, "canonical_records_changed": 0},
        "policy": {"human_and_independence_checks": "self_attestation_only", "identity_authenticated": False,
            "source_bytes_revalidated": False, "scientific_promotion_permitted": False,
            "hash_limit": "Hashes bind unchanged material; they do not authenticate a reviewer or establish scientific truth.",
            "decision_options": sorted(OUTCOMES),
            "date_rule": "A decision requires a timezone-aware time on or after packet generation and not in the future.",
            "source_rule": "Non-deferred decisions require an explicit source SHA-256 for each locator; prebound hashes must match. Unpinned HTML hashes remain reviewer self-reports."},
        "items": items}
    packet["packet_id"] = "editorial-packet-" + digest({key: value for key, value in packet.items() if key != "generated_at"})
    return packet


def validate_packet(packet, inputs, now=None):
    if not isinstance(packet, dict) or packet.get("schema") != PACKET_SCHEMA:
        raise ValueError("unsupported_review_packet")
    if _stamp(packet.get("generated_at")) > (now or _now()):
        raise ValueError("packet_timestamp_in_future")
    expected = build_packet(inputs, packet["generated_at"])
    if packet != expected:
        raise ValueError("review_packet_stale_or_modified")
    return packet


def blank_decision(item):
    return {"item_id": item["item_id"], "item_sha256": item["item_sha256"],
        "source_row_sha256": item["source_row_sha256"], "scope": item["review_scope"],
        "decision": None, "reviewed_at": None, "rationale": "", "supersedes_entry_sha256": None,
        "attestation": {"scope_acknowledged": None, "no_scientific_promotion": None,
            "source_examined_at_declared_locator": None, "statement_and_limits_checked": None, "source_versions": []}}


def decision_template(packet, packet_sha256):
    return {"schema": DECISION_SCHEMA, "packet_id": packet["packet_id"], "packet_sha256": packet_sha256,
        "reviewer": {"reviewer_id": "", "display_name": "", "human_self_attested": None,
            "independence_self_attested": None, "independence_statement": "", "identity_authenticated": False},
        "decisions": [blank_decision(item) for item in packet["items"]]}


def validate_decisions(document, packet, packet_sha256, now=None):
    if not isinstance(document, dict) or set(document) != {"schema", "packet_id", "packet_sha256", "reviewer", "decisions"} or document.get("schema") != DECISION_SCHEMA:
        raise ValueError("unsupported_review_decisions")
    if document.get("packet_id") != packet["packet_id"] or document.get("packet_sha256") != packet_sha256:
        raise ValueError("decision_packet_binding_mismatch")
    reviewer = document.get("reviewer")
    if not isinstance(reviewer, dict) or set(reviewer) != REVIEWER_KEYS or not all(_text(reviewer.get(key)) for key in ("reviewer_id", "display_name", "independence_statement")):
        raise ValueError("reviewer_self_attestation_incomplete")
    if reviewer["human_self_attested"] is not True or type(reviewer["independence_self_attested"]) is not bool or reviewer["identity_authenticated"] is not False:
        raise ValueError("human_or_identity_attestation_invalid")
    decisions = document.get("decisions")
    if not isinstance(decisions, list):
        raise ValueError("decisions_must_be_a_list")
    lookup = {item["item_id"]: item for item in packet["items"]}
    complete, seen = [], set()
    now = now or _now()
    for decision in decisions:
        if not isinstance(decision, dict) or set(decision) != DECISION_KEYS:
            raise ValueError("unexpected_decision_fields")
        identifier = decision.get("item_id")
        if not _text(identifier) or identifier in seen or identifier not in lookup:
            raise ValueError("unknown_or_duplicate_review_item")
        seen.add(identifier); item = lookup[identifier]
        if any(decision[key] != blank_decision(item)[key] for key in ("item_sha256", "source_row_sha256", "scope")):
            raise ValueError("decision_item_or_scope_binding_mismatch")
        if decision["decision"] is None:
            if decision != blank_decision(item):
                raise ValueError("partially_filled_decision_without_outcome")
            continue
        if decision["decision"] not in OUTCOMES or not _text(decision["rationale"]):
            raise ValueError("invalid_decision_or_missing_rationale")
        reviewed_at = _stamp(decision["reviewed_at"])
        if reviewed_at < _stamp(packet["generated_at"]) or reviewed_at > now:
            raise ValueError("decision_timestamp_outside_review_window")
        if decision["supersedes_entry_sha256"] is not None and not _sha(decision["supersedes_entry_sha256"]):
            raise ValueError("invalid_superseded_entry_hash")
        attestation = decision["attestation"]
        if not isinstance(attestation, dict) or set(attestation) != ATTESTATION_KEYS or attestation["scope_acknowledged"] is not True or attestation["no_scientific_promotion"] is not True:
            raise ValueError("scope_attestation_required")
        for key in ("source_examined_at_declared_locator", "statement_and_limits_checked"):
            if type(attestation[key]) is not bool or (decision["decision"] != "defer" and attestation[key] is not True):
                raise ValueError("actual_source_review_attestation_required")
        versions = attestation["source_versions"]
        if not isinstance(versions, list):
            raise ValueError("source_versions_must_be_a_list")
        sources = {value["id"]: value for value in item["sources"]}
        verified_sources, source_ids = [], set()
        for version in versions:
            if not isinstance(version, dict) or set(version) != {"passage_id", "source_url", "source_sha256"}:
                raise ValueError("source_version_fields_invalid")
            source_id = version["passage_id"]
            if not _text(source_id) or source_id not in sources or source_id in source_ids:
                raise ValueError("unknown_or_duplicate_source_version")
            source_ids.add(source_id); source = sources[source_id]
            if version["source_url"] != source["source_url"] or not _sha(version["source_sha256"]):
                raise ValueError("source_version_identity_or_hash_invalid")
            expected_hash = source.get("source_sha256")
            if expected_hash is not None and version["source_sha256"] != expected_hash:
                raise ValueError("reviewed_source_hash_differs_from_packet")
            verified_sources.append({**version, "hash_binding": "matched_prebound_sha256" if expected_hash else "reviewer_self_reported_unbound_sha256",
                                     "source_bytes_revalidated": False})
        if (decision["decision"] != "defer" or attestation["source_examined_at_declared_locator"]) and source_ids != set(sources):
            raise ValueError("every_declared_locator_requires_a_source_version")
        complete.append({"decision": deepcopy(decision), "source_version_bindings": verified_sources})
    if not complete:
        raise ValueError("no_completed_review_decisions")
    return deepcopy(reviewer), complete


def read_ledger(raw):
    """Check an append-only event chain; this is integrity checking, not identity authentication."""
    if raw and not raw.endswith(b"\n"):
        raise ValueError("ledger_has_incomplete_final_line")
    entries, previous, latest = [], None, {}
    for line in raw.splitlines():
        if not line.strip():
            raise ValueError("ledger_contains_empty_line")
        entry = parse(line)
        if not isinstance(entry, dict) or entry.get("schema") != ENTRY_SCHEMA:
            raise ValueError("unsupported_review_ledger_entry")
        claimed = entry.get("entry_sha256")
        if not _sha(claimed) or digest({key: value for key, value in entry.items() if key != "entry_sha256"}) != claimed:
            raise ValueError("ledger_entry_hash_mismatch")
        if type(entry.get("sequence")) is not int or entry["sequence"] != len(entries) + 1 or entry.get("previous_entry_sha256") != previous:
            raise ValueError("ledger_chain_discontinuity")
        if entry.get("identity_authenticated") is not False or entry.get("source_bytes_revalidated") is not False or entry.get("canonical_records_changed") != 0:
            raise ValueError("ledger_cannot_claim_authentication_or_canonical_promotion")
        if not _sha(entry.get("packet_sha256")) or not _sha(entry.get("decision_document_sha256")):
            raise ValueError("ledger_input_binding_missing")
        reviewer, decision = entry.get("reviewer", {}), entry.get("decision", {})
        if not isinstance(reviewer, dict) or set(reviewer) != REVIEWER_KEYS or reviewer["human_self_attested"] is not True or \
                type(reviewer["independence_self_attested"]) is not bool or reviewer["identity_authenticated"] is not False or \
                not all(_text(reviewer.get(key)) for key in ("reviewer_id", "display_name", "independence_statement")):
            raise ValueError("ledger_reviewer_self_attestation_invalid")
        if not isinstance(decision, dict) or set(decision) != DECISION_KEYS or not all(_sha(decision.get(key)) for key in ("item_sha256", "source_row_sha256")):
            raise ValueError("ledger_decision_shape_invalid")
        if _stamp(decision.get("reviewed_at")) > _stamp(entry.get("imported_at")):
            raise ValueError("ledger_review_date_after_import")
        if _stamp(entry["imported_at"]) > _now():
            raise ValueError("ledger_import_timestamp_in_future")
        key = (entry.get("packet_sha256"), decision.get("item_id"), reviewer.get("reviewer_id"))
        if not all(_text(value) for value in key) or decision.get("decision") not in OUTCOMES:
            raise ValueError("ledger_decision_identity_invalid")
        if decision.get("supersedes_entry_sha256") != latest.get(key):
            raise ValueError("ledger_supersession_is_not_latest_same_review")
        latest[key] = claimed
        entries.append(entry); previous = claimed
    return entries


def _protected(path, inputs, extra=(), ledger=False):
    path = Path(path)
    resolved = path.resolve()
    protected = [value["path"] for value in inputs.values()] + [Path(value) for value in extra]
    for source in protected:
        if resolved == source.resolve() or (path.exists() and source.exists() and os.path.samefile(path, source)):
            raise ValueError("output_aliases_protected_input")
    data = (ROOT / "data").resolve()
    if resolved.is_relative_to(data):
        allowed = ledger and resolved.parent == data and re.fullmatch(r"editorial_review_decisions(?:_[a-zA-Z0-9_-]+)?\.jsonl", resolved.name)
        if not allowed:
            raise ValueError("output_would_overwrite_or_pollute_canonical_data")
    if path.is_symlink():
        raise ValueError("output_symlink_not_allowed")
    return path


def prepare(inputs, output_dir, refresh=False):
    packet_path, template_path = Path(output_dir) / "packet.json", Path(output_dir) / "decisions-template.json"
    for path in (packet_path, template_path):
        _protected(path, inputs)
    if packet_path.exists() != template_path.exists():
        raise ValueError("incomplete_existing_review_packet_use_another_directory")
    packet = None
    if packet_path.exists():
        previous_raw = packet_path.read_bytes(); previous = parse(previous_raw)
        if not isinstance(previous, dict) or previous.get("schema") != PACKET_SCHEMA or "items" not in previous:
            raise ValueError("refusing_to_overwrite_unrecognized_packet")
        if parse(template_path.read_bytes()) != decision_template(previous, raw_digest(previous_raw)):
            raise ValueError("refusing_to_overwrite_edited_review_decisions")
        try:
            packet = validate_packet(previous, inputs)
        except ValueError:
            if not refresh:
                raise ValueError("existing_packet_is_stale_use_refresh_or_another_directory")
    if packet is not None:
        return packet_path, template_path, packet
    packet = build_packet(inputs); raw = encoded(packet)
    template = decision_template(packet, raw_digest(raw))
    packet_path.parent.mkdir(parents=True, exist_ok=True)
    packet_path.write_bytes(raw); template_path.write_bytes(encoded(template))
    return packet_path, template_path, packet


def append_decisions(ledger_path, packet_raw, decision_raw, inputs,
                     protected_paths=(), now=None, expected_ledger_sha256=None):
    """Validate the entire batch before appending. Existing ledger bytes are never rewritten."""
    now = now or _now()
    packet, packet_sha256 = _document_bytes(packet_raw, "packet")
    document, decision_document_sha256 = _document_bytes(decision_raw, "decision")
    validate_packet(packet, inputs, now)
    reviewer, decisions = validate_decisions(document, packet, packet_sha256, now)
    lock_backend()  # Fail before creating any file on unsupported platforms.
    path = _protected(ledger_path, inputs, protected_paths, ledger=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_RDWR | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    descriptor = os.open(path, flags, 0o600)
    with os.fdopen(descriptor, "a+b", buffering=0) as stream, ledger_lock(stream):
        destination_stat = os.fstat(stream.fileno())
        for source_path in [value["path"] for value in inputs.values()] + [Path(value) for value in protected_paths]:
            source_stat = source_path.stat()
            if (source_stat.st_dev, source_stat.st_ino) == (destination_stat.st_dev, destination_stat.st_ino):
                raise ValueError("open_ledger_aliases_protected_input")
        stream.seek(0); original = stream.read()
        if expected_ledger_sha256 is not None and expected_ledger_sha256 != raw_digest(original):
            raise ValueError("ledger_changed_since_expected_hash")
        existing = read_ledger(original)
        latest = {(entry["packet_sha256"], entry["decision"]["item_id"], entry["reviewer"]["reviewer_id"]): entry["entry_sha256"] for entry in existing}
        new_entries, previous = [], existing[-1]["entry_sha256"] if existing else None
        for reviewed in decisions:
            decision = reviewed["decision"]
            key = (packet_sha256, decision["item_id"], reviewer["reviewer_id"])
            if decision["supersedes_entry_sha256"] != latest.get(key):
                raise ValueError("duplicate_review_requires_explicit_latest_supersession")
            entry = {"schema": ENTRY_SCHEMA, "sequence": len(existing) + len(new_entries) + 1,
                "previous_entry_sha256": previous, "packet_id": packet["packet_id"], "packet_sha256": packet_sha256,
                "decision_document_sha256": decision_document_sha256, "input_manifest": packet["input_manifest"],
                "reviewer": reviewer, **reviewed, "imported_at": now.isoformat(),
                "identity_authenticated": False, "source_bytes_revalidated": False,
                "human_and_independence_status": "reviewer_self_attested_only", "canonical_records_changed": 0}
            entry["entry_sha256"] = digest(entry)
            new_entries.append(entry); previous = entry["entry_sha256"]; latest[key] = previous
        payload = b"".join((json.dumps(entry, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode() for entry in new_entries)
        _validate_inputs(inputs)
        # Short writes are possible. Other cooperative readers/writers stay
        # outside this transaction until the complete batch is durable.
        try:
            remaining = memoryview(payload)
            while remaining:
                count = stream.write(remaining)
                if not count:
                    raise OSError("ledger append made no progress")
                remaining = remaining[count:]
            os.fsync(stream.fileno())
        except OSError:
            # Restore only this transaction's new suffix on an ordinary I/O
            # error. A process/power failure may still leave a partial suffix;
            # read_ledger rejects it, never silently repairs historical bytes.
            os.ftruncate(stream.fileno(), len(original))
            os.fsync(stream.fileno())
            raise
    return {"ledger": _label(path), "ledger_sha256": raw_digest(original + payload),
            "entries_appended": len(new_entries), "entry_sha256": [entry["entry_sha256"] for entry in new_entries],
            "identity_authenticated": False, "source_bytes_revalidated": False, "canonical_records_changed": 0}


def check_packet(packet_raw, inputs, ledger_raw=b""):
    packet, packet_sha256 = _document_bytes(packet_raw, "packet")
    validate_packet(packet, inputs)
    entries = read_ledger(ledger_raw)
    latest = {}
    for entry in entries:
        if entry["packet_sha256"] == packet_sha256:
            _, validated = validate_decisions({"schema": DECISION_SCHEMA, "packet_id": packet["packet_id"],
                "packet_sha256": packet_sha256, "reviewer": entry["reviewer"], "decisions": [entry["decision"]]},
                packet, packet_sha256, _stamp(entry["imported_at"]))
            if entry.get("source_version_bindings") != validated[0]["source_version_bindings"]:
                raise ValueError("ledger_source_bindings_disagree_with_attestation")
            latest[(entry["decision"]["item_id"], entry["reviewer"]["reviewer_id"])] = entry
    return {"schema": REPORT_SCHEMA, "packet_id": packet["packet_id"], "packet_sha256": packet_sha256,
        "input_hashes_current": True, **packet["summary"], "ledger_entries": len(entries),
        "current_packet_self_attested_decisions": len(latest),
        "current_packet_decision_outcomes": dict(sorted(Counter(entry["decision"]["decision"] for entry in latest.values()).items())),
        "items_with_non_deferred_decision": len({entry["decision"]["item_id"] for entry in latest.values() if entry["decision"]["decision"] != "defer"}),
        "independence_self_attested_decisions": sum(entry["reviewer"]["independence_self_attested"] is True for entry in latest.values()),
        "identity_authenticated": False, "source_bytes_revalidated": False, "scientific_claims_promoted": 0}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("prepare", "check", "import"):
        child = sub.add_parser(command)
        for name, filename in INPUT_FILES.items():
            child.add_argument("--" + name, type=Path, default=ROOT / "data" / filename)
        if command == "prepare":
            child.add_argument("--output-dir", type=Path, default=ROOT / "build/editorial-review")
            child.add_argument("--refresh", action="store_true", help="Refresh only a recognized packet with an untouched blank template")
        else:
            child.add_argument("--packet", type=Path, required=True)
            child.add_argument("--ledger", type=Path, required=command == "import")
            child.add_argument("--expected-ledger-sha256")
        if command == "import":
            child.add_argument("--decisions", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        inputs = read_inputs({name: getattr(args, name) for name in INPUT_FILES})
        if args.command == "prepare":
            packet_path, template_path, packet = prepare(inputs, args.output_dir, args.refresh)
            result = {"packet": _label(packet_path), "blank_decision_template": _label(template_path), **packet["summary"]}
        else:
            raw = args.packet.read_bytes()
            if args.command == "check":
                ledger_raw = ledger_snapshot(args.ledger) if args.ledger else b""
                if args.expected_ledger_sha256 is not None and (not args.ledger or raw_digest(ledger_raw) != args.expected_ledger_sha256):
                    raise ValueError("ledger_changed_since_expected_hash")
                result = check_packet(raw, inputs, ledger_raw)
            else:
                decision_raw = args.decisions.read_bytes()
                result = append_decisions(args.ledger, raw, decision_raw, inputs,
                    (args.packet, args.decisions), expected_ledger_sha256=args.expected_ledger_sha256)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        # Never echo reviewer text, source content or arbitrary OS exception paths.
        reason = str(exc) if isinstance(exc, ValueError) and re.fullmatch(r"[a-z_]+", str(exc)) else type(exc).__name__
        parser.exit(2, json.dumps({"status": "blocked", "reason": reason}) + "\n")
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
