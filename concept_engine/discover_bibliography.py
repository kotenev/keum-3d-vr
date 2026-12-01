"""Discover literature candidates; never promote them to evidence automatically."""
import argparse
import json
import os
import re
import time
import unicodedata
from pathlib import Path
from urllib.parse import urlencode, unquote
if __package__:
    from .reconcile_sources import get_json
else:
    from reconcile_sources import get_json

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
    doi = row.get("doi") or row.get("DOI") or ""
    if not doi and "doi.org/" in row.get("url", ""):
        doi = row["url"].split("doi.org/", 1)[1]
    doi = unquote(doi).lower().removeprefix("https://doi.org/")
    title = normalize(row.get("title", ""))
    year = str(row.get("year", ""))
    return ([("doi", doi)] if doi else []) + ([("title-year", title, year)] if title else [])

def openalex_rows(query, size):
    params = {"search": query, "per_page": size, "select": "id,doi,display_name,publication_year,type,authorships,primary_location"}
    if os.getenv("OPENALEX_API_KEY"):
        params["api_key"] = os.environ["OPENALEX_API_KEY"]
    data = get_json("https://api.openalex.org/works?" + urlencode(params))
    if "_error" in data:
        return [], "OpenAlex lookup failed"
    rows = []
    for w in data.get("results", []):
        rows.append({"title":w.get("display_name"),"year":w.get("publication_year"),"doi":w.get("doi"),"url":w.get("doi") or w.get("id"),"type":w.get("type"),"author":"; ".join(a.get("author",{}).get("display_name","") for a in w.get("authorships",[])), "provider":"openalex"})
    return rows, None

def crossref_rows(query, size):
    data = get_json("https://api.crossref.org/works?" + urlencode({"query.bibliographic":query,"rows":size}))
    if "_error" in data:
        return [], "Crossref lookup failed"
    rows=[]
    for w in data.get("message",{}).get("items",[]):
        year=(w.get("issued",{}).get("date-parts") or [[None]])[0][0]
        rows.append({"title":(w.get("title") or [""])[0],"year":year,"doi":w.get("DOI"),"url":w.get("URL"),"type":w.get("type"),"author":"; ".join(" ".join(filter(None,[a.get("given"),a.get("family")])) for a in w.get("author",[])), "provider":"crossref"})
    return rows,None

def discover(catalog, refs, online=False, size=20, pause=0.5):
    known={k for r in refs for k in keys(r)}
    found={}
    index={}
    errors=[]
    coverage={c["category"]:[] for c in catalog}
    for category, queries in TOPICS.items():
        for query in queries:
            if not online: continue
            for provider in (openalex_rows,crossref_rows):
                rows,error=provider(query,size)
                if error: errors.append({"category":category,"query":query,"error":error})
                for row in rows:
                    if not row.get("title") or not row.get("url"): continue
                    ks=keys(row)
                    if any(k in known for k in ks): continue
                    existing=next((index[k] for k in ks if k in index),None)
                    if existing is None:
                        existing="candidate-%05d"%(len(found)+1)
                        found[existing]={**row,"id":existing,"categories":[],"queries":[],"status":"manual_review_required","relation":"category_search_candidate_not_claim_evidence"}
                    for k in ks: index[k]=existing
                    item=found[existing]
                    if category not in item["categories"]: item["categories"].append(category)
                    if query not in item["queries"]: item["queries"].append(query)
                    if existing not in coverage.setdefault(category, []): coverage[category].append(existing)
                time.sleep(pause)
    return {"schema":"keum.discovery.v1","mode":"online" if online else "offline","candidate_count":len(found),"errors":errors,"candidates":list(found.values()),"concept_queue":[{"id":c["id"],"name":c["name"],"candidate_ids":coverage[c["category"]],"status":"manual_review_required"} for c in catalog]}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--online",action="store_true")
    p.add_argument("--size",type=int,default=20,choices=range(1,51))
    p.add_argument("--output",type=Path,default=ROOT/"build/bibliography/discovery.json")
    a=p.parse_args()
    c=json.loads((ROOT/"data/catalog.json").read_text(encoding="utf-8"))
    r=json.loads((ROOT/"data/references.json").read_text(encoding="utf-8"))["records"]
    report=discover(c,r,a.online,a.size)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"candidate_count":report["candidate_count"],"errors":len(report["errors"]),"concepts":len(report["concept_queue"])}))

if __name__=="__main__": main()
