"""Export provenance and HTML embedding boundaries; synthetic schema fixture only."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from .coupled import source_binding
from .server import strict_json
from .smoke import _validate_inputs
from .settings import PRESETS
from .viewer import ROOT, export_viewer, render_viewer, validate_gallery


def fixture():
    return {"schema": "keum.atmosphere-gallery.v2", "results": {"synthetic": {
        "schema": "keum.atmosphere-experiment.v2", "status": "completed",
        "parameters": {"case": "synthetic"}, "source_binding": source_binding(),
        "diagnostics": {"source_unchanged_during_run": True},
        "warnings": ["Synthetic packaging test, not a physical experiment", "</script><img src=x onerror=alert(1)>"]}}}


class ViewerExportTests(unittest.TestCase):
    def test_literal_markup_is_data_and_document_has_no_external_runtime(self):
        packet = fixture()
        raw, meta = render_viewer(packet)
        self.assertNotIn(b"<img src=x", raw)
        self.assertIn(b"\\u003c/script>", raw)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), meta["result_sha256"])
        self.assertFalse(meta["runtime"]["external_resources_required"])
        self.assertNotIn(b'src="atmosphere-lab.mjs"', raw)

    def test_stale_or_interrupted_calculation_cannot_be_bundled(self):
        for field in ("source_binding", "diagnostics", "status"):
            value = fixture()
            value["results"]["synthetic"][field] = {} if field != "status" else "failed"
            with self.assertRaises(ValueError):
                validate_gallery(value)

    def test_export_refuses_implicit_overwrite_and_checks_bytes(self):
        (ROOT/"build").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT/"build") as directory:
            source, target = Path(directory)/"fixture.json", Path(directory)/"viewer.html"
            source.write_text(json.dumps(fixture()))
            result = export_viewer(source, target)
            self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), result["result_sha256"])
            self.assertTrue(target.with_suffix(".manifest.json").exists())
            with self.assertRaises(FileExistsError):
                export_viewer(source, target)

    def test_nonfinite_import_and_outside_output_are_rejected(self):
        for value in ('{"a":1e999}', '{"a":NaN}', '{"a":1,"a":2}'):
            with self.assertRaises(ValueError):
                strict_json(value)
        with self.assertRaises(ValueError):
            export_viewer("unused.json", ROOT/"demos/overwrite.html")

    def test_browser_preflight_rejects_stale_supplied_html_and_stale_sources(self):
        packet = fixture()
        raw, meta = render_viewer(packet)
        with tempfile.TemporaryDirectory() as directory:
            standalone = Path(directory)/"viewer.html"
            standalone.write_bytes(raw)
            checked, evidence = _validate_inputs(packet, standalone, allow_partial_gallery=True)
            self.assertEqual(checked, packet)
            self.assertEqual(evidence["result_sha256"], meta["result_sha256"])
            standalone.write_bytes(raw+b"\n<!-- Different viewer or gallery -->")
            with self.assertRaisesRegex(ValueError, "standalone HTML does not match"):
                _validate_inputs(packet, standalone, allow_partial_gallery=True)
            standalone.write_bytes(raw)
            packet["results"]["synthetic"]["source_binding"]["sha256"] = "0"*64
            with self.assertRaisesRegex(ValueError, "current implementation"):
                _validate_inputs(packet, standalone, allow_partial_gallery=True)

    def test_browser_full_gallery_preflight_requires_all_scenarios_and_components(self):
        packet = fixture()
        with self.assertRaisesRegex(ValueError, "missing:"):
            _validate_inputs(packet)
        specimen = packet["results"]["synthetic"]
        packet["results"] = {key: copy.deepcopy(specimen) for key in PRESETS}
        for key, value in packet["results"].items():
            value["parameters"]["case"] = key
        with self.assertRaisesRegex(ValueError, "computed gallery components"):
            _validate_inputs(packet)
        packet["components"] = {"unit_test": "Synthetic packaging fixture only"}
        checked, _ = _validate_inputs(packet)
        self.assertEqual(set(checked["results"]), set(PRESETS))


if __name__ == "__main__":
    unittest.main()
