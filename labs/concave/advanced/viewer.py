"""Bundle actual calculated experiments into an offline, dependency-free HTML viewer."""
from __future__ import annotations

import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re

from .coupled import ROOT, source_binding
from .server import strict_json


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def validate_gallery(value):
    if not isinstance(value, dict):
        raise ValueError("Expected a gallery object")
    if value.get("schema") == "keum.atmosphere-experiment.v2":
        value = {"schema": "keum.atmosphere-gallery.v2", "results": {value["parameters"]["case"]: value}}
    if value.get("schema") != "keum.atmosphere-gallery.v2" or not isinstance(value.get("results"), dict) or not value["results"]:
        raise ValueError("Expected a nonempty atmosphere-gallery.v2")
    binding = source_binding()
    for experiment in value["results"].values():
        if experiment.get("schema") != "keum.atmosphere-experiment.v2" or experiment.get("status") != "completed":
            raise ValueError("Only completed experiments can be bundled")
        if not experiment.get("diagnostics", {}).get("source_unchanged_during_run"):
            raise ValueError("An experiment was calculated while its source files changed")
        if experiment.get("source_binding") != binding:
            raise ValueError("Calculated experiment does not match the current implementation/data/viewer")
    return value


class Audit(HTMLParser):
    def __init__(self):
        super().__init__()
        self.external = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and "src" in attrs:
            self.external.append(attrs["src"])
        if tag == "link" and attrs.get("rel") in {"stylesheet", "preload", "modulepreload"}:
            self.external.append(attrs.get("href", ""))
        if tag in {"img", "iframe", "source", "video", "audio", "object", "embed"}:
            for key in ("src", "srcset", "poster", "data"):
                if attrs.get(key) and not attrs[key].startswith(("data:", "blob:", "#")):
                    self.external.append(attrs[key])


def render_viewer(packet):
    """Keep the ES module intact; it has no imports and works inline on file://."""
    packet = validate_gallery(packet)
    inputs = {name: (ROOT/"demos"/name).read_bytes() for name in (
        "atmosphere-lab.html", "atmosphere-lab.css", "atmosphere-lab.mjs")}
    html, css, script = (inputs[name].decode() for name in inputs)
    if re.search(r"@import\b|</style\b", css, re.I) or re.search(r"(?m)^\s*import\b|\bimport\s*\(", script):
        raise ValueError("Unexpected external dependency or unembeddable stylesheet")
    for match in re.finditer(r"url\(\s*(['\"]?)(.*?)\1\s*\)", css, re.I | re.S):
        if not match.group(2).strip().startswith(("data:", "#")):
            raise ValueError("External CSS resource")
    embedded = json.dumps(packet, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    script = re.sub(r"</script", r"<\\/script", script, flags=re.I)
    html, a = re.subn(r'<link rel="stylesheet" href="atmosphere-lab.css">', lambda _: "<style>"+css+"</style>", html)
    html, b = re.subn(r'<script type="module" src="atmosphere-lab.mjs"></script>', lambda _: '<script type="module">'+script+"</script>", html)
    html, c = re.subn(r'<script id="embedded-atmosphere" type="application/json">null</script>', lambda _: '<script id="embedded-atmosphere" type="application/json">'+embedded+"</script>", html)
    if (a, b, c) != (1, 1, 1):
        raise ValueError("Unexpected laboratory template")
    html = html.replace('href="concave-lab.html"', 'href="https://kotenev.github.io/keum-3d-vr/demos/concave-lab.html"')
    audit = Audit()
    audit.feed(html)
    if audit.external:
        raise ValueError("Unbundled runtime resources: "+str(audit.external))
    raw = html.encode()
    return raw, {
        "schema": "keum.atmosphere-viewer-export.v2",
        "inputs": {name: {"sha256": _hash(content), "bytes": len(content)} for name, content in inputs.items()},
        "source_binding_sha256": packet["results"][next(iter(packet["results"]))]["source_binding"]["sha256"],
        "gallery_sha256": _hash(embedded.encode()),
        "result_sha256": _hash(raw), "bytes": len(raw),
        "runtime": {"offline": True, "external_resources_required": False,
                    "new_physical_calculations_require": "local Python service"},
    }


def export_viewer(input_path, output_path, *, force=False):
    from .cli import write_json
    source, target = Path(input_path), Path(output_path)
    source = source if source.is_absolute() else ROOT/source
    target = target if target.is_absolute() else ROOT/target
    if target.suffix.lower() != ".html" or not target.resolve().is_relative_to(ROOT/"build"):
        raise ValueError("Use an HTML output inside build/")
    if any(p.is_symlink() for p in (target, *target.parents) if p.is_relative_to(ROOT)):
        raise ValueError("Output must not use a symbolic link")
    manifest = target.with_suffix(".manifest.json")
    if not force and (target.exists() or manifest.exists()):
        raise FileExistsError("Choose a new path or explicitly use --force")
    raw, metadata = render_viewer(strict_json(source.read_bytes()))
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("wb" if force else "xb") as file:
        file.write(raw)
    write_json(manifest, metadata, force=force)
    return {"status": "built", "path": str(target), "manifest": str(manifest), **metadata}
