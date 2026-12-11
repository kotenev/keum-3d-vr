"""Real byte-preserving round trips for complete synthetic recovery archives."""
import copy
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from . import independent_ozone_recovery_audit as recovery
from . import ozone_evidence_storage as storage


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(storage.encoded(value))


def fixture(directory):
    """Produce valid receipts/outcomes and real gzip fields, without a solver."""
    source_name = "research_tools/synthetic_frozen_solver.py"
    source = directory / "executed-sources" / source_name
    source.parent.mkdir(parents=True)
    source.write_bytes(b"# Synthetic archive source; never executed.\n")
    plan = {"tasks": {"r1_backend-equivalence": {"role": "backend-equivalence", "parameters": {"n": 1}},
                      "r16_height": {"role": "height", "parameters": {"n": 16}},
                      "r32_height": {"role": "height", "parameters": {"n": 32}}},
            "sources_sha256": {source_name: sha(source.read_bytes())},
            "physical_sources": {"synthetic": "declared-fixture"}}
    plan["plan_sha256"] = sha(json.dumps(plan, sort_keys=True, separators=(",", ":"),
                                        ensure_ascii=False, allow_nan=False).encode())
    save(directory / "plan.json", plan)
    runner = b"# Synthetic saved recovery runner; never executed.\n"
    for name, task in plan["tasks"].items():
        value = {"pilot": True} if task["role"] == "backend-equivalence" else {
            "field": [sha((name + str(i)).encode()) for i in range(16)]}
        raw = storage.encoded(value)
        packed = gzip.compress(raw, mtime=0)
        target = directory / "results" / (name + ".json.gz")
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(packed)
        receipt = {"task": name, "parameters": task["parameters"],
                   "plan_sha256": plan["plan_sha256"], "result_path": "results/" + name + ".json.gz",
                   "source_unchanged_during_run": True, "compressed_sha256": sha(packed),
                   "result_sha256": sha(raw)}
        receipt_path = directory / "receipts" / (name + ".json")
        save(receipt_path, receipt)
        if task["role"] == "backend-equivalence":
            continue
        for attempt_id in ("completed-001", "interrupted-000"):
            attempt = directory / "attempts" / name / attempt_id
            metadata = {"schema": "keum.ozone-recovery-attempt.v1", "task": name, "attempt_id": attempt_id,
                        "plan_sha256": plan["plan_sha256"], "parameters": task["parameters"],
                        "physical_sources": plan["physical_sources"],
                        "campaign_sources_sha256": plan["sources_sha256"],
                        "historical_progress_untouched": True, "restarts_original_initial_value_problem": True,
                        "resumes_partial_physical_state": False, "runner_sha256": sha(runner)}
            save(attempt / "metadata.json", metadata)
            (attempt / "runner.py").write_bytes(runner)
            (attempt / "progress.jsonl").write_bytes(b'{"synthetic_progress":0.5}\n')
            if attempt_id.startswith("interrupted"):
                continue
            (attempt / "result.json.gz").write_bytes(packed)
            (attempt / "completed-receipt.json").write_bytes(receipt_path.read_bytes())
            save(attempt / "outcome.json", {
                "schema": metadata["schema"], "task": name, "attempt_id": attempt_id, "status": "completed",
                "compressed_sha256": sha(packed), "result_sha256": sha(raw),
                "compressed_bytes": len(packed), "uncompressed_bytes": len(raw),
                "published_receipt_sha256": sha(receipt_path.read_bytes())})
    return plan


class OzoneEvidenceStorageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name) / "campaign"
        self.directory.mkdir()
        fixture(self.directory)
        self.original = {p.relative_to(self.directory).as_posix(): p.read_bytes()
                         for p in self.directory.rglob("*") if p.is_file()}

    def packed_checkout(self, part_bytes=128):
        result = storage.pack(self.directory, part_bytes=part_bytes)
        for name in result["omittable_payload_paths"]:
            (self.directory / name).unlink()
        return result

    def index(self):
        return json.loads((self.directory / storage.INDEX_NAME).read_bytes())

    def replace_index(self, value):
        value["index_sha256"] = storage.digest({k: v for k, v in value.items() if k != "index_sha256"})
        save(self.directory / storage.INDEX_NAME, value)

    def assert_missing(self, packed, *, except_path=None):
        for name in packed["omittable_payload_paths"]:
            if name != except_path:
                self.assertFalse((self.directory / name).exists(), name)

    def test_roundtrip_restores_canonical_and_staged_bytes_from_one_part_set(self):
        first = storage.pack(self.directory, part_bytes=128)
        self.assertEqual(first, storage.pack(self.directory, part_bytes=128))
        self.assertEqual(first["split_payload_count"], 2)
        self.assertEqual(len(list((self.directory / "storage").glob("*-parts.json"))), 2)
        for name in first["omittable_payload_paths"]:
            (self.directory / name).unlink()
        result = storage.restore(self.directory)
        self.assertEqual(result["restored_locations"], 4)
        self.assertTrue(result["all_required_recovery_tasks_verified"])
        self.assertEqual(result["solver_calls"], 0)
        for name, raw in self.original.items():
            self.assertEqual((self.directory / name).read_bytes(), raw, name)
        self.assertEqual(storage.restore(self.directory)["restored_locations"], 0)
        self.assertTrue(recovery.audit(self.directory)["all_required_recovery_tasks_verified"])

    def test_small_payloads_stay_inline_but_missing_staged_copy_is_restored(self):
        packed = self.packed_checkout(part_bytes=8000000)
        self.assertEqual(packed["split_payload_count"], 0)
        self.assertTrue(all(name.startswith("attempts/") for name in packed["omittable_payload_paths"]))
        self.assertEqual(storage.restore(self.directory)["restored_locations"], 2)
        for name, raw in self.original.items():
            self.assertEqual((self.directory / name).read_bytes(), raw)

    def test_tampered_later_part_never_publishes_any_missing_destination(self):
        packed = self.packed_checkout()
        row = self.index()["payloads"][-1]
        manifest_path = self.directory / row["storage"]["manifest_path"]
        manifest = json.loads(manifest_path.read_bytes())
        part = manifest_path.parent / manifest["parts"][-1]["path"]
        part.write_bytes(part.read_bytes() + b"tampering")
        with self.assertRaisesRegex(ValueError, "Part hash or size"):
            storage.restore(self.directory)
        self.assert_missing(packed)

    def test_existing_differing_destination_is_preserved_before_other_writes(self):
        packed = self.packed_checkout()
        name = self.index()["payloads"][-1]["destinations"][-1]
        (self.directory / name).write_bytes(b"keep these differing bytes")
        with self.assertRaisesRegex(ValueError, "Existing destination differs"):
            storage.restore(self.directory)
        self.assertEqual((self.directory / name).read_bytes(), b"keep these differing bytes")
        self.assert_missing(packed, except_path=name)

    def test_unsafe_duplicated_or_reordered_index_paths_are_rejected_after_rehash(self):
        packed = self.packed_checkout()
        original = self.index()
        variations = []
        for target in ("../escape.gz", "/absolute.gz", "results\\outside.gz"):
            value = copy.deepcopy(original)
            value["payloads"][-1]["destinations"][0] = target
            variations.append(value)
        for kind in ("duplicate", "reverse_destinations", "reverse_tasks", "manifest"):
            value = copy.deepcopy(original)
            if kind == "duplicate":
                value["payloads"][-1]["destinations"].append(value["payloads"][-1]["destinations"][0])
            elif kind == "reverse_destinations":
                value["payloads"][-1]["destinations"].reverse()
            elif kind == "reverse_tasks":
                value["payloads"].reverse()
            else:
                value["payloads"][-1]["storage"]["manifest_path"] = "../outside-parts.json"
            variations.append(value)
        for value in variations:
            with self.subTest(payloads=value["payloads"]):
                self.replace_index(value)
                with self.assertRaises(ValueError):
                    storage.restore(self.directory)
                self.assert_missing(packed)

    def test_reordered_or_traversing_parts_rejected_with_resealed_index(self):
        packed = self.packed_checkout()
        original_index = self.index()
        row = original_index["payloads"][-1]
        path = self.directory / row["storage"]["manifest_path"]
        original_manifest = json.loads(path.read_bytes())
        for mode in ("reorder", "traversal"):
            manifest = copy.deepcopy(original_manifest)
            if mode == "reorder":
                manifest["parts"].reverse()
            else:
                manifest["parts"][0]["path"] = "../escape"
            save(path, manifest)
            index = copy.deepcopy(original_index)
            index["payloads"][-1]["storage"]["manifest_sha256"] = sha(path.read_bytes())
            self.replace_index(index)
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                storage.restore(self.directory)
            self.assert_missing(packed)

    def test_provenance_tampering_is_rejected_before_restore(self):
        packed = self.packed_checkout()
        progress = next((self.directory / "attempts").glob("*/*/progress.jsonl"))
        progress.write_bytes(progress.read_bytes() + b'{"changed":true}\n')
        with self.assertRaisesRegex(ValueError, "Storage provenance differs"):
            storage.restore(self.directory)
        self.assert_missing(packed)

    def test_duplicate_json_and_bad_index_hash_are_rejected(self):
        packed = self.packed_checkout()
        index_path = self.directory / storage.INDEX_NAME
        original = index_path.read_bytes()
        index_path.write_bytes(b'{"schema":"one","schema":"two"}')
        with self.assertRaisesRegex(ValueError, "Duplicate JSON"):
            storage.restore(self.directory)
        changed = json.loads(original)
        changed["part_bytes"] += 1
        save(index_path, changed)
        with self.assertRaisesRegex(ValueError, "Storage index hash differs"):
            storage.restore(self.directory)
        self.assert_missing(packed)

    def test_symlink_destinations_and_parts_are_rejected(self):
        packed = self.packed_checkout()
        row = self.index()["payloads"][-1]
        target = self.directory / row["destinations"][-1]
        outside = self.directory.parent / "outside.gz"
        outside.write_bytes(self.original[row["canonical_path"]])
        target.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "symlink"):
            storage.restore(self.directory)
        target.unlink()
        manifest_path = self.directory / row["storage"]["manifest_path"]
        manifest = json.loads(manifest_path.read_bytes())
        part = manifest_path.parent / manifest["parts"][0]["path"]
        saved = self.directory.parent / "outside.part"
        saved.write_bytes(part.read_bytes())
        part.unlink()
        part.symlink_to(saved)
        with self.assertRaisesRegex(ValueError, "symlink"):
            storage.restore(self.directory)
        self.assert_missing(packed)

    def test_missing_receipts_locks_and_uncompleted_payloads_block_packing(self):
        receipt = self.directory / "receipts/r32_height.json"
        raw = receipt.read_bytes()
        receipt.unlink()
        with self.assertRaisesRegex(ValueError, "All declared task receipts"):
            storage.pack(self.directory)
        receipt.write_bytes(raw)
        lock = self.directory / "recovery-locks/active.lock"
        lock.parent.mkdir()
        lock.write_bytes(b"active worker")
        with self.assertRaisesRegex(ValueError, "Unresolved recovery"):
            storage.pack(self.directory)
        lock.unlink()
        partial = self.directory / "attempts/r16_height/interrupted-000/result.json.gz"
        partial.write_bytes(b"partial gzip remains evidence")
        with self.assertRaisesRegex(ValueError, "Uncompleted attempt payloads"):
            storage.pack(self.directory)
        self.assertFalse((self.directory / "storage").exists())

    def test_existing_index_is_append_only(self):
        storage.pack(self.directory, part_bytes=128)
        index_path = self.directory / storage.INDEX_NAME
        index_path.write_bytes(b"preserve differing prior index")
        with self.assertRaisesRegex(ValueError, "Refusing to overwrite differing evidence"):
            storage.pack(self.directory, part_bytes=128)
        self.assertEqual(index_path.read_bytes(), b"preserve differing prior index")

    def test_cli_restores_without_site_or_numerical_packages(self):
        self.packed_checkout()
        result = subprocess.run([sys.executable, "-S", "-m", "research_tools.ozone_evidence_storage", "restore",
                                 "--directory", str(self.directory)],
                                cwd=Path(__file__).resolve().parents[1], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["all_required_recovery_tasks_verified"])
        self.assertEqual(report["restored_locations"], 4)


if __name__ == "__main__":
    unittest.main()
