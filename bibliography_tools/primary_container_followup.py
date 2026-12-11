"""Narrow IOP chapter/container review, preserving every DOI manifestation.

Different publisher containers establish a bibliographic distinction only. They
do not establish independent underlying works or rule out reused chapter text.
The immutable older remediation verifier is intentionally not changed.
"""
from __future__ import annotations

from collections import Counter
import copy
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from bibliography_tools.metadata_remediation import (
    ROOT, _review_scope, _snapshot_pair, bound_bytes,
)
from concept_engine.metadata_conflicts import (
    EVIDENCE_SCHEMA, _MetadataHTML, digest, doi, normalize, verify_review_evidence,
)

REGISTRY_SCHEMA = "keum.bibliography.publisher-container-resolutions.v1"
CONTAINER_SCHEMA = "keum.bibliography.publisher-container-evidence.v1"
OUTCOME = "documented_distinct_publisher_containers"


def container_extraction(record):
    return {key: record.get(key) for key in (
        "doi", "publisher_evidence_id", "publisher_extraction_sha256", "parent_doi",
        "parent_evidence_id", "parent_title", "chapter_number", "first_page", "last_page",
        "edition_label", "locators",
    )}


def verify_container_record(record, primary, root=ROOT, mode="pinned_metadata_extraction"):
    """Validate literal container/title/chapter/page fields against typed locators.

    Raw mode is used once when the source bytes are available. Offline replay
    validates the exact pinned extraction and reports that it did not reread HTML.
    An omitted edition label remains unknown; it never becomes a first edition.
    """
    root = Path(root)
    if mode not in {"raw_source", "pinned_metadata_extraction"}:
        raise ValueError("unsupported_container_evidence_mode")
    if record.get("extraction_sha256") != digest(container_extraction(record)):
        raise ValueError("container_extraction_digest_mismatch")
    chapter = primary.get(record.get("publisher_evidence_id"))
    parent = primary.get(record.get("parent_evidence_id"))
    if not chapter or not parent:
        raise ValueError("container_primary_source_missing")
    if (doi(chapter.get("doi")) != record.get("doi")
            or doi(parent.get("doi")) != record.get("parent_doi")
            or record["doi"] == record["parent_doi"]
            or chapter.get("extraction_sha256") != record.get("publisher_extraction_sha256")):
        raise ValueError("container_primary_identity_mismatch")
    for source in (chapter, parent):
        url = urlsplit(source.get("source_url", ""))
        if (url.scheme != "https" or url.hostname != "iopscience.iop.org"
                or not url.path.startswith("/book/mono/")
                or source.get("source_representation") != "raw_html"):
            raise ValueError("container_source_must_be_exact_iop_publisher_html")
        verify_review_evidence(source, root, mode)
    if "/chapter/" not in urlsplit(chapter["source_url"]).path or "/chapter/" in urlsplit(parent["source_url"]).path:
        raise ValueError("container_source_roles_invalid")
    parent_titles = {normalize(c["value"]) for c in parent["assertions"] if c["field"] == "title"}
    if normalize(record.get("parent_title")) not in parent_titles:
        raise ValueError("container_parent_title_not_supported")
    number = record.get("chapter_number")
    if type(number) is not int or number < 1:
        raise ValueError("container_chapter_number_invalid")
    first, last = record.get("first_page"), record.get("last_page")
    first_match = re.fullmatch(r"(\d+)-(\d+)", str(first))
    last_match = re.fullmatch(r"(\d+)-(\d+)", str(last))
    if (not first_match or not last_match or int(first_match[1]) != number
            or int(last_match[1]) != number or int(first_match[2]) > int(last_match[2])):
        raise ValueError("container_page_range_invalid")
    locators = record.get("locators", {})
    expected = {
        "parent_title": {"type": "html_meta", "name": "citation_inbook_title", "expected": [record["parent_title"]]},
        "chapter_number": {"type": "html_text", "exact_text": f"Chapter {number}"},
        "page_range": {"type": "html_text", "exact_text": f"Pages {first} to {last}"},
    }
    edition = record.get("edition_label")
    if edition is not None:
        if (not isinstance(edition, str) or not edition.strip()
                or not re.search(r"\bedition\b", edition, re.I)
                or edition not in record["parent_title"]):
            raise ValueError("container_edition_must_be_literal")
        expected["edition_label"] = {"type": "html_meta", "name": "citation_inbook_title",
                                      "expected": [record["parent_title"]], "literal_substring": edition}
    if locators != expected:
        raise ValueError("container_locator_value_mismatch")
    if mode == "raw_source":
        root = Path(root).resolve()
        path = (root / chapter["raw_source_path"]).resolve()
        if not path.is_relative_to(root):
            raise ValueError("container_raw_source_outside_repository")
        parser = _MetadataHTML()
        parser.feed(path.read_bytes().decode("utf-8-sig"))
        text = " ".join(" ".join(parser.text).split())
        for locator in locators.values():
            if locator["type"] == "html_meta":
                if parser.meta.get(locator["name"]) != locator["expected"]:
                    raise ValueError("container_raw_meta_mismatch")
            elif locator["exact_text"] not in text:
                raise ValueError("container_raw_text_mismatch")
    return {"doi": record["doi"], "parent_doi": record["parent_doi"],
            "parent_title": record["parent_title"], "chapter_number": number,
            "first_page": first, "last_page": last, "edition_label": edition,
            "raw_source_revalidated": mode == "raw_source",
            "scope": "Publisher container manifestation; edition absent means unknown"}


