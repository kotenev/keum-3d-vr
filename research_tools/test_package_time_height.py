"""Delivery-boundary tests using tiny synthetic manifests, never real solvers.

The fixture represents verified-input metadata solely to exercise packaging. It
does not claim to be an atmospheric result and is never retained outside the
temporary test directory.
"""
import gzip
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
import zipfile

from research_tools import package_time_height as delivery


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def seal(value, key):
    body = {k: v for k, v in value.items() if k != key}
    value[key] = sha(json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())
    return value


class TimeHeightPackageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.campaign = self.root / delivery.CAMPAIGN_RELATIVE
        self.previous = self.root / delivery.PREVIOUS_RELATIVE
        self.output = self.root / "build/delivery"
        self.make_fixture()

    def write(self, relative, raw):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        return path

    def write_json(self, relative, value):
        return self.write(relative, (json.dumps(value, indent=2, allow_nan=False) + "\n").encode())

    def campaign_json(self, relative, value):
        return self.write_json(delivery.CAMPAIGN_RELATIVE + "/" + relative, value)

    def make_fixture(self):
        for path in delivery.EXTRA_SOURCES:
            self.write(path, ("synthetic package fixture: " + path + "\n").encode())
        physics = {}
        for path in ("labs/concave/advanced/settings.py", "labs/concave/advanced/requirements.txt"):
            physics[path] = sha(self.write(path, ("frozen fixture " + path).encode()).read_bytes())
        analysis = {}
        for name in ("atmosphere_time_height", "atmosphere_vertical_followup", "verify_atmosphere_vertical_followup",
                     "atmosphere_convergence", "atmosphere_error_budget", "atmosphere_spectral_diagnostics",
                     "atmosphere_observations"):
            path = "research_tools/" + name + ".py"
            raw = ("frozen analysis fixture " + name).encode()
            self.write(path, raw)
            self.write(delivery.CAMPAIGN_RELATIVE + "/executed-analysis-sources/" + path, raw)
            analysis[path] = sha(raw)
        reused, previous_hashes = {}, {}
        for name in ("plan.json", "report.json"):
            path = self.write_json(delivery.PREVIOUS_RELATIVE + "/" + name, {"fixture": name})
            previous_hashes[name] = sha(path.read_bytes())
        for level in (4, 8):
            for step in (20, 10, 5):
                name, original = f"r{level}_dt{step}", f"tight_r{level}_dt{step}"
                provenance = {"original_task": original, "receipt": "receipts/" + original + ".json",
                              "result": "results/" + original + ".json.gz"}
                reused[name] = provenance
                for kind in ("receipt", "result"):
                    relative = provenance[kind]
                    raw = gzip.compress(("old synthetic result " + original).encode(), mtime=0) if kind == "result" else b'{"fixture":true}\n'
                    self.write(delivery.PREVIOUS_RELATIVE + "/" + relative, raw)
                    previous_hashes[relative] = sha(raw)
        binding = {"files_sha256": physics, "sha256": sha(json.dumps(physics, sort_keys=True, separators=(",", ":")).encode())}
        self.plan = seal({"schema": "keum.atmosphere-time-height.v1", "fixture_description": "synthetic package boundary test",
                          "tasks": {name: {} for name in sorted(delivery.EXPECTED_POINTS)},
                          "new_tasks": sorted(delivery.EXPECTED_POINTS - set(reused)), "reused_inputs": reused,
                          "previous_evidence_relative_path": delivery.PREVIOUS_RELATIVE,
                          "previous_input_sha256": previous_hashes, "source_binding": binding,
                          "analysis_sources": analysis, "result_part_bytes": 13}, "plan_sha256")
        self.campaign_json("plan.json", self.plan)
        self.campaign_json("previous-verification.json", {"fixture": "retained previous verification"})
        for name in self.plan["new_tasks"]:
            raw = ("new synthetic result " + name).encode()
            packed = gzip.compress(raw, mtime=0)
            parts = []
            for offset in range(0, len(packed), 13):
                content = packed[offset:offset + 13]
                relative = f"results/{name}.json.gz.part{len(parts) + 1:03d}"
                self.write(delivery.CAMPAIGN_RELATIVE + "/" + relative, content)
                parts.append({"path": relative, "bytes": len(content), "sha256": sha(content)})
            self.campaign_json("receipts/" + name + ".json", {
                "task": name, "status": "completed", "origin": "new_execution", "plan_sha256": self.plan["plan_sha256"],
                "source_binding_sha256": binding["sha256"], "compressed_bytes": len(packed), "compressed_sha256": sha(packed),
                "result_bytes": len(raw), "result_sha256": sha(raw), "parts": parts})
        self.report = seal({"schema": "keum.atmosphere-time-height.v1", "status": "completed",
                            "plan_sha256": self.plan["plan_sha256"], "source_binding_sha256": binding["sha256"],
                            "new_coupled_runs": 6, "reused_coupled_runs": 6, "total_parameter_points": 12}, "report_sha256")
        self.campaign_json("report.json", self.report)
        verification = {"schema": "keum.atmosphere-time-height.v1", "status": "verified", "verification_passed": True,
                        "plan_sha256": self.plan["plan_sha256"], "report_sha256": self.report["report_sha256"],
                        "new_solver_calls": 0, "archived_code_executed": False,
                        "verified_new_results": 6, "verified_reused_results": 6}
        self.campaign_json("verification.json", verification)
        audit_inputs = {}
        for relative in [*physics, *analysis, "research_tools/independent_time_height_audit.py"]:
            audit_inputs["implementation/" + relative] = sha((self.root / relative).read_bytes())
        for path in self.campaign.rglob("*"):
            if path.is_file():
                audit_inputs["campaign/" + path.relative_to(self.campaign).as_posix()] = sha(path.read_bytes())
        audit_inputs.update({"previous/" + path: digest for path, digest in previous_hashes.items()})
        independent = seal({**verification, "schema": "keum.independent-time-height-audit.v1",
                            "verified_raw_metrics": 60, "verified_parameter_sequences": 20,
                            "input_files_sha256": audit_inputs}, "verification_sha256")
        self.campaign_json("validation/independent-audit.json", independent)
        docs_path = "mkdocs/models/atmosphere-time-height-2026-12-09.md"
        docs = self.write(docs_path, b"# Synthetic package fixture report\n")
        figure_path = delivery.CAMPAIGN_RELATIVE + "/figures/time-height-points.csv"
        figure = self.write(figure_path, b"point,synthetic\nr1,1\n")
        self.campaign_json("figures/document-receipt.json", {
            "schema": "keum.atmosphere-time-height-documentation.v1", "report_sha256": self.report["report_sha256"],
            "plan_sha256": self.plan["plan_sha256"], "input_report_path": delivery.CAMPAIGN_RELATIVE + "/report.json",
            "input_report_bytes_sha256": sha((self.campaign / "report.json").read_bytes()),
            "generator_sha256": sha((self.root / "research_tools/document_time_height.py").read_bytes()),
            "output_sha256": {docs_path: sha(docs.read_bytes()), figure_path: sha(figure.read_bytes())},
            "new_solver_calls": 0, "scientific_analysis_recomputed": False, "synthetic_fixture": False})
        # These unrelated files must never be dragged into a complete-study ZIP.
        self.write(delivery.PREVIOUS_RELATIVE + "/results/unrelated.json.gz", b"unrelated old result")
        self.write("build/unrelated-output.log", b"unrelated build output")

    def build(self, output=None):
        return delivery.package(self.campaign, output or self.output, repository_root=self.root)

    def test_exact_bytes_complete_dependency_closure_and_reproducible_zip(self):
        first = self.build()
        zip_path = self.output / delivery.ARCHIVE_NAME
        zip_bytes = zip_path.read_bytes()
        self.assertEqual(first["archive"]["sha256"], sha(zip_bytes))
        self.assertEqual(first["archive"]["bytes"], len(zip_bytes))
        with zipfile.ZipFile(zip_path) as archive:
            manifest = json.loads(archive.read(delivery.MANIFEST_MEMBER))
            self.assertEqual(set(archive.namelist()), set(manifest["files"]) | {delivery.MANIFEST_MEMBER})
            self.assertEqual(first["file_count"], len(manifest["files"]))
            self.assertEqual(first["manifest_sha256"], sha(archive.read(delivery.MANIFEST_MEMBER)))
            self.assertEqual(sum(m["role"] == "reused-input" for m in manifest["files"].values()), 14)
            self.assertNotIn(delivery.PREVIOUS_RELATIVE + "/results/unrelated.json.gz", manifest["files"])
            self.assertNotIn("build/unrelated-output.log", manifest["files"])
            self.assertNotIn("LICENSE", manifest["files"])
            self.assertIn(b"python -I -S", archive.read(delivery.README_MEMBER))
            for name, metadata in manifest["files"].items():
                archived = archive.read(name)
                self.assertEqual((len(archived), sha(archived)), (metadata["bytes"], metadata["sha256"]))
                if name != delivery.README_MEMBER:
                    self.assertEqual(archived, (self.root / name).read_bytes())
                    os.utime(self.root / name, (1700000000, 1700000000))
                info = archive.getinfo(name)
                self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
                self.assertEqual(info.external_attr >> 16, 0o100644)
                if ".gz" in name:
                    self.assertEqual(info.compress_type, zipfile.ZIP_STORED)
        second = self.build(self.root / "build/second")
        self.assertEqual(first, second)
        self.assertEqual(zip_bytes, (self.root / "build/second" / delivery.ARCHIVE_NAME).read_bytes())

    def test_missing_reused_input_prevents_publication(self):
        (self.previous / "results/tight_r8_dt5.json.gz").unlink()
        with self.assertRaisesRegex(ValueError, "Missing or escaping package input"):
            self.build()
        self.assertFalse(self.output.exists())

    def test_tampered_new_result_rejects_stale_successful_audit(self):
        path = next((self.campaign / "results").iterdir())
        path.write_bytes(path.read_bytes() + b"tampering")
        with self.assertRaisesRegex(ValueError, "Input digest differs"):
            self.build()
        self.assertFalse(self.output.exists())

    def test_both_verification_records_are_required(self):
        for relative in ("verification.json", "validation/independent-audit.json"):
            with self.subTest(relative=relative):
                path = self.campaign / relative
                original = path.read_bytes()
                value = json.loads(original)
                value["verification_passed"] = False
                path.write_text(json.dumps(value))
                with self.assertRaisesRegex(ValueError, "Completed verification"):
                    self.build()
                path.write_bytes(original)
        self.assertFalse(self.output.exists())

    def test_incomplete_receipt_inventory_is_rejected(self):
        # A success record must not excuse a missing checkpoint receipt.
        (self.campaign / "receipts/r1_dt5.json").unlink()
        with self.assertRaisesRegex(ValueError, "Missing or escaping package input"):
            self.build()
        self.assertFalse(self.output.exists())

    def test_unlisted_result_is_not_silently_included(self):
        (self.campaign / "results/unlisted.json.gz.part001").write_bytes(b"stray result")
        with self.assertRaisesRegex(ValueError, "Unlisted or missing result parts"):
            self.build()
        self.assertFalse(self.output.exists())

    def test_documentation_must_match_generator_and_report_receipt(self):
        (self.root / "mkdocs/models/atmosphere-time-height-2026-12-09.md").write_text("Edited without regeneration")
        with self.assertRaisesRegex(ValueError, "Input digest differs"):
            self.build()
        self.assertFalse(self.output.exists())

    def test_active_locks_and_build_outputs_are_rejected(self):
        for relative, message in (("locks/r8_dt2p5.lock", "Active campaign lock"),
                                  ("build/old-package.zip", "Build output in retained campaign")):
            with self.subTest(relative=relative):
                path = self.write(delivery.CAMPAIGN_RELATIVE + "/" + relative, b"temporary")
                with self.assertRaisesRegex(ValueError, message):
                    self.build()
                path.unlink()
                path.parent.rmdir()
        self.assertFalse(self.output.exists())

    def test_symlink_in_campaign_is_rejected_without_following_it(self):
        path = self.campaign / "external.txt"
        path.symlink_to(self.root / "build/unrelated-output.log")
        with self.assertRaisesRegex(ValueError, "Campaign symlink rejected"):
            self.build()
        self.assertFalse(self.output.exists())

    def test_output_must_not_pollute_evidence_or_source_binding(self):
        for output in (self.campaign / "delivery", self.root / "labs/concave/advanced/delivery"):
            with self.subTest(output=output), self.assertRaisesRegex(ValueError, "output must"):
                self.build(output)
            self.assertFalse(output.exists())

    def test_existing_successful_package_is_never_replaced(self):
        self.build()
        before = {path.name: path.read_bytes() for path in self.output.iterdir()}
        with self.assertRaisesRegex(ValueError, "Package output already exists"):
            self.build()
        self.assertEqual(before, {path.name: path.read_bytes() for path in self.output.iterdir()})

    def test_existing_license_is_preserved_without_assigning_new_terms(self):
        original = b"Existing repository license text for fixture only.\n"
        self.write("LICENSE", original)
        self.build()
        with zipfile.ZipFile(self.output / delivery.ARCHIVE_NAME) as archive:
            self.assertEqual(archive.read("LICENSE"), original)


if __name__ == "__main__":
    unittest.main()
