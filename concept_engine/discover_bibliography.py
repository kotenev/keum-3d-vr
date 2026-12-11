"""Discover literature candidates; never promote them to evidence automatically."""
import argparse
import copy
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path
from collections import Counter, defaultdict
from urllib.parse import urlencode, unquote
if __package__:
    from .reconcile_sources import get_json
    from .bibliography_http import JsonSession, MAX_CHECKPOINT_AGE, CROSSREF_FIELDS
    from .discovery_identity import (audit_candidates, candidate_identity_key,
                                    metadata_conflicts, normalized, record_dois,
                                    stable_candidate_id)
else:
    from reconcile_sources import get_json
    from bibliography_http import JsonSession, MAX_CHECKPOINT_AGE, CROSSREF_FIELDS
    from discovery_identity import (audit_candidates, candidate_identity_key,
                                   metadata_conflicts, normalized, record_dois,
                                   stable_candidate_id)

ROOT = Path(__file__).resolve().parents[1]
TOPICS = {
    "Космология": ["physical cosmology", "history of cosmology", "western esoteric cosmology"],
    "Сакральная геометрия": ["polyhedral geometry", "geometry religious symbolism", "symmetry mathematics"],
    "Меркаба и поля": ["merkabah mysticism", "electromagnetic field theory", "Jewish mystical literature"],
    "Дыхание и циклы": ["respiratory physiology", "paced breathing systematic review", "biological oscillators"],
    "Энергетическая анатомия": ["subtle body religious studies", "chakra history", "therapeutic touch systematic review"],
    "Планетарные модели": ["celestial mechanics", "history of astronomy", "astrology empirical tests"],
    "Тела Hova": ["western esoteric subtle bodies", "New Age religion", "theosophy history"],
    "ДНК и коды": ["genetic code molecular biology", "DNA structure", "gene regulation"],
    "Кристаллическое тело": ["crystallography symmetry", "solid state physics", "crystal symbolism religion"],
    "Пламена и Eukatharista": ["New Age religious symbolism", "fire symbolism religion", "western esotericism"],
    "Спирали и вихри": ["vortex dynamics", "logarithmic spiral", "phyllotaxis"],
    "Проекции и голография": ["optical holography", "projective geometry", "holographic principle"],
    "Матрицы излучения": ["electromagnetic radiation", "radiative transfer", "polarization optics"],
    "Коды и Christos": ["Christian esotericism", "Gnosticism history", "religious symbolism"],
    "Алхимия и символические соответствия": ["history of alchemy", "alchemy iconography", "Hermeticism"],
    "Психологические модели": ["analytical psychology history", "self regulation psychology", "transpersonal psychology critical review"],
}

def normalize(s):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", str(s)).casefold()))

def keys(row):
    # Legacy compatibility only: historical imports hash these exact keys.
    # New discovery does not use a title/year collision as an identity proof.
    doi = row.get("doi") or row.get("DOI") or ""
    if not doi and "doi.org/" in row.get("url", ""):
        doi = row["url"].split("doi.org/", 1)[1]
    doi = unquote(doi).lower().removeprefix("https://doi.org/")
    title = normalize(row.get("title", ""))
    year = str(row.get("year", ""))
    return ([("doi", doi)] if doi else []) + ([("title-year", title, year)] if title else [])


def _provider_error(provider, data, transport=None):
    """Keep useful error classes/status codes without leaking query/API keys."""
    if transport is not None:
        transport.reject_last_response()
    raw = str(data.get("_error", "")) if isinstance(data, dict) else ""
    match = re.search(r"HTTP Error (\d{3})", raw, re.I)
    detail = data.get("_http", {}) if isinstance(data, dict) else {}
    status = detail.get("http_status") or (int(match.group(1)) if match else None)
    kind = ("http_error" if status else "timeout" if "timed out" in raw.lower()
            or "timeout" in raw.lower() else "network_error" if raw else "invalid_response")
    result = {"provider": provider, "error": provider + " lookup failed",
            "error_type": kind, "http_status": status,
            "retryable": status in (408, 429, 500, 502, 503, 504) if status else kind in ("timeout", "network_error")}
    for field in ("reason", "retry_after_seconds", "reset_after_seconds", "stop_reason", "network_attempts"):
        if field in detail:
            result[field] = detail[field]
    if "retryable" in detail:
        result["retryable"] = detail["retryable"]
    return result


