import copy
import gzip
import json
from pathlib import Path
import tempfile
import unittest

from bibliography_tools import bibliography_status as status


BASE = {"id": "fixture", "observed_at": "2026-01-02T03:04:05+00:00", "source_commit": "a" * 40,
        "source_state": "archived_ci_artifact"}


def finding(identifier, subject, state="unresolved", classification="possible_variant", evidence="a"):
    return {"conflict_id": identifier, "subject": subject, "field": "author", "status": state,
            "classification": classification, "evidence_sha256": evidence * 64}


def report(rows, observations):
    open_rows = [row for row in rows if row["status"] in status.OPEN]
    return {"schema": "keum.bibliography.metadata-conflicts.v1", "findings": rows, "observations": observations,
            "input_manifest": [{"document": "historical.json", "sha256": "b" * 64}],
            "summary": {"findings": len(rows), "unresolved_findings": len(open_rows),
                        "unresolved_contradictions": sum(row["classification"] in status.CONTRADICTIONS for row in open_rows),
                        "stale_resolutions": sum(row["status"] == "resolution_stale" for row in rows), "input_errors": 0}}


class StatusTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.observations = [{"subject": "doi:canonical", "kind": "canonical_record"},
                             {"subject": "doi:canonical", "kind": "discovery_provider"},
                             {"subject": "doi:canonical", "kind": "crossref_snapshot"},
                             {"subject": "doi:candidate", "kind": "discovery_provider"},
                             {"subject": "doi:history", "kind": "historical_correction_before"}]
        self.rows = [finding("canonical-1", "doi:canonical", classification="conflict"),
                     finding("candidate-1", "doi:candidate"),
                     finding("history-1", "doi:history", state="resolution_stale", classification="conflict")]

    def snapshot(self, rows=None, name="before", **updates):
        path = self.root / (name + ".json.gz")
        path.write_bytes(gzip.compress(status.encoded(report(self.rows if rows is None else rows, self.observations)), mtime=0))
        spec = {**BASE, "id": name, "scope": "canonical_discovery_historical_union", "path": path.name, **updates}
        return status.metadata_snapshot(spec, self.root)

    def test_scopes_are_disjoint_but_evidence_origins_overlap(self):
        snapshot = self.snapshot()
        counts = {row["name"]: row["value"] for row in snapshot["metrics"]}
        self.assertEqual(counts["open_findings"], 3)
        self.assertEqual(counts["open_contradictions"], 2)
        self.assertEqual(counts["stale_resolution_findings"], 1)
        self.assertEqual(sum(counts["open_findings:" + scope] for scope in status.SUBJECT_SCOPES), 3)
        self.assertEqual(counts["open_with_observation_kind:discovery_provider"], 2)
        self.assertEqual(counts["open_with_observation_kind:canonical_record"], 1)
        canonical = next(row for row in snapshot["findings"] if row["stable_id"] == "canonical-1")
        self.assertEqual(canonical["subject_scope"], "canonical_subject")
        for metric in snapshot["metrics"]:
            self.assertEqual(metric["date"], BASE["observed_at"])
            self.assertEqual(metric["source_commit"], BASE["source_commit"])
            self.assertEqual(metric["source_snapshot"], "before")
            self.assertIn("metadata_report", metric["source_sha256"])
            self.assertTrue(metric["scope"])

    def test_equal_counts_do_not_hide_population_changes_or_resolve_removed_items(self):
        before = self.snapshot()
        rows = [finding("canonical-1", "doi:canonical", state="resolved", classification="conflict", evidence="c"),
                finding("history-1", "doi:history", state="resolution_stale", classification="conflict"),
                finding("new-1", "doi:candidate")]
        after = self.snapshot(rows, "after")
        delta = status.compare_snapshots(before, after)
        self.assertEqual(delta["removed_ids"], ["candidate-1"])
        self.assertEqual(delta["added_ids"], ["new-1"])
        self.assertEqual(delta["removed_open_ids_not_claimed_resolved"], ["candidate-1"])
        self.assertEqual(delta["explicitly_resolved_shared_ids"], ["canonical-1"])
        self.assertFalse(delta["identical_finding_population"])
        self.assertEqual(delta["changed_shared_findings"][0]["before"]["evidence_sha256"], "a" * 64)
        self.assertEqual(delta["changed_shared_findings"][0]["after"]["evidence_sha256"], "c" * 64)

    def test_duplicate_ids_and_forged_summary_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate_metadata"):
            self.snapshot(self.rows + [copy.deepcopy(self.rows[0])])
        document = report(self.rows, self.observations)
        document["summary"]["unresolved_findings"] = 0
        path = self.root / "forged.json"
        path.write_bytes(status.encoded(document))
        with self.assertRaisesRegex(ValueError, "summary_disagrees"):
            status.metadata_snapshot({**BASE, "scope": "fixture", "path": path.name}, self.root)

    def test_provenance_requires_full_commit_and_timezone(self):
        for key, value in (("observed_at", "2026-01-01"), ("source_commit", "aaaaaaa"), ("source_state", "latest")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                status.snapshot_identity({**BASE, key: value})

    def test_unknown_historical_date_and_generated_commit_are_not_invented(self):
        identity = status.snapshot_identity({**BASE, "observed_at": None, "date_status": "not_recorded",
                                             "source_commit": None, "source_commit_status": "not_recorded",
                                             "checked_in_commit": "b" * 40, "source_state": "archived_report_bytes"})
        self.assertIsNone(identity["observed_at"])
        self.assertIsNone(identity["source_commit"])
        self.assertEqual(identity["checked_in_commit"], "b" * 40)
        with self.assertRaisesRegex(ValueError, "explicit_status"):
            status.snapshot_identity({**BASE, "observed_at": None})

    def test_compressed_and_uncompressed_binding_retains_exact_bytes(self):
        snapshot = self.snapshot()
        binding = snapshot["input_manifest"]["metadata_report"]
        raw = (self.root / binding["path"]).read_bytes()
        self.assertEqual(binding["stored_sha256"], status.sha(raw))
        self.assertEqual(binding["sha256"], status.sha(gzip.decompress(raw)))
        self.assertNotEqual(binding["stored_sha256"], binding["sha256"])

    def test_current_registry_uses_distinct_denominators_and_dynamic_rows(self):
        snapshot = status.registry_snapshot({**BASE, "id": "canonical", "source_state": "working_tree_bytes"})
        counts = {row["name"]: row["value"] for row in snapshot["metrics"]}
        pages = json.loads((status.ROOT / "data/page_attributions.json").read_bytes())["reviews"]
        pairs = {(row["concept_id"], row["reference_id"]) for row in pages}
        self.assertEqual(counts["passage_attributions"], len(pages))
        self.assertEqual(counts["located_pairs"], len(pairs))
        self.assertEqual(counts["pairs_without_passage"] + len(pairs), counts["thematic_pairs"])
        self.assertAlmostEqual(counts["located_pair_percent"], 100 * len(pairs) / counts["thematic_pairs"])
        self.assertIsNone(counts["independent_work_count"])

    def test_source_checks_keep_their_own_reviewset_and_do_not_approve_new_passages(self):
        rows = [{"review_id": "old-passage", "reference_id": "old-reference", "concept_id": 1,
                 "locator_kind": "pdf_page", "source_url": "https://example.org/a.pdf", "status": "matched_page_excerpt",
                 "scientific_support_established": False, "whole_work_reviewed": False,
                 "observed_sha256": "d" * 64, "pdf_page_index": 1, "actual_pdf_page_count": 3}]
        document = {"schema": "keum.page-source-checks.v1", "mode": "online", "results": rows,
                    "checked_reviews": 1, "matched_count": 1, "blocked_count": 0, "unique_source_representations": 1,
                    "status_counts": {"matched_page_excerpt": 1}, "scientific_claims_approved": 0,
                    "new_passage_reviews": 0, "ledger_modified": False}
        path = self.root / "checks.json"
        path.write_bytes(status.encoded(document))
        result = status.source_check_snapshot({**BASE, "path": path.name}, self.root)
        self.assertEqual(result["checked_review_ids"], ["old-passage"])
        self.assertFalse(result["applies_to_current_registry_automatically"])
        self.assertTrue(all(row["reviewset_sha256"] == result["reviewset_sha256"] for row in result["metrics"]))
        document["results"][0]["pdf_page_index"] = 2
        path.write_bytes(status.encoded(document))
        changed = status.source_check_snapshot({**BASE, "path": path.name}, self.root)
        self.assertNotEqual(changed["reviewset_sha256"], result["reviewset_sha256"])
        document["matched_count"] = 2
        path.write_bytes(status.encoded(document))
        with self.assertRaisesRegex(ValueError, "summary_disagrees"):
            status.source_check_snapshot({**BASE, "path": path.name}, self.root)


if __name__ == "__main__":
    unittest.main()
