import copy
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from concept_engine import replay_source_review as module


class SourceReviewReplayTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        shutil.copytree(module.ROOT / "data", self.root / "data")
        # This suite exercises the published 93-row checkpoint; the current
        # append-only extension is tested by bibliography_tools.test_replay.
        historical = module.ROOT / "data/bibliography_remediation_2026-12-10/baseline/predecessor/data/page_attributions.json"
        (self.root / "data/page_attributions.json").write_bytes(historical.read_bytes())
        self.path = self.root / module.DEFAULT_BUNDLE
        self.bundle = json.loads(self.path.read_bytes())
        self.baseline = json.loads(gzip.decompress((self.root / self.bundle["inputs"]["baseline"]["path"]).read_bytes()))

    def rebind(self, name, mutate):
        binding = self.bundle["inputs"][name]
        path = self.root / binding["path"]
        original = path.read_bytes()
        value = json.loads(gzip.decompress(original) if binding.get("compression") == "gzip" else original)
        mutate(value)
        raw = module.canonical_bytes(value)
        stored = gzip.compress(raw, mtime=0) if binding.get("compression") == "gzip" else raw
        path.write_bytes(stored)
        binding["sha256"] = hashlib.sha256(raw).hexdigest()
        if "stored_sha256" in binding:
            binding["stored_sha256"] = hashlib.sha256(stored).hexdigest()
        self.path.write_bytes(module.canonical_bytes(self.bundle))

    def test_exact_read_only_offline_replay_preserves_history_and_no_science_approval(self):
        before = {name: (self.root / ("data/" + name + ".json")).read_bytes() for name in module.helpers.CHECKPOINT_NAMES}
        with patch("urllib.request.urlopen", side_effect=AssertionError("network")), \
             patch("subprocess.run", side_effect=AssertionError("raw source read")):
            catalog, refs, ledger, report = module.replay(self.root)
        self.assertEqual(report["status"], "verified_exact_replay")
        self.assertEqual(refs["records"][:-1], self.baseline["references"]["records"])
        self.assertEqual(ledger["reviews"][:82], self.baseline["page_attributions"]["reviews"])
        self.assertEqual(report["added_passage_count"], 11)
        self.assertEqual(report["added_concept_reference_pairs"], 9)
        self.assertEqual(report["added_thematic_links"], 1)
        self.assertFalse(report["source_bytes_revalidated"])
        self.assertFalse(report["doi_alias_replay"]["record_merge_permitted"])
        self.assertEqual(report["scientific_claims_verified"], 0)
        self.assertEqual(report["human_passage_reviews_added"], 0)
        self.assertFalse(report["previous_replay"]["current_canonical_checked"])
        self.assertEqual(before, {name: (self.root / ("data/" + name + ".json")).read_bytes() for name in before})

    def test_source_rows_cannot_be_changed_without_binding(self):
        path = self.root / self.bundle["inputs"]["passages"]["path"]
        value = json.loads(path.read_bytes())
        value["reviews"][0]["statement"] = "Changed"
        path.write_bytes(module.canonical_bytes(value))
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            module.replay(self.root)

    def test_rebound_false_scientific_or_human_approval_is_rejected(self):
        self.rebind("passages", lambda value: value["reviews"][0].update(scientific_support_for_concept=True))
        with self.assertRaises(ValueError):
            module.replay(self.root)
        self.rebind("passages", lambda value: value["reviews"][0].update(scientific_support_for_concept=False, human_approved=True))
        with self.assertRaisesRegex(ValueError, "promote human_approved"):
            module.replay(self.root)

    def test_bound_report_cannot_substitute_wrong_table_identity(self):
        def mutate(value):
            next(row for row in value["source_check"]["results"] if row["locator_kind"] == "jats_table")["table_id"] = "OTHER"
        self.rebind("page_source_check", mutate)
        with self.assertRaisesRegex(ValueError, "source check result mismatch"):
            module.replay(self.root)

    def test_older_history_cannot_be_rewritten_by_rebinding_current_baseline(self):
        self.rebind("baseline", lambda value: value["page_attributions"]["reviews"][0].update(statement="Altered historical statement"))
        with self.assertRaisesRegex(ValueError, "canonical/checkpoint bytes differ"):
            module.replay(self.root)

    def test_changed_existing_canonical_record_is_detected(self):
        path = self.root / "data/references.json"
        value = json.loads(path.read_bytes())
        value["records"][0]["title"] = "Unreviewed replacement"
        path.write_bytes(module.canonical_bytes(value))
        with self.assertRaisesRegex(ValueError, "references differs"):
            module.replay(self.root)

    def test_extra_thematic_link_cannot_pass_original_expected_counts(self):
        self.rebind("reference_addition", lambda value: value["review"]["concept_ids"].append(1))
        with self.assertRaisesRegex(ValueError, "expected count mismatch"):
            module.replay(self.root)

    def test_explicit_historical_checkpoint_does_not_claim_current_canonical(self):
        checkpoint = {name: (self.root / ("data/" + name + ".json")).read_bytes() for name in module.helpers.CHECKPOINT_NAMES}
        (self.root / "data/references.json").write_text("{}\n")
        _, _, _, report = module.replay(self.root, checkpoint_bytes=checkpoint)
        self.assertFalse(report["current_canonical_checked"])
        self.assertEqual(report["comparison_scope"], "supplied_checkpoint")
        self.assertEqual((self.root / "data/references.json").read_text(), "{}\n")


if __name__ == "__main__":
    unittest.main()
