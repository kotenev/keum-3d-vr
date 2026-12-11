"""Real failed-run replay and adversarial limits for two explicit re-reviews."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from bibliography_tools import live_metadata_revisions as live
from bibliography_tools import metadata_remediation as mr
from concept_engine.metadata_conflicts import digest


class LiveMetadataRevisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.review, cls.validation = live.validate()
        cls.before = live.checked(cls.review["failed_input"], live.ROOT)
        cls.failed = live.checked(cls.review["failed_after"], live.ROOT)
        cls.after, cls.audit = live.apply(cls.before)
        cls.ids = {r["conflict_id"] for r in cls.review["revisions"]}
        cls.registry = live.checked(cls.review["active_registry"], live.ROOT)
        cls.ledger = live.checked(cls.review["live_ledger"], live.ROOT)

    def test_retained_failure_reproduces_without_rewriting_history(self):
        failed, _ = mr.apply_remediation(self.before)
        self.assertEqual(failed, self.failed)
        self.assertEqual(failed["summary"]["stale_resolutions"], 2)
        self.assertEqual(self.validation["archive"]["conclusion_preserved"], "failure")
        self.assertEqual(self.validation["archive"]["members_verified"], 6)

    def test_reviewed_changes_pass_with_same_selected_values_and_full_observations(self):
        self.assertEqual(self.after["summary"]["stale_resolutions"], 0)
        self.assertEqual(self.after["summary"]["unresolved_findings"], 734)
        self.assertEqual(self.after["summary"]["unresolved_contradictions"], 3)
        self.assertEqual(self.after["summary"]["statuses"]["resolved"], 198)
        self.assertEqual(self.before["observations"], self.after["observations"])
        self.assertEqual([x["conflict_id"] for x in self.before["findings"]],
                         [x["conflict_id"] for x in self.after["findings"]])
        for key in ("human_reviews_added", "claims_promoted", "canonical_records_changed", "doi_merges"):
            self.assertEqual(self.audit[key], 0)
        self.assertEqual(self.audit["live_revision_review"]["new_network_requests"], 0)
        self.assertFalse(self.audit["live_revision_review"]["raw_sources_revalidated"])
        pair = next(f for f in self.after["findings"] if f["conflict_id"] in self.ids and f["field"] == "doi")
        self.assertEqual(pair["resolution"]["validation"]["outcome"], "documented_version_relation")
        self.assertIsNone(pair["selected_value"])
        self.assertFalse(pair["resolution"]["validation"]["merge_permitted"])

    def test_subsequent_unreviewed_provider_id_still_reopens_pair(self):
        changed = copy.deepcopy(self.before)
        finding = next(f for f in changed["findings"] if f["conflict_id"] in self.ids and f["field"] == "doi")
        finding["observed_values"][0]["source_identity"] = "https://openalex.org/W9999999999"
        after, _ = live.apply(changed)
        result = next(f for f in after["findings"] if f["conflict_id"] == finding["conflict_id"])
        self.assertEqual(result["status"], "resolution_stale")
        self.assertEqual(result["resolution"]["reason"], "field_observations_changed")

    def test_subsequent_unreviewed_year_is_never_accepted(self):
        changed = copy.deepcopy(self.before)
        finding = next(f for f in changed["findings"] if f["conflict_id"] in self.ids and f["field"] == "year")
        value = finding["observed_values"][0]
        value.update(value=2027, normalized="2027")
        after, _ = live.apply(changed)
        result = next(f for f in after["findings"] if f["conflict_id"] == finding["conflict_id"])
        self.assertEqual(result["status"], "resolution_stale")
        self.assertIsNone(result["selected_value"])

    def test_preexisting_stale_result_is_never_erased(self):
        changed = copy.deepcopy(self.before)
        finding = next(f for f in changed["findings"] if f["conflict_id"] in self.ids)
        finding["status"] = "resolution_stale"
        finding["resolution"] = {"status": "stale", "reason": "separate_unreviewed_problem"}
        changed["summary"]["stale_resolutions"] = 1
        after, _ = live.apply(changed)
        result = next(f for f in after["findings"] if f["conflict_id"] == finding["conflict_id"])
        self.assertEqual(result, finding)
        self.assertGreaterEqual(after["summary"]["stale_resolutions"], 1)

    def test_wrong_doi_pair_cannot_borrow_valid_version_relation(self):
        changed = copy.deepcopy(self.before)
        finding = next(f for f in changed["findings"] if f["conflict_id"] in self.ids and f["field"] == "doi")
        finding["subjects"][0] = "doi:10.1234/unrelated"
        after, _ = live.apply(changed)
        result = next(f for f in after["findings"] if f["conflict_id"] == finding["conflict_id"])
        self.assertEqual(result["status"], "resolution_stale")
        self.assertEqual(result["resolution"]["reason"], "doi_identity_scope_invalid")

    def mutated_manifest(self, directory, mutate):
        review, registry, ledger = copy.deepcopy((self.review, self.registry, self.ledger))
        mutate(review, registry, ledger)
        def write(name, value):
            path = directory / name
            path.write_text(json.dumps(value))
            return {"path": str(path.relative_to(live.ROOT)),
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        review["active_registry"] = write("active.json", registry)
        ledger["active_registry"] = review["active_registry"]
        review["live_ledger"] = write("ledger.json", ledger)
        return write("review.json", review)["path"]

    def test_rehashed_unreviewed_registry_change_is_rejected(self):
        def mutate(review, registry, ledger):
            d = next(d for d in registry["decisions"] if d["conflict_id"] not in self.ids)
            d["rationale"] += " unreviewed change"
        with tempfile.TemporaryDirectory(dir=live.ROOT / "build") as temporary:
            manifest = self.mutated_manifest(Path(temporary), mutate)
            with self.assertRaisesRegex(ValueError, "unreviewed registry content changed"):
                live.validate(manifest_path=manifest)

    def test_rehashed_revision_cannot_add_future_assertion(self):
        def mutate(review, registry, ledger):
            d = next(d for d in registry["decisions"] if d["conflict_id"] in self.ids)
            probe = copy.deepcopy(d["reviewed_field_assertions"][0])
            probe["source_identity"] = "unreviewed_future_provider"
            d["reviewed_field_assertions"].append(probe)
            d["evidence_sha256"] = digest(d["reviewed_field_assertions"])
            row = next(r for r in review["revisions"] if r["conflict_id"] == d["conflict_id"])
            row["new_decision_sha256"] = digest(d)
        with tempfile.TemporaryDirectory(dir=live.ROOT / "build") as temporary:
            manifest = self.mutated_manifest(Path(temporary), mutate)
            with self.assertRaisesRegex(ValueError, "outside the exact reviewed union"):
                live.validate(manifest_path=manifest)

    def test_rehashed_revision_cannot_change_selected_value(self):
        def mutate(review, registry, ledger):
            d = next(d for d in registry["decisions"] if d["conflict_id"] in self.ids and d["field"] == "year")
            d["selected_value"] = 2012
            row = next(r for r in review["revisions"] if r["conflict_id"] == d["conflict_id"])
            row["new_decision_sha256"] = digest(d)
        with tempfile.TemporaryDirectory(dir=live.ROOT / "build") as temporary:
            manifest = self.mutated_manifest(Path(temporary), mutate)
            with self.assertRaisesRegex(ValueError, "outcome or identity: selected_value"):
                live.validate(manifest_path=manifest)

    def test_live_ledger_cannot_rebind_previous_baseline(self):
        def mutate(review, registry, ledger):
            ledger["baseline"]["sha256"] = "0" * 64
        with tempfile.TemporaryDirectory(dir=live.ROOT / "build") as temporary:
            manifest = self.mutated_manifest(Path(temporary), mutate)
            with self.assertRaisesRegex(ValueError, "more than the active registry"):
                live.validate(manifest_path=manifest)


if __name__ == "__main__":
    unittest.main()
