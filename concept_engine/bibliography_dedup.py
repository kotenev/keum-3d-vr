"""Read-only work/edition duplicate candidate audit; never merge automatically."""
import argparse
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path
from reconcile_sources import extract_doi

ROOT=Path(__file__).resolve().parents[1]

def normalized(value):
    value=unicodedata.normalize("NFKC",str(value or "")).casefold()
    return " ".join(re.findall(r"[^\W_]+",value,flags=re.UNICODE))

def audit(records):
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
            "work_count_verified":None}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,default=ROOT/"build/bibliography/duplicates.json")
    args=parser.parse_args()
    records=json.loads((ROOT/"data/references.json").read_text(encoding="utf-8"))["records"]
    result=audit(records)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:len(v) if isinstance(v,list) else v for k,v in result.items()}))
if __name__=="__main__": main()
