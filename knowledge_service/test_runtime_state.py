import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from knowledge_service.runtime_state import (
    GraphCache, audit_model, audit_points, embedding_identity, graph_revision,
    index_spec, DEFAULT_LLM_DIGEST, DEFAULT_LLM_MODEL,
)


def graph(label="A"):
    return {"nodes": [{"id": "concept:1", "kind": "concept", "label": label, "description": "Text"},
                      {"id": "concept:2", "kind": "concept", "label": "B", "description": "More text"}],
            "edges": [{"source": "concept:1", "target": "concept:2", "kind": "related", "status": "unverified"}]}


class RuntimeStateTests(unittest.TestCase):
    def test_graph_revision_is_order_independent_and_rejects_bad_identity(self):
        value = graph()
        self.assertEqual(graph_revision(value), graph_revision({**value, "nodes": value["nodes"][::-1]}))
        for mutation in (lambda g: g["nodes"].append(g["nodes"][0]),
                         lambda g: g["edges"].append(g["edges"][0]),
                         lambda g: g["edges"][0].update(target="missing")):
            changed = copy.deepcopy(value)
            mutation(changed)
            with self.assertRaises(ValueError):
                graph_revision(changed)

    def test_refresh_uses_bytes_and_bounded_ttl_not_file_mtime(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "input.json"
            path.write_text('"A"')
            now, builds = [0], []
            def build():
                builds.append(1)
                return graph(json.loads(path.read_text()))
            cache = GraphCache(build, folder, ttl=5, inputs=("input.json",), clock=lambda: now[0])
            first = cache.snapshot()
            saved = path.stat()
            path.write_text('"Z"')
            os.utime(path, ns=(saved.st_atime_ns, saved.st_mtime_ns))
            self.assertIs(cache.snapshot(), first)
            now[0] = 5
            self.assertNotEqual(cache.snapshot()["graph_sha256"], first["graph_sha256"])
            self.assertEqual(len(builds), 2)
            path.write_text('"C"')
            self.assertEqual(cache.snapshot(force=True)["graph"]["nodes"][0]["label"], "C")

    def test_missing_or_unstable_sources_never_return_stale_readiness(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "input"
            path.write_text("1")
            def unstable():
                path.write_text(str(int(path.read_text()) + 1))
                return graph()
            with self.assertRaisesRegex(ValueError, "changed during"):
                GraphCache(unstable, folder, inputs=("input",)).snapshot()
            cache = GraphCache(graph, folder, inputs=("input",))
            cache.snapshot()
            path.unlink()
            with self.assertRaises(FileNotFoundError):
                cache.snapshot(force=True)
        for ttl in (0, -1, float("inf"), 301):
            with self.assertRaises(ValueError):
                GraphCache(graph, ".", ttl=ttl)

    def test_revision_and_registry_changes_get_distinct_indexes(self):
        with patch.dict(os.environ, {}, clear=True):
            identity = embedding_identity()
        spec = index_spec(graph(), identity, "project")
        for other in (index_spec(graph("changed"), identity, "project"),
                      index_spec(graph(), {**identity, "revision": "f" * 40}, "project"),
                      index_spec(graph(), identity, "other-project")):
            self.assertNotEqual(spec["collection"], other["collection"])
        for env in ({"KEUM_EMBEDDING_MODEL": "custom"}, {"KEUM_EMBEDDING_REVISION": "main"}):
            with patch.dict(os.environ, env, clear=True), self.assertRaises(ValueError):
                embedding_identity()

    def test_exact_index_audit_detects_stale_extra_duplicate_and_payload_rows(self):
        spec = index_spec(graph(), {"dimension": 2, "revision": "a" * 40}, "project")
        rows = [{"id": key, "payload": payload} for key, payload in spec["expected_points"].items()]
        self.assertTrue(audit_points(spec, rows, 2, "Cosine")["current"])
        for bad in ([], rows[:1], rows + [{"id": 9, "payload": {}}], rows + rows[:1],
                    [{**rows[0], "payload": {"node_id": "concept:1"}}, rows[1]],
                    [{**rows[0], "payload": {**rows[0]["payload"], "scope": "foreign"}}, rows[1]]):
            self.assertFalse(audit_points(spec, bad, 2, "cosine")["current"])
        self.assertFalse(audit_points(spec, rows, 3, "cosine")["current"])
        self.assertFalse(audit_points(spec, rows, 2, "dot")["current"])

    def test_model_connectivity_cannot_substitute_for_exact_identity(self):
        row = {"name": DEFAULT_LLM_MODEL, "digest": DEFAULT_LLM_DIGEST}
        self.assertTrue(audit_model({"models": [row]}, DEFAULT_LLM_MODEL, DEFAULT_LLM_DIGEST)["current"])
        for metadata, pin in (({"models": []}, DEFAULT_LLM_DIGEST),
                              ({"models": [row, row]}, DEFAULT_LLM_DIGEST),
                              ({"models": [{**row, "digest": "0" * 64}]}, DEFAULT_LLM_DIGEST),
                              ({"models": [row]}, "latest")):
            self.assertFalse(audit_model(metadata, DEFAULT_LLM_MODEL, pin)["current"])


if __name__ == "__main__":
    unittest.main()