def openalex_rows(query, size, transport=None):
    params = {"search": query, "per_page": size, "select": "id,doi,display_name,publication_year,type,authorships,primary_location"}
    if os.getenv("OPENALEX_API_KEY"):
        params["api_key"] = os.environ["OPENALEX_API_KEY"]
    data = (transport.get_json if transport else get_json)("https://api.openalex.org/works?" + urlencode(params))
    if not isinstance(data, dict) or "_error" in data or not isinstance(data.get("results"), list):
        return [], _provider_error("openalex", data, transport)
    rows = []
    for w in data.get("results", []):
        if not isinstance(w, dict):
            return [], _provider_error("openalex", {}, transport)
        try:
            authors = "; ".join(a.get("author",{}).get("display_name","") or ""
                                for a in (w.get("authorships") or []))
        except (TypeError, AttributeError):
            return [], _provider_error("openalex", {}, transport)
        rows.append({"title":w.get("display_name"),"year":w.get("publication_year"),
                     "doi":w.get("doi"),"url":w.get("doi") or w.get("id"),"type":w.get("type"),
                     "author":authors,"provider":"openalex", "provider_id":w.get("id"),
                     "provider_metadata":copy.deepcopy(w)})
    return rows, None

def crossref_rows(query, size, transport=None):
    data = (transport.get_json if transport else get_json)("https://api.crossref.org/works?" + urlencode({"query.bibliographic":query,"rows":size}))
    if (not isinstance(data, dict) or "_error" in data or
            not isinstance(data.get("message"), dict) or
            not isinstance(data["message"].get("items"), list)):
        return [], _provider_error("crossref", data, transport)
    rows=[]
    for w in data.get("message",{}).get("items",[]):
        if not isinstance(w, dict):
            return [], _provider_error("crossref", {}, transport)
        try:
            year=(w.get("issued",{}).get("date-parts") or [[None]])[0][0]
            authors = "; ".join(" ".join(filter(None,[a.get("given"),a.get("family"),a.get("name")]))
                                for a in (w.get("author") or []))
            titles = w.get("title") or [""]
            if not isinstance(titles, list) or not isinstance(titles[0], str):
                return [], _provider_error("crossref", {}, transport)
        except (TypeError, AttributeError, IndexError):
            return [], _provider_error("crossref", {}, transport)
        fields = CROSSREF_FIELDS
        rows.append({"title":titles[0],"year":year,"doi":w.get("DOI"),"url":w.get("URL"),
                     "type":w.get("type"),"author":authors,"provider":"crossref",
                     "provider_id":w.get("DOI"),
                     "provider_metadata":{k:copy.deepcopy(w[k]) for k in fields if k in w}})
    return rows,None


def _canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _display_rank(row):
    # A deterministic, complete display record is not an editorial correction.
    # Every alternate value remains in metadata_variants below.
    complete = sum(bool(row.get(k)) for k in ("title", "author", "year", "doi", "url", "type"))
    return (-complete, -len(str(row.get("title") or "")),
            0 if row.get("provider") == "crossref" else 1, _canonical_json(row))


def _aggregate(observations):
    variants = sorted((entry["row"] for entry in observations.values()), key=_display_rank)
    item = copy.deepcopy(variants[0])
    item.pop("provider_metadata", None)
    item["id"] = stable_candidate_id(item)
    for field in ("title", "author", "year", "url", "type"):
        values = {normalized(v[field]):v[field] for v in reversed(variants) if v.get(field)}
        if not item.get(field) and len(values) == 1:
            item[field] = next(iter(values.values()))
    item["metadata_variants"] = copy.deepcopy(variants)
    item["providers"] = sorted({str(v.get("provider") or "unknown") for v in variants})
    item["source_observations"] = [
        {"metadata_variant": variants.index(entry["row"]),
         "categories": sorted(entry["categories"]), "queries": sorted(entry["queries"])}
        for entry in sorted(observations.values(), key=lambda e: _display_rank(e["row"]))]
    item["categories"] = sorted({x for entry in observations.values() for x in entry["categories"]})
    item["queries"] = sorted({x for entry in observations.values() for x in entry["queries"]})
    item["identity_conflicts"] = []
    dois = {doi for row in variants for doi in record_dois(row)}
    if len(dois) > 1:
        item["identity_conflicts"].append({"field": "doi", "values": sorted(dois)})
    if len(dois) == 1:
        item["doi"] = next(iter(dois))
    # Compare every alternate against every other one; comparing only the
    # representative could miss a conflict through an incomplete metadata row.
    fields = {field for i, a in enumerate(variants) for b in variants[i + 1:]
              for field in metadata_conflicts(a, b)}
    for field in sorted(fields):
        source_field = "type" if field == "publication_kind" else field
        item["identity_conflicts"].append({"field": field,
            "values": sorted({str(v.get(source_field)) for v in variants if v.get(source_field)})})
    item["status"] = "blocked_identity_conflict" if item["identity_conflicts"] else "manual_review_required"
    item["relation"] = "category_search_candidate_not_claim_evidence"
    item["identity_basis"] = "identifier_observations_not_verified_work"
    return item


