"""Export KEUM references without upgrading their verification status."""
import json
from pathlib import Path
import argparse
import re

if __package__:
    from .bibliography_dedup import doi_values
else:
    from bibliography_dedup import doi_values

ROOT = Path(__file__).resolve().parents[1]

def publication_kind(record):
    typ = record.get("publication_type", "")
    source = record.get("source_type", "")
    if typ == "book-chapter" or "chapter" in source:
        return "chapter"
    if typ == "journal-article" or source == "peer-reviewed" or source.endswith("-article"):
        return "article"
    if typ in ("book", "monograph", "edited-book", "reference-book") or source.endswith("-book") or source in ("book", "textbook", "historical-primary", "historical-secondary", "esoteric-primary"):
        return "book"
    return "document"


def names(value):
    # Keep names as supplied, without guessing family names or changing order.
    return [name.strip() for name in str(value or "").split(";") if name.strip()]

def export(records, target):
    target.mkdir(parents=True, exist_ok=True)
    bib, ris, csl = [], [], []
    def tex(s):
        escapes = {"\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "&": r"\&", "%": r"\%", "#": r"\#", "_": r"\_", "$": r"\$", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}
        return "".join(escapes.get(c, c) for c in str(s))
    for r in records:
        # Use the same identifier extraction as the identity audit. Older
        # canonical records sometimes store a DOI only in the resolver URL.
        # An export must not silently choose between conflicting identifiers.
        dois = doi_values(r)
        if len(dois) > 1:
            raise ValueError("Conflicting DOI fields for " + r["id"])
        doi = dois[0] if dois else None
        kind = publication_kind(r)
        author_role = "editor" if r.get("contributor_role") == "editor" else "author"
        contributors = names(r.get(author_role, r.get("author", "")))
        container = r.get("container_title") or r.get("journal") or r.get("booktitle")
        fields = {author_role: " and ".join(contributors), "title":r["title"], "year":r["year"], "url":r["url"], "note":r["verification"]}
        if doi: fields["doi"] = doi
        if container and kind in ("article", "chapter"):
            fields["journal" if kind == "article" else "booktitle"] = container
        for key in ("publisher", "pages", "volume", "edition"):
            if r.get(key): fields[key] = r[key]
        if r.get("issue"): fields["number"] = r["issue"]
        if isinstance(r.get("isbn"), str): fields["isbn"] = r["isbn"]
        bib_kind = {"article": "article", "chapter": "incollection", "book": "book", "document": "misc"}[kind]
        bib.append("@"+bib_kind+"{"+r["id"]+",\n"+",\n".join("  "+k+" = {"+tex(v)+"}" for k,v in fields.items())+"\n}")
        lines = ["TY  - "+{"article":"JOUR", "chapter":"CHAP", "book":"BOOK", "document":"GEN"}[kind],"ID  - "+r["id"]]
        lines.extend(("A2  - " if author_role == "editor" else "AU  - ") + name for name in contributors)
        lines.extend(["TI  - "+r["title"],"PY  - "+str(r["year"]),"UR  - "+r["url"],"N1  - "+r["verification"]])
        if doi: lines.append("DO  - "+doi)
        if container: lines.append("T2  - " + container)
        for key, tag in (("publisher", "PB"), ("volume", "VL"), ("issue", "IS"), ("edition", "ET")):
            if r.get(key): lines.append(tag + "  - " + str(r[key]))
        if r.get("pages"):
            page_range = re.fullmatch(r"\s*(\d+)\s*[-–—]\s*(\d+)\s*", str(r["pages"]))
            lines.append("SP  - " + (page_range.group(1) if page_range else str(r["pages"])))
            if page_range: lines.append("EP  - " + page_range.group(2))
        ris.append("\n".join(lines+["ER  - "]))
        item={"id":r["id"],"type":"article-journal" if kind == "article" else kind,"title":r["title"],author_role:[{"literal":name} for name in contributors],"URL":r["url"],"note":r["verification"]}
        if str(r["year"]).isdigit(): item["issued"]={"date-parts":[[int(r["year"])]]}
        if doi: item["DOI"]=doi
        if container: item["container-title"] = container
        for key, target_key in (("publisher", "publisher"), ("pages", "page"), ("volume", "volume"), ("issue", "issue"), ("edition", "edition")):
            if r.get(key): item[target_key] = r[key]
        if isinstance(r.get("isbn"), str): item["ISBN"] = r["isbn"]
        csl.append(item)
    for name, value in [("keum.bib","\n\n".join(bib)),("keum.ris","\n\n".join(ris)),("keum.csl.json",json.dumps(csl,ensure_ascii=False,indent=2))]:
        (target/name).write_text(value+"\n",encoding="utf-8")

if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--output",type=Path,default=ROOT/"build/bibliography")
    a=p.parse_args()
    export(json.loads((ROOT/"data/references.json").read_text(encoding="utf-8"))["records"],a.output)