def verify_container_resolution(decision, finding, root=ROOT):
    _review_scope(decision, finding)
    if any(decision.get(key) != 0 for key in (
            "canonical_records_changed", "scientific_claims_approved", "human_reviews_added")):
        raise ValueError("followup_nonbibliographic_action_not_permitted")
    proof = decision.get("verification", {})
    if proof.get("type") != "publisher_container_review" or proof.get("outcome") != OUTCOME:
        raise ValueError("container_review_scope_invalid")
    checked = {b["path"]: bound_bytes(b, root) for b in decision.get("required_bindings", [])}
    messages = _snapshot_pair(decision, finding, checked)
    if proof.get("primary_evidence") not in checked or proof.get("container_evidence") not in checked:
        raise ValueError("container_evidence_not_hash_bound")
    primary_document = json.loads(checked[proof["primary_evidence"]])
    container_document = json.loads(checked[proof["container_evidence"]])
    if (primary_document.get("schema") != EVIDENCE_SCHEMA
            or container_document.get("schema") != CONTAINER_SCHEMA):
        raise ValueError("container_evidence_schema_invalid")
    primary = {r["evidence_id"]: r for r in primary_document["records"]}
    records = {r["doi"]: r for r in container_document["records"]}
    if len(primary) != len(primary_document["records"]) or len(records) != len(container_document["records"]):
        raise ValueError("duplicate_container_evidence")
    if set(proof.get("chapter_dois", [])) != set(messages) or len(proof.get("chapter_dois", [])) != 2:
        raise ValueError("container_chapter_pair_mismatch")
    validated = []
    for identifier, message in messages.items():
        if identifier not in records:
            raise ValueError("container_chapter_record_missing")
        record = records[identifier]
        validation = verify_container_record(record, primary, root)
        parents = {doi(x.get("id")) for x in message.get("relation", {}).get("is-part-of", [])
                   if x.get("id-type") == "doi"}
        if message.get("type") != "book-chapter" or record["parent_doi"] not in parents:
            raise ValueError("container_explicit_part_relation_missing")
        parent_titles = {normalize(c["value"]) for c in primary[record["parent_evidence_id"]]["assertions"]
                         if c["field"] == "title"}
        if not {normalize(title) for title in message.get("container-title", [])}.intersection(parent_titles):
            raise ValueError("container_deposit_title_disagrees_with_primary")
        if message.get("page") and message["page"] != f"{record['first_page']}-{record['last_page']}":
            raise ValueError("container_deposit_page_disagrees_with_primary")
        validated.append(validation)
    if (validated[0]["parent_doi"] == validated[1]["parent_doi"]
            or normalize(validated[0]["parent_title"]) == normalize(validated[1]["parent_title"])):
        raise ValueError("distinct_publisher_containers_not_established")
    return {"type": "publisher_container_review", "outcome": OUTCOME,
            "containers": validated, "provider_snapshot_replayed": True,
            "raw_source_revalidated": False, "merge_permitted": False,
            "independent_work_count": None, "content_reuse_assessed": False,
            "scope": "Distinct bibliographic container manifestations; preserve both DOIs; chapter reuse and work independence remain unassessed"}


