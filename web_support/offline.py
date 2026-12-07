"""Verify pinned browser assets and build a reproducible offline atlas archive."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
GRAPH_INPUTS = (
    "data/catalog.json", "data/references.json", "data/entity_geometry_index.json",
    "data/new_concepts_mathematics.json",
    "reconstruction/results/concept_image_links_581.json",
)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2,
                       allow_nan=False) + "\n").encode()


def _relative(value):
    if not isinstance(value, str):
        raise ValueError("Asset path must be text")
    path = PurePosixPath(value)
    if "\\" in value or path.is_absolute() or any(
        part in {"", ".", ".."} for part in value.split("/")
    ):
        raise ValueError("Unsafe asset path")
    return path


def _read(root, name):
    root = Path(root).resolve()
    path = root.joinpath(*_relative(name).parts)
    if path.is_symlink() or any(parent.is_symlink() for parent in path.parents
                                if parent.is_relative_to(root)):
        raise ValueError("Asset paths must not use symlinks: " + name)
    if not path.resolve().is_relative_to(root):
        raise ValueError("Asset escapes root: " + name)
    return path.read_bytes()


def verify_assets(root=ROOT):
    root = Path(root).resolve()
    base = root / "vendor/three"
    manifest = json.loads(_read(root, "vendor/three/manifest.json"))
    if (manifest.get("schema"), manifest.get("name"), manifest.get("version")) != (
        "keum.web-vendor.v1", "three", "0.170.0"
    ):
        raise ValueError("Unexpected pinned Three.js identity")
    expected = {"build/three.module.js", "examples/jsm/controls/OrbitControls.js",
                "examples/jsm/webxr/VRButton.js", "LICENSE", "package.json"}
    rows = manifest.get("files", [])
    if len(rows) != len(expected) or {r.get("path") for r in rows} != expected:
        raise ValueError("Pinned asset inventory differs")
    for row in rows:
        raw = _read(base, row["path"])
        if digest(raw) != row["sha256"] or len(raw) != row["bytes"]:
            raise ValueError("Pinned asset bytes differ: " + row["path"])
    package = json.loads((base / "package.json").read_bytes())
    if package["version"] != manifest["version"] or package["license"] != "MIT":
        raise ValueError("Package identity/license differs")
    for page in ("index.html", "knowledge-xr.html"):
        import re
        text = _read(root, page).decode()
        found = re.findall(r'<script\s+type="importmap"\s*>(.*?)</script>', text, re.S)
        if len(found) != 1 or json.loads(found[0]).get("imports") != {
            "three": "./vendor/three/build/three.module.js",
            "three/addons/": "./vendor/three/examples/jsm/",
        }:
            raise ValueError("Browser import map must use the pinned local package: " + page)
    return {"schema": "keum.web-assets-audit.v1", "status": "verified",
            "three_version": manifest["version"], "files": len(rows),
            "external_runtime_dependencies": 0, "license": manifest["license"],
            "manifest_sha256": digest((base / "manifest.json").read_bytes())}


def graph_snapshot(root=ROOT):
    root = Path(root).resolve()
    if (root / "offline-manifest.json").exists():
        manifest = json.loads(_read(root, "offline-manifest.json"))
        raw = _read(root, "graph.json")
        if manifest["files"]["graph.json"]["sha256"] != digest(raw):
            raise ValueError("Offline graph differs from its manifest")
        return raw
    before = {name: digest(_read(root, name)) for name in GRAPH_INPUTS}
    engine = str(root / "concept_engine")
    if engine not in sys.path:
        sys.path.insert(0, engine)
    import knowledge_graph
    if Path(knowledge_graph.ROOT).resolve() != root:
        raise ValueError("Graph builder belongs to another repository")
    graph = knowledge_graph.build()
    after = {name: digest(_read(root, name)) for name in GRAPH_INPUTS}
    if after != before:
        raise ValueError("Registry changed during graph generation; retry")
    graph["source_sha256"] = before
    graph["scope"] = "Current registry snapshot; thematic edges remain unverified claims."
    return json_bytes(graph)


def backlog_snapshot(root=ROOT):
    root = Path(root).resolve()
    if (root / "offline-manifest.json").exists():
        manifest = json.loads(_read(root, "offline-manifest.json"))
        raw = _read(root, "backlog.json")
        if manifest["files"]["backlog.json"]["sha256"] != digest(raw):
            raise ValueError("Offline backlog differs from its manifest")
        return raw
    if root != ROOT:
        raise ValueError("Backlog builder belongs to another repository")
    from concept_engine.review_backlog import build
    return json_bytes(build(root=root))


def bundle(output, root=ROOT):
    root = Path(root).resolve()
    output = Path(output).resolve()
    if not output.is_relative_to(root / "build") or output.exists():
        raise ValueError("Use a new ZIP path inside build/")
    assets = verify_assets(root)
    names = {
        "index.html", "src.js", "atlas_boot.js", "concave_earth.js",
        "knowledge-xr.html", "knowledge-xr.js", "webxr-session.js", "xr-diagnostics.js", "serve.py",
        "review-backlog.html", "review-backlog.js",
        "web_support/__init__.py", "web_support/offline.py",
        "data/catalog.json", "data/references.json", "data/page_attributions.json",
    }
    for pattern in ("vector_engine/*.html", "vector_engine/*.js",
                    "vector_engine/*.css", "vector_engine/graph_exports/*.json",
                    "vendor/three/**/*", "demos/*.html", "demos/*.js",
                    "demos/*.json", "demos/*.css", "demos/*.mjs"):
        names.update(str(path.relative_to(root)) for path in root.glob(pattern) if path.is_file())
    entries = {name: _read(root, name) for name in sorted(names)}
    entries["graph.json"] = graph_snapshot(root)
    entries["backlog.json"] = backlog_snapshot(root)
    entries["START_HERE.txt"] = (
        "KEUM offline atlas\n\nRun: python serve.py\nOpen: http://localhost:8000\n"
        "No package installation or internet connection is required for the atlas,\n"
        "graph studio and knowledge graph. A local Python 3 interpreter and a\n"
        "browser with WebGL are required. WebXR also requires compatible hardware.\n"
        "This static package does not include LLM/Neo4j/Qdrant services, private\n"
        "source archives or human review decisions. Thematic links are not proof.\n"
    ).encode()
    manifest = {
        "schema": "keum.offline-atlas.v1", "assets": assets,
        "files": {name: {"bytes": len(raw), "sha256": digest(raw)}
                  for name, raw in sorted(entries.items())},
        "scope": "Offline browser atlas and graph snapshot; no service or scientific approvals.",
    }
    entries["offline-manifest.json"] = json_bytes(manifest)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("xb") as handle:
        with zipfile.ZipFile(handle, "w", compression=zipfile.ZIP_DEFLATED,
                             compresslevel=9) as archive:
            for name, raw in sorted(entries.items()):
                item = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                item.external_attr = 0o100644 << 16
                item.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(item, raw, compress_type=zipfile.ZIP_DEFLATED,
                                 compresslevel=9)
    return {"schema": "keum.offline-atlas-build.v1", "status": "built",
            "path": str(output.relative_to(root)), "bytes": output.stat().st_size,
            "sha256": digest(output.read_bytes()), "file_count": len(entries),
            "external_network_required_for_atlas": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("verify")
    pack = commands.add_parser("bundle")
    pack.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    result = verify_assets() if args.command == "verify" else bundle(args.output)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
