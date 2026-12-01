from pathlib import Path
from rdflib import Graph
from pyshacl import validate
from knowledge_graph import build
from knowledge_platform import export
out=Path("build/knowledge")
export(build(),out)
g=Graph().parse(out/"graph.ttl",format="turtle")
shapes=Graph().parse("knowledge_service/shapes.ttl",format="turtle")
ok,_,report=validate(g,shacl_graph=shapes)
print(report)
raise SystemExit(0 if ok else 1)
