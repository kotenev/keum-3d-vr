"""Export provenance and HTML embedding boundaries; synthetic schema fixture only."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from .coupled import source_binding
from .server import strict_json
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


if __name__ == "__main__":
    unittest.main()
