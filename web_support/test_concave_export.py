"""Verify that standalone packaging preserves the source model without imports."""
from html.parser import HTMLParser
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from web_support.export_concave_lab import (
    INPUTS, ROOT, SCHEMA, compile_kernel, export,
)


class HTMLInspection(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = []
        self.scripts = []
        self.current_script = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append((tag, attrs))
        if tag == "script":
            self.current_script = []
            self.scripts.append((attrs, self.current_script))

    def handle_data(self, data):
        if self.current_script is not None:
            self.current_script.append(data)

    def handle_endtag(self, tag):
        if tag == "script":
            self.current_script = None


class ConcaveExportTests(unittest.TestCase):
    def setUp(self):
        (ROOT / "build").mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "build", prefix="concave-export-test-")
        self.addCleanup(self.temp.cleanup)
        self.fixture = Path(self.temp.name)
        for name in INPUTS:
            path = self.fixture / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, path)

    def build(self, subdirectory="first"):
        output = self.fixture / "build" / subdirectory / "laboratory.html"
        result = export(output, root=self.fixture)
        manifest = json.loads(output.with_suffix(".manifest.json").read_bytes())
        parser = HTMLInspection()
        parser.feed(output.read_text())
        return output, result, manifest, parser

    def test_self_contained_html_retains_controls_and_binds_exact_source_bytes(self):
        output, result, manifest, parser = self.build()
        self.assertEqual(manifest["schema"], SCHEMA)
        self.assertEqual(set(manifest["inputs"]), set(INPUTS))
        for name, metadata in manifest["inputs"].items():
            raw = (self.fixture / name).read_bytes()
            self.assertEqual(metadata["bytes"], len(raw))
            self.assertEqual(metadata["sha256"], hashlib.sha256(raw).hexdigest())
        digest = hashlib.sha256(output.read_bytes()).hexdigest()
        self.assertEqual(manifest["result"]["sha256"], digest)
        self.assertEqual(result["sha256"], digest)
        self.assertEqual(manifest["result"]["bytes"], output.stat().st_size)
        self.assertEqual(len(parser.scripts), 1)
        self.assertEqual(parser.scripts[0][0]["type"], "module")
        self.assertNotIn("src", parser.scripts[0][0])
        self.assertFalse(any(tag == "link" and attrs.get("rel") == "stylesheet"
                             for tag, attrs in parser.tags))
        self.assertTrue(any(tag == "style" for tag, _ in parser.tags))
        identifiers = {attrs.get("id") for _, attrs in parser.tags}
        self.assertTrue({"geometry", "scenario", "sky-view", "export-state", "import-state"} <= identifiers)
        navigation = [attrs["href"] for tag, attrs in parser.tags
                      if tag == "a" and "href" in attrs]
        self.assertTrue(all(url.startswith(("https://", "#")) for url in navigation))
        script = "".join(parser.scripts[0][1])
        self.assertIsNone(re.search(r"(?m)^\s*(?:import|export)\b", script))
        self.assertIn(manifest["input_binding_sha256"], output.read_text())

    def test_export_is_deterministic_and_changed_input_changes_its_binding(self):
        first, _, first_manifest, _ = self.build("first")
        second, _, second_manifest, _ = self.build("second")
        self.assertEqual(first.read_bytes(), second.read_bytes())
        self.assertEqual(first_manifest, second_manifest)
        css = self.fixture / "demos/concave-lab.css"
        css.write_bytes(css.read_bytes() + b"\n/* controlled source change */\n")
        third, _, changed, _ = self.build("third")
        self.assertNotEqual(first.read_bytes(), third.read_bytes())
        self.assertNotEqual(first_manifest["input_binding_sha256"], changed["input_binding_sha256"])
        self.assertNotEqual(first_manifest["inputs"][INPUTS[1]], changed["inputs"][INPUTS[1]])
        for name in (INPUTS[0], INPUTS[2], INPUTS[3]):
            self.assertEqual(first_manifest["inputs"][name], changed["inputs"][name])

    def test_new_runtime_dependency_is_rejected_without_partial_output(self):
        controller = self.fixture / "demos/concave-lab.mjs"
        controller.write_text("import remote from './new-dependency.mjs';\n" + controller.read_text())
        output = self.fixture / "build/laboratory.html"
        with self.assertRaisesRegex(ValueError, "import"):
            export(output, root=self.fixture)
        self.assertFalse(output.exists())
        self.assertFalse(output.with_suffix(".manifest.json").exists())

    def test_output_scope_and_explicit_replacement_preserve_existing_files(self):
        with self.assertRaisesRegex(ValueError, "build"):
            export(self.fixture / "laboratory.html", root=self.fixture)
        output, result, _, _ = self.build()
        original = output.read_bytes()
        with self.assertRaises(FileExistsError):
            export(output, root=self.fixture)
        self.assertEqual(output.read_bytes(), original)
        self.assertEqual(export(output, root=self.fixture, force=True)["sha256"], result["sha256"])
        outside = self.fixture / "outside"
        outside.mkdir()
        link = self.fixture / "build/escape"
        link.symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlink"):
            export(link / "laboratory.html", root=self.fixture)
        self.assertFalse((outside / "laboratory.html").exists())

    @unittest.skipUnless(shutil.which("node"), "Node.js is required to verify bundled JavaScript")
    def test_generated_module_parses_and_packaged_kernel_matches_original_api(self):
        output, _, manifest, parser = self.build()
        script_path = output.with_suffix(".mjs")
        script_path.write_text("".join(parser.scripts[0][1]))
        subprocess.run(["node", "--check", str(script_path)], check=True,
                       capture_output=True, text=True, timeout=30)
        kernel_path = self.fixture / "demos/concave-physics.mjs"
        compiled, _ = compile_kernel(kernel_path.read_text())
        script = compiled + "\n" + """
const original = await import(process.argv[1]);
const cases = [
  { cloudOpticalDepth: 12, cloudCoverage: 1 },
  { geometry: 'concave', orbitalPhaseDeg: 35, occultor: true },
  { geometry: 'inversion', sunElevationDeg: -4, airglowRayleigh: 250 }
];
console.log(JSON.stringify({
  originalKeys: Object.keys(original).sort(),
  packagedKeys: Object.keys(KEUMPhysics).sort(),
  equal: cases.map(parameters =>
    JSON.stringify(original.evaluateModel(parameters)) ===
    JSON.stringify(KEUMPhysics.evaluateModel(parameters)))
}));
"""
        observed = subprocess.run(
            ["node", "--input-type=module", "-e", script, kernel_path.as_uri()],
            check=True, capture_output=True, text=True, timeout=30,
        )
        actual = json.loads(observed.stdout)
        self.assertEqual(actual["originalKeys"], actual["packagedKeys"])
        self.assertEqual(actual["originalKeys"], sorted(manifest["kernel_exports"]))
        self.assertEqual(actual["equal"], [True, True, True])


if __name__ == "__main__":
    unittest.main()
