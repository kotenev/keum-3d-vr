"""Recount online artifacts and reject incomplete or inconsistent successful runs.

Candidate records, identifiers and provisional work groups are distinct units.
Provider availability and metadata identity never establish full-text evidence.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
import re
import time
from pathlib import Path
from urllib.parse import urlencode

if __package__:
    from .bibliography_dedup import audit as identity_audit, doi_values
    from .discovery_identity import audit_candidates
    from .discover_bibliography import TOPICS
    from .bibliography_http import MAX_CHECKPOINT_AGE, public_url, CROSSREF_REPRESENTATION, is_digest
else:
    from bibliography_dedup import audit as identity_audit, doi_values
    from discovery_identity import audit_candidates
    from discover_bibliography import TOPICS
    from bibliography_http import MAX_CHECKPOINT_AGE, public_url, CROSSREF_REPRESENTATION, is_digest

ROOT = Path(__file__).resolve().parents[1]


def audit_http_receipts(discovery, now=None):
    """Require one current, successful receipt per exact query, even on resume."""
    receipts = discovery.get("http_requests")
    size = discovery.get("query_parameters", {}).get("size")
    if not isinstance(receipts, list) or type(size) is not int or not 1 <= size <= 50:
        return ["discovery_http_receipts_unavailable"]
    expected = []
    for queries in TOPICS.values():
        for query in queries:
            expected.append(public_url("https://api.openalex.org/works?" + urlencode({
                "search": query, "per_page": size,
                "select": "id,doi,display_name,publication_year,type,authorships,primary_location"})))
            expected.append(public_url("https://api.crossref.org/works?" + urlencode({
                "query.bibliographic": query, "rows": size})))
    if any(not isinstance(row, dict) for row in receipts):
        return ["discovery_http_receipts_malformed"]
    if Counter(row.get("url") for row in receipts if isinstance(row.get("url"), str)) != Counter(expected):
        return ["discovery_http_receipt_query_coverage_mismatch"]
    now = time.time() if now is None else now
    problems = []
    for row in receipts:
        if (row.get("http_status") != 200 or row.get("source") not in ("network", "checkpoint")
                or row.get("payload_validation") == "rejected"):
            problems.append("discovery_http_receipt_not_successful")
            continue
        acquired = row.get("fetched_at_unix")
        if (type(acquired) not in (int, float) or not math.isfinite(acquired) or
                not 0 <= now - acquired <= MAX_CHECKPOINT_AGE):
            problems.append("discovery_http_receipt_stale_or_future")
        if not isinstance(row.get("response_sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", row["response_sha256"]):
            problems.append("discovery_http_receipt_missing_response_hash")
        expected_representation = CROSSREF_REPRESENTATION if row["url"].startswith("https://api.crossref.org/") else "provider-json"
        if row.get("representation") != expected_representation or not is_digest(row.get("network_response_sha256")):
            problems.append("discovery_http_receipt_representation_or_network_hash_missing")
    transport = discovery.get("request_summary", {}).get("transport", {})
    sources = Counter(row.get("source") for row in receipts if isinstance(row.get("source"), str))
    if any(transport.get(key) != sources[source] for key, source in (
            ("network_successes", "network"), ("checkpoint_hits", "checkpoint"), ("deferred_calls", "deferred"))):
        problems.append("discovery_http_transport_count_mismatch")
    return sorted(set(problems))


def decision_label(row):
    value = row.get("decision", "missing")
    return value if isinstance(value, str) else "invalid_decision_type:" + type(value).__name__


def audit(references, discovery, reconciliation, csl, identity_decisions=()):
    records = references["records"]
    problems = []
    ids = {r["id"] for r in records}
    if len(ids) != len(records) or references.get("count") != len(records):
        problems.append("canonical_reference_count_or_duplicate_id")
    identity = identity_audit(records, identity_decisions)
    candidates = discovery.get("candidates", [])
    if discovery.get("mode") != "online":
        problems.append("discovery_not_online")
    if discovery.get("candidate_count") != len(candidates):
        problems.append("discovery_candidate_count_mismatch")
    if len({r.get("id") for r in candidates}) != len(candidates):
        problems.append("duplicate_candidate_ids")
    counts = audit_candidates(candidates, records)
    counts.pop("identity_review_queue", None)
    discovery_errors = len(discovery.get("errors", []))
    if discovery_errors:
        problems.append("discovery_provider_errors")
    if "http_requests" in discovery:
        problems.extend(audit_http_receipts(discovery))
    expected_calls = sum(len(queries) for queries in TOPICS.values())
    telemetry = discovery.get("request_summary", {})
    if discovery.get("schema") != "keum.discovery.v2" or not isinstance(telemetry, dict):
        problems.append("discovery_request_telemetry_unavailable")
        telemetry = {}
    if telemetry.get("provider_calls") != {"openalex": expected_calls, "crossref": expected_calls}:
        problems.append("discovery_incomplete_provider_calls")
    if telemetry.get("failed_calls") != discovery_errors:
        problems.append("discovery_failed_call_count_mismatch")
    returned = telemetry.get("provider_returned_rows", {})
    if not isinstance(returned, dict) or set(returned) != {"openalex", "crossref"} or any(type(n) is not int or n < 0 for n in returned.values()):
        problems.append("discovery_invalid_provider_row_telemetry")
    if reconciliation.get("mode") != "online":
        problems.append("reconciliation_not_online")
    rows = reconciliation.get("records", [])
    recon_ids = [r.get("reference_id") for r in rows]
    if len(rows) != len(records) or len(set(recon_ids)) != len(rows) or set(recon_ids) != ids:
        problems.append("reconciliation_missing_or_duplicate_references")
    decisions = Counter(decision_label(r) for r in rows)
    allowed_decisions = {"high_confidence_candidate_not_verified", "ambiguous_candidate_manual_review",
                         "not_queried_unsupported", "no_candidate", "provider_error"}
    if set(decisions) - allowed_decisions:
        problems.append("reconciliation_unknown_or_unresolved_decision")
    ref_lookup = {r["id"]: r for r in records}
    for row in rows:
        ref = ref_lookup.get(row.get("reference_id"))
        if ref and row.get("original") != {key: ref.get(key) for key in ("author", "title", "year", "url", "verification")}:
            problems.append("reconciliation_stale_original_metadata:" + ref["id"])
        matches = [c for c in row.get("candidates", []) if "error" not in c and isinstance(c.get("match"), dict)]
        if decision_label(row) in {"high_confidence_candidate_not_verified", "ambiguous_candidate_manual_review"} and not matches:
            problems.append("reconciliation_match_decision_without_candidate:" + str(row.get("reference_id")))
        if decision_label(row) in {"no_candidate", "not_queried_unsupported"} and row.get("candidates"):
            problems.append("reconciliation_empty_decision_has_candidates:" + str(row.get("reference_id")))
    if decisions.get("not_queried_limit", 0) or decisions.get("not_queried_offline", 0):
        problems.append("reconciliation_incomplete")
    reconciliation_errors = sum("error" in c for r in rows for c in r.get("candidates", []))
    if reconciliation_errors or decisions.get("provider_error", 0):
        problems.append("reconciliation_provider_errors")
    canonical_dois = {r["id"]: doi_values(r) for r in records}
    if any(len(values) > 1 for values in canonical_dois.values()) or identity["conflict_count"]:
        problems.append("canonical_identity_conflicts")
    csl_ids = [r.get("id") for r in csl]
    if len(csl_ids) != len(set(csl_ids)) or set(csl_ids) != ids:
        problems.append("citation_export_reference_mismatch")
    else:
        for item in csl:
            exported = doi_values({"doi": item.get("DOI")})
            if exported != canonical_dois[item["id"]]:
                problems.append("citation_export_doi_mismatch:" + item["id"])
    return {
        "schema": "keum.bibliography.online-audit.v1",
        "status": "complete_without_provider_errors" if not problems else "blocked_or_incomplete",
        "problems": sorted(set(problems)),
        "canonical_records": len(records),
        "metadata_reviewed_records": sum(r.get("verification") == "editor-reviewed-metadata" for r in records),
        "canonical_unique_dois": identity["unique_doi_count"],
        "csl_unique_dois": len({d for item in csl for d in doi_values({"doi": item.get("DOI")})}),
        "provisional_work_groups": identity["identity"]["provisional_work_count"],
        "verified_independent_work_count": None,
        "discovery": counts,
        "discovery_requests": {"expected_calls_per_provider": expected_calls, **telemetry},
        "provider_errors": {"discovery": discovery_errors, "reconciliation": reconciliation_errors},
        "reconciliation_decisions": dict(sorted(decisions.items())),
        "policy": "Identifier counts are not independently verified works. Search candidates, metadata matches and source-text matches do not approve scientific claims or whole-work reading.",
    }


def audit_metadata_conflicts(report, *, references_sha256, discovery_sha256,
                             resolution_registry_sha256, expected_resolution_ids,
                             record_count, additional_registry_bindings=(),
                             resolution_document=None):
    """Recount the diagnostic queue and bind it to this run's actual inputs.

    Unresolved editorial findings are expected and do not mean provider failure.
    A missing/stale resolution, input error, or mismatched report is a failure.
    """
    problems = []
    if not isinstance(report, dict) or report.get("schema") != "keum.bibliography.metadata-conflicts.v1":
        return {"status": "blocked_or_incomplete"}, ["metadata_conflict_schema_mismatch"]
    if report.get("references_input") != {"sha256": references_sha256, "record_count": record_count}:
        problems.append("metadata_conflict_reference_binding_mismatch")
    discovery_input = report.get("discovery_input")
    if not isinstance(discovery_input, dict) or discovery_input.get("sha256") != discovery_sha256:
        problems.append("metadata_conflict_discovery_binding_mismatch")
    registry_input = report.get("resolution_registry")
    if (not isinstance(registry_input, dict) or registry_input.get("mode") != "checked"
            or registry_input.get("sha256") != resolution_registry_sha256):
        problems.append("metadata_conflict_resolution_registry_binding_mismatch")
    # Additional ledgers are explicit inputs, not inferred from untrusted report rows.
    actual_additional = report.get("additional_resolution_registries", [])
    if actual_additional != list(additional_registry_bindings):
        problems.append("metadata_conflict_additional_registry_binding_mismatch")
    findings = report.get("findings")
    resolutions = report.get("resolution_audit")
    errors = report.get("input_errors")
    if not isinstance(findings, list) or not isinstance(resolutions, list) or not isinstance(errors, list):
        return {"status": "blocked_or_incomplete"}, problems + ["metadata_conflict_report_incomplete"]
    if any(not isinstance(row, dict) for row in findings + resolutions):
        return {"status": "blocked_or_incomplete"}, problems + ["metadata_conflict_report_malformed"]
    if any(not isinstance(row.get("conflict_id"), str) or not row["conflict_id"].strip()
           or not isinstance(row.get("status"), str) for row in findings + resolutions):
        return {"status": "blocked_or_incomplete"}, problems + ["metadata_conflict_report_malformed"]
    if (not isinstance(expected_resolution_ids, (list, tuple))
            or any(not isinstance(cid, str) or not cid.strip() for cid in expected_resolution_ids)
            or len(set(expected_resolution_ids)) != len(expected_resolution_ids)):
        return {"status": "blocked_or_incomplete"}, problems + ["metadata_conflict_resolution_registry_invalid"]
    if {row["conflict_id"] for row in resolutions} != set(expected_resolution_ids):
        problems.append("metadata_conflict_resolution_audit_coverage_mismatch")
    # Revocation must come from the exact externally supplied decision ledgers.
    # A report cannot rename a failed decision to "withdrawn" on its own.
    withdrawals = []
    if resolution_document is not None:
        try:
            if __package__:
                from .metadata_conflicts import validated_withdrawals
            else:
                from metadata_conflicts import validated_withdrawals
            if (not isinstance(resolution_document, dict)
                    or resolution_document.get("schema") != "keum.bibliography.metadata-conflict-resolutions.v1"
                    or not isinstance(resolution_document.get("decisions"), list)
                    or [r.get("conflict_id") for r in resolution_document["decisions"]] != list(expected_resolution_ids)):
                raise ValueError("Resolution document differs from the declared decision coverage")
            withdrawals = validated_withdrawals(resolution_document)
        except (ValueError, KeyError, TypeError, AttributeError):
            return {"status": "blocked_or_incomplete"}, problems + ["metadata_conflict_withdrawal_registry_invalid"]
    if report.get("resolution_withdrawals", []) != withdrawals:
        problems.append("metadata_conflict_withdrawal_registry_binding_mismatch")
    withdrawals_by_id = {row["conflict_id"]: row for row in withdrawals}
    statuses = Counter(row.get("status") for row in findings)
    allowed = {"documented_variant", "resolved", "unresolved", "resolution_stale"}
    if set(statuses) - allowed:
        problems.append("metadata_conflict_unknown_finding_status")
    if len({row.get("conflict_id") for row in findings}) != len(findings) or any(not row.get("conflict_id") for row in findings):
        problems.append("metadata_conflict_duplicate_or_missing_id")
    if len({row["conflict_id"] for row in resolutions}) != len(resolutions):
        problems.append("metadata_conflict_duplicate_resolution_id")
    if any(row["status"] not in {"resolved", "stale", "withdrawn", "not_observed_in_this_input"} for row in resolutions):
        problems.append("metadata_conflict_unknown_resolution_status")
    findings_by_id = {row["conflict_id"]: row for row in findings}
    resolutions_by_id = {row["conflict_id"]: row for row in resolutions}
    for row in resolutions:
        finding = findings_by_id.get(row["conflict_id"])
        expected = {"resolved": "resolved", "stale": "resolution_stale", "withdrawn": "unresolved"}.get(row["status"])
        if expected and (not finding or finding["status"] != expected):
            problems.append("metadata_conflict_resolution_finding_mismatch")
        if row["status"] == "not_observed_in_this_input" and finding is not None:
            problems.append("metadata_conflict_resolution_finding_mismatch")
        withdrawal = withdrawals_by_id.get(row["conflict_id"])
        if withdrawal is not None:
            expected_status = "withdrawn" if finding is not None else "not_observed_in_this_input"
            if row["status"] != expected_status or row.get("withdrawal") != withdrawal:
                problems.append("metadata_conflict_withdrawal_audit_mismatch")
            if finding is not None:
                detail = finding.get("resolution")
                if (finding["status"] != "unresolved" or not isinstance(detail, dict)
                        or detail.get("status") != "withdrawn" or detail.get("withdrawal") != withdrawal
                        or detail.get("resolution_id") != withdrawal["resolution_id"]
                        or finding.get("subject") != withdrawal["subject"]
                        or finding.get("field") != withdrawal["field"]
                        or finding.get("selected_value") is not None):
                    problems.append("metadata_conflict_withdrawal_finding_mismatch")
        elif row["status"] == "withdrawn" or "withdrawal" in row:
            problems.append("metadata_conflict_unregistered_withdrawal")
    for finding in findings:
        detail = finding.get("resolution")
        if (isinstance(detail, dict) and (detail.get("status") == "withdrawn" or "withdrawal" in detail)
                and finding["conflict_id"] not in withdrawals_by_id):
            problems.append("metadata_conflict_unregistered_withdrawal")
        if finding["status"] not in {"resolved", "resolution_stale"}:
            continue
        audit_row = resolutions_by_id.get(finding["conflict_id"], {})
        expected_audit = "resolved" if finding["status"] == "resolved" else "stale"
        expected_detail = "verified" if finding["status"] == "resolved" else "stale"
        if (audit_row.get("status") != expected_audit or not isinstance(detail, dict)
                or detail.get("status") != expected_detail):
            problems.append("metadata_conflict_missing_or_inconsistent_resolution")
    unresolved = [row for row in findings if row.get("status") in {"unresolved", "resolution_stale"}]
    recounted = {
        "findings": len(findings),
        "statuses": dict(statuses),
        "unresolved_findings": len(unresolved),
        "unresolved_contradictions": sum(row.get("classification") in {"conflict", "invalid_value"} for row in unresolved),
        "stale_resolutions": sum(row.get("status") == "stale" for row in resolutions),
        "withdrawn_resolutions": sum(row.get("status") == "withdrawn" for row in resolutions),
        "input_errors": len(errors),
    }
    summary = report.get("summary")
    if not isinstance(summary, dict):
        return {"status": "blocked_or_incomplete"}, problems + ["metadata_conflict_report_incomplete"]
    if any(summary.get(key, 0 if key == "withdrawn_resolutions" else None) != value
           for key, value in recounted.items()):
        problems.append("metadata_conflict_summary_count_mismatch")
    if errors:
        problems.append("metadata_conflict_input_errors")
    if recounted["stale_resolutions"] or statuses.get("resolution_stale", 0):
        problems.append("metadata_conflict_stale_resolutions")
    if summary.get("canonical_records_changed") != 0 or summary.get("claims_promoted") != 0:
        problems.append("metadata_conflict_unexpected_canonical_mutation")
    return {"status": "checked_editorial_queue" if not problems else "blocked_or_incomplete", **recounted,
            "unresolved_findings_are_provider_errors": False}, problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=ROOT / "build/bibliography")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--fail-on-error", action="store_true")
    parser.add_argument("--require-http-receipts", action="store_true",
                        help="Require fresh, successful HTTP receipts for every discovery query")
    parser.add_argument("--additional-resolutions", type=Path, action="append", default=[],
                        help="Exact additional ledger(s) used by metadata_conflicts, in the same order")
    args = parser.parse_args(argv)
    paths = {
        "references": ROOT / "data/references.json",
        "discovery": args.directory / "discovery.json",
        "reconciliation": args.directory / "reconciliation-online.json",
        "csl": args.directory / "keum.csl.json",
        "identity_decisions": ROOT / "data/bibliography_identity_decisions.json",
        "metadata_conflict_resolutions": ROOT / "data/metadata_conflict_resolutions_2026-12-03.json",
        "metadata_conflicts": args.directory / "metadata-conflicts.json",
    }
    for index, path in enumerate(args.additional_resolutions):
        paths[f"additional_resolution_registry_{index}"] = path
    missing = [key for key, path in paths.items() if not path.is_file()]
    if missing:
        result = {"schema": "keum.bibliography.online-audit.v1", "status": "blocked_or_incomplete",
                  "problems": ["missing_artifact:" + name for name in missing]}
    else:
        raw = {key: path.read_bytes() for key, path in paths.items()}
        values = {key: json.loads(value) for key, value in raw.items()}
        conflict_report = values.pop("metadata_conflicts")
        resolution_registry = values.pop("metadata_conflict_resolutions")
        additional_bindings = []
        registries = [resolution_registry]
        for index, path in enumerate(args.additional_resolutions):
            key = f"additional_resolution_registry_{index}"
            registries.append(values.pop(key))
            try:
                label = path.resolve().relative_to(ROOT.resolve()).as_posix()
            except ValueError:
                label = str(path.resolve())
            additional_bindings.append({"path": label, "sha256": hashlib.sha256(raw[key]).hexdigest()})
        expected_resolution_ids = None
        resolution_document = None
        if all(isinstance(registry, dict)
                and registry.get("schema") == "keum.bibliography.metadata-conflict-resolutions.v1"
                and isinstance(registry.get("decisions"), list)
                and isinstance(registry.get("withdrawals", []), list) for registry in registries):
            expected_resolution_ids = [row.get("conflict_id") if isinstance(row, dict) else None
                                       for registry in registries for row in registry["decisions"]]
            resolution_document = {"schema": "keum.bibliography.metadata-conflict-resolutions.v1",
                                   "decisions": [row for registry in registries for row in registry["decisions"]],
                                   "withdrawals": [row for registry in registries for row in registry.get("withdrawals", [])]}
        values["identity_decisions"] = values["identity_decisions"]["decisions"]
        result = audit(**values)
        if args.require_http_receipts and "http_requests" not in values["discovery"]:
            result["problems"].append("discovery_http_receipts_unavailable")
        result["input_sha256"] = {key: hashlib.sha256(value).hexdigest() for key, value in raw.items()}
        conflict_counts, conflict_problems = audit_metadata_conflicts(
            conflict_report, references_sha256=result["input_sha256"]["references"],
            discovery_sha256=result["input_sha256"]["discovery"],
            resolution_registry_sha256=result["input_sha256"]["metadata_conflict_resolutions"],
            expected_resolution_ids=expected_resolution_ids,
            record_count=result["canonical_records"], additional_registry_bindings=additional_bindings,
            resolution_document=resolution_document)
        result["metadata_conflicts"] = conflict_counts
        result["problems"] = sorted(set(result["problems"] + conflict_problems))
        if result["problems"]:
            result["status"] = "blocked_or_incomplete"
    output = args.output or args.directory / "online-audit.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return 1 if args.fail_on_error and result["problems"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
