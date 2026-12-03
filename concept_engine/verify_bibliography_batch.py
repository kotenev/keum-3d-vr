"""Verify explicitly selected bibliography metadata against Crossref, then stage.

This never discovers/approves relevance itself and never changes the canonical
registry. A title/author/DOI match is not a full-text or scientific-claim review.
Snapshots make the exact editorial batch replayable without a live provider.
"""
from __future__ import annotations

import argparse
import copy
import gzip
import hashlib
import html
import json
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

if __package__:
    from .review_identity import SELECTION_SCHEMA, bound_candidates, validate_provenance
else:
    from review_identity import SELECTION_SCHEMA, bound_candidates, validate_provenance

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_TYPES = {"journal-article", "book", "monograph", "edited-book", "book-chapter", "reference-book"}
EXCLUDED_TITLE = re.compile(r"\b(book reviews?|review essay|corrigendum|erratum|retraction|retracted|editorial|front matter|back matter|table of contents)\b", re.I)


def message_digest(message):
    return hashlib.sha256(json.dumps(message, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def read_bytes(path):
    raw = Path(path).read_bytes()
    return gzip.decompress(raw) if Path(path).suffix == ".gz" else raw


def save_json(path, value):
    raw = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()
    Path(path).write_bytes(gzip.compress(raw, mtime=0) if Path(path).suffix == ".gz" else raw)


def contributors_match(candidate_author, contributors):
    parts = [normalize(p) for p in str(candidate_author or "").split(";") if p.strip()]
    if not contributors or len(parts) != len(contributors):
        return False
    for candidate_name, person in zip(parts, contributors):
        if person.get("name") and not person.get("family"):
            if candidate_name != normalize(person["name"]):
                return False
            continue
        family = normalize(person.get("family")).split()
        words = candidate_name.split()
        if not family or not set(family).issubset(words):
            return False
        candidate_given = [w for w in words if w not in family]
        source_given = normalize(person.get("given")).split()
        if not source_given and not candidate_given:
            continue  # Both source and explicitly reviewed record are surname-only.
        if not source_given or not candidate_given or len(candidate_given) != len(source_given):
            return False
        for expected, actual in zip(candidate_given, source_given):
            if expected != actual and not (expected[0] == actual[0] and (len(expected) == 1 or len(actual) == 1)):
                return False
    return True


def apply_corrections(candidates, selections, document, snapshots, artifact_sha):
    """Apply explicit, sourced author/year corrections without changing identity.

    Discovery is preserved byte-for-byte; the review ledger records the original
    and corrected values. DOI/title changes require a separate identity review.
    """
    if document.get("source_artifact_sha256") != artifact_sha:
        raise ValueError("Corrections refer to another discovery snapshot")
    candidates, selections = copy.deepcopy(candidates), copy.deepcopy(selections)
    lookup = {c["id"]: c for c in candidates}
    chosen = {s["candidate_id"]: s for s in selections}
    seen = set()
    for decision in document.get("corrections", []):
        cid = decision.get("candidate_id")
        if cid not in chosen or cid in seen:
            raise ValueError("Unknown or duplicate correction")
        seen.add(cid)
        for field in ("reason", "reviewer", "reviewed_at", "metadata_source"):
            if not isinstance(decision.get(field), str) or not decision[field].strip():
                raise ValueError("Correction lacks provenance: " + str(cid))
        original, corrected = decision.get("original", {}), decision.get("corrected", {})
        if not corrected or set(corrected) - {"author", "year"} or set(original) != set(corrected):
            raise ValueError("Only explicit author/year corrections are supported")
        candidate = lookup[cid]
        if any(str(candidate.get(k)) != str(v) for k, v in original.items()):
            raise ValueError("Correction does not match the original candidate")
        snapshot = snapshots.get(doi_key(candidate.get("doi")), {})
        if decision["metadata_source"] != snapshot.get("metadata_source"):
            raise ValueError("Correction source is not the verified DOI metadata")
        candidate.update(corrected)
        verdict = metadata_check(candidate, snapshot)
        if verdict["status"] != "metadata_verified":
            raise ValueError("Corrected record still fails verification: " + cid + " " + repr(verdict["reasons"]))
        chosen[cid]["metadata_correction"] = decision
    return candidates, selections


def normalize(value):
    value = re.sub(r"<[^>]+>", "", html.unescape(str(value or "")))
    value = unicodedata.normalize("NFKD", value.casefold())
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in value if not unicodedata.combining(c))))


def doi_key(value):
    value = urllib.parse.unquote(str(value or "").strip()).lower()
    value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", value)
    if not re.fullmatch(r"10\.\d{4,9}/[^\s?#]+", value):
        raise ValueError("Invalid DOI")
    return value


