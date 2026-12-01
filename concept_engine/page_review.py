"""Generate page-level review tasks; never fabricate evidence."""
import json
import argparse
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def queue(catalog, refs):
    lookup={r["id"]:r for r in refs}
    return [{"concept_id":c["id"],"concept":c["name"],"reference_id":rid,
             "title":lookup[rid]["title"],"url":lookup[rid]["url"],
             "edition":None,"page":None,"section":None,"excerpt":None,
             "reviewer":None,"reviewed_at":None,"relation":None,
             "status":"pending_full_text_review"}
            for c in catalog for rid in c["bibliography"]["reference_ids"]]

def validate_review(row):
    if row["status"]!="verified": return False
    required=("edition","page","excerpt","reviewer","reviewed_at","relation")
    if not all(str(row.get(k) or "").strip() for k in required):
        raise ValueError("Verified review lacks evidence")
    if row["relation"] not in ("documents_author_claim","scientific_comparison","supports_claim","contradicts_claim","historical_context"):
        raise ValueError("Unknown evidence relation")
    return True

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output",type=Path,default=ROOT/"build/bibliography/page-review.json")
    a=p.parse_args()
    c=json.loads((ROOT/"data/catalog.json").read_text(encoding="utf-8"))
    r=json.loads((ROOT/"data/references.json").read_text(encoding="utf-8"))["records"]
    rows=queue(c,r)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    if a.output.exists():
        raise SystemExit("Refusing to overwrite an existing review queue")
    a.output.write_text(json.dumps(rows,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"tasks":len(rows),"verified":0}))
if __name__=="__main__": main()
