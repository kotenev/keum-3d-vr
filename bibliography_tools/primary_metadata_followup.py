"""Acquire exact DOI publisher metadata and replay a separately reviewed batch.

Acquisition produces candidates, never editorial decisions. A replay uses the
existing metadata-remediation verifier and immutable evidence bindings. Neither
operation merges works or people, changes scientific claims, or adds human reviews.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import re
import urllib.error
import urllib.parse
import urllib.request

from bibliography_tools.metadata_remediation import ROOT, apply_remediation, bound_bytes, read_json
from concept_engine.metadata_conflicts import (
    EVIDENCE_SCHEMA, SCHEMA, _MetadataHTML, digest, doi, normalize,
    reviewed_extraction, verify_review_evidence,
)

DIRECTORY = "data/bibliography_followup_2026-12-11"
DEFAULT_LEDGER = DIRECTORY + "/remediation-ledger.json"
DEFAULT_INPUT = "data/bibliography_remediation_2026-12-10/metadata/after.json.gz"
MAX_SOURCE_BYTES = 8 * 1024 * 1024
ACQUISITION_SCHEMA = "keum.bibliography.primary-acquisition.v1"


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def public_source_url(url):
    """Retain the source location without publishing transient session codes.

    Query arguments identifying an article (for example ``articleId``) survive;
    only common authentication/session/tracking arguments are removed. A receipt
    retains a hash of the complete response URL when any argument is redacted.
    """
    parsed = urllib.parse.urlsplit(url)
    hidden = {"code", "token", "access_token", "id_token", "session", "sessionid",
              "session_id", "jsessionid", "state", "samlresponse", "samlrequest"}
    pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    kept = [(key, value) for key, value in pairs
            if key.lower() not in hidden and not key.lower().startswith("utm_")]
    query = urllib.parse.urlencode(kept) if pairs != kept else parsed.query
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, ""))


def _response_location(url):
    public = public_source_url(url)
    result = {"source_url": public}
    if public != url:
        result.update(response_url_sha256=sha256(url.encode()),
                      response_url_redaction="Transient query parameters or fragment omitted; source location retained")
    return result


def _new_output(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json_bytes(value)
    if path.suffix == ".gz":
        raw = gzip.compress(raw, mtime=0)
    # Do not silently overwrite an earlier network attempt or reviewed result.
    with path.open("xb") as stream:
        stream.write(raw)


def plan_targets(report):
    """List unresolved DOI fields without modifying the report or inventing IDs."""
    if report.get("schema") != SCHEMA:
        raise ValueError("metadata_report_schema_invalid")
    grouped = {}
    for finding in report["findings"]:
        subject = finding.get("subject", "")
        if (finding.get("status") != "unresolved" or finding.get("field") not in {"author", "title", "type"}
                or not subject.startswith("doi:") or not doi(subject[4:])):
            continue
        item = grouped.setdefault(subject, {"doi": subject[4:], "url": "https://doi.org/" + subject[4:],
                                            "findings": [], "titles": []})
        item["findings"].append({"conflict_id": finding["conflict_id"], "field": finding["field"]})
    for observation in report.get("observations", []):
        item = grouped.get(observation.get("subject"))
        if item is None:
            continue
        for value in observation.get("fields", {}).get("title", []):
            if value.get("state") == "known" and value["value"] not in item["titles"]:
                item["titles"].append(value["value"])
    return [grouped[key] for key in sorted(grouped)]


def extract_candidate(raw, target, source_url, raw_path, retrieved_at):
    """Require exact DOI, matching title, and one unambiguous typed export.

    General site authors, names from references, title resemblance, and DOI
    strings found only in article text cannot establish the target identity.
    The returned record is still an unreviewed bibliographic candidate. The
    reviewer must confirm whether the publisher export actually describes an
    author, editor, introduction contributor, or author of a reviewed book.
    """
    parsed = urllib.parse.urlsplit(source_url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("publisher_https_url_required")
    if not raw or len(raw) >= MAX_SOURCE_BYTES:
        raise ValueError("publisher_source_size_invalid")
    try:
        html = raw.decode("utf-8-sig")
    except UnicodeError as exc:
        raise ValueError("publisher_html_utf8_required") from exc
    parser = _MetadataHTML()
    parser.feed(html)
    metadata = parser.meta
    doi_tags = [name for name in ("citation_doi", "dc.identifier", "prism.doi")
                if any(doi(value) == target["doi"] for value in metadata.get(name, []))]
    if not doi_tags:
        raise ValueError("exact_doi_metadata_missing")
    declared_dois = {doi(value) for name in ("citation_doi", "prism.doi") for value in metadata.get(name, [])}
    declared_dois.discard(None)
    if declared_dois - {target["doi"]}:
        raise ValueError("ambiguous_doi_metadata")
    title_tags = [name for name in ("citation_title", "dc.title", "bepress_citation_title")
                  if metadata.get(name)]
    if not title_tags:
        raise ValueError("typed_title_metadata_missing")
    title_tag = title_tags[0]
    titles = {normalize(value) for value in metadata[title_tag]}
    if len(titles) != 1 or not titles <= {normalize(value) for value in target.get("titles", [])}:
        raise ValueError("publisher_title_identity_not_confirmed")
    title = metadata[title_tag][0]
    author_tags = [name for name in ("citation_author", "bepress_citation_author", "dc.creator", "dc.contributor.author")
                   if metadata.get(name)]
    claims = [{"field": "title", "value": title, "qualifier": "main_title",
               "locator": {"type": "html_meta", "name": title_tag, "expected": metadata[title_tag]}}]
    if author_tags:
        author_tag = author_tags[0]
        names = metadata[author_tag]
        if (any(not normalize(name) or re.search(r"\bet\s+al\b|…|\.\.\.", name, re.I) for name in names)
                or len({normalize(name) for name in names}) != len(names)):
            raise ValueError("incomplete_or_duplicate_byline")
        # Conflicting author exports require actual editorial inspection.
        if any([normalize(n) for n in metadata[tag]] != [normalize(n) for n in names] for tag in author_tags[1:]):
            raise ValueError("conflicting_typed_bylines")
        claims.append({"field": "author", "value": names, "qualifier": "author",
                       "locator": {"type": "html_meta", "name": author_tag, "expected": names}})
    if not author_tags and any(f["field"] == "author" for f in target["findings"]):
        raise ValueError("typed_author_byline_missing")
    entry = {
        "evidence_id": "primary-followup-" + sha256(target["doi"].encode())[:24],
        "doi": target["doi"], "title": title, "source_url": source_url,
        "source_representation": "raw_html", "raw_source_path": str(raw_path),
        "raw_source_sha256": sha256(raw), "retrieved_at": retrieved_at,
        "reviewer": "KEUM literal metadata acquisition; editorial review pending",
        "reviewer_kind": "automated_metadata_extraction", "reviewed_at": retrieved_at,
        "review_status": "candidate_not_approved",
        "identity_locators": [
            {"type": "html_meta", "name": doi_tags[0], "expected": metadata[doi_tags[0]],
             "identity_field": "doi", "identity_value": target["doi"]},
            {"type": "html_meta", "name": title_tag, "expected": metadata[title_tag],
             "identity_field": "title", "identity_value": title},
        ],
        "assertions": claims,
        "scope": "Literal publisher metadata candidate only; no work/person identity, scientific review, or human approval.",
    }
    entry["extraction_sha256"] = digest(reviewed_extraction(entry))
    verify_review_evidence(entry, mode="pinned_metadata_extraction")
    return entry


def acquire_one(target, cache, root=ROOT, timeout=15):
    stamp = datetime.now(timezone.utc).isoformat()
    receipt = {"doi": target["doi"], "requested_url": target["url"], "retrieved_at": stamp}
    path = Path(cache) / (sha256(target["doi"].encode())[:24] + ".html")
    try:
        request = urllib.request.Request(target["url"], headers={
            "User-Agent": "KEUM-Bibliography-Metadata/1.0", "Accept": "text/html,application/xhtml+xml"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(MAX_SOURCE_BYTES)
            receipt.update(http_status=response.status, **_response_location(response.url),
                           content_type=response.headers.get("Content-Type"), bytes=len(raw),
                           raw_source_sha256=sha256(raw))
        if len(raw) >= MAX_SOURCE_BYTES:
            raise ValueError("publisher_source_size_invalid")
        # Save the actual response; a candidate is never assembled from another URL.
        relative = path.resolve().relative_to(Path(root).resolve())
        with path.open("xb") as stream:
            stream.write(raw)
        receipt["raw_source_path"] = relative.as_posix()
        candidate = extract_candidate(raw, target, receipt["source_url"], relative.as_posix(), stamp)
        validation = verify_review_evidence(candidate, root, "raw_source")
        receipt.update(status="metadata_candidate", validation=validation)
        return receipt, candidate
    except urllib.error.HTTPError as exc:
        receipt.update(status="blocked", reason="http_error", http_status=exc.code,
                       **_response_location(exc.url))
    except (OSError, ValueError, UnicodeError) as exc:
        receipt.update(status="blocked", reason=str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
    return receipt, None


def acquire(report, output_dir, root=ROOT, timeout=15, workers=6):
    output = Path(output_dir)
    if not output.is_absolute():
        output = Path(root) / output
    output = output.resolve()
    if not output.is_relative_to(Path(root).resolve()):
        raise ValueError("acquisition_output_outside_repository")
    output.mkdir(parents=True, exist_ok=False)
    cache = output / "raw"
    cache.mkdir()
    targets = plan_targets(report)
    _new_output(output / "plan.json", {"schema": ACQUISITION_SCHEMA, "input_sha256": digest(report),
                                      "targets": targets, "timeout_seconds": timeout, "workers": workers})
    receipts, candidates = [], []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(acquire_one, t, cache, root, timeout): t for t in targets}
        for index, future in enumerate(as_completed(futures), 1):
            receipt, candidate = future.result()
            receipts.append(receipt)
            if candidate:
                candidates.append(candidate)
            # Each individual result survives a later interruption.
            _new_output(output / "receipts" / (sha256(receipt["doi"].encode())[:24] + ".json"), receipt)
            if index % 20 == 0:
                print(json.dumps({"completed": index, "total": len(targets), "candidates": len(candidates)}), flush=True)
    receipts.sort(key=lambda row: row["doi"])
    candidates.sort(key=lambda row: row["doi"])
    result = {"schema": ACQUISITION_SCHEMA, "input_sha256": digest(report), "receipts": receipts,
              "counts": {"attempted": len(targets), "metadata_candidates": len(candidates),
                         "blocked": len(targets) - len(candidates), "editorial_decisions": 0,
                         "human_reviews_added": 0},
              "blocked_reasons": dict(sorted(Counter(row.get("reason") for row in receipts if row["status"] == "blocked").items()))}
    _new_output(output / "acquisition.json", result)
    _new_output(output / "candidates.json", {"schema": EVIDENCE_SCHEMA, "records": candidates})
    return result


def replay(root=ROOT, ledger_path=DEFAULT_LEDGER, input_path=DEFAULT_INPUT):
    """Reproduce the reviewed overlay while preserving the previous stage."""
    root = Path(root)
    before = read_json(root / input_path)
    result, audit = apply_remediation(before, root, ledger_path)
    ledger = read_json(root / ledger_path)
    registry = json.loads(bound_bytes(ledger["active_registry"], root))
    findings = {f["conflict_id"]: f for f in result["findings"]}
    evidence_cache = {}
    for decision in registry["decisions"]:
        finding = findings.get(decision["conflict_id"])
        if not finding or finding.get("status") != "resolved":
            continue
        path = decision["verification"]["evidence"]
        if path not in evidence_cache:
            binding = next(b for b in decision["required_bindings"] if b["path"] == path)
            evidence_cache[path] = json.loads(bound_bytes(binding, root))["records"]
        qualifier = verify_selected_qualifier(decision, evidence_cache[path])
        finding["selected_qualifier"] = qualifier
        finding["resolution"]["validation"]["selected_qualifier"] = qualifier
    if ledger.get("container_registry"):
        from bibliography_tools.primary_container_followup import apply_container_followup
        result, audit = apply_container_followup(result, audit, ledger["container_registry"], root)
    # A new overlay must not change previously recorded observations.
    if digest(before["observations"]) != digest(result["observations"]):
        raise ValueError("historical_observations_changed")
    if {r["conflict_id"] for r in before["findings"]} != {r["conflict_id"] for r in result["findings"]}:
        raise ValueError("historical_finding_ids_changed")
    return result, audit


def verify_selected_qualifier(decision, records):
    """Preserve editor/author roles in the new overlay's selected display."""
    if (decision.get("merge_permitted") is not False
            or any(decision.get(key) != 0 for key in (
                "canonical_records_changed", "scientific_claims_approved", "human_reviews_added"))):
        raise ValueError("followup_nonbibliographic_action_not_permitted")
    qualifier = decision.get("selected_qualifier")
    evidence_ids = set(decision["verification"]["evidence_ids"])
    claims = [claim for entry in records if entry["evidence_id"] in evidence_ids
              for claim in entry["assertions"] if claim["field"] == decision["field"]]
    if not qualifier or not any(claim.get("qualifier") == qualifier
                                and claim.get("value") == decision.get("selected_value") for claim in claims):
        raise ValueError("selected_contributor_role_or_qualifier_not_supported")
    return qualifier


