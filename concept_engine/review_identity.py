"""Bind editorial decisions to exact discovery bytes before using candidate IDs.

These checks establish which metadata row was reviewed. They do not establish
full-text access, publication quality, or scientific support for a claim.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import date
from urllib.parse import unquote, urlsplit

REVIEW_SCHEMA = "keum.bibliography.review-manifest.v2"
SELECTION_SCHEMA = "keum.bibliography.editorial-selection.v2"


def normalize(value):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", str(value or "")).casefold()))


def normalize_doi(value):
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError("DOI must be a string or explicit null")
    value = unquote(value.strip()).casefold()
    if value.startswith(("http://", "https://")):
        parsed = urlsplit(value)
        if parsed.hostname not in {"doi.org", "dx.doi.org"} or parsed.username or parsed.password:
            raise ValueError("DOI URL must use doi.org")
        if parsed.query or parsed.fragment:
            raise ValueError("DOI identity must not contain URL query/fragment")
        value = parsed.path.lstrip("/")
    value = re.sub(r"^doi:\s*", "", value)
    if not re.fullmatch(r"10\.\d{4,9}/[^\s?#]+", value):
        raise ValueError("Invalid DOI")
    return value


def candidate_doi(row):
    values = set()
    for key in ("doi", "DOI"):
        if row.get(key):
            values.add(normalize_doi(row[key]))
    url = row.get("url")
    if isinstance(url, str):
        parsed = urlsplit(url)
        if parsed.hostname in {"doi.org", "dx.doi.org"}:
            values.add(normalize_doi(url))
    if len(values) > 1:
        raise ValueError("Conflicting DOI fields")
    return next(iter(values), None)


def require_https(value):
    if not isinstance(value, str):
        raise ValueError("HTTPS metadata source required")
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("HTTPS metadata source required")
    return value


def validate_snapshot(discovery_bytes, expected_sha256):
    if not isinstance(discovery_bytes, bytes):
        raise ValueError("Exact discovery bytes are required; a parsed or reserialized object is not a snapshot")
    if not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", expected_sha256):
        raise ValueError("Review manifest lacks a valid discovery SHA-256")
    digest = hashlib.sha256(discovery_bytes).hexdigest()
    if digest != expected_sha256.lower():
        raise ValueError("Discovery snapshot SHA-256 mismatch")
    return digest


def bound_candidates(discovery_bytes, manifest, schema, decision_field, *, primary_metadata_context=None):
    if not isinstance(manifest, dict) or manifest.get("schema") != schema:
        raise ValueError("Snapshot-bound v2 review manifest required; migrate eligible historical decisions first")
    snapshot = manifest.get("snapshot")
    if not isinstance(snapshot, dict):
        raise ValueError("Review manifest lacks snapshot binding")
    digest = validate_snapshot(discovery_bytes, snapshot.get("discovery_sha256"))
    discovery = json.loads(discovery_bytes)
    rows = discovery.get("candidates")
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("Discovery candidates must be a list of objects")
    ids = [row.get("id") for row in rows]
    if any(not isinstance(cid, str) or not cid.strip() for cid in ids):
        raise ValueError("Non-empty string candidate IDs required")
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate candidate IDs")
    if "candidate_count" in discovery and (type(discovery["candidate_count"]) is not int or discovery["candidate_count"] != len(rows)):
        raise ValueError("Discovery candidate count mismatch")
    decisions = manifest.get(decision_field)
    if not isinstance(decisions, list) or any(not isinstance(item, dict) for item in decisions):
        raise ValueError("Review decisions must be a list of objects")
    seen = set()
    lookup = dict(zip(ids, rows))
    for decision in decisions:
        cid = decision.get("candidate_id")
        if cid not in lookup:
            raise ValueError("Unknown candidate ID: " + str(cid))
        if cid in seen:
            raise ValueError("Duplicate editorial decision: " + cid)
        seen.add(cid)
        validate_candidate(lookup[cid], decision, primary_metadata_context=primary_metadata_context,
                           discovery_sha256=digest)
    return lookup, decisions, digest


def validate_candidate(row, review, *, primary_metadata_context=None, discovery_sha256=None):
    if "expected_doi" not in review:
        raise ValueError("Approval lacks expected DOI (explicit null required for DOI-less sources)")
    if candidate_doi(row) != normalize_doi(review["expected_doi"]):
        raise ValueError("Candidate DOI mismatch")
    for field in ("title", "author"):
        value = review.get("expected_" + field)
        if not isinstance(value, str) or (field == "title" and not normalize(value)) or normalize(value) != normalize(row.get(field)):
            raise ValueError("Candidate " + field + " mismatch")
    year = review.get("expected_year")
    if isinstance(year, bool) or not isinstance(year, (str, int)) or not str(year).strip() or str(year) != str(row.get("year")):
        raise ValueError("Candidate year mismatch")
    if row.get("identity_conflicts") or row.get("status") == "blocked_identity_conflict":
        # All existing callers remain fail-closed. A supplied context contains
        # evidence bytes, never a trusted "resolved" flag. Verify the complete
        # unchanged original and exact discovery binding before allowing this
        # narrowly typed byline preference.
        if primary_metadata_context is None or "primary_metadata_review" not in review:
            raise ValueError("Candidate has unresolved identity conflicts")
        if __package__:
            from .primary_metadata_review import verify_primary_metadata
        else:
            from primary_metadata_review import verify_primary_metadata
        context = primary_metadata_context
        proof = verify_primary_metadata(row, review,
            (context.get("metadata_snapshots") or {}).get(candidate_doi(row), {}),
            context.get("evidence_bytes"), context.get("source_bytes"), context.get("mode", "raw_source"),
            discovery_sha256)
        if not proof["identity_conflicts_resolved"]:
            raise ValueError("Candidate has unresolved identity conflicts")


def validate_provenance(review):
    for key in ("reviewer", "reviewed_at", "source_type", "domain", "relevance_note"):
        if not isinstance(review.get(key), str) or not review[key].strip():
            raise ValueError("Approval lacks editorial provenance: " + key)
    try:
        date.fromisoformat(review["reviewed_at"])
    except (ValueError, TypeError):
        raise ValueError("Approval requires an ISO review date") from None
    if review.get("full_text_reviewed") is True or review.get("scientific_evidence_for_claim") is True:
        raise ValueError("Bibliography import cannot promote full-text or scientific-claim evidence")
