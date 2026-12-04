"""Exact certificates for explicitly assumed graph diffusion and observations.

This module implements a research model; the viewer still animates procedural
geometry. Graph edges/weights become undirected diffusion coefficients only
after an explicit modelling choice. Rational arithmetic certifies the supplied
finite matrices, not physical provenance or the universal theorems in the note.
"""
from __future__ import annotations

import argparse
from decimal import Decimal
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path


def rational(value):
    """Interpret finite decimal input exactly; a float's printed decimal is used."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal, Fraction)):
        raise ValueError("A coefficient must be an integer, rational string, or finite decimal")
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Nonfinite coefficients are not allowed")
        value = str(value)
    try:
        return Fraction(value)
    except (ValueError, ZeroDivisionError, OverflowError) as exc:
        raise ValueError("Invalid rational coefficient") from exc


def matrix(value):
    if not isinstance(value, (list, tuple)) or not value:
        raise ValueError("A matrix needs at least one row")
    if any(not isinstance(row, (list, tuple)) or not row for row in value):
        raise ValueError("A matrix needs nonempty rows")
    width = len(value[0])
    if any(len(row) != width for row in value):
        raise ValueError("A matrix must be rectangular")
    return [[rational(x) for x in row] for row in value]


def identity(n):
    if type(n) is not int or n < 1:
        raise ValueError("Dimension must be a positive integer")
    return [[Fraction(int(i == j)) for j in range(n)] for i in range(n)]


def multiply(left, right):
    left, right = matrix(left), matrix(right)
    if len(left[0]) != len(right):
        raise ValueError("Matrix dimensions do not match")
    return [[sum(a * b for a, b in zip(row, col)) for col in zip(*right)] for row in left]


def matvec(mat, vector):
    mat = matrix(mat)
    if not isinstance(vector, (list, tuple)) or len(vector) != len(mat[0]):
        raise ValueError("Vector dimension does not match the matrix")
    vector = [rational(x) for x in vector]
    return [sum(a * b for a, b in zip(row, vector)) for row in mat]


def encoded(value):
    if isinstance(value, Fraction):
        return str(value)
    if isinstance(value, dict):
        return {key: encoded(child) for key, child in value.items()}
    if isinstance(value, (list, tuple)):
        return [encoded(child) for child in value]
    return value


def _apply_operation(rows, operation):
    """Replay only invertible elementary row operations, with strict indices."""
    if not isinstance(operation, dict):
        raise ValueError("A row operation must be an object")
    n = len(rows)
    def index(key):
        value = operation.get(key)
        if type(value) is not int or not 0 <= value < n:
            raise ValueError("Invalid row operation index")
        return value
    kind = operation.get("kind")
    if kind == "swap":
        i, j = index("i"), index("j")
        rows[i], rows[j] = rows[j], rows[i]
    elif kind == "scale":
        i, factor = index("i"), rational(operation.get("factor"))
        if not factor:
            raise ValueError("Scaling by zero is not an invertible operation")
        rows[i] = [factor * x for x in rows[i]]
    elif kind == "add":
        i, j, factor = index("i"), index("j"), rational(operation.get("factor"))
        if i == j:
            raise ValueError("A row addition needs two different rows")
        rows[i] = [a + factor * b for a, b in zip(rows[i], rows[j])]
    else:
        raise ValueError("Unknown row operation")


def rank_certificate(values):
    """Return exact RREF and an independently replayable elementary-operation log."""
    original = matrix(values)
    rows = [row[:] for row in original]
    operations, pivots = [], []
    next_row = 0
    def apply(operation):
        _apply_operation(rows, operation)
        operations.append(operation)
    for col in range(len(rows[0])):
        pivot = next((i for i in range(next_row, len(rows)) if rows[i][col]), None)
        if pivot is None:
            continue
        if pivot != next_row:
            apply({"kind": "swap", "i": next_row, "j": pivot})
        if rows[next_row][col] != 1:
            apply({"kind": "scale", "i": next_row, "factor": 1 / rows[next_row][col]})
        for i in range(len(rows)):
            if i != next_row and rows[i][col]:
                apply({"kind": "add", "i": i, "j": next_row, "factor": -rows[i][col]})
        pivots.append(col)
        next_row += 1
        if next_row == len(rows):
            break
    free = [j for j in range(len(rows[0])) if j not in pivots]
    kernel = []
    for col in free:
        vector = [Fraction(0)] * len(rows[0])
        vector[col] = Fraction(1)
        for i, pivot in enumerate(pivots):
            vector[pivot] = -rows[i][col]
        kernel.append(vector)
    result = encoded({
        "schema": "keum.research.rational-rank-certificate.v1",
        "matrix": original, "row_operations": operations, "rref": rows,
        "pivot_columns": pivots, "rank": len(pivots),
        "nullity": len(free), "kernel_basis": kernel,
        "scope": "Exact rank of this finite rational matrix only",
        "semantic_proof_verified": False,
    })
    verify_rank_certificate(result)
    return result


def verify_rank_certificate(certificate):
    """Verify rank without trusting a claimed rank or recomputing elimination."""
    if not isinstance(certificate, dict) or certificate.get("schema") != "keum.research.rational-rank-certificate.v1":
        raise ValueError("Unsupported rank certificate")
    original = matrix(certificate.get("matrix"))
    rows = [row[:] for row in original]
    operations = certificate.get("row_operations")
    if not isinstance(operations, list):
        raise ValueError("A certificate requires row operations")
    for operation in operations:
        _apply_operation(rows, operation)
    if rows != matrix(certificate.get("rref")):
        raise ValueError("Row operation replay does not equal the claimed RREF")
    pivots, zero_seen = [], False
    for i, row in enumerate(rows):
        pivot = next((j for j, value in enumerate(row) if value), None)
        if pivot is None:
            zero_seen = True
            continue
        if zero_seen or (pivots and pivot <= pivots[-1]) or row[pivot] != 1:
            raise ValueError("Claimed reduced matrix is not in RREF")
        if any(rows[k][pivot] for k in range(len(rows)) if k != i):
            raise ValueError("A pivot column is not reduced")
        pivots.append(pivot)
    width = len(rows[0])
    stated_pivots = certificate.get("pivot_columns")
    if (not isinstance(stated_pivots, list) or any(type(i) is not int for i in stated_pivots) or
            stated_pivots != pivots or
            type(certificate.get("rank")) is not int or certificate["rank"] != len(pivots) or
            type(certificate.get("nullity")) is not int or certificate["nullity"] != width - len(pivots)):
        raise ValueError("The stated rank or nullity does not match RREF")
    if certificate.get("semantic_proof_verified") is not False:
        raise ValueError("A finite rank certificate cannot certify semantic or physical truth")
    free = [j for j in range(width) if j not in pivots]
    kernel = certificate.get("kernel_basis")
    if not isinstance(kernel, list) or len(kernel) != len(free):
        raise ValueError("The kernel basis has the wrong size")
    for number, vector in enumerate(kernel):
        if any(matvec(original, vector)):
            raise ValueError("A claimed kernel vector is not in the kernel")
        if [rational(vector[j]) for j in free] != [Fraction(int(i == number)) for i in range(len(free))]:
            raise ValueError("The kernel vectors do not have the certified free coordinates")
    return True


def undirected_laplacian(graph, *, interpret_as_undirected=False):
    """Interpret each listed edge once; parallel/reciprocal rows add weights.

    Direction has no physical meaning in this research adapter. Requiring an
    explicit opt-in prevents a directed or semantic graph being silently changed.
    """
    if interpret_as_undirected is not True:
        raise ValueError("An explicit undirected modelling interpretation is required")
    if not isinstance(graph, dict):
        raise ValueError("A graph must be an object")
    nodes, edges = graph.get("nodes"), graph.get("edges")
    if not isinstance(nodes, list) or not nodes or not isinstance(edges, list):
        raise ValueError("A graph requires nonempty nodes and an edge list")
    ids = [row.get("id") if isinstance(row, dict) else None for row in nodes]
    if any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids):
        raise ValueError("Node IDs must be unique nonempty strings")
    positions = {node: i for i, node in enumerate(ids)}
    weights = [[Fraction(0) for _ in ids] for _ in ids]
    edge_rows, seen, parallel = [], set(), 0
    for row in edges:
        if not isinstance(row, dict):
            raise ValueError("Each edge must be an object")
        a, b = row.get("source"), row.get("target")
        if not isinstance(a, str) or not isinstance(b, str) or a not in positions or b not in positions or a == b:
            raise ValueError("Edges must join two different known nodes")
        w = rational(row.get("weight", 1))
        if w < 0:
            raise ValueError("Diffusion coefficients must be nonnegative")
        i, j = positions[a], positions[b]
        pair = tuple(sorted((i, j)))
        parallel += int(pair in seen)
        seen.add(pair)
        weights[i][j] += w
        weights[j][i] += w
        edge_rows.append((i, j, w))
    degrees = [sum(row) for row in weights]
    laplacian = [[degrees[i] if i == j else -weights[i][j] for j in range(len(ids))] for i in range(len(ids))]
    remaining, components = set(range(len(ids))), []
    while remaining:
        todo, component = [min(remaining)], []
        while todo:
            i = todo.pop()
            if i not in remaining:
                continue
            remaining.remove(i)
            component.append(i)
            todo.extend(j for j in remaining if weights[i][j] > 0)
        components.append(sorted(component))
    return {"node_ids": ids, "edges": edge_rows, "weights": weights, "degrees": degrees,
            "laplacian": laplacian, "components": components, "parallel_edge_rows": parallel}


def euler_transition(laplacian, step):
    laplacian, step = matrix(laplacian), rational(step)
    n = len(laplacian)
    if any(len(row) != n for row in laplacian) or step < 0:
        raise ValueError("Euler needs a square Laplacian and a nonnegative step")
    if (any(sum(row) for row in laplacian) or
            any(laplacian[i][j] != laplacian[j][i] for i in range(n) for j in range(n)) or
            any(laplacian[i][j] > 0 for i in range(n) for j in range(n) if i != j)):
        raise ValueError("Expected a symmetric combinatorial diffusion Laplacian")
    return [[Fraction(int(i == j)) - step * laplacian[i][j] for j in range(n)] for i in range(n)]


def diffuse_exact(laplacian, initial, *, step, iterations):
    """Advance the assumed model; reject a step that permits negative mass."""
    if type(iterations) is not int or iterations < 0:
        raise ValueError("Iterations must be a nonnegative integer")
    transition = euler_transition(laplacian, step)
    if any(value < 0 for row in transition for value in row):
        raise ValueError("The step exceeds the exact nonnegativity bound 1/d_max")
    state = [rational(x) for x in initial]
    if len(state) != len(transition) or any(x < 0 for x in state):
        raise ValueError("Initial mass must have the right dimension and be nonnegative")
    for _ in range(iterations):
        state = matvec(transition, state)
    return state


def graph_certificate(graph, *, interpret_as_undirected=False, step=None):
    model = undirected_laplacian(graph, interpret_as_undirected=interpret_as_undirected)
    laplacian, n = model["laplacian"], len(model["node_ids"])
    factorized = [[Fraction(0) for _ in range(n)] for _ in range(n)]
    # Each edge contributes w (e_i-e_j)(e_i-e_j)^T. This is a coefficient
    # identity for the whole quadratic form, not a few sampled vectors.
    for i, j, w in model["edges"]:
        factorized[i][i] += w
        factorized[j][j] += w
        factorized[i][j] -= w
        factorized[j][i] -= w
    max_degree = max(model["degrees"])
    limit = 1 / max_degree if max_degree else None
    selected = rational(step) if step is not None else (limit / 2 if limit is not None else Fraction(1))
    transition = euler_transition(laplacian, selected)
    rank = rank_certificate(laplacian)
    initial = [Fraction(1)] + [Fraction(0)] * (n - 1)
    safe = all(value >= 0 for row in transition for value in row)
    witness = None
    if not safe:
        i = next(i for i in range(n) if transition[i][i] < 0)
        vector = [Fraction(int(j == i)) for j in range(n)]
        witness = {"initial": vector, "after_one_step": matvec(transition, vector), "negative_component": i}
    return encoded({
        "schema": "keum.research.graph-certificate.v1",
        "interpretation": "Each listed edge is an undirected interaction; weights are assumed coefficients, not measurements",
        "node_ids": model["node_ids"], "components": [[model["node_ids"][i] for i in c] for c in model["components"]],
        "edge_rows": model["edges"], "parallel_edge_rows_added": model["parallel_edge_rows"],
        "weights": model["weights"], "laplacian": laplacian,
        "factorized_laplacian": factorized,
        "factorization_verified": factorized == laplacian,
        "mass_conservation_verified": all(sum(row) == 0 for row in zip(*laplacian)),
        "rank_certificate": rank, "rank_equals_nodes_minus_components": rank["rank"] == n - len(model["components"]),
        "euler": {"step": selected, "max_degree": max_degree,
            "positivity_step_upper_bound": limit, "no_bound_needed_if_no_edges": max_degree == 0,
            "transition": transition, "preserves_nonnegative_mass": safe,
            "strict_bound_for_nontrivial_graph": limit is not None and 0 < selected < limit,
            "counterexample_if_unsafe": witness,
            "illustrative_initial": initial,
            "after_8_steps": diffuse_exact(laplacian, initial, step=selected, iterations=8) if safe else None},
        "physical_validity_established": False, "finite_checks_are_universal_proof": False,
        "canonical_records_changed": False,
    })


def observation_certificate(transition, sensors, *, steps):
    """Exact finite observability of x[k+1]=A*x[k], y[k]=C*x[k]."""
    transition, sensors = matrix(transition), matrix(sensors)
    n = len(transition)
    if any(len(row) != n for row in transition) or len(sensors[0]) != n:
        raise ValueError("Transition and sensor dimensions do not match")
    if type(steps) is not int or steps < 1:
        raise ValueError("Observation steps must be a positive integer")
    power, stacked = identity(n), []
    for _ in range(steps):
        stacked.extend(multiply(sensors, power))
        power = multiply(power, transition)
    result = rank_certificate(stacked)
    return {"schema": "keum.research.observation-certificate.v1",
            "transition": encoded(transition), "sensors": encoded(sensors), "steps": steps,
            "rank_certificate": result, "unique_initial_state_under_model": result["rank"] == n,
            "unobservable_dimensions": result["nullity"], "physical_validity_established": False}


def finite_checks():
    path = {"nodes": [{"id": str(i)} for i in range(3)],
            "edges": [{"source": "0", "target": "1"}, {"source": "1", "target": "2"}]}
    graph = graph_certificate(path, interpret_as_undirected=True, step="1/4")
    transition = graph["euler"]["transition"]
    endpoint = observation_certificate(transition, [[1, 0, 0]], steps=3)
    center = observation_certificate(transition, [[0, 1, 0]], steps=3)
    projection = identity(15)[:3]
    projection_rank = rank_certificate(projection)
    five_views = rank_certificate(identity(15))
    repeated = rank_certificate(projection * 5)
    checks = {
        "path_factorization": graph["factorization_verified"],
        "path_rank": graph["rank_certificate"]["rank"] == 2,
        "endpoint_observable": endpoint["unique_initial_state_under_model"],
        "center_hidden_mode": center["unobservable_dimensions"] == 1,
        "single_15d_projection_nullity_12": projection_rank["nullity"] == 12,
        "five_complementary_views_rank_15": five_views["rank"] == 15,
        "five_repeated_views_rank_3": repeated["rank"] == 3,
    }
    return {"schema": "keum.research.graph-checks.v1", "checks": checks,
            "all_finite_checks_pass": all(checks.values()), "graph": graph,
            "projection_15d": projection_rank, "five_complementary_views": five_views,
            "five_repeated_views": repeated, "endpoint_observation": endpoint, "center_observation": center,
            "finite_checks_are_universal_proof": False, "semantic_proof_verified": False,
            "canonical_records_changed": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, help="A KEUM graph/concept JSON with nodes and edges")
    parser.add_argument("--interpret-undirected", action="store_true", help="Explicitly assume listed edges are undirected interactions")
    parser.add_argument("--step", help="Exact Euler step, e.g. 1/100; default 1/(2*d_max)")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.graph:
            raw = args.graph.read_bytes()
            def no_constant(value):
                raise ValueError("Nonfinite JSON number: " + value)
            def unique_object(pairs):
                result = {}
                for key, value in pairs:
                    if key in result:
                        raise ValueError("Duplicate JSON key: " + key)
                    result[key] = value
                return result
            graph = json.loads(raw, parse_float=Decimal, parse_constant=no_constant, object_pairs_hook=unique_object)
            report = graph_certificate(graph, interpret_as_undirected=args.interpret_undirected, step=args.step)
            report["input_file_sha256"] = hashlib.sha256(raw).hexdigest()
        else:
            if args.step is not None or args.interpret_undirected:
                raise ValueError("--step and --interpret-undirected require --graph")
            report = finite_checks()
        text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            if args.graph and args.output.resolve() == args.graph.resolve():
                raise ValueError("Output must not overwrite the input graph")
            if args.output.exists():
                try:
                    previous = json.loads(args.output.read_text(encoding="utf-8"))
                except (ValueError, UnicodeError) as exc:
                    raise ValueError("Refusing to overwrite an existing non-report file") from exc
                if not isinstance(previous, dict) or previous.get("schema") not in {
                        "keum.research.graph-certificate.v1", "keum.research.graph-checks.v1"}:
                    raise ValueError("Refusing to overwrite an existing file that is not a graph research report")
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text, encoding="utf-8")
            print(json.dumps({"status": "written", "output": str(args.output), "canonical_records_changed": False}))
        else:
            print(text, end="")
        return 0
    except (ValueError, OSError, TypeError) as exc:
        print(json.dumps({"status": "invalid_input", "error": str(exc), "canonical_records_changed": False}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
