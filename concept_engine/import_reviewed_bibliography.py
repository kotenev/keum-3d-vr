"""Stage reviewed bibliography additions without modifying canonical files."""
import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urlparse
if __package__:
    from .discover_bibliography import keys, normalize
    from .validate_bibliography import validate
else:
    from discover_bibliography import keys, normalize
    from validate_bibliography import validate

ROOT=Path(__file__).resolve().parents[1]

def validate_snapshot(discovery_bytes, expected_sha256):
    if not expected_sha256 or hashlib.sha256(discovery_bytes).hexdigest() != expected_sha256.lower():
        raise ValueError("Discovery snapshot SHA-256 mismatch")


def validate_candidate(row, review):
    expected = review.get("expected_doi")
    if "expected_doi" not in review:
        raise ValueError("Approval lacks expected DOI (explicit null required for DOI-less sources)")
    actual = next((k[1] for k in keys(row) if k[0] == "doi"), None)
    if actual != (str(expected).lower().removeprefix("https://doi.org/") if expected else None):
        raise ValueError("Candidate DOI mismatch")
    for field in ("title", "author"):
        value = review.get("expected_" + field)
        if not value or normalize(value) != normalize(row.get(field, "")):
            raise ValueError("Candidate " + field + " mismatch")
    if not review.get("expected_year") or str(review["expected_year"]) != str(row.get("year")):
        raise ValueError("Candidate year mismatch")


def stage(catalog, references, discovery, reviews):
    import copy
    catalog, references=copy.deepcopy(catalog),copy.deepcopy(references)
    candidates={x["id"]:x for x in discovery["candidates"]}
    if len(candidates) != len(discovery["candidates"]):
        raise ValueError("Duplicate candidate IDs")
    concepts={x["id"]:x for x in catalog}
    known={k for r in references["records"] for k in keys(r)}
    accepted=[]
    for review in reviews:
        if review.get("status")!="approved": continue
        if not all(str(review.get(k) or "").strip() for k in ("reviewer","reviewed_at","metadata_source","relevance_note")):
            raise ValueError("Approval lacks editorial provenance")
        row=candidates[review["candidate_id"]]
        validate_candidate(row, review)
        ids=review.get("concept_ids",[])
        if not ids or any(i not in concepts for i in ids):
            raise ValueError("Explicit valid concept IDs required")
        if not all(row.get(k) for k in ("title","author","year","url")) or urlparse(row["url"]).scheme!="https":
            raise ValueError("Incomplete metadata")
        ks=keys(row)
        if not ks or any(k in known for k in ks): continue
        rid="REV-"+hashlib.sha256(repr(ks).encode()).hexdigest()[:20]
        record={"id":rid,"title":row["title"],"author":row["author"],"year":str(row["year"]),"url":row["url"],
                "source_type":review["source_type"],"domain":review["domain"],"verification":"editor-reviewed-metadata",
                "scope":"Editorially reviewed thematic relevance; not page-level evidence",
                "review":review}
        if row.get("doi"): record["doi"]=row["doi"]
        references["records"].append(record)
        known.update(ks)
        for i in set(ids): concepts[i]["bibliography"]["reference_ids"].append(rid)
        accepted.append(rid)
    references["count"]=len(references["records"])
    summary=validate(catalog,references)
    return catalog,references,{"accepted":accepted,**summary}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--discovery",type=Path,required=True)
    p.add_argument("--discovery-sha256",required=True)
    p.add_argument("--reviews",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    def load(p): return json.loads(p.read_text(encoding="utf-8"))
    raw=a.discovery.read_bytes()
    validate_snapshot(raw,a.discovery_sha256)
    c,r,s=stage(load(ROOT/"data/catalog.json"),load(ROOT/"data/references.json"),json.loads(raw),load(a.reviews))
    a.output.mkdir(parents=True,exist_ok=False)
    for name,value in (("catalog.json",c),("references.json",r),("import-report.json",s)):
        (a.output/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(s,ensure_ascii=False))
if __name__=="__main__": main()
