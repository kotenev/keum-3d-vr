"""Independent examples and hostile certificate cases for graph research."""
import copy
from contextlib import redirect_stdout
from fractions import Fraction as F
import io
import json
from pathlib import Path
import tempfile
import unittest

try:
    from concept_engine import research_graph_dynamics as r
except ImportError:
    import research_graph_dynamics as r


def graph(n, edges):
    return {"nodes": [{"id": str(i)} for i in range(n)],
            "edges": [{"source": str(a), "target": str(b), "weight": w} for a, b, w in edges]}


class GraphDiffusionTests(unittest.TestCase):
    def test_weighted_path_exact_factorization_rank_and_component_limit(self):
        g = graph(4, [(0, 1, "1/2"), (1, 2, "3/2")])
        c = r.graph_certificate(g, interpret_as_undirected=True)
        self.assertEqual(r.matrix(c["laplacian"]), [
            [F(1, 2), F(-1, 2), 0, 0],
            [F(-1, 2), 2, F(-3, 2), 0],
            [0, F(-3, 2), F(3, 2), 0], [0, 0, 0, 0]])
        self.assertTrue(c["factorization_verified"])
        self.assertEqual(c["components"], [["0", "1", "2"], ["3"]])
        self.assertEqual(c["rank_certificate"]["rank"], 2)
        self.assertEqual(c["euler"]["positivity_step_upper_bound"], "1/2")
        state = r.diffuse_exact(c["laplacian"], [6, 0, 0, 7], step="1/4", iterations=60)
        self.assertEqual(sum(state[:3]), 6)
        self.assertEqual(state[3], 7)
        self.assertTrue(all(abs(float(x) - 2) < 1e-4 for x in state[:3]))

    def test_boundary_can_preserve_mass_without_converging(self):
        c = r.graph_certificate(graph(2, [(0, 1, 1)]), interpret_as_undirected=True, step=1)
        self.assertTrue(c["euler"]["preserves_nonnegative_mass"])
        self.assertFalse(c["euler"]["strict_bound_for_nontrivial_graph"])
        self.assertEqual(r.diffuse_exact(c["laplacian"], [1, 0], step=1, iterations=1), [0, 1])
        self.assertEqual(r.diffuse_exact(c["laplacian"], [1, 0], step=1, iterations=2), [1, 0])

    def test_positivity_bound_has_explicit_negative_witness(self):
        # Star eigenvalues are 0,1,1,4. h=2/5 is below the l2 stability
        # limit 1/2 but above the positivity limit 1/3.
        g = graph(4, [(0, 1, 1), (0, 2, 1), (0, 3, 1)])
        c = r.graph_certificate(g, interpret_as_undirected=True, step="2/5")
        self.assertEqual(c["euler"]["positivity_step_upper_bound"], "1/3")
        self.assertFalse(c["euler"]["preserves_nonnegative_mass"])
        witness = c["euler"]["counterexample_if_unsafe"]
        self.assertEqual(witness["initial"], ["1", "0", "0", "0"])
        self.assertEqual(witness["after_one_step"], ["-1/5", "2/5", "2/5", "2/5"])
        with self.assertRaises(ValueError):
            r.diffuse_exact(c["laplacian"], [1, 0, 0, 0], step="2/5", iterations=1)

    def test_isolated_nodes_and_zero_edges_have_no_step_bound(self):
        c = r.graph_certificate(graph(2, [(0, 1, 0)]), interpret_as_undirected=True, step=100)
        self.assertIsNone(c["euler"]["positivity_step_upper_bound"])
        self.assertTrue(c["euler"]["no_bound_needed_if_no_edges"])
        self.assertEqual(c["rank_certificate"]["rank"], 0)
        self.assertEqual(c["components"], [["0"], ["1"]])
        self.assertEqual(r.diffuse_exact(c["laplacian"], [3, 5], step=100, iterations=2), [3, 5])

    def test_parallel_rows_add_with_explicit_count(self):
        c = r.graph_certificate(graph(2, [(0, 1, "1/2"), (1, 0, "1/3")]), interpret_as_undirected=True)
        self.assertEqual(c["parallel_edge_rows_added"], 1)
        self.assertEqual(c["laplacian"][0][0], "5/6")

    def test_refuse_silent_direction_change_and_bad_graph(self):
        with self.assertRaises(ValueError):
            r.graph_certificate(graph(2, [(0, 1, 1)]))
        for g in [graph(2, [(0, 1, -1)]), graph(1, [(0, 0, 1)]),
                  graph(2, [(0, 3, 1)]), graph(2, [(0, 1, float("nan"))]),
                  {"nodes": [{"id": "x"}, {"id": "x"}], "edges": []}]:
            with self.subTest(g=g), self.assertRaises(ValueError):
                r.graph_certificate(g, interpret_as_undirected=True)

    def test_euler_rejects_non_laplacian_or_negative_step(self):
        for lap, step in [([[1, -1], [0, 0]], 1), ([[0, 1], [1, 0]], 1),
                          ([[1, -1], [-1, 1]], -1), ([[1, 2]], 1)]:
            with self.subTest(lap=lap), self.assertRaises(ValueError):
                r.euler_transition(lap, step)