# Candidate routing is a discovery heuristic, never an evidence decision.
_ROUTING_STOP = frozenset("a an and the of for in on to with by from as is are study studies model models theory theories system systems concept concepts spiral spirals geometry geometric analysis research review method methods".split())

def _routing_tokens(value):
    return set(normalize(value or "").split()) - _ROUTING_STOP

def rank_concept_queue(catalog, candidates, limit=50):
    """Rank globally by specific title/name overlap; retain all raw candidates.

    Category is only a tie-breaker. Generic shared words and search-query
    provenance alone cannot establish individual relevance. No import or
    evidence status is changed. Empty queues explicitly require targeted search.
    """
    import math
    candidates = list(candidates)
    prepared = []
    frequency = Counter()
    for row in candidates:
        title = _routing_tokens(row.get("title"))
        for variant in row.get("metadata_variants", []):
            title |= _routing_tokens(variant.get("title"))
        frequency.update(title)
        prepared.append((row, title))
    queues = []
    for concept in catalog:
        terms = _routing_tokens(concept["name"])
        matches = []
        for row, title in prepared:
            shared = terms & title
            if not shared:
                continue
            score = sum(math.log((len(prepared)+1)/(frequency[t]+1))+1
                        for t in sorted(shared))
            same_category = concept["category"] in row.get("categories", [])
            matches.append((score, same_category, row["id"], sorted(shared)))
        matches.sort(key=lambda x: (-x[0], -int(x[1]), x[2]))
        chosen = matches[:limit]
        queues.append({"id": concept["id"], "name": concept["name"],
                       "candidate_ids": [x[2] for x in chosen],
                       "status": "manual_review_required" if chosen else "targeted_search_required",
                       "matched_count": len(matches),
                       "routing_evidence": [{"candidate_id": x[2], "score": round(x[0], 8),
                                             "matched_title_terms": x[3],
                                             "same_category": x[1]} for x in chosen]})
    return queues


