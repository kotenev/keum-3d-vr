"""Build a reproducible, self-contained HTML copy of the atmosphere laboratory.

Only the Python standard library is needed. The limited module transformation
accepts this project's named function/const exports and one named controller
import; unfamiliar module syntax fails instead of producing a partial bundle.
"""
from __future__ import annotations

import argparse
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import tempfile


ROOT = Path(__file__).resolve().parents[2]
INPUTS = (
    "demos/concave-lab.html",
    "demos/concave-lab.css",
    "demos/concave-lab.mjs",
    "demos/concave-physics.mjs",
)
SCHEMA = "keum.concave-lab-export.v1"
BUILDER_VERSION = 1
DEFAULT_OUTPUT = "build/concave-lab/concave-atmosphere-lab.html"
REPOSITORY = "https://github.com/kotenev/keum-3d-vr"
IDENTIFIER = r"[A-Za-z_$][A-Za-z0-9_$]*"


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def json_bytes(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2,
                       allow_nan=False) + "\n").encode("utf-8")


def _no_module_dependencies(source: str) -> None:
    if (re.search(r"(?m)^\s*import\b", source) or
            re.search(r"\bimport\s*(?:\(|\.|\{|\*|['\"])", source)):
        raise ValueError("An unbundled module import remains")
    if re.search(r"(?m)^\s*export\b", source):
        raise ValueError("Unsupported module export syntax")


def compile_kernel(source: str) -> tuple[str, tuple[str, ...]]:
    """Keep the kernel intact except for its named export declaration prefixes."""
    names = tuple(re.findall(
        rf"(?m)^[ \t]*export[ \t]+(?:function|const)[ \t]+({IDENTIFIER})\b", source
    ))
    if not names or len(set(names)) != len(names):
        raise ValueError("Expected unique named kernel function/const exports")
    body = re.sub(r"(?m)^([ \t]*)export[ \t]+(?=(?:function|const)\b)", r"\1", source)
    _no_module_dependencies(body)
    wrapped = ("const KEUMPhysics = (() => {\n'use strict';\n" + body +
               "\nreturn Object.freeze({" + ", ".join(names) + "});\n})();\n")
    return wrapped, names


def compile_controller(source: str, exported_names: tuple[str, ...]) -> tuple[str, tuple[str, ...]]:
    pattern = re.compile(
        r"(?m)^[ \t]*import\s*\{(?P<names>[^{}]+)\}\s*from\s*"
        r"(?P<quote>['\"])\./concave-physics\.mjs(?P=quote)[ \t]*;"
    )
    matches = list(pattern.finditer(source))
    if len(matches) != 1:
        raise ValueError("Expected exactly one named import from concave-physics.mjs")
    imported, bindings, locals_ = [], [], set()
    for token in matches[0].group("names").split(","):
        token = token.strip()
        if not token:
            continue
        match = re.fullmatch(rf"({IDENTIFIER})(?:\s+as\s+({IDENTIFIER}))?", token)
        if not match:
            raise ValueError("Unsupported controller import binding")
        original, alias = match.group(1), match.group(2) or match.group(1)
        if original not in exported_names or alias in locals_:
            raise ValueError("Unknown export or duplicate controller binding: " + token)
        imported.append(original)
        locals_.add(alias)
        bindings.append(original if original == alias else original + ": " + alias)
    if not imported:
        raise ValueError("The controller must import a numerical kernel API")
    body = pattern.sub(lambda _: "const { " + ", ".join(bindings) + " } = KEUMPhysics;", source)
    _no_module_dependencies(body)
    return ";(() => {\n'use strict';\n" + body + "\n})();\n", tuple(imported)