class RankAndObservationTests(unittest.TestCase):
    def test_rectangular_exact_rank_with_fractional_dependence(self):
        c = r.rank_certificate([[1, "1/3", 2], [2, "2/3", 4]])
        self.assertEqual(c["rank"], 1)
        self.assertEqual(c["nullity"], 2)
        self.assertEqual(c["kernel_basis"], [["-1/3", "1", "0"], ["-2", "0", "1"]])
        self.assertTrue(r.verify_rank_certificate(c))

    def test_tiny_exact_pivot_is_not_dropped_as_numerical_zero(self):
        c = r.rank_certificate([[1, 0], [0, "1/1000000000000000000000000000000"]])
        self.assertEqual(c["rank"], 2)
        self.assertTrue(r.verify_rank_certificate(c))

    def test_certificate_tampering_is_rejected(self):
        original = r.rank_certificate([[2, 1, 0], [0, 3, 1]])
        changes = [lambda c: c.update(rank=3),
                   lambda c: c.update(semantic_proof_verified=True),
                   lambda c: c.update(pivot_columns=[False, True]),
                   lambda c: c["rref"][0].__setitem__(0, "2"),
                   lambda c: c["row_operations"].append({"kind": "scale", "i": 0, "factor": "0"}),
                   lambda c: c["row_operations"].append({"kind": "add", "i": 0, "j": 0, "factor": "-1"}),
                   lambda c: c["row_operations"].append({"kind": "swap", "i": True, "j": 0}),
                   lambda c: c["kernel_basis"][0].__setitem__(2, "0")]
        for change in changes:
            c = copy.deepcopy(original)
            change(c)
            with self.subTest(c=c), self.assertRaises(ValueError):
                r.verify_rank_certificate(c)

    def test_five_views_must_be_independent(self):
        p = r.identity(15)[:3]
        self.assertEqual(r.rank_certificate(p)["nullity"], 12)
        self.assertEqual(r.rank_certificate(p * 5)["rank"], 3)
        self.assertEqual(r.rank_certificate(r.identity(15))["rank"], 15)

    def test_center_sensor_cannot_see_antisymmetric_mode(self):
        lap = [[1, -1, 0], [-1, 2, -1], [0, -1, 1]]
        a = r.euler_transition(lap, "1/4")
        center = r.observation_certificate(a, [[0, 1, 0]], steps=7)
        endpoint = r.observation_certificate(a, [[1, 0, 0]], steps=3)
        self.assertEqual(center["unobservable_dimensions"], 1)
        self.assertTrue(endpoint["unique_initial_state_under_model"])
        self.assertEqual(r.matvec(a, [1, 0, -1]), [F(3, 4), 0, F(-3, 4)])
        # Even two nonnegative initial states can be observationally identical.
        for steps in [0, 1, 2, 3, 9]:
            first = r.diffuse_exact(lap, [2, 1, 0], step="1/4", iterations=steps)
            second = r.diffuse_exact(lap, [0, 1, 2], step="1/4", iterations=steps)
            self.assertEqual(first[1], second[1])

    def test_observation_shape_and_step_validation(self):
        for a, c, steps in [([[1, 0]], [[1, 0]], 1), ([[1]], [[1, 0]], 1),
                            ([[1]], [[1]], 0), ([[1]], [[1]], True)]:
            with self.subTest(a=a), self.assertRaises(ValueError):
                r.observation_certificate(a, c, steps=steps)

    def test_no_nonfinite_boolean_or_empty_coefficients(self):
        for value in [True, float("inf"), "NaN", "1/0"]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                r.rational(value)
        for value in [[], [[]], [[1], [1, 2]]]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                r.rank_certificate(value)

    def test_cli_binds_actual_graph_and_does_not_overwrite_input(self):
        with tempfile.TemporaryDirectory() as temp:
            source, output = Path(temp) / "graph.json", Path(temp) / "report.json"
            source.write_text(json.dumps(graph(2, [(0, 1, 0.1)])), encoding="utf-8")
            original = source.read_bytes()
            with redirect_stdout(io.StringIO()):
                self.assertEqual(r.main(["--graph", str(source), "--interpret-undirected", "--output", str(output)]), 0)
                self.assertEqual(r.main(["--graph", str(source), "--interpret-undirected", "--output", str(source)]), 1)
                self.assertEqual(r.main(["--graph", str(source), "--output", str(output)]), 1)
            self.assertEqual(source.read_bytes(), original)
            report = json.loads(output.read_text())
            self.assertEqual(report["laplacian"][0][0], "1/10")
            self.assertEqual(len(report["input_file_sha256"]), 64)
            self.assertFalse(report["physical_validity_established"])

    def test_declared_finite_checks_all_pass(self):
        report = r.finite_checks()
        self.assertTrue(report["all_finite_checks_pass"])
        self.assertFalse(report["finite_checks_are_universal_proof"])

    def test_cli_will_not_overwrite_canonical_or_unrelated_files(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "catalog.json"
            for content in ['[{"id": 21}]', '{"schema":"keum.references.v1","records":[]}', 'important notes']:
                path.write_text(content, encoding="utf-8")
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(r.main(["--output", str(path)]), 1)
                self.assertEqual(path.read_text(encoding="utf-8"), content)


if __name__ == "__main__":
    unittest.main()
