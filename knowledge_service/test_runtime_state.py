import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from knowledge_service.runtime_state import (
    GraphCache, audit_model, audit_points, audit_ollama_runtime, audit_ollama_runtime_evidence,
    embedding_identity, graph_revision,
    index_spec, main, DEFAULT_LLM_DIGEST, DEFAULT_LLM_MODEL, DEFAULT_OLLAMA_IMAGE,
)


def graph(label="A"):
    return {"nodes": [{"id": "concept:1", "kind": "concept", "label": label, "description": "Text"},
                      {"id": "concept:2", "kind": "concept", "label": "B", "description": "More text"}],
            "edges": [{"source": "concept:1", "target": "concept:2", "kind": "related", "status": "unverified"}]}


def write_runtime_evidence(folder):
    """Synthetic Docker/API observations, only for isolated unit tests."""
    root = Path(folder)
    root.mkdir(parents=True, exist_ok=True)
    image_id = "sha256:" + "a" * 64
    container = [{"Config": {"Image": DEFAULT_OLLAMA_IMAGE}, "Image": image_id,
                  "State": {"Running": True}}]
    image = [{"Id": image_id, "RepoDigests": [DEFAULT_OLLAMA_IMAGE]}]
    version = {"version": "0.40.20"}
    documents = {"runtime-container.json": container, "runtime-image.json": image,
                 "ollama-version.json": version,
                 "runtime-audit.json": audit_ollama_runtime(container, image, version)}
    for name, value in documents.items():
        (root / name).write_text(json.dumps(value), encoding="utf-8")
    return root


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

    def test_runtime_audit_links_manifest_to_running_container_image(self):
        # A manifest digest is not the container's image configuration digest.
        image_id = "sha256:" + "a" * 64
        container = [{"Config": {"Image": DEFAULT_OLLAMA_IMAGE}, "Image": image_id,
                      "State": {"Running": True}}]
        image = [{"Id": image_id, "RepoDigests": [DEFAULT_OLLAMA_IMAGE]}]
        version = {"version": "0.40.20"}
        report = audit_ollama_runtime(container, image, version)
        self.assertTrue(report["current"])
        self.assertTrue(all(report["checks"].values()))
        self.assertNotEqual(report["container_image_id"], DEFAULT_OLLAMA_IMAGE.split("@", 1)[1])
        changed = audit_ollama_runtime(container, image, {"version": "0.40.21"})
        self.assertNotEqual(report["source_metadata_sha256"]["version"], changed["source_metadata_sha256"]["version"])

    def test_mutable_missing_stopped_or_mismatched_runtime_never_passes(self):
        image_id = "sha256:" + "a" * 64
        container = [{"Config": {"Image": DEFAULT_OLLAMA_IMAGE}, "Image": image_id,
                      "State": {"Running": True}}]
        image = [{"Id": image_id, "RepoDigests": [DEFAULT_OLLAMA_IMAGE]}]
        version = {"version": "0.40.20"}
        mutations = (
            ([], image, version, DEFAULT_OLLAMA_IMAGE),
            (container * 2, image, version, DEFAULT_OLLAMA_IMAGE),
            (container, image * 2, version, DEFAULT_OLLAMA_IMAGE),
            ([{**container[0], "Config": {"Image": "ollama/ollama:latest"}}], image, version, DEFAULT_OLLAMA_IMAGE),
            ([{**container[0], "Config": []}], image, version, DEFAULT_OLLAMA_IMAGE),
            ([{**container[0], "State": {"Running": False}}], image, version, DEFAULT_OLLAMA_IMAGE),
            ([{**container[0], "Image": "sha256:" + "b" * 64}], image, version, DEFAULT_OLLAMA_IMAGE),
            (container, [{**image[0], "RepoDigests": ["ollama/ollama@sha256:" + "c" * 64]}], version, DEFAULT_OLLAMA_IMAGE),
            (container, [{**image[0], "RepoDigests": None}], version, DEFAULT_OLLAMA_IMAGE),
            (container, image, {}, DEFAULT_OLLAMA_IMAGE),
            (container, image, {"version": " "}, DEFAULT_OLLAMA_IMAGE),
            (container, image, version, "ollama/ollama:latest"),
        )
        for observed_container, observed_image, observed_version, expected in mutations:
            with self.subTest(container=observed_container, image=observed_image, version=observed_version, expected=expected):
                self.assertFalse(audit_ollama_runtime(observed_container, observed_image, observed_version, expected)["current"])

    def test_runtime_cli_preserves_failure_report_and_returns_nonzero(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, value in (("container", []), ("image", []), ("version", {"version": "0.40.20"})):
                (root / (name + ".json")).write_text(json.dumps(value), encoding="utf-8")
            out = root / "runtime-audit.json"
            arguments = ["audit-ollama", "--output", str(out)]
            for name in ("container", "image", "version"):
                arguments += ["--" + name, str(root / (name + ".json"))]
            self.assertEqual(main(arguments), 1)
            self.assertFalse(json.loads(out.read_text())["current"])

    def test_portable_runtime_evidence_recomputes_audit_and_binds_original_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = write_runtime_evidence(folder)
            result = audit_ollama_runtime_evidence(root)
            self.assertTrue(result["audit"]["current"])
            self.assertEqual(len(result["files_sha256"]), 4)
            for name, expected in result["files_sha256"].items():
                self.assertEqual(expected, hashlib.sha256((root / name).read_bytes()).hexdigest())
                self.assertNotIn(str(root), name)

    def test_portable_runtime_evidence_rejects_stale_or_forged_saved_audit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = write_runtime_evidence(folder)
            (root / "ollama-version.json").write_text('{"version": "different"}')
            with self.assertRaisesRegex(ValueError, "Saved runtime audit differs"):
                audit_ollama_runtime_evidence(root)
            write_runtime_evidence(root)
            path = root / "runtime-audit.json"
            saved = json.loads(path.read_text())
            saved["source_metadata_sha256"]["container"] = "0" * 64
            path.write_text(json.dumps(saved))
            with self.assertRaisesRegex(ValueError, "Saved runtime audit differs"):
                audit_ollama_runtime_evidence(root)

    def test_portable_runtime_evidence_requires_the_raw_running_image(self):
        with tempfile.TemporaryDirectory() as folder:
            root = write_runtime_evidence(folder)
            path = root / "runtime-container.json"
            container = json.loads(path.read_text())
            container[0]["State"]["Running"] = False
            path.write_text(json.dumps(container))
            with self.assertRaisesRegex(ValueError, "pinned running image"):
                audit_ollama_runtime_evidence(root)
            path.unlink()
            with self.assertRaises(FileNotFoundError):
                audit_ollama_runtime_evidence(root)

    def test_portable_runtime_evidence_rejects_duplicate_and_nonfinite_json(self):
        with tempfile.TemporaryDirectory() as folder:
            root = write_runtime_evidence(folder)
            for content in ('{"version":"0.40.20","version":"0.40.20"}',
                            '{"version":"0.40.20","extra":NaN}'):
                (root / "ollama-version.json").write_text(content)
                with self.subTest(content=content), self.assertRaises(ValueError):
                    audit_ollama_runtime_evidence(root)


if __name__ == "__main__":
    unittest.main()