def discover(catalog, refs, online=False, size=20, pause=0.5, transport=None):
    # Collect first, then aggregate deterministically. Provider, query or result
    # order cannot change IDs, discard stronger metadata, or fuse different DOI.
    groups = defaultdict(dict)
    errors=[]
    calls = Counter()
    row_counts = Counter()
    invalid_rows = 0
    refs = list(refs)
    known_by_identity = defaultdict(list)
    for ref in refs:
        known_by_identity[_canonical_json(candidate_identity_key(ref))].append(ref)
    for category, queries in sorted(TOPICS.items()):
        for query in sorted(queries):
            if not online: continue
            for name, provider in (("openalex",openalex_rows),("crossref",crossref_rows)):
                rows,error=provider(query,size,transport) if transport is not None else provider(query,size)
                calls[name] += 1
                if error:
                    # Third-party wrapper errors are deliberately not echoed.
                    safe_error = error if isinstance(error, dict) else _provider_error(name, {"_error": str(error)})
                    errors.append({"category":category,"query":query, **safe_error})
                row_counts[name] += len(rows)
                for row in rows:
                    if not row.get("title") or not row.get("url"):
                        invalid_rows += 1
                        continue
                    row = copy.deepcopy(row)
                    row.setdefault("provider", name)
                    identity = _canonical_json(candidate_identity_key(row))
                    value = _canonical_json(row)
                    entry = groups[identity].setdefault(value, {"row":row,"categories":set(),"queries":set()})
                    entry["categories"].add(category)
                    entry["queries"].add(query)
                time.sleep(pause)
    found, already_known = [], []
    for identity, observations in sorted(groups.items()):
        item = _aggregate(observations)
        known = known_by_identity.get(identity, [])
        if known:
            item["existing_reference_ids"] = sorted(r["id"] for r in known)
            conflicts = {field for ref in known for variant in item["metadata_variants"]
                         for field in metadata_conflicts(ref, variant)}
            for field in sorted(conflicts):
                item["identity_conflicts"].append({"field":field,"against":"existing_reference"})
            if not item["identity_conflicts"]:
                item["status"] = "already_indexed_identifier_not_new_work"
                already_known.append(item)
                continue
            item["status"] = "blocked_identity_conflict"
        found.append(item)
    found.sort(key=lambda r:r["id"])
    already_known.sort(key=lambda r:r["id"])
    counts = audit_candidates(found, refs)
    queue = counts.pop("identity_review_queue")
    report = {"schema":"keum.discovery.v2","mode":"online" if online else "offline",
            "candidate_count":len(found),"errors":errors,"candidates":found,
            "counts":counts,"identity_review_queue":queue,
            "already_indexed_observations":already_known,
            "request_summary":{"provider_calls":dict(sorted(calls.items())),
                               "provider_returned_rows":dict(sorted(row_counts.items())),
                               "failed_calls":len(errors), "discarded_incomplete_rows":invalid_rows},
            "identity_policy":"Stable identifiers group search observations; independent works require editorial review. Snapshot binding is still mandatory.",
            "concept_queue":rank_concept_queue(catalog, found),
            "routing_policy":"Global title/name lexical ranking; no evidence or import approval; top 50 per concept"}
    if transport is not None:
        report["query_parameters"] = {"size": size}
        report["completed_at_unix"] = time.time()
        report["http_requests"] = transport.receipts
        report["request_summary"]["transport"] = transport.summary()
        report["request_summary"]["provider_calls_definition"] = "logical queries; network attempts and checkpoint hits are reported separately"
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--online",action="store_true")
    p.add_argument("--fail-on-provider-error",action="store_true",
                   help="Write the complete result, then fail if any provider call failed")
    p.add_argument("--audit-discovery",type=Path,help="Recount an existing v1/v2 snapshot offline; do not re-identify or import candidates")
    p.add_argument("--rerank-discovery",type=Path,help="Rebuild review queues from a historical snapshot without altering it")
    p.add_argument("--size",type=int,default=20,choices=range(1,51))
    p.add_argument("--checkpoint-directory", type=Path,
                   help="Resume exact successful HTTP responses acquired at most six hours ago")
    p.add_argument("--checkpoint-max-age", type=float, default=MAX_CHECKPOINT_AGE)
    p.add_argument("--max-seconds", type=float, default=1800,
                   help="Network budget; unfinished requests remain explicit errors")
    p.add_argument("--pause", type=float, default=0.5)
    p.add_argument("--output",type=Path,default=ROOT/"build/bibliography/discovery.json")
    a=p.parse_args()
    if not 0 < a.checkpoint_max_age <= MAX_CHECKPOINT_AGE or a.max_seconds <= 0 or a.pause < 0:
        p.error("checkpoint age must be 0..21600 seconds, budget positive, and pause non-negative")
    if a.checkpoint_directory and not a.online:
        p.error("HTTP checkpoints are available only with --online")
    c=json.loads((ROOT/"data/catalog.json").read_text(encoding="utf-8"))
    r=json.loads((ROOT/"data/references.json").read_text(encoding="utf-8"))["records"]
    if a.rerank_discovery:
        if a.online or a.audit_discovery:
            p.error("--rerank-discovery is an exclusive offline operation")
        if a.output.resolve() == a.rerank_discovery.resolve():
            p.error("refusing to overwrite the input snapshot")
        import hashlib
        raw = a.rerank_discovery.read_bytes()
        snapshot = json.loads(raw)
        report = {"schema": "keum.discovery.routing.v1", "mode": "offline-rerank",
                  "source_sha256": hashlib.sha256(raw).hexdigest(),
                  "candidate_count": len(snapshot["candidates"]),
                  "concept_queue": rank_concept_queue(c, snapshot["candidates"]),
                  "evidence_promotions": 0}
        report["empty_queue_count"] = sum(not q["candidate_ids"] for q in report["concept_queue"])
    elif a.audit_discovery:
        if a.online:
            p.error("--audit-discovery is offline and cannot be combined with --online")
        snapshot=json.loads(a.audit_discovery.read_text(encoding="utf-8"))
        report={"schema":"keum.discovery.identity-audit.v1","mode":"offline-audit",
                "source":str(a.audit_discovery), **audit_candidates(snapshot["candidates"],r)}
    else:
        transport = JsonSession(a.checkpoint_directory, max_age=a.checkpoint_max_age,
                                max_seconds=a.max_seconds) if a.checkpoint_directory else None
        report=discover(c,r,a.online,a.size,a.pause,transport)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k not in ("candidates","concept_queue","identity_review_queue","already_indexed_observations","http_requests")},ensure_ascii=False))
    return 2 if a.fail_on_provider_error and report.get("errors") else 0

if __name__=="__main__": sys.exit(main())
