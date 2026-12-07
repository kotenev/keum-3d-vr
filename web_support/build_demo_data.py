"""Generate finite, source-bound examples for the offline mathematical demos."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "concept_engine"))
from research_graph_dynamics import graph_certificate, rank_certificate
from research_dynamics import evolve_difference


def build():
    kathara_path = ROOT / "vector_engine/graph_exports/kathara.json"
    kathara = json.loads(kathara_path.read_bytes())
    names = [("Путь из пяти узлов", 5, [(i, i + 1) for i in range(4)]),
             ("Цикл из шести узлов", 6, [(i, (i + 1) % 6) for i in range(6)]),
             ("Две несвязанные компоненты", 6, [(0, 1), (1, 2), (3, 4), (4, 5)])]
    graphs = []
    for label, n, edges in names:
        graph = {"nodes": [{"id": str(i)} for i in range(n)],
                 "edges": [{"source": str(i), "target": str(j), "weight": 1}
                           for i, j in edges]}
        graphs.append({"label": label, "certificate": graph_certificate(
            graph, interpret_as_undirected=True)})
    graphs.append({"label": "Kathara: явно выбранная неориентированная модель",
                   "certificate": graph_certificate(kathara, interpret_as_undirected=True)})
    projection = [[int(i == j) for j in range(15)] for i in range(3)]
    cases = [{"initial": .4, "delta_omega": d, "coupling": k, "duration": 12,
              "max_step": .01, "expected": evolve_difference(.4, d, k, 12, .01)}
             for d, k in [(1, 2), (2, 1), (1, 1), (0, 0), (-.5, 1.5)]]
    return {
        "schema": "keum.mathematical-demo-examples.v1",
        "scope": "Conditional finite mathematical models; no empirical or physical approval.",
        "source_sha256": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                          for name in ["concept_engine/research_graph_dynamics.py",
                                       "concept_engine/research_dynamics.py",
                                       "vector_engine/graph_exports/kathara.json"]},
        "diffusion": graphs, "projection": rank_certificate(projection),
        "phase_regression_examples": cases,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    target = ROOT / "demos/examples.json"
    raw = (json.dumps(build(), ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    if args.check:
        if target.read_bytes() != raw:
            raise SystemExit("Mathematical examples are stale")
    else:
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(raw)
    print("Finite mathematical examples checked" if args.check else "Finite mathematical examples generated")


if __name__ == "__main__":
    main()