def verify_bundle(after, audit, root=ROOT):
    """Check every published artifact and the consistency of the latest status."""
    root = Path(root)
    directory = root / DIRECTORY
    manifest = read_json(directory / "manifest.json")
    bindings = manifest.get("files", [])
    if manifest.get("schema") != "keum.bibliography.followup-manifest.v1" or not isinstance(bindings, list):
        raise ValueError("followup_manifest_schema_invalid")
    paths = [b.get("path") for b in bindings]
    required = {DIRECTORY + "/" + name for name in (
        "remediation-ledger.json", "active-resolutions.json", "container-resolutions.json",
        "publisher-evidence.json", "container-evidence.json", "initial-primary-validation.json",
        "after.json.gz", "audit.json", "latest-status.json", "remaining-review-queue.json.gz",
        "acquisition-receipts.json.gz", "parent-acquisition-receipts.json", "conflict-reviews.json",
        "rejected-candidates.json",
    )}
    if len(set(paths)) != len(paths) or not required <= set(paths):
        raise ValueError("followup_manifest_incomplete_or_duplicate")
    for binding in bindings:
        if not binding["path"].startswith(DIRECTORY + "/"):
            raise ValueError("followup_manifest_path_outside_batch")
        bound_bytes(binding, root)
    status = read_json(directory / "latest-status.json")
    pending = [f for f in after["findings"] if f["status"] in {"unresolved", "resolution_stale"}]
    if (status.get("schema") != "keum.bibliography.followup-latest-status.v1"
            or status.get("counts") != audit["counts"]
            or status.get("remaining_by_field") != dict(sorted(Counter(f["field"] for f in pending).items()))
            or status.get("remaining_by_classification") != dict(sorted(Counter(f["classification"] for f in pending).items()))):
        raise ValueError("followup_latest_status_disagrees_with_replay")
    for key in ("canonical_records_changed", "doi_merges", "human_reviews_added", "scientific_claims_approved"):
        if status.get("invariants", {}).get(key) != 0:
            raise ValueError("followup_scope_invariant_violated")
    queue = read_json(directory / "remaining-review-queue.json.gz")
    baseline = json.loads(bound_bytes(status["baseline_report"], root))
    expected_ids = {f["conflict_id"] for f in baseline["findings"] if f["status"] == "unresolved"}
    rows = queue.get("records", [])
    actual_ids = {r["conflict_id"] for r in rows}
    findings = {f["conflict_id"]: f for f in after["findings"]}
    if (actual_ids != expected_ids or len(rows) != len(actual_ids)
            or any(r["current_status"] != findings[r["conflict_id"]]["status"] for r in rows)
            or queue["counts"]["pending"] != len(pending)):
        raise ValueError("followup_queue_disagrees_with_replay")
    acquisition = read_json(directory / "acquisition-receipts.json.gz")
    receipts = acquisition.get("receipts", [])
    counts = acquisition.get("counts", {})
    if (len(receipts) != counts.get("attempted") or len({r["doi"] for r in receipts}) != len(receipts)
            or sum(r["status"] == "metadata_candidate" for r in receipts) != counts.get("metadata_candidates")
            or sum(r["status"] == "blocked" for r in receipts) != counts.get("blocked")
            or counts.get("editorial_decisions") != 0 or counts.get("human_reviews_added") != 0):
        raise ValueError("followup_acquisition_counts_invalid")
    return {"published_bindings_verified": len(bindings), "latest_status_matches_replay": True,
            "complete_baseline_queue_preserved": True, "acquisition_receipts_consistent": True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("acquire", "verify"))
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--input", default=DEFAULT_INPUT)
    parser.add_argument("--ledger", default=DEFAULT_LEDGER)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--timeout", type=float, default=15)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args(argv)
    if args.timeout <= 0 or args.timeout > 60 or not 1 <= args.workers <= 12:
        parser.error("timeout must be in (0, 60] and workers in [1, 12]")
    try:
        if args.command == "acquire":
            if args.output_dir is None:
                parser.error("acquire requires a new --output-dir")
            summary = acquire(read_json(args.root / args.input), args.output_dir, args.root, args.timeout, args.workers)
            print(json.dumps(summary["counts"]))
            return 0
        after, audit = replay(args.root, args.ledger, args.input)
        expected = read_json(args.root / DIRECTORY / "after.json.gz")
        expected_audit = read_json(args.root / DIRECTORY / "audit.json")
        exact = digest(after) == digest(expected) and digest(audit) == digest(expected_audit)
        bundle_validation = verify_bundle(after, audit, args.root)
        status = {"schema": "keum.bibliography.followup-verification.v1", "exact_replay": exact,
                  "counts": audit["counts"], "observations_preserved": True,
                  "human_reviews_added": 0, "doi_merges": 0,
                  "raw_sources_revalidated_during_replay": False, **bundle_validation}
        if args.output_dir:
            args.output_dir.mkdir(parents=True, exist_ok=False)
            _new_output(args.output_dir / "verification.json", status)
        print(json.dumps(status))
        return 0 if exact and not audit["counts"]["stale"] else 2
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
