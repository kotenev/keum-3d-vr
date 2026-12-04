"""Non-destructive work/manifestation identity audit with explicit provenance.

A work may have several editions, translations or publication versions. Shared
titles are review candidates, never an identity proof. No source rows are changed.
"""
import argparse
import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from datetime import date
from itertools import combinations
from pathlib import Path
from urllib.parse import urlsplit

if __package__:
    from .reconcile_sources import extract_doi
else:
    from reconcile_sources import extract_doi

ROOT = Path(__file__).resolve().parents[1]
RELATIONS = {"same_work", "same_manifestation", "distinct_work", "distinct_manifestation"}


def normalized(value):
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return " ".join(re.findall(r"[^\W_]+", value, flags=re.UNICODE))


def isbn13(value):
    """Validate ISBN checksum and normalize ISBN-10 to ISBN-13."""
    x = re.sub(r"[^0-9Xx]", "", str(value or "")).upper()
    if len(x) == 10 and x[:9].isdigit() and (x[-1].isdigit() or x[-1] == "X"):
        if sum((10-i)*(10 if c == "X" else int(c)) for i, c in enumerate(x)) % 11:
            return None
        x = "978" + x[:9]
        x += str((-sum(int(c)*(1 if i % 2 == 0 else 3) for i, c in enumerate(x))) % 10)
    if len(x) == 13 and x.isdigit() and x.startswith(("978", "979")):
        if sum(int(c)*(1 if i % 2 == 0 else 3) for i, c in enumerate(x)) % 10 == 0:
            return x
    return None


def doi_values(record):
    """Preserve DOI punctuation, excluding URL query/fragment tracking data."""
    values = set()
    for field in ("doi", "url"):
        value = str(record.get(field) or "").strip()
        if value.startswith(("http://", "https://")):
            value = urlsplit(value).path
        doi = extract_doi({"doi": value})
        if doi:
            values.add(doi)
    return sorted(values)


def _isbn_identifiers(record):
    """Normalize individual ISBNs without confusing format alternatives.

    A publisher may deposit both print and digital ISBNs on one metadata row.
    Such a set identifies possible manifestations, not one verified edition.
    Container ISBNs (for chapters) intentionally do not identify the chapter.
    """
    primary = record.get("isbn")
    raw = []
    issues = []
    if primary:
        if not isinstance(primary, (str, int)) or isinstance(primary, bool):
            issues.append({"reason": "isbn must be one scalar identifier", "isbn": primary})
        else:
            raw.append(primary)
    alternatives = record.get("isbns", [])
    if not isinstance(alternatives, list):
        issues.append({"reason": "isbns must be a list of individual identifiers", "isbns": alternatives})
    else:
        raw.extend(alternatives)
    values = set()
    for value in raw:
        valid = isbn13(value) if isinstance(value, (str, int)) and not isinstance(value, bool) else None
        if valid:
            values.add(valid)
        else:
            issue = {"reason": "invalid ISBN checksum", "isbn": value}
            if issue not in issues:
                issues.append(issue)
    values = sorted(values)
    return {"isbn13": values[0] if len(values) == 1 else None,
            "primary_isbn13": isbn13(primary) if isinstance(primary, (str, int)) and not isinstance(primary, bool) else None,
            "isbn13_values": values,
            "isbn_manifestation_ambiguous": len(values) > 1}, issues


class _Components:
    def __init__(self, ids):
        self.parent = {i: i for i in ids}

    def root(self, i):
        while self.parent[i] != i:
            i = self.parent[i]
        return i

    def members(self, i):
        key = self.root(i)
        return [r for r in sorted(self.parent) if self.root(r) == key]

    def merge(self, a, b):
        a, b = self.root(a), self.root(b)
        self.parent[max(a, b)] = min(a, b)

    def groups(self, level):
        groups = defaultdict(list)
        for i in sorted(self.parent):
            groups[self.root(i)].append(i)
        return [{level+"_id": level+":"+k, "reference_ids": v}
                for k, v in sorted(groups.items())]


def _validate_decision(decision, lookup):
    a, b = decision.get("left"), decision.get("right")
    if a not in lookup or b not in lookup or a == b:
        raise ValueError("Invalid identity pair")
    if decision.get("relation") not in RELATIONS:
        raise ValueError("Unknown identity relation")
    urls = decision.get("evidence_urls")
    if not isinstance(urls, list) or not urls or any(
        not isinstance(u, str) or urlsplit(u).scheme not in ("http", "https")
        or not urlsplit(u).hostname or urlsplit(u).username for u in urls
    ):
        raise ValueError("Identity decision requires evidence URLs")
    if not isinstance(decision.get("reason"), str) or not decision["reason"].strip():
        raise ValueError("Identity decision requires a reason")
    try:
        date.fromisoformat(decision.get("reviewed_at", ""))
    except (TypeError, ValueError):
        raise ValueError("Identity decision requires an ISO review date") from None