class _RuntimeAudit(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.module_scripts = 0
        self.runtime_resources = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script":
            self.module_scripts += attrs.get("type") == "module"
            if attrs.get("src"):
                self.runtime_resources.append(attrs["src"])
        if tag == "link" and set(attrs.get("rel", "").split()) & {
            "stylesheet", "preload", "modulepreload", "prefetch"
        }:
            self.runtime_resources.append(attrs.get("href", "missing link URL"))
        if tag in {"img", "iframe", "source", "video", "audio", "object", "embed"}:
            for key in ("src", "srcset", "poster", "data"):
                value = attrs.get(key, "")
                if value and not value.startswith(("data:", "blob:", "#")):
                    self.runtime_resources.append(value)


def _read_inputs(root: Path) -> dict[str, bytes]:
    values = {}
    for name in INPUTS:
        path = root / name
        if any(part.is_symlink() for part in (path, *path.parents) if part.is_relative_to(root)):
            raise ValueError("Input paths must not use symlinks: " + name)
        if not path.resolve().is_relative_to(root):
            raise ValueError("Input escapes repository: " + name)
        values[name] = path.read_bytes()
    return values


def render_document(inputs: dict[str, bytes]) -> tuple[bytes, dict]:
    text = {name: inputs[name].decode("utf-8") for name in INPUTS}
    css = text[INPUTS[1]]
    if re.search(r"@import\b", css, re.I) or re.search(r"</style\b", css, re.I):
        raise ValueError("CSS imports or closing style elements cannot be embedded")
    for match in re.finditer(r"url\(\s*(['\"]?)(.*?)\1\s*\)", css, re.I | re.S):
        if not match.group(2).strip().startswith(("data:", "#")):
            raise ValueError("CSS contains an external runtime resource")
    kernel, exports = compile_kernel(text[INPUTS[3]])
    controller, imports = compile_controller(text[INPUTS[2]], exports)
    script = re.sub(r"</script", r"<\\/script", kernel + "\n" + controller, flags=re.I)
    html = text[INPUTS[0]]
    html, css_count = re.subn(
        r"<link\b[^>]*\bhref=(['\"])\./concave-lab\.css\1[^>]*>",
        lambda _: '<style data-keum-standalone="stylesheet">\n' + css + "\n</style>",
        html, flags=re.I,
    )
    html, script_count = re.subn(
        r"<script\b[^>]*\bsrc=(['\"])\./concave-lab\.mjs\1[^>]*>\s*</script\s*>",
        lambda _: '<script type="module" data-keum-standalone="application">\n' + script + "</script>",
        html, flags=re.I,
    )
    if (css_count, script_count) != (1, 1):
        raise ValueError("Expected exactly one laboratory stylesheet and module script")
    html = re.sub(
        r"\bhref=(['\"])(\.\./|\./)\1",
        lambda match: 'href="' + REPOSITORY +
        ("/tree/main/demos" if match.group(2) == "./" else "") + '"',
        html,
    )
    metadata = {name: {"bytes": len(raw), "sha256": sha256(raw)}
                for name, raw in sorted(inputs.items())}
    binding = sha256(json_bytes(metadata))
    meta = ('<meta name="keum-standalone-schema" content="' + SCHEMA + '">\n'
            '<meta name="keum-input-binding-sha256" content="' + binding + '">\n')
    if html.lower().count("</head>") != 1:
        raise ValueError("Expected one HTML head")
    html = re.sub(r"</head>", lambda _: meta + "</head>", html, count=1, flags=re.I)
    audit = _RuntimeAudit()
    audit.feed(html)
    if audit.runtime_resources or audit.module_scripts != 1:
        raise ValueError("The generated HTML retains external runtime resources")
    return html.encode("utf-8"), {
        "inputs": metadata, "input_binding_sha256": binding,
        "kernel_exports": list(exports), "controller_imports": list(imports),
    }


def export(output=DEFAULT_OUTPUT, *, root=ROOT, force=False) -> dict:
    root = Path(root).resolve()
    output = Path(output)
    if not output.is_absolute():
        output = root / output
    base = root / "build"
    if ".." in output.parts or not output.is_relative_to(base) or output.suffix.lower() != ".html":
        raise ValueError("Use an HTML path inside the repository build/ directory")
    manifest_path = output.with_suffix(".manifest.json")
    for path in (output, manifest_path, *output.parents):
        if path.is_relative_to(root) and path.is_symlink():
            raise ValueError("Output paths must not use symlinks")
    if not output.resolve().is_relative_to(base):
        raise ValueError("Output escapes build/")
    if not force and (output.exists() or manifest_path.exists()):
        raise FileExistsError("Choose a new output path or explicitly pass --force")
    raw, binding = render_document(_read_inputs(root))
    manifest = {
        "schema": SCHEMA, "builder_version": BUILDER_VERSION,
        "builder_sha256": sha256(Path(__file__).read_bytes()),
        "scope": "Self-contained numerical laboratory; declared physical assumptions, no empirical validation.",
        **binding,
        "result": {"file": output.name, "bytes": len(raw), "sha256": sha256(raw)},
        "runtime": {"external_resources_required": False, "module_imports": 0,
                    "supported_opening": ["local_file", "local_http"]},
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    created = []
    try:
        for path, content in ((output, raw), (manifest_path, json_bytes(manifest))):
            if force:
                with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".keum-export-", delete=False) as handle:
                    temporary = Path(handle.name)
                    handle.write(content)
                try:
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
            else:
                with path.open("xb") as handle:
                    created.append(path)
                    handle.write(content)
    except Exception:
        for path in created:
            path.unlink(missing_ok=True)
        raise
    return {"schema": SCHEMA, "status": "built", "path": str(output.relative_to(root)),
            "manifest": str(manifest_path.relative_to(root)), "bytes": len(raw),
            "sha256": sha256(raw), "input_binding_sha256": binding["input_binding_sha256"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(DEFAULT_OUTPUT))
    parser.add_argument("--force", action="store_true", help="Explicitly replace an earlier export and its manifest")
    args = parser.parse_args(argv)
    result = export(args.output, force=args.force)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
