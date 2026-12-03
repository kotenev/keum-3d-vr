"""Conservative identities for *search records*, never proof of independent works.

DOI-bearing observations are grouped by their deposited identifier. Conflicting
metadata remain visible and block promotion. DOI-less signatures and subtitle
similarities are only lookup aids; editions/works still need editorial decisions.
"""
import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from itertools import combinations
from urllib.parse import unquote, urlsplit


def normalized(value):
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return " ".join(re.findall(r"[^\W_]+", value))


def normalized_doi(value):
    """Normalize an identifier, not a registration/existence check.

    Only DOI resolver URLs are identifiers. Arbitrary URLs which happen to
    contain ``10.x`` must never establish bibliographic identity.
    """
    value = str(value or "").strip()
    if value.lower().startswith(("https://", "http://")):
        parsed = urlsplit(value)
        if parsed.hostname not in ("doi.org", "dx.doi.org", "www.doi.org"):
            return None
        value = parsed.path.lstrip("/")
    value = unquote(value).strip().lower()
    if value.startswith("doi:"):
        value = value[4:].strip()
    # Short prefixes occur in historical synthetic fixtures. Registration and
    # format validation of real imports is a separate, stricter operation.
    return value if re.fullmatch(r"10\.\d+/\S+", value) else None


def record_dois(row):
    values = set()
    for field in ("doi", "DOI"):
        doi = normalized_doi(row.get(field))
        if doi:
            values.add(doi)
    url = str(row.get("url") or "")
    if url.lower().startswith(("http://", "https://")):
        doi = normalized_doi(url)
        if doi:
            values.add(doi)
    return tuple(sorted(values))


def publication_kind(row):
    raw_kind = row.get("type") or row.get("publication_type")
    kind = normalized(raw_kind or row.get("source_type"))
    if kind in ("book review", "review", "peer review", "review article"):
        return "review"
    if kind in ("book", "monograph", "edited book", "reference book", "textbook",
                "scientific book", "academic book", "scientific textbook", "scientific monograph"):
        return "book"
    if kind in ("book chapter", "chapter", "book part", "reference entry",
                "scientific chapter", "academic chapter"):
        return "chapter"
    if kind in ("article", "journal article", "proceedings article",
                "scientific article", "academic article"):
        return "article"
    # source_type often describes evidential role, not publication format.
    return kind if raw_kind else ""


def metadata_signature(row):
    return (normalized(row.get("title")), normalized(row.get("author")),
            str(row.get("year") or "").strip(), publication_kind(row))


def main_title(row):
    # A subtitle is only a suggestion of a shared work. Truncation does not
    # change the exact signature or the DOI-less candidate identifier.
    return normalized(re.split(r"\s*[:：]\s*", str(row.get("title") or ""), maxsplit=1)[0])


def title_compatible(a, b):
    x, y = normalized(a.get("title")), normalized(b.get("title"))
    return x == y or (main_title(a) == main_title(b) and
                     (x == main_title(a) or y == main_title(b)))


def metadata_conflicts(a, b):
    conflicts = []
    if a.get("title") and b.get("title") and not title_compatible(a, b):
        conflicts.append("title")
    for field in ("author", "year"):
        if a.get(field) and b.get(field) and normalized(a[field]) != normalized(b[field]):
            conflicts.append(field)
    x, y = publication_kind(a), publication_kind(b)
    if x and y and x != y:
        conflicts.append("publication_kind")
    return conflicts


def conservative_candidate_relation(a, b):
    """Return a review cue; callers must not equate any cue to a verified work."""
    da, db = record_dois(a), record_dois(b)
    if len(da) > 1 or len(db) > 1:
        return "conflicting_identifier_fields"
    if da and da == db:
        return "identifier_metadata_conflict" if metadata_conflicts(a, b) else "same_identifier"
    ta, aa, ya, ka = metadata_signature(a)
    tb, ab, yb, kb = metadata_signature(b)
    if not ta or not tb or not aa or aa != ab:
        return None
    if ka and kb and ka != kb:
        return "publication_kind_conflict" if main_title(a) == main_title(b) else None
    if ta == tb:
        if not ya or not yb:
            return "incomplete_metadata_candidate"
        if ya != yb:
            return "possible_edition_or_distinct_work"
        if da and db and da != db:
            return "same_metadata_distinct_doi"
        return "same_metadata_candidate"
    if ya and ya == yb and title_compatible(a, b):
        return "subtitle_alias_candidate"
    return None


def candidate_identity_key(row):
    dois = record_dois(row)
    if len(dois) == 1:
        return ("doi", dois[0])
    signature = metadata_signature(row)
    if dois:
        return ("conflicting_doi_fields", dois, signature)
    if all(signature[:3]):
        return ("metadata", signature)
    # Missing authors/year cannot justify collapsing equal generic titles.
    return ("incomplete_metadata", signature, row.get("provider", ""),
            row.get("provider_id") or row.get("url", ""))


def stable_candidate_id(row):
    key = json.dumps(candidate_identity_key(row), ensure_ascii=False,
                     separators=(",", ":"), sort_keys=True)
    return "candidate-sha256-" + hashlib.sha256(key.encode("utf-8")).hexdigest()


def audit_candidates(candidates, references=()):
    """Recount existing v1/v2 snapshots without reassigning IDs or importing.

    Counts describe observable identifiers/signatures. The number of independent
    works is deliberately unknown until separately adjudicated.
    """
    candidates, references = list(candidates), list(references)
    buckets = defaultdict(list)
    by_id = {}
    for row in candidates:
        label = "candidate:" + str(row["id"])
        if label in by_id:
            raise ValueError("Duplicate candidate IDs in discovery snapshot")
        by_id[label] = row
        buckets[main_title(row)].append(label)
    for row in references:
        label = "reference:" + str(row["id"])
        by_id[label] = row
        buckets[main_title(row)].append(label)
    # Exact same identifiers can carry entirely different titles.
    doi_buckets = defaultdict(list)
    for label, row in by_id.items():
        for doi in record_dois(row):
            doi_buckets[doi].append(label)
    pairs = set()
    for bucket in list(buckets.values()) + list(doi_buckets.values()):
        pairs.update(tuple(sorted(pair)) for pair in combinations(bucket, 2)
                     if any(x.startswith("candidate:") for x in pair))
    cues = []
    for left, right in sorted(pairs):
        relation = conservative_candidate_relation(by_id[left], by_id[right])
        if relation:
            cues.append({"left": left, "right": right, "relation": relation,
                         "decision": "manual_identity_review_required"})
    dois = {doi for row in candidates for doi in record_dois(row)}
    signatures = {metadata_signature(row)[:3] for row in candidates
                  if all(metadata_signature(row)[:3])}
    return {
        "candidate_records": len(candidates),
        "doi_bearing_candidates": sum(bool(record_dois(row)) for row in candidates),
        "candidates_without_doi": sum(not record_dois(row) for row in candidates),
        "unique_normalized_dois": len(dois),
        "unique_normalized_titles": len({normalized(r.get("title")) for r in candidates
                                         if normalized(r.get("title"))}),
        "complete_title_author_year_signatures": len(signatures),
        "conflicting_identifier_records": sum(len(record_dois(r)) > 1 for r in candidates),
        "metadata_conflict_candidates": sum(bool(r.get("identity_conflicts")) for r in candidates),
        "possible_duplicate_pairs": len(cues),
        "independent_work_count": None,
        "work_count_status": "not_established_by_discovery",
        "identity_review_queue": cues,
    }