def identity_audit(records, decisions=()):
    """Build separate equivalence graphs and reject contradictory merges.

    Explicit same_work links never collapse manifestations. Distinct-work and
    distinct-manifestation constraints are checked across whole components,
    preventing a forbidden merge through an intermediate record.
    """
    lookup = {r["id"]: r for r in records}
    if len(lookup) != len(records):
        raise ValueError("Duplicate record IDs")
    if any(not isinstance(i, str) or not i.strip() for i in lookup):
        raise ValueError("Non-empty string record IDs required")
    decisions = list(decisions)
    for d in decisions:
        _validate_decision(d, lookup)
    decisions = sorted(decisions, key=lambda d: (sorted((d["left"], d["right"])),
                                                d["relation"], json.dumps(d, sort_keys=True)))
    distinct = {frozenset((d["left"], d["right"])) for d in decisions
                if d["relation"] == "distinct_work"}
    distinct_manifestations = distinct | {
        frozenset((d["left"], d["right"])) for d in decisions
        if d["relation"] == "distinct_manifestation"}
    work, manifestation = _Components(lookup), _Components(lookup)
    identifiers = {}
    issues, conflicts, pending, edges = [], [], [], []
    for i in sorted(lookup):
        isbns, isbn_issues = _isbn_identifiers(lookup[i])
        identifiers[i] = {"dois": doi_values(lookup[i]), **isbns}
        issues.extend({"reference_id": i, **issue} for issue in isbn_issues)
        if len(identifiers[i]["dois"]) > 1:
            issues.append({"reference_id": i, "reason": "conflicting DOI fields",
                           "dois": identifiers[i]["dois"]})
    invalid_ids = {x["reference_id"] for x in issues}

    def refusal(a, b, reason, basis, level):
        conflicts.append({"left": a, "right": b, "reason": reason,
                          "basis": basis, "level": level})

    def forbidden(graph, a, b, constraints):
        return any(frozenset((x, y)) in constraints for x in graph.members(a)
                   for y in graph.members(b))

    def merge(a, b, basis, level, decision=None):
        if forbidden(work, a, b, distinct):
            refusal(a, b, "conflicting distinct-work decision", basis, level)
            return
        if decision is None:
            for field in ("title", "author"):
                values = {normalized(lookup[i].get(field))
                          for i in work.members(a) + work.members(b)
                          if normalized(lookup[i].get(field))}
                if len(values) > 1:
                    refusal(a, b, "work metadata conflict: " + field, basis, level)
                    return
        if level == "manifestation":
            if forbidden(manifestation, a, b, distinct_manifestations):
                refusal(a, b, "conflicting distinct-manifestation decision", basis, level)
                return
            members = set(manifestation.members(a) + manifestation.members(b))
            # A transitive bridge cannot silently join different publication
            # identifiers, editions or languages into one manifestation.
            fields = ("dois", "isbn13", "edition", "language", "format")
            if decision is None:
                fields += ("title", "author")
            for field in fields:
                values = set()
                for i in members:
                    value = identifiers[i].get(field) if field in ("dois", "isbn13") else normalized(lookup[i].get(field))
                    if value:
                        values.update(value if isinstance(value, list) else [value])
                if len(values) > 1:
                    refusal(a, b, "manifestation metadata conflict: " + field, basis, level)
                    return
            manifestation.merge(a, b)
        work.merge(a, b)
        edge = {"left": a, "right": b, "basis": basis, "level": level,
                "provenance": {"left_identifiers": identifiers[a],
                               "right_identifiers": identifiers[b]}}
        if decision is not None:
            # Includes original URLs, reason, review date and any reviewer or
            # edition-specific notes; the caller's decision is never mutated.
            edge["provenance"]["decision"] = dict(decision)
        edges.append(edge)

    for a, b in combinations(sorted(lookup), 2):
        x, y = lookup[a], lookup[b]
        dx, dy = identifiers[a]["dois"], identifiers[b]["dois"]
        ix, iy = identifiers[a]["isbn13"], identifiers[b]["isbn13"]
        basis = "same DOI" if dx and dx == dy else "same checksum-valid ISBN" if ix and ix == iy else None
        if basis is None:
            overlap = sorted(set(identifiers[a]["isbn13_values"]) & set(identifiers[b]["isbn13_values"]))
            if overlap:
                pending.append({"left": a, "right": b, "basis": "overlapping alternative ISBNs",
                                "isbn13_values": overlap, "level": "work",
                                "reason": "multiple format ISBNs do not establish manifestation identity"})
            continue
        if a in invalid_ids or b in invalid_ids:
            refusal(a, b, "record identifier conflict", basis, "manifestation")
            continue
        if not normalized(x.get("title")) or not normalized(y.get("title")):
            pending.append({"left": a, "right": b, "basis": basis,
                            "reason": "shared identifier with incomplete title metadata"})
            continue
        mismatch = [field for field in ("title", "author")
                    if normalized(x.get(field)) and normalized(y.get(field))
                    and normalized(x[field]) != normalized(y[field])]
        if mismatch:
            refusal(a, b, "shared identifier metadata disagreement: " + ", ".join(mismatch), basis, "manifestation")
        elif basis.endswith("ISBN") and (not x.get("author") or not y.get("author")):
            pending.append({"left": a, "right": b, "basis": basis,
                            "reason": "shared ISBN with incomplete author metadata"})
        else:
            ambiguous = identifiers[a]["isbn_manifestation_ambiguous"] or identifiers[b]["isbn_manifestation_ambiguous"]
            merge(a, b, basis, "work" if ambiguous else "manifestation")
            if ambiguous:
                pending.append({"left": a, "right": b, "basis": basis, "level": "manifestation",
                                "reason": "shared DOI establishes a work link; multiple format ISBNs leave manifestation identity unverified"})
    for d in decisions:
        if d["relation"] in ("same_work", "same_manifestation"):
            merge(d["left"], d["right"], "editorial decision",
                  "work" if d["relation"] == "same_work" else "manifestation", d)
    work_groups, manifestation_groups = work.groups("work"), manifestation.groups("manifestation")
    digest = hashlib.sha256(json.dumps({"records": [lookup[i] for i in sorted(lookup)],
                                      "decisions": decisions}, sort_keys=True,
                                     ensure_ascii=False).encode()).hexdigest()
    return {"work_groups": work_groups, "manifestation_groups": manifestation_groups,
            "identity_edges": edges, "conflicts": conflicts, "identifier_issues": issues,
            "pending_identity_pairs": pending,
            "distinct_work_decisions": [sorted(x) for x in sorted(distinct, key=lambda x: sorted(x))],
            "distinct_manifestation_decisions": [sorted(x) for x in sorted(distinct_manifestations, key=lambda x: sorted(x))],
            "decision_provenance": decisions,
            "provisional_work_count": len(work_groups),
            "provisional_manifestation_count": len(manifestation_groups),
            "work_count_verified": None, "input_sha256": digest,
            "policy": "Accepted identity edges define provisional groups, not a fully verified distinct-work count. Work equivalence does not imply edition or text identity. No record deletion."}


