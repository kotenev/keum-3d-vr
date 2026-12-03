"""Read-only work/edition duplicate candidate audit; never merge automatically."""
import argparse
import json
import re
import unicodedata
from itertools import combinations
from collections import defaultdict
from pathlib import Path
from reconcile_sources import extract_doi

ROOT=Path(__file__).resolve().parents[1]

def normalized(value):
    value=unicodedata.normalize("NFKC",str(value or "")).casefold()
    return " ".join(re.findall(r"[^\W_]+",value,flags=re.UNICODE))

def isbn13(value):
    """Validate ISBN checksum and normalize ISBN-10 to ISBN-13."""
    x=re.sub(r"[^0-9Xx]","",str(value or "")).upper()
    if len(x)==10 and x[:9].isdigit() and (x[-1].isdigit() or x[-1]=="X"):
        if sum((10-i)*(10 if c=="X" else int(c)) for i,c in enumerate(x))%11:
            return None
        x="978"+x[:9]
        x+=str((-sum(int(c)*(1 if i%2==0 else 3) for i,c in enumerate(x)))%10)
    if len(x)==13 and x.isdigit() and x.startswith(("978","979")):
        if sum(int(c)*(1 if i%2==0 else 3) for i,c in enumerate(x))%10==0:
            return x
    return None

def identity_audit(records, decisions=()):
    """Evidence-backed equivalence; reject inconsistent transitive merges."""
    lookup={r["id"]:r for r in records}
    if len(lookup)!=len(records): raise ValueError("Duplicate record IDs")
    parent={i:i for i in lookup}
    def root(i):
        while parent[i]!=i: i=parent[i]
        return i
    distinct=set()
    approved=[]
    for d in decisions:
        a,b=d["left"],d["right"]
        if a not in lookup or b not in lookup or a==b: raise ValueError("Invalid identity pair")
        if not d.get("evidence_urls") or not d.get("reason") or not d.get("reviewed_at"):
            raise ValueError("Identity decision requires evidence and review date")
        if d["relation"]=="distinct_work": distinct.add(frozenset((a,b)))
        elif d["relation"] in ("same_work","same_manifestation"): approved.append(d)
        else: raise ValueError("Unknown identity relation")
    edges=[]
    conflicts=[]
    def merge(a,b,reason,level):
        ra,rb=root(a),root(b)
        if ra!=rb:
            left=[i for i in parent if root(i)==ra]
            right=[i for i in parent if root(i)==rb]
            if any(frozenset((x,y)) in distinct for x in left for y in right):
                conflicts.append({"left":a,"right":b,"reason":"conflicting distinct-work decision"})
                return
            parent[max(ra,rb)]=min(ra,rb)
        edges.append({"left":a,"right":b,"basis":reason,"level":level})
    for a,b in combinations(sorted(lookup),2):
        x,y=lookup[a],lookup[b]
        dx,dy=extract_doi(x),extract_doi(y)
        ix,iy=isbn13(x.get("isbn")),isbn13(y.get("isbn"))
        if dx and dx==dy:
            if normalized(x.get("title")) and normalized(y.get("title")) and normalized(x.get("title"))!=normalized(y.get("title")):
                conflicts.append({"left":a,"right":b,"reason":"same DOI with differing titles; review required"})
            else: merge(a,b,"same DOI","manifestation")
        elif ix and ix==iy:
            if dx and dy and dx!=dy:
                conflicts.append({"left":a,"right":b,"reason":"same ISBN with different DOIs; review required"})
            elif normalized(x.get("title"))==normalized(y.get("title")) and normalized(x.get("author"))==normalized(y.get("author")):
                merge(a,b,"same checksum-valid ISBN","manifestation")
            else: conflicts.append({"left":a,"right":b,"reason":"ISBN metadata disagreement"})
    for d in approved:
        merge(d["left"],d["right"],d,"manifestation" if d["relation"]=="same_manifestation" else "work")
    groups=defaultdict(list)
    for i in sorted(parent): groups[root(i)].append(i)
    return {"work_groups":[{"work_id":"work:"+k,"reference_ids":v} for k,v in sorted(groups.items())],
            "identity_edges":edges,"conflicts":conflicts,
            "distinct_work_decisions":[sorted(x) for x in sorted(distinct,key=lambda x:sorted(x))],
            "provisional_work_count":len(groups),
            "work_count_verified":None,
            "policy":"Counts collapse only accepted identity edges; singleton works are not independently verified. No record deletion."}

def audit(records, decisions=()):
    doi_groups=defaultdict(list)
    work_groups=defaultdict(list)
    edition_groups=defaultdict(list)
    for row in records:
        rid=row["id"]
        doi=extract_doi(row)
        if doi: doi_groups[doi].append(rid)
        title,author=normalized(row.get("title")),normalized(row.get("author"))
        if title and author:
            work_groups[(title,author)].append(rid)
            edition_groups[(title,author,normalized(row.get("year")))].append(rid)
    def groups(index):
        return [{"key":key,"reference_ids":ids} for key,ids in sorted(index.items()) if len(ids)>1]
    return {"schema":"keum.bibliography.duplicates.v1",
            "policy":"Candidates only; preserve original IDs, editions and provenance. No automatic merging.",
            "record_count":len(records),"unique_doi_count":len(doi_groups),
            "doi_duplicate_groups":groups(doi_groups),
            "same_title_author_candidates":groups(work_groups),
            "same_title_author_year_candidates":groups(edition_groups),
            "unresolved_metadata_ids":[r["id"] for r in records if r.get("verification") in ("bibliographic-search","bibliographic-pointer")],
            "work_count_verified":None,
            "identity":identity_audit(records,decisions)}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,default=ROOT/"build/bibliography/duplicates.json")
    args=parser.parse_args()
    records=json.loads((ROOT/"data/references.json").read_text(encoding="utf-8"))["records"]
    decision_path=ROOT/"data/bibliography_identity_decisions.json"
    decisions=json.loads(decision_path.read_text(encoding="utf-8"))["decisions"] if decision_path.exists() else []
    result=audit(records,decisions)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:len(v) if isinstance(v,list) else v for k,v in result.items()}))
if __name__=="__main__": main()
