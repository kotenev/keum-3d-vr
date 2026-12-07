"""Bounded graph snapshots and inspectable identities for derived services."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import threading
import time

DEFAULT_EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
# Immutable revision observed through the model author's Hugging Face API.
DEFAULT_EMBEDDING_REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
DEFAULT_LLM_MODEL = "qwen2.5:3b"
DEFAULT_LLM_DIGEST = "357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b"
DEFAULT_OLLAMA_IMAGE = "ollama/ollama@sha256:41533952898761147bfd18506b99c9a0481121ac9a2d9c006c9c53a8e9153535"
GRAPH_INPUTS = ("data/catalog.json", "data/references.json", "data/entity_geometry_index.json",
                "data/new_concepts_mathematics.json", "reconstruction/results/concept_image_links_581.json")


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def graph_revision(graph):
    nodes, edges = graph["nodes"], graph["edges"]
    ids = [row["id"] for row in nodes]
    known = set(ids)
    keys = [(row["source"], row["target"], row["kind"]) for row in edges]
    if len(set(ids)) != len(ids) or len(set(keys)) != len(keys) or any(
            row["source"] not in known or row["target"] not in known for row in edges):
        raise ValueError("Invalid graph identity or edge endpoints")
    return digest({**graph, "nodes": sorted(nodes, key=lambda row: row["id"]),
                   "edges": sorted(edges, key=lambda row: (row["source"], row["target"], row["kind"]))})


class GraphCache:
    """Refresh exact source bindings within a finite TTL; readiness can force it."""
    def __init__(self, builder, root, ttl=5.0, clock=time.monotonic, inputs=GRAPH_INPUTS):
        if not 0 < float(ttl) <= 300:
            raise ValueError("Graph refresh TTL must be greater than zero and at most 300 seconds")
        self.builder, self.root, self.ttl, self.clock = builder, Path(root), float(ttl), clock
        self.inputs, self.lock, self.value, self.checked_at = tuple(inputs), threading.RLock(), None, None

    def _sources(self):
        return {name: hashlib.sha256((self.root / name).read_bytes()).hexdigest() for name in self.inputs}

    def snapshot(self, force=False):
        with self.lock:
            now = self.clock()
            if self.value is not None and not force and now - self.checked_at < self.ttl:
                return self.value
            before = self._sources()
            if self.value is None or before != self.value["source_sha256"]:
                for _ in range(3):
                    graph = self.builder()
                    after = self._sources()
                    if before == after:
                        self.value = {"graph": graph, "graph_sha256": graph_revision(graph), "source_sha256": after}
                        break
                    before = after
                else:
                    raise ValueError("Graph sources changed during snapshot construction")
            self.checked_at = now
            return self.value


def project_scope():
    value = os.getenv("KEUM_GRAPH_SCOPE", "keum-3d-vr")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", value):
        raise ValueError("Invalid managed graph scope")
    return value


def embedding_identity():
    name = os.getenv("KEUM_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL)
    revision = os.getenv("KEUM_EMBEDDING_REVISION", DEFAULT_EMBEDDING_REVISION if name == DEFAULT_EMBEDDING_MODEL else "")
    dimension = int(os.getenv("KEUM_EMBEDDING_DIMENSION", "384"))
    if not name.strip() or not re.fullmatch(r"[0-9a-f]{40}", revision) or not 1 <= dimension <= 65536:
        raise ValueError("Embedding model needs an immutable 40-character revision and a valid dimension")
    return {"model": name, "revision": revision, "dimension": dimension, "distance": "cosine", "normalize_embeddings": True}


def index_spec(graph, embedding, scope):
    revision = graph_revision(graph)
    binding = {"schema": "keum.vector-index.v2", "scope": scope, "graph_sha256": revision, "embedding": embedding}
    index_digest = digest(binding)
    expected = {}
    for row in graph["nodes"]:
        if row["kind"] != "concept":
            continue
        identifier = int(row["id"].split(":", 1)[1])
        if identifier in expected:
            raise ValueError("Duplicate vector point identity")
        expected[identifier] = {"node_id": row["id"], "scope": scope, "index_sha256": index_digest,
                                "record_sha256": digest({key: row.get(key, "") for key in ("id", "label", "description")})}
    return {**binding, "index_sha256": index_digest, "collection": "keum_v2_" + index_digest[:24], "expected_points": expected}


def audit_points(spec, points, dimension, distance):
    expected = spec["expected_points"]
    observed, duplicates, invalid = {}, [], []
    for point in points:
        identifier, payload = point["id"], point.get("payload")
        if identifier in observed:
            duplicates.append(identifier)
        observed[identifier] = payload
        if identifier in expected and (not isinstance(payload, dict) or
                any(payload.get(key) != value for key, value in expected[identifier].items())):
            invalid.append(identifier)
    missing, extra = set(expected) - set(observed), set(observed) - set(expected)
    compatible = dimension == spec["embedding"]["dimension"] and str(distance).lower() == "cosine"
    current = not (missing or extra or duplicates or invalid) and compatible
    return {"status": "current" if current else "stale_or_incomplete", "current": current,
            "collection": spec["collection"], "index_sha256": spec["index_sha256"],
            "expected_count": len(expected), "observed_count": len(points), "vector_configuration_matches": compatible,
            "missing_ids": sorted(missing), "extra_ids": sorted(extra, key=str), "duplicate_ids": duplicates,
            "mismatched_payload_ids": invalid, "embedding": spec["embedding"],
            "scope": "Exact current point IDs, payload bindings and vector configuration; not semantic quality certification"}


def audit_model(metadata, name, expected_digest):
    matches = [row for row in metadata.get("models", []) if isinstance(row, dict) and name in (row.get("name"), row.get("model"))]
    pinned = isinstance(expected_digest, str) and re.fullmatch(r"[0-9a-f]{64}", expected_digest) is not None
    observed = matches[0].get("digest") if len(matches) == 1 else None
    current = pinned and len(matches) == 1 and observed == expected_digest
    return {"status": "available_pinned_model" if current else
            "model_identity_unpinned" if not pinned else "model_missing_or_digest_mismatch",
            "current": current, "model": name, "expected_digest": expected_digest or None,
            "observed_digest": observed, "matching_names": len(matches),
            "scope": "Configured model is installed with the expected digest; inference quality is measured separately"}


def audit_ollama_runtime(container_metadata, image_metadata, version_metadata,
                         expected_image=DEFAULT_OLLAMA_IMAGE):
    """Bind a running container to an immutable repository digest and version.

    Docker's container Image and image Id are configuration digests, whereas
    RepoDigests identify repository manifests. They must be linked, not treated
    as interchangeable hashes. A mutable launch reference is rejected even if
    it happens to resolve to the pinned image on this particular machine.
    """
    def single(value):
        return value[0] if isinstance(value, list) and len(value) == 1 and isinstance(value[0], dict) else {}

    container, image = single(container_metadata), single(image_metadata)
    config = container.get("Config") or {}
    state = container.get("State") or {}
    observed_image = config.get("Image") if isinstance(config, dict) else None
    running = state.get("Running") is True if isinstance(state, dict) else False
    container_id, image_id = container.get("Image"), image.get("Id")
    repo_digests = image.get("RepoDigests")
    version = version_metadata.get("version") if isinstance(version_metadata, dict) else None
    pinned = isinstance(expected_image, str) and re.fullmatch(r"[^\s@]+@sha256:[0-9a-f]{64}", expected_image) is not None
    checks = {
        "immutable_expected_image": pinned,
        "single_container_and_image": bool(container) and bool(image),
        "container_running": running,
        "launch_reference_matches": pinned and observed_image == expected_image,
        "container_image_matches_inspected_image": isinstance(container_id, str)
            and re.fullmatch(r"sha256:[0-9a-f]{64}", container_id) is not None and container_id == image_id,
        "repository_digest_matches": pinned and isinstance(repo_digests, list)
            and all(isinstance(item, str) for item in repo_digests) and expected_image in repo_digests,
        "version_observed": isinstance(version, str) and bool(version.strip()) and version == version.strip(),
    }
    current = all(checks.values())
    return {"schema": "keum.ollama-runtime-audit.v1", "current": current,
            "status": "running_pinned_runtime" if current else "runtime_identity_mismatch",
            "expected_image": expected_image, "observed_image": observed_image,
            "container_image_id": container_id, "inspected_image_id": image_id,
            "repo_digests": repo_digests, "version": version, "checks": checks,
            "source_metadata_sha256": {"container": digest(container_metadata),
                                       "image": digest(image_metadata), "version": digest(version_metadata)},
            "scope": "Observed Docker container, image manifest identity and API version; not model quality or independent scientific validation"}


def audit_ollama_runtime_evidence(runtime_dir, expected_image=DEFAULT_OLLAMA_IMAGE):
    """Recompute a saved runtime audit from its portable, original JSON files.

    A copied ``current: true`` flag is not evidence on its own. Both the raw
    Docker/API documents and the saved audit must agree with the current
    immutable-image contract. Hash the bytes actually parsed, so callers can
    bind the same evidence before and after inference without absolute paths.
    This verifies the observations; it does not assert continuous availability.
    """
    def unique(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("Duplicate JSON key in runtime evidence")
            value[key] = item
        return value

    def nonfinite(_value):
        raise ValueError("Nonfinite JSON number in runtime evidence")

    names = ("runtime-container.json", "runtime-image.json", "ollama-version.json", "runtime-audit.json")
    directory = Path(runtime_dir)
    raw = {name: (directory / name).read_bytes() for name in names}
    documents = {name: json.loads(value, object_pairs_hook=unique, parse_constant=nonfinite)
                 for name, value in raw.items()}
    audit = audit_ollama_runtime(documents[names[0]], documents[names[1]], documents[names[2]], expected_image)
    if not audit["current"]:
        raise ValueError("Observed runtime does not match the pinned running image")
    if documents[names[3]] != audit:
        raise ValueError("Saved runtime audit differs from its original Docker/API evidence")
    return {"audit": audit,
            "files_sha256": {name: hashlib.sha256(value).hexdigest() for name, value in raw.items()}}


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description="Verify an observed immutable Ollama runtime")
    subcommands = parser.add_subparsers(dest="command", required=True)
    audit = subcommands.add_parser("audit-ollama")
    for name in ("container", "image", "version", "output"):
        audit.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args(argv)
    result = audit_ollama_runtime(*(json.loads(getattr(args, name).read_text(encoding="utf-8"))
                                    for name in ("container", "image", "version")))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: result[key] for key in ("status", "current", "expected_image", "version", "checks")}))
    return 0 if result["current"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
