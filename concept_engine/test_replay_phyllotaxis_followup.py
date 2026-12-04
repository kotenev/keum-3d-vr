import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from concept_engine import replay_phyllotaxis_followup as replay_module
from concept_engine.import_reviewed_bibliography import stage
from concept_engine.replay_phyllotaxis_followup import (
    DEFAULT_BUNDLE, EXISTING_DOI, EXISTING_ID, SCHEMA, canonical_bytes, replay,
)
from concept_engine.verify_bibliography_batch import message_digest


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class PhyllotaxisReplayTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.directory = Path(DEFAULT_BUNDLE).parent
        self.inputs = {}
        original = {"id": EXISTING_ID, "title": "The Algorithmic Beauty of Plants",
                    "author": "Ada Plant and Beatrice Stem", "year": "1990",
                    "url": "https://author.example/book.pdf", "source_type": "scientific-monograph",
                    "verification": "author-hosted-full-text", "domain": "phyllotaxis", "scope": "Comparison only"}
        old = {"id": "OLD", "title": "Older source", "author": "Other Writer", "year": "1980",
               "url": "https://publisher.example/older", "source_type": "scientific-article",
               "verification": "metadata-only"}
        catalog = [{"id": i, "name": "Concept " + str(i), "bibliography": {
            "reference_ids": ["OLD"] + ([EXISTING_ID] if i == 576 else []),
            "primary_source_verified": False, "scientific_evidence_for_claim": False}}
            for i in range(1, 582)]
        references = {"count": 2, "records": [old, original]}
        self.put_input("baseline", {"catalog": catalog, "references": references}, compressed=True)
        self.rows = [{"id": "ci-one", "title": "Phyllotaxis I", "author": "Ada Plant", "year": 2020,
                      "doi": "10.1234/ci", "url": "https://doi.org/10.1234/ci"},
                     {"id": "target-one", "title": "Golden angle II", "author": "Ada Plant", "year": 2021,
                      "doi": "10.1234/target", "url": "https://doi.org/10.1234/target"}]
        snapshots = {}
        for row in self.rows + [{**original, "doi": EXISTING_DOI}]:
            authors = [{"given": "Ada", "family": "Plant"}]
            if row["doi"] == EXISTING_DOI:
                authors.append({"given": "Beatrice", "family": "Stem"})
            message = {"DOI": row["doi"], "title": [row["title"]], "author": authors,
                       "issued": {"date-parts": [[int(row["year"])]]},
                       "type": "book" if row["doi"] == EXISTING_DOI else "journal-article"}
            snapshots[row["doi"]] = {"doi": row["doi"], "metadata_source": "https://api.crossref.org/works/" + row["doi"],
                                      "message": message, "message_sha256": message_digest(message),
                                      "response_sha256": "a" * 64, "retrieved_at": "2026-12-04T10:00:00+00:00"}
        self.put_input("metadata", snapshots)
        for label, row, concepts in (("ci", self.rows[0], [577]), ("targeted", self.rows[1], [576, 577])):
            self.put_input("discovery_" + label, {"candidate_count": 1, "candidates": [row]}, compressed=label == "ci")
            snapshot = snapshots[row["doi"]]
            review = {"status": "approved", "candidate_id": row["id"],
                      **{"expected_" + key: row[key] for key in ("doi", "title", "author", "year")},
                      "concept_ids": concepts, "source_type": "scientific-article", "domain": "phyllotaxis",
                      "reviewer": "Fixture reviewer", "reviewed_at": "2026-12-04",
                      "relevance_note": "Explicit bounded thematic comparison only",
                      "metadata_source": snapshot["metadata_source"],
                      "metadata_response_sha256": snapshot["response_sha256"],
                      "metadata_message_sha256": snapshot["message_sha256"],
                      "metadata_retrieved_at": snapshot["retrieved_at"],
                      "full_text_reviewed": False, "scientific_evidence_for_claim": False}
            discovery_binding = self.inputs["discovery_" + label]
            manifest = {"schema": "keum.bibliography.review-manifest.v2",
                        "snapshot": {"path": discovery_binding["path"], "discovery_sha256": discovery_binding["sha256"]},
                        "metadata_snapshot": self.inputs["metadata"], "reviews": [review]}
            self.put_input("review_" + label, manifest)
            catalog, references, _ = stage(catalog, references, self.read_input("discovery_" + label),
                                           manifest, metadata_bytes=self.read_input("metadata"))
        book_snapshot = snapshots[EXISTING_DOI]
        corrected = {**original, "author": "Ada Plant; Beatrice Stem", "doi": EXISTING_DOI,
                     "publication_type": "book", "metadata_review": {
                         "reviewer": "Fixture reviewer", "reviewed_at": "2026-12-04",
                         "metadata_source": book_snapshot["metadata_source"],
                         "metadata_response_sha256": book_snapshot["response_sha256"],
                         "metadata_message_sha256": book_snapshot["message_sha256"],
                         "metadata_retrieved_at": book_snapshot["retrieved_at"],
                         "full_text_reviewed": False, "scientific_evidence_for_claim": False}}
        before = list(catalog[576]["bibliography"]["reference_ids"])
        update = {"schema": "keum.metadata-correction.v1", "original": original, "corrected": corrected,
                  "doi": EXISTING_DOI, "reviewer": "Fixture reviewer", "reviewed_at": "2026-12-04",
                  "reason": "Check exact publication and add one justified thematic relation",
                  "metadata_snapshot": self.inputs["metadata"], "independent_new_work": False,
                  "concept_link": {"concept_id": 577, "reference_id": EXISTING_ID,
                                   "before": before, "after": before + [EXISTING_ID]}}
        self.put_input("existing_record_update", update)
        references["records"][1] = corrected
        catalog[576]["bibliography"]["reference_ids"] = before + [EXISTING_ID]
        self.write("data/catalog.json", canonical_bytes(catalog))
        self.write("data/references.json", canonical_bytes(references))
        page_bytes = canonical_bytes({"reviews": []})
        self.write("data/page_attributions.json", page_bytes)
        self.bundle = {"schema": SCHEMA, "inputs": self.inputs, "expected": {
            "canonical_catalog_sha256": sha(canonical_bytes(catalog)),
            "canonical_references_sha256": sha(canonical_bytes(references)),
            "page_attributions_sha256": sha(page_bytes), "accepted_count": 2, "added_link_count": 4}}
        self.write_bundle()

    def write(self, name, raw):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)

    def put_input(self, name, value, compressed=False):
        raw = canonical_bytes(value)
        path = str(self.directory / (name + (".json.gz" if compressed else ".json")))
        binding = {"path": path, "sha256": sha(raw)}
        if compressed:
            binding["compression"] = "gzip"
        self.write(path, gzip.compress(raw, mtime=0) if compressed else raw)
        self.inputs[name] = binding

    def read_input(self, name):
        binding = self.inputs[name]
        raw = (self.root / binding["path"]).read_bytes()
        return gzip.decompress(raw) if binding.get("compression") == "gzip" else raw

    def write_bundle(self):
        self.write(DEFAULT_BUNDLE, canonical_bytes(self.bundle))

    def mutate_update(self, callback):
        value = json.loads(self.read_input("existing_record_update"))
        callback(value)
        self.put_input("existing_record_update", value)
        self.write_bundle()

    def test_exact_replay_leaves_every_input_and_canonical_file_untouched(self):
        before = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        catalog, references, report = replay(self.root)
        after = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)
        self.assertEqual((len(catalog), references["count"], report["accepted_count"]), (581, 4, 2))
        self.assertEqual(report["added_link_count"], 4)
        self.assertEqual(report["canonical_files_written"], 0)
        self.assertFalse(report["source_bytes_revalidated"])
        self.assertTrue(report["page_attributions_unchanged"])
        self.assertTrue(report["current_canonical_checked"])
        self.assertEqual(report["comparison_scope"], "current_canonical")

    def test_exact_replay_is_reproducible_across_python_hash_seeds(self):
        script = (
            "import json,sys; from concept_engine.replay_phyllotaxis_followup import replay; "
            "_,_,r=replay(sys.argv[1]); "
            "print(json.dumps([r['catalog_sha256'],r['references_sha256']]))"
        )
        results = []
        for seed in ("1", "9173"):
            result = subprocess.run([sys.executable, "-c", script, str(self.root)],
                                    cwd=Path(__file__).resolve().parents[1],
                                    env={**os.environ, "PYTHONHASHSEED": seed},
                                    text=True, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            results.append(json.loads(result.stdout))
        self.assertEqual(results[0], results[1])

    def test_every_bound_input_rejects_changed_bytes_even_with_identical_json(self):
        for name, binding in self.inputs.items():
            with self.subTest(name=name):
                path = self.root / binding["path"]
                stored = path.read_bytes()
                altered = self.read_input(name) + b"\n"
                path.write_bytes(gzip.compress(altered) if binding.get("compression") else altered)
                with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                    replay(self.root)
                path.write_bytes(stored)

    def test_current_canonical_expected_result_and_page_ledger_are_all_bound(self):
        for name in ("catalog", "references", "page_attributions"):
            with self.subTest(name=name):
                path = self.root / ("data/" + name + ".json")
                raw = path.read_bytes()
                path.write_bytes(raw + b"\n")
                with self.assertRaisesRegex(ValueError, "canonical bytes differ|page-attribution ledger differs"):
                    replay(self.root)
                path.write_bytes(raw)
        self.bundle["expected"]["accepted_count"] = 3
        self.write_bundle()
        with self.assertRaisesRegex(ValueError, "accepted count differs"):
            replay(self.root)

    def checkpoint_bytes(self):
        return {name: (self.root / ("data/" + name + ".json")).read_bytes()
                for name in ("catalog", "references", "page_attributions")}

    def test_supplied_checkpoint_verifies_history_after_current_advances_without_writes(self):
        checkpoint = self.checkpoint_bytes()
        catalog = json.loads(checkpoint["catalog"])
        references = json.loads(checkpoint["references"])
        for index in (1, 2):
            row = {**references["records"][0], "id": "LATER-" + str(index),
                   "title": "Later reviewed source " + str(index)}
            references["records"].append(row)
            catalog[576]["bibliography"]["reference_ids"].append(row["id"])
        references["count"] = len(references["records"])
        self.write("data/catalog.json", canonical_bytes(catalog))
        self.write("data/references.json", canonical_bytes(references))
        self.write("data/page_attributions.json", canonical_bytes({"reviews": [{"id": "LATER-LOCATOR"}]}))
        before = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        with self.assertRaisesRegex(ValueError, "canonical bytes differ"):
            replay(self.root)
        _, historical, report = replay(self.root, checkpoint_bytes=checkpoint)
        after = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)
        self.assertEqual(historical["count"], 4)
        self.assertEqual(references["count"], 6)
        self.assertEqual(report["comparison_scope"], "supplied_checkpoint")
        self.assertFalse(report["current_canonical_checked"])
        self.assertFalse(report["source_bytes_revalidated"])
        self.assertEqual(report["canonical_files_written"], 0)
        self.assertIn("current canonical files were not checked", report["scope"])
        self.assertEqual(report["catalog_sha256"], self.bundle["expected"]["canonical_catalog_sha256"])
        self.assertEqual(report["references_sha256"], self.bundle["expected"]["canonical_references_sha256"])

    def test_supplied_checkpoint_rejects_wrong_bytes_missing_unknown_keys_and_nonbytes(self):
        checkpoint = self.checkpoint_bytes()
        for name in checkpoint:
            with self.subTest(name=name):
                changed = {**checkpoint, name: checkpoint[name] + b"\n"}
                with self.assertRaisesRegex(ValueError, "checkpoint.*differ"):
                    replay(self.root, checkpoint_bytes=changed)
        invalid = [[], {**checkpoint, "unbound": b"{}"},
                   {key: value for key, value in checkpoint.items() if key != "page_attributions"},
                   {**checkpoint, "catalog": checkpoint["catalog"].decode("utf-8")}]
        for value in invalid:
            with self.subTest(value_type=type(value).__name__):
                with self.assertRaisesRegex(ValueError, "checkpoint"):
                    replay(self.root, checkpoint_bytes=value)

    def test_supplied_checkpoint_keeps_input_and_expected_result_bindings_strict(self):
        checkpoint = self.checkpoint_bytes()
        path = self.root / self.inputs["metadata"]["path"]
        original = path.read_bytes()
        path.write_bytes(original + b"\n")
        with self.assertRaisesRegex(ValueError, "metadata SHA-256 mismatch"):
            replay(self.root, checkpoint_bytes=checkpoint)
        path.write_bytes(original)
        self.bundle["expected"]["canonical_references_sha256"] = "0" * 64
        self.write_bundle()
        with self.assertRaisesRegex(ValueError, "references replay SHA-256 mismatch"):
            replay(self.root, checkpoint_bytes=checkpoint)

    def test_cli_accepts_explicit_json_and_gzip_checkpoint_after_current_changes(self):
        values = {name: json.loads(raw) for name, raw in self.checkpoint_bytes().items()}
        self.write("data/references.json", b'{"later_current_state":true}\n')
        for suffix, stored in ((".json", json.dumps(values).encode()),
                               (".json.gz", gzip.compress(json.dumps(values).encode(), mtime=0))):
            with self.subTest(suffix=suffix):
                name = "data/explicit-checkpoint" + suffix
                self.write(name, stored)
                before = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
                output = StringIO()
                with patch.object(replay_module, "ROOT", self.root), redirect_stdout(output):
                    status = replay_module.main(["--checkpoint", name])
                self.assertEqual(status, 0, output.getvalue())
                report = json.loads(output.getvalue())
                self.assertFalse(report["current_canonical_checked"])
                self.assertEqual(report["comparison_scope"], "supplied_checkpoint")
                after = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
                self.assertEqual(before, after)

    def test_cli_rejects_checkpoint_traversal_duplicate_keys_and_unbound_shapes(self):
        values = {name: json.loads(raw) for name, raw in self.checkpoint_bytes().items()}
        invalid = [
            ("", None),
            ("../outside.json", None),
            ("data/duplicate.json", b'{"catalog":[],"catalog":[],"references":{},"page_attributions":{}}'),
            ("data/unknown.json", canonical_bytes({**values, "unbound": {}})),
            ("data/missing.json", canonical_bytes({"catalog": values["catalog"], "references": values["references"]})),
            ("data/wrong-shape.json", canonical_bytes({**values, "catalog": {}})),
            ("data/truncated.json.gz", gzip.compress(canonical_bytes(values))[:12]),
        ]
        for name, raw in invalid:
            with self.subTest(name=name):
                if raw is not None:
                    self.write(name, raw)
                output = StringIO()
                with patch.object(replay_module, "ROOT", self.root), redirect_stdout(output):
                    status = replay_module.main(["--checkpoint", name])
                self.assertEqual(status, 2, output.getvalue())
                self.assertEqual(json.loads(output.getvalue())["status"], "replay_failed")

    def test_rebound_correction_cannot_change_identity_original_scope_or_evidence(self):
        original = self.read_input("existing_record_update")
        mutations = [
            lambda u: u["original"].update(year="1989"),
            lambda u: u["corrected"].update(doi="10.1234/unrelated"),
            lambda u: (u.update(doi="10.1234/unrelated"), u["corrected"].update(doi="10.1234/unrelated")),
            lambda u: u["corrected"].update(title="Unrelated title"),
            lambda u: u["corrected"].update(year="2012"),
            lambda u: u["corrected"].update(url="https://publisher.example/another-edition"),
            lambda u: u["corrected"].update(scope="Physical claim proved"),
            lambda u: u["corrected"]["metadata_review"].update(full_text_reviewed=True),
            lambda u: u.update(independent_new_work=True),
            lambda u: u["metadata_snapshot"].update(sha256="0" * 64),
        ]
        for index, mutate in enumerate(mutations):
            with self.subTest(index=index):
                self.put_input("existing_record_update", json.loads(original))
                self.mutate_update(mutate)
                with self.assertRaises(ValueError):
                    replay(self.root)

    def test_rebound_link_cannot_remove_reorder_duplicate_or_retarget_references(self):
        original = self.read_input("existing_record_update")
        mutations = [
            lambda u: u["concept_link"].update(after=[EXISTING_ID]),
            lambda u: u["concept_link"].update(after=list(reversed(u["concept_link"]["after"]))),
            lambda u: u["concept_link"]["after"].append(EXISTING_ID),
            lambda u: u["concept_link"].update(concept_id=576),
            lambda u: u["concept_link"].update(reference_id="OLD"),
        ]
        for index, mutate in enumerate(mutations):
            with self.subTest(index=index):
                self.put_input("existing_record_update", json.loads(original))
                self.mutate_update(mutate)
                with self.assertRaisesRegex(ValueError, "existing link"):
                    replay(self.root)

    def test_bundle_rejects_path_escape_and_unbound_or_substituted_review(self):
        self.inputs["baseline"]["path"] = "../outside.json"
        self.write_bundle()
        with self.assertRaisesRegex(ValueError, "repository-relative"):
            replay(self.root)
        self.inputs["baseline"]["path"] = str(self.directory / "baseline.json.gz")
        manifest = json.loads(self.read_input("review_ci"))
        manifest["reviews"][0]["expected_doi"] = "10.1234/substituted"
        self.put_input("review_ci", manifest)
        self.write_bundle()
        with self.assertRaisesRegex(ValueError, "Candidate DOI mismatch"):
            replay(self.root)


if __name__ == "__main__":
    unittest.main()
