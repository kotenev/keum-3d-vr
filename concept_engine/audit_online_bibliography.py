"""Recount online artifacts and reject incomplete or inconsistent successful runs.

Candidate records, identifiers and provisional work groups are distinct units.
Provider availability and metadata identity never establish full-text evidence.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

if __package__:
    from .bibliography_dedup import audit as identity_audit, doi_values
    from .discovery_identity import audit_candidates
    from .discover_bibliography import TOPICS
else:
    from bibliography_dedup import audit as identity_audit, doi_values
    from discovery_identity import audit_candidates
    from discover_bibliography import TOPICS

ROOT = Path(__file__).resolve().parents[1]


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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=ROOT / "build/bibliography")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--fail-on-error", action="store_true")
    args = parser.parse_args(argv)
    paths = {
        "references": ROOT / "data/references.json",
        "discovery": args.directory / "discovery.json",
        "reconciliation": args.directory / "reconciliation-online.json",
        "csl": args.directory / "keum.csl.json",
        "identity_decisions": ROOT / "data/bibliography_identity_decisions.json",
    }
    missing = [key for key, path in paths.items() if not path.is_file()]
    if missing:
        result = {"schema": "keum.bibliography.online-audit.v1", "status": "blocked_or_incomplete",
                  "problems": ["missing_artifact:" + name for name in missing]}
    else:
        raw = {key: path.read_bytes() for key, path in paths.items()}
        values = {key: json.loads(value) for key, value in raw.items()}
        values["identity_decisions"] = values["identity_decisions"]["decisions"]
        result = audit(**values)
        result["input_sha256"] = {key: hashlib.sha256(value).hexdigest() for key, value in raw.items()}
    output = args.output or args.directory / "online-audit.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return 1 if args.fail_on_error and result["problems"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