def apply_container_followup(report, audit, registry_binding, root=ROOT):
    document = json.loads(bound_bytes(registry_binding, root))
    decisions = document.get("decisions", [])
    if document.get("schema") != REGISTRY_SCHEMA or not isinstance(decisions, list):
        raise ValueError("container_registry_schema_invalid")
    if len({d.get("conflict_id") for d in decisions}) != len(decisions):
        raise ValueError("duplicate_container_decision")
    findings = {f["conflict_id"]: f for f in report["findings"]}
    additions = []
    for decision in decisions:
        cid = decision["conflict_id"]
        finding = findings.get(cid)
        if finding is None or finding.get("status") != "unresolved":
            raise ValueError("container_decision_requires_unresolved_finding")
        previous = copy.deepcopy(finding.get("resolution"))
        try:
            validation = verify_container_resolution(decision, finding, root)
        except (ValueError, KeyError, TypeError, OSError, json.JSONDecodeError) as exc:
            reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
            finding.update(status="resolution_stale", selected_value=None,
                           resolution={"resolution_id": decision.get("resolution_id"), "status": "stale", "reason": reason})
            additions.append({"conflict_id": cid, "status": "stale", "reason": reason})
            continue
        finding.update(status="resolved", selected_value=None,
                       resolution={"resolution_id": decision["resolution_id"], "status": "verified",
                                   "rationale": decision["rationale"], "reviewer": decision["reviewer"],
                                   "reviewer_kind": decision["reviewer_kind"], "reviewed_at": decision["reviewed_at"],
                                   "validation": validation, "required_bindings": decision["required_bindings"]})
        additions.append({"conflict_id": cid, "status": "resolved", "previous_resolution": previous,
                          "subject": finding["subject"], "field": "doi", "classification": "identity_review",
                          "evidence_sha256": decision["evidence_sha256"],
                          "reviewed_field_assertions": decision["reviewed_field_assertions"], "supersedes_withdrawal": False})
    pending = [f for f in findings.values() if f["status"] in {"unresolved", "resolution_stale"}]
    summary = report["summary"]
    summary.update(statuses=dict(sorted(Counter(f["status"] for f in findings.values()).items())),
                   unresolved_findings=len(pending),
                   unresolved_contradictions=sum(f["classification"] in {"conflict", "invalid_value"} for f in pending),
                   stale_resolutions=sum(f["status"] == "resolution_stale" for f in findings.values()))
    for candidate in report.get("original_flagged_candidates", []):
        relevant = [findings[cid] for cid in candidate.get("finding_ids", []) if cid in findings]
        pending_candidate = [f for f in relevant if f["status"] in {"unresolved", "resolution_stale"}]
        candidate["status"] = ("unresolved_contradiction" if any(f["classification"] in {"conflict", "invalid_value"} for f in pending_candidate)
                               else "variant_review_required" if pending_candidate
                               else "explicit_resolution_verified" if relevant and all(f["status"] == "resolved" for f in relevant)
                               else "documented_variants_only" if relevant else "original_flag_not_reproduced_in_current_inputs")
    summary["original_flagged_candidate_review"] = dict(sorted(Counter(c["status"] for c in report.get("original_flagged_candidates", [])).items()))
    audit["counts"]["field_decisions_applied"] = audit["counts"]["applied"]
    audit["counts"]["container_decisions_applied"] = sum(a["status"] == "resolved" for a in additions)
    audit["decisions"].extend(additions)
    audit["active_container_registry"] = registry_binding
    audit["output_summary"] = summary
    audit["counts"].update(after=len(pending), blocked=len(pending), stale=summary["stale_resolutions"],
                           applied=sum(a["status"] == "resolved" for a in audit["decisions"]),
                           reopened=sum(a["status"] == "stale" for a in audit["decisions"]))
    report["metadata_remediation"] = audit
    return report, audit
