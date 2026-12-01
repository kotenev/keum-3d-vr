"""Create review-only claim candidates from registry descriptions."""
import json
from pathlib import Path
from knowledge_graph import build
def candidates(g):
    return [{"concept_id":n["id"],"subject":n["label"],"predicate":None,"object":None,"scope":None,"polarity":None,"source_id":None,"raw_text":n.get("description",""),"review_status":"pending","reason":"Requires source passage and normalized proposition"} for n in g["nodes"] if n["kind"]=="concept"]
if __name__=="__main__":
    p=Path("build/knowledge/claim_candidates.json");p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(candidates(build()),ensure_ascii=False,indent=2),encoding="utf-8")
