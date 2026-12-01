"""Export KEUM references without upgrading their verification status."""
import json
from pathlib import Path
import argparse

ROOT = Path(__file__).resolve().parents[1]

def export(records, target):
    target.mkdir(parents=True, exist_ok=True)
    bib, ris, csl = [], [], []
    def tex(s):
        return str(s).replace("\\", r"\textbackslash{}").replace("&", r"\&").replace("%", r"\%").replace("#", r"\#").replace("_", r"\_")
    for r in records:
        article = r["source_type"] == "peer-reviewed"
        book = r["source_type"] in ("book", "textbook", "historical-primary", "historical-secondary", "esoteric-primary")
        kind = "article" if article else "book" if book else "misc"
        fields = {"author":r["author"], "title":r["title"], "year":r["year"], "url":r["url"], "note":r["verification"]}
        if r.get("doi"): fields["doi"] = r["doi"]
        bib.append("@"+kind+"{"+r["id"]+",\n"+",\n".join("  "+k+" = {"+tex(v)+"}" for k,v in fields.items())+"\n}")
        lines = ["TY  - "+("JOUR" if article else "BOOK" if book else "GEN"),"ID  - "+r["id"],"AU  - "+r["author"],"TI  - "+r["title"],"PY  - "+str(r["year"]),"UR  - "+r["url"],"N1  - "+r["verification"]]
        if r.get("doi"): lines.append("DO  - "+r["doi"])
        ris.append("\n".join(lines+["ER  - "]))
        item={"id":r["id"],"type":"article-journal" if article else "book" if book else "document","title":r["title"],"author":[{"literal":r["author"]}],"URL":r["url"],"note":r["verification"]}
        if str(r["year"]).isdigit(): item["issued"]={"date-parts":[[int(r["year"])]]}
        if r.get("doi"): item["DOI"]=r["doi"]
        csl.append(item)
    for name, value in [("keum.bib","\n\n".join(bib)),("keum.ris","\n\n".join(ris)),("keum.csl.json",json.dumps(csl,ensure_ascii=False,indent=2))]:
        (target/name).write_text(value+"\n",encoding="utf-8")

if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--output",type=Path,default=ROOT/"build/bibliography")
    a=p.parse_args()
    export(json.loads((ROOT/"data/references.json").read_text(encoding="utf-8"))["records"],a.output)