def audit(records, decisions=()):
    doi_groups, work_groups, edition_groups = defaultdict(list), defaultdict(list), defaultdict(list)
    for row in sorted(records, key=lambda r: r["id"]):
        rid = row["id"]
        for doi in doi_values(row):
            doi_groups[doi].append(rid)
        title, author = normalized(row.get("title")), normalized(row.get("author"))
        if title and author:
            work_groups[(title, author)].append(rid)
            edition_groups[(title, author, normalized(row.get("year")))].append(rid)

    def groups(index):
        return [{"key": key, "reference_ids": ids} for key, ids in sorted(index.items()) if len(ids) > 1]

    identity = identity_audit(records, decisions)
    return {"schema": "keum.bibliography.duplicates.v2",
            "policy": "Candidates only; preserve original IDs, editions and provenance. No automatic source-row merging.",
            "record_count": len(records), "unique_doi_count": len(doi_groups),
            "doi_duplicate_groups": groups(doi_groups),
            "same_title_author_candidates": groups(work_groups),
            "same_title_author_year_candidates": groups(edition_groups),
            "unresolved_metadata_ids": sorted(r["id"] for r in records if r.get("verification") in ("bibliographic-search", "bibliographic-pointer")),
            "work_count_verified": None, "identity": identity,
            "conflict_count": len(identity["conflicts"])+len(identity["identifier_issues"])}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT/"build/bibliography/duplicates.json")
    parser.add_argument("--fail-on-conflict", action="store_true", help="Exit 1 on contradictory identity decisions or invalid identifiers; retain the JSON report")
    args = parser.parse_args(argv)
    records = json.loads((ROOT/"data/references.json").read_text(encoding="utf-8"))["records"]
    decision_path = ROOT/"data/bibliography_identity_decisions.json"
    decisions = json.loads(decision_path.read_text(encoding="utf-8"))["decisions"] if decision_path.exists() else []
    result = audit(records, decisions)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps({"records": result["record_count"], "provisional_work_count": result["identity"]["provisional_work_count"],
                      "provisional_manifestation_count": result["identity"]["provisional_manifestation_count"],
                      "conflicts": result["conflict_count"], "work_count_verified": None,
                      "output": str(args.output)}, ensure_ascii=False))
    return 1 if args.fail_on_conflict and result["conflict_count"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
