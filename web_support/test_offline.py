import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.request
import zipfile

from web_support.offline import ROOT, bundle, graph_snapshot, verify_assets
from web_support.build_demo_data import build as build_demo
from serve import make_server


class OfflineTests(unittest.TestCase):
    def test_pinned_local_assets_and_declared_license(self):
        result = verify_assets()
        self.assertEqual(result["external_runtime_dependencies"], 0)
        self.assertEqual(result["three_version"], "0.170.0")
        self.assertEqual(result["license"], "MIT")

    def test_modified_vendor_byte_or_remote_map_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shutil.copytree(ROOT / "vendor", root / "vendor")
            for name in ("index.html", "knowledge-xr.html"):
                shutil.copyfile(ROOT / name, root / name)
            original = (root / "vendor/three/build/three.module.js").read_bytes()
            (root / "vendor/three/build/three.module.js").write_bytes(original + b"\n")
            with self.assertRaisesRegex(ValueError, "bytes differ"):
                verify_assets(root)
            (root / "vendor/three/build/three.module.js").write_bytes(original)
            page = root / "index.html"
            page.write_text(page.read_text().replace("./vendor/three/build/", "https://example.invalid/"))
            with self.assertRaisesRegex(ValueError, "import map"):
                verify_assets(root)

    def test_graph_http_returns_current_registry_without_external_services(self):
        server = make_server(0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen("http://127.0.0.1:" + str(server.server_port) + "/graph.json") as response:
                graph = json.load(response)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
            concepts = json.loads((ROOT / "data/catalog.json").read_bytes())
            self.assertEqual(sum(row["kind"] == "concept" for row in graph["nodes"]), len(concepts))
            self.assertEqual(graph["source_sha256"]["data/catalog.json"],
                             hashlib.sha256((ROOT / "data/catalog.json").read_bytes()).hexdigest())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)

    def test_archive_is_deterministic_complete_and_graph_bound(self):
        (ROOT / "build").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / "build") as temp:
            root = Path(temp)
            first = bundle(root / "first.zip")
            second = bundle(root / "second.zip")
            self.assertEqual(first["sha256"], second["sha256"])
            with zipfile.ZipFile(root / "first.zip") as archive:
                self.assertIsNone(archive.testzip())
                names = archive.namelist()
                self.assertFalse(any(name.startswith((".git/", "build/")) for name in names))
                self.assertFalse(any(name.lower().endswith((".pdf", ".jpg")) for name in names))
                self.assertIn("vendor/three/LICENSE", names)
                self.assertIn("demos/math.mjs", names)
                manifest = json.loads(archive.read("offline-manifest.json"))
                for name, metadata in manifest["files"].items():
                    self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(), metadata["sha256"])
                unpacked = root / "unpacked"
                archive.extractall(unpacked)
            self.assertEqual(graph_snapshot(unpacked), (unpacked / "graph.json").read_bytes())
            (unpacked / "graph.json").write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "differs"):
                graph_snapshot(unpacked)
            with self.assertRaises(ValueError):
                bundle(root / "first.zip")

    def test_numerical_browser_kernel_matches_exact_and_python_examples(self):
        data = build_demo()
        script = """
import {diffuse,evolvePhase,rational} from './demos/math.mjs';
const data=JSON.parse(process.argv[1]);
const diffusion=data.diffusion.map(x=>{
 const c=x.certificate;
 const r=diffuse(c.laplacian,c.euler.illustrative_initial.map(rational),rational(c.euler.step),8);
 let rejected=false;try{diffuse(c.laplacian,c.euler.illustrative_initial.map(rational),2*rational(c.euler.positivity_step_upper_bound),1)}catch{rejected=true}
 return {actual:r.history.at(-1),error:r.conservation_error,rejected};
});
const phase=data.phase_regression_examples.map(x=>evolvePhase(x.initial,x.delta_omega,x.coupling,x.duration,x.max_step).history.at(-1));
console.log(JSON.stringify({diffusion,phase}));
"""
        result = subprocess.run(["node", "--input-type=module", "-e", script, json.dumps(data)],
                                cwd=ROOT, text=True, capture_output=True, check=True)
        actual = json.loads(result.stdout)
        from fractions import Fraction
        for expected, observed in zip(data["diffusion"], actual["diffusion"]):
            self.assertTrue(observed["rejected"])
            self.assertLess(observed["error"], 1e-12)
            for x, y in zip(expected["certificate"]["euler"]["after_8_steps"], observed["actual"]):
                self.assertAlmostEqual(float(Fraction(x)), y, places=12)
        for expected, observed in zip(data["phase_regression_examples"], actual["phase"]):
            self.assertAlmostEqual(expected["expected"], observed, places=12)


if __name__ == "__main__":
    unittest.main()