def fetch_snapshot(doi, timeout=20):
    doi = doi_key(doi)
    url = "https://api.crossref.org/works/" + urllib.parse.quote(doi, safe="/")
    req = urllib.request.Request(url, headers={
        "User-Agent": "KEUM-Bibliography-Audit/2.0 (github.com/kotenev/keum-3d-vr)",
        "Accept": "application/json",
    })
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                raw = response.read(8 * 1024 * 1024 + 1)
            if len(raw) > 8 * 1024 * 1024:
                raise ValueError("Metadata response too large")
            envelope = json.loads(raw)
            if envelope.get("status") != "ok" or not isinstance(envelope.get("message"), dict):
                raise ValueError("Invalid Crossref response")
            fields = ("DOI", "title", "subtitle", "type", "author", "editor", "issued", "published", "published-print", "published-online", "publisher", "container-title", "volume", "issue", "page", "article-number", "ISBN", "URL", "resource", "relation", "update-to")
            msg = {k: v for k, v in envelope["message"].items() if k in fields}
            for role in ("author", "editor"):
                if role in msg:
                    msg[role] = [{k: v for k, v in a.items() if k in ("given", "family", "name", "ORCID")} for a in msg[role]]
            return {"doi": doi, "metadata_source": url,
                    "retrieved_at": datetime.now(timezone.utc).isoformat(),
                    "response_sha256": hashlib.sha256(raw).hexdigest(),
                    "message_sha256": message_digest(msg), "message": msg}
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            terminal = isinstance(exc, urllib.error.HTTPError) and exc.code in (400, 401, 403, 404)
            if terminal or attempt == 2:
                return {"doi": doi, "metadata_source": url, "error": str(exc)}
            delay = 1.5 * (attempt + 1)
            if isinstance(exc, urllib.error.HTTPError) and exc.code == 429:
                try:
                    delay = min(30, max(delay, float(exc.headers.get("Retry-After", delay))))
                except ValueError:
                    pass
            time.sleep(delay)


