"""Build KEUM knowledge graph and local graph retrieval; no external dependencies."""
import argparse, json, re, math
from pathlib import Path
from collections import Counter, defaultdict
ROOT=Path(__file__).resolve().parents[1]
def read(p): return json.loads((ROOT/p).read_text(encoding="utf-8"))
def tokens(s): return set(re.findall(r"[^\W_]+",s.lower()))
def build():
    nodes={}; edges={}
    def node(i,kind,label,**attrs):
        nodes.setdefault(i,dict(id=i,kind=kind,label=label,**attrs))
        return i
    def edge(a,b,kind,status="registry",**attrs):
        edges[a,b,kind]=dict(source=a,target=b,kind=kind,status=status,**attrs)
    catalog=read("data/catalog.json")
    refs=read("data/references.json")["records"]
    for r in refs: node("ref:"+r["id"],"reference",r["title"],metadata=r)
    for c in catalog:
        i=node("concept:"+str(c["id"]),"concept",c["name"],description=c["description"],bibliography=c["bibliography"])
        k=node("category:"+c["category"],"category",c["category"])
        edge(i,k,"belongs_to")
        for r in c["bibliography"]["reference_ids"]: edge(i,"ref:"+r,"thematic_reference","unverified_claim")
    for g in read("data/entity_geometry_index.json"):
        i="concept:"+str(g["entity_id"])
        for name in [g["primary_geometry"]]+g.get("related_geometry",[]):
            if name: edge(i,node("geometry:"+name,"geometry",name),"geometry_candidate","unverified",confidence=g.get("confidence"))
    for m in read("data/new_concepts_mathematics.json")["records"]:
        i="concept:"+str(m["id"])
        f=node("formula:"+str(m["id"]),"formula",m.get("formula_tex") or m["formal_type"],metadata=m)
        edge(i,f,"formal_encoding","proposed")
    for r in read("reconstruction/results/concept_image_links_581.json")["records"]:
        i="concept:"+str(r["concept_id"])
        for j in set(r.get("image_ids",[])+r.get("candidate_image_ids",[])):
            edge(i,node("image:"+str(j),"image","Image "+str(j)),"image_candidate","unverified")
    paradigms={"ontology":["Космология","Планетарные модели"],"geometry":["Сакральная геометрия","Меркаба и поля","Спирали и вихри"],"energy":["Дыхание и циклы","Матрицы излучения","Пламена и Eukatharista"],"information":["Проекции и голография","ДНК и коды","Коды и Christos"],"anthropology":["Энергетическая анатомия","Тела Hova","Кристаллическое тело","Психологические модели"],"symbolism":["Алхимия и символические соответствия","Коды и Christos"]}
    for p,cs in paradigms.items():
        n=node("paradigm:"+p,"paradigm",p)
        for c in cs: edge("category:"+c,n,"proposed_classification","editorial")
    for e in edges.values():
        if e["source"] not in nodes or e["target"] not in nodes: raise ValueError(e)
    return {"schema":"keum.knowledge_graph.v1","nodes":list(nodes.values()),"edges":list(edges.values()),"policy":"No causal or contradiction claims inferred from thematic links."}
def retrieve(graph,query,k=8):
    q=tokens(query); adj=defaultdict(list); nodes={n["id"]:n for n in graph["nodes"]}
    for e in graph["edges"]:
        adj[e["source"]].append(e);adj[e["target"]].append(e)
    ranked=[]
    for n in nodes.values():
        if n["kind"]!="concept": continue
        t=tokens(n["label"]+" "+n.get("description",""))
        s=len(q&t)/math.sqrt(max(1,len(t)))
        if s: ranked.append((s,n["id"]))
    out=[]
    for score,i in sorted(ranked,reverse=True)[:k]:
        out.append({"score":score,"concept":nodes[i],"neighbors":[{"edge":e,"node":nodes[e["target"] if e["source"]==i else e["source"]]} for e in adj[i]]})
    return {"query":query,"retrieval":"lexical graph expansion; not LLM-generated answer","results":out}
def main():
    p=argparse.ArgumentParser();p.add_argument("--output",default="build/knowledge_graph.json");p.add_argument("--query");a=p.parse_args()
    g=build();o=Path(a.output);o.parent.mkdir(parents=True,exist_ok=True);o.write_text(json.dumps(g,ensure_ascii=False),encoding="utf-8")
    print(json.dumps(retrieve(g,a.query) if a.query else {"nodes":dict(Counter(n["kind"] for n in g["nodes"])),"edges":dict(Counter(e["kind"] for e in g["edges"]))},ensure_ascii=False,indent=2))
if __name__=="__main__":main()