def metadata_check(candidate, snapshot):
    """Fail closed on mismatches; return an explicit bibliographic verdict."""
    if snapshot.get("error"):
        return {"status": "provider_error", "reasons": [snapshot["error"]]}
    msg = snapshot.get("message", {})
    reasons = []
    if snapshot.get("message_sha256") != message_digest(msg):
        reasons.append("snapshot_message_integrity_failure")
    expected_source = "https://api.crossref.org/works/" + urllib.parse.quote(str(snapshot.get("doi", "")), safe="/")
    if snapshot.get("metadata_source") != expected_source or not re.fullmatch(r"[0-9a-f]{64}", snapshot.get("response_sha256", "")):
        reasons.append("invalid_metadata_provenance")
    try:
        stamp = datetime.fromisoformat(snapshot.get("retrieved_at", "").replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            raise ValueError("Timezone required")
    except (ValueError, TypeError):
        reasons.append("invalid_retrieval_timestamp")
    try:
        if doi_key(candidate.get("doi")) != doi_key(msg.get("DOI")) or doi_key(snapshot.get("doi")) != doi_key(msg.get("DOI")):
            reasons.append("doi_mismatch")
    except ValueError:
        reasons.append("invalid_doi")
    title = " ".join(msg.get("title") or [])
    variants = [title, title + ": " + " ".join(msg.get("subtitle") or [])]
    similarity = max(SequenceMatcher(None, normalize(candidate.get("title")), normalize(t)).ratio() for t in variants)
    if not title or normalize(candidate.get("title")) not in {normalize(t) for t in variants}:
        reasons.append("title_mismatch")
    if EXCLUDED_TITLE.search(title):
        reasons.append("non_substantive_or_update_title")
    if msg.get("type") not in ALLOWED_TYPES:
        reasons.append("unsupported_publication_type")
    authors = msg.get("author") or msg.get("editor") or []
    if not contributors_match(candidate.get("author"), authors):
        reasons.append("author_or_contributor_mismatch")
    years = set()
    for key in ("issued", "published", "published-print", "published-online"):
        parts = msg.get(key, {}).get("date-parts") or []
        if parts and parts[0]:
            years.add(str(parts[0][0]))
    if str(candidate.get("year")) not in years:
        reasons.append("publication_year_mismatch")
    if msg.get("update-to"):
        reasons.append("update_notice_requires_review")
    return {"status": "metadata_verified" if not reasons else "held_for_review",
            "reasons": reasons, "title_similarity": round(similarity, 6),
            "publication_years": sorted(years), "full_text_reviewed": False}


def _stage_verified_rows(catalog, references, candidates, selections, snapshots):
    """Only an explicit editorial selection plus passing metadata can be staged."""
    catalog, references = copy.deepcopy(catalog), copy.deepcopy(references)
    if len({c["id"] for c in candidates}) != len(candidates):
        raise ValueError("Duplicate discovery candidate IDs")
    candidates = {c["id"]: c for c in candidates}
    concepts = {c["id"]: c for c in catalog}
    known_dois, known_titles = set(), set()
    for record in references["records"]:
        try:
            known_dois.add(doi_key(record.get("doi") or record.get("url")))
        except ValueError:
            pass
        known_titles.add(normalize(record.get("title")))
    seen_selections, decisions = set(), []
    for selection in selections:
        validate_provenance(selection)
        cid = selection["candidate_id"]
        if cid in seen_selections:
            raise ValueError("Duplicate selection: " + cid)
        seen_selections.add(cid)
        candidate = candidates[cid]
        if selection.get("candidate_doi") and doi_key(selection["candidate_doi"]) != doi_key(candidate.get("doi")):
            raise ValueError("Candidate DOI changed since editorial selection: " + cid)
        if selection.get("candidate_title") and normalize(selection["candidate_title"]) != normalize(candidate.get("title")):
            raise ValueError("Candidate title changed since editorial selection: " + cid)
        ids = selection.get("concept_ids", [])
        if not ids or any(type(i) is not int or i not in concepts for i in ids) or len(ids) != len(set(ids)):
            raise ValueError("Explicit unique valid concept IDs required: " + cid)
        for field in ("reviewer", "reviewed_at", "source_type", "domain", "relevance_note"):
            if not isinstance(selection.get(field), str) or not selection[field].strip():
                raise ValueError("Missing editorial field " + field + ": " + cid)
        doi = doi_key(candidate.get("doi"))
        snapshot = snapshots.get(doi, {"error": "No metadata snapshot"})
        result = {"candidate_id": cid, "doi": doi, **metadata_check(candidate, snapshot)}
        if result["status"] == "metadata_verified":
            msg = snapshot["message"]
            title = " ".join(msg["title"])
            if doi in known_dois or normalize(title) in known_titles:
                result.update(status="duplicate_or_same_title_review", reasons=["existing_doi_or_title_requires_work_identity_review"])
            else:
                rid = "REV-DOI-" + hashlib.sha256(doi.encode()).hexdigest()[:16]
                contributors = msg.get("author") or msg.get("editor") or []
                publication_suffix = "chapter" if msg["type"] == "book-chapter" else "article" if msg["type"] == "journal-article" else "book"
                selected_type = selection["source_type"]
                if selected_type.startswith("historical-primary"):
                    verified_source_type = "historical-primary"
                elif selected_type.startswith("historical-secondary"):
                    verified_source_type = "historical-secondary"
                else:
                    verified_source_type = ("scientific-" if selected_type.startswith("scientific") else "academic-") + publication_suffix
                record = {"id": rid, "doi": doi, "url": "https://doi.org/" + doi,
                          "title": title, "author": "; ".join(" ".join(filter(None, [a.get("given"), a.get("family")])) or a.get("name", "") for a in contributors),
                          "year": str(candidate["year"]), "source_type": verified_source_type,
                          "domain": selection["domain"], "verification": "editor-reviewed-metadata",
                          "scope": selection["relevance_note"],
                          "publication_type": msg["type"],
                          "review": {**selection, "status": "approved", "review_method": "AI-assisted relevance review of title and bibliographic context; exact DOI metadata checked against Crossref",
                                     "metadata_source": snapshot["metadata_source"], "metadata_retrieved_at": snapshot["retrieved_at"],
                                     "metadata_response_sha256": snapshot["response_sha256"],
                                     "metadata_message_sha256": snapshot["message_sha256"],
                                     "locator": "Publisher-deposited bibliographic metadata only; no page-level claim review",
                                     "full_text_reviewed": False}}
                for source, target in (("publisher", "publisher"), ("page", "pages"), ("volume", "volume"), ("issue", "issue"), ("article-number", "article_number")):
                    if msg.get(source):
                        record[target] = msg[source]
                if msg.get("container-title"):
                    record["container_title"] = "; ".join(msg["container-title"])
                if msg.get("ISBN"):
                    # Chapters share their container's ISBN; it is not their own
                    # manifestation identifier and must not merge sibling works.
                    record["container_isbn" if msg["type"] == "book-chapter" else "isbns"] = msg["ISBN"]
                if not msg.get("author") and msg.get("editor"):
                    record["contributor_role"] = "editor"
                    record["editor"] = record["author"]
                references["records"].append(record)
                for concept_id in ids:
                    concepts[concept_id]["bibliography"]["reference_ids"].append(rid)
                known_dois.add(doi)
                known_titles.add(normalize(title))
                result["reference_id"] = rid
        decisions.append(result)
    references["count"] = len(references["records"])
    return catalog, references, {"schema": "keum.bibliography.batch.v1", "decisions": decisions,
        "accepted_count": sum("reference_id" in d for d in decisions),
        "held_count": sum("reference_id" not in d for d in decisions),
        "full_text_reviews_added": 0, "scientific_claims_verified": 0}


def stage(catalog, references, discovery_bytes, selection_manifest, snapshots, corrections=None):
    """Verify a v2 manifest against raw discovery bytes for every API call.

    Original candidate identity is checked before any individually sourced
    author/year correction. Legacy ID-only decisions must be migrated first.
    """
    lookup, selections, digest = bound_candidates(
        discovery_bytes, selection_manifest, SELECTION_SCHEMA, "selections")
    candidates, selections = copy.deepcopy(list(lookup.values())), copy.deepcopy(selections)
    for selection in selections:
        selection["source_artifact_sha256"] = digest
        selection["source_artifact_id"] = selection_manifest["snapshot"].get("artifact_id")
    if corrections is not None:
        candidates, selections = apply_corrections(candidates, selections, corrections, snapshots, digest)
    catalog, references, report = _stage_verified_rows(catalog, references, candidates, selections, snapshots)
    report["source_artifact_sha256"] = digest
    report["review_manifest_schema"] = SELECTION_SCHEMA
    return catalog, references, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--discovery", type=Path, required=True)
    parser.add_argument("--selections", type=Path, nargs="+", required=True)
    parser.add_argument("--snapshots", type=Path, required=True)
    parser.add_argument("--corrections", type=Path, help="Explicit author/year editorial correction ledger")
    parser.add_argument("--baseline", type=Path, help="Optional preserved catalog/references input for an exact historical replay")
    parser.add_argument("--online", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=3, choices=range(1, 5))
    args = parser.parse_args()
    if args.output.resolve().is_relative_to((ROOT / "data").resolve()):
        parser.error("Staging output must not overwrite the canonical data directory")
    discovery_bytes = read_bytes(args.discovery)
    discovery = json.loads(discovery_bytes)
    discovery_hash = hashlib.sha256(discovery_bytes).hexdigest()
    candidates = discovery["candidates"]
    lookup = {c["id"]: c for c in candidates}
    if len(lookup) != len(candidates):
        raise ValueError("Duplicate discovery candidate IDs")
    selection_document = {"schema": SELECTION_SCHEMA, "snapshot": {"discovery_sha256": discovery_hash}, "selections": []}
    artifact_ids = set()
    for path in args.selections:
        value = json.loads(path.read_text(encoding="utf-8"))
        _, selections, _ = bound_candidates(discovery_bytes, value, SELECTION_SCHEMA, "selections")
        selection_document["selections"].extend(selections)
        artifact_id = value["snapshot"].get("artifact_id")
        if artifact_id:
            artifact_ids.add(artifact_id)
    if len(artifact_ids) > 1:
        raise ValueError("Selection manifests disagree on source artifact ID")
    selection_document["snapshot"]["artifact_id"] = next(iter(artifact_ids), None)
    selections = selection_document["selections"]
    snapshots = json.loads(read_bytes(args.snapshots)) if args.snapshots.exists() else {}
    dois = sorted({doi_key(lookup[s["candidate_id"]]["doi"]) for s in selections})
    if args.online:
        missing = [doi for doi in dois if doi not in snapshots or snapshots[doi].get("error")]
        args.snapshots.parent.mkdir(parents=True, exist_ok=True)
        with ThreadPoolExecutor(max_workers=args.workers) as executor:
            pending = {executor.submit(fetch_snapshot, doi): doi for doi in missing}
            for i, future in enumerate(as_completed(pending), 1):
                doi = pending[future]
                snapshots[doi] = future.result()
                if i % 10 == 0 or i == len(missing):
                    save_json(args.snapshots, snapshots)
                    print(json.dumps({"metadata_fetched": i, "requested": len(missing)}), flush=True)
    corrections = json.loads(read_bytes(args.corrections)) if args.corrections else None
    if args.baseline:
        baseline = json.loads(read_bytes(args.baseline))
        catalog, refs = baseline["catalog"], baseline["references"]
    else:
        catalog = json.loads((ROOT / "data/catalog.json").read_text(encoding="utf-8"))
        refs = json.loads((ROOT / "data/references.json").read_text(encoding="utf-8"))
    baseline_sha = message_digest({"catalog": catalog, "references": refs})
    catalog, refs, report = stage(catalog, refs, discovery_bytes, selection_document, snapshots, corrections)
    report["baseline_sha256"] = baseline_sha
    report["source_artifact_sha256"] = discovery_hash
    report["source_artifact_ids"] = sorted(artifact_ids)
    args.output.mkdir(parents=True, exist_ok=True)
    for name, value in (("catalog.json", catalog), ("references.json", refs), ("batch-report.json", report)):
        (args.output / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "decisions"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
