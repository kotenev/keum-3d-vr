"""The supplement must not mutate historical inputs or invent source matches."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from bibliography_tools import passage_followup as followup


class PassageFollowupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog, cls.references, cls.baseline = [json.loads((followup.ROOT / name).read_bytes())
                                                    for name in followup.INPUTS]
        cls.supplement = json.loads((followup.ROOT / followup.DIRECTORY / "supplement.json").read_bytes())

    def combine(self, supplement):
        return followup.combined_reviews(self.catalog, self.references, self.baseline, supplement)

    def test_exact_eight_new_pairs_and_unchanged_baseline(self):
        before = copy.deepcopy(self.baseline)
        report, combined, *_ = followup.calculate()
        self.assertEqual(self.baseline, before)
        self.assertEqual(combined["reviews"][:len(before["reviews"])], before["reviews"])
        self.assertEqual(report["new_attribution_rows"], 8)
        self.assertEqual(report["newly_located_pair_count"], 8)
        self.assertEqual(report["source_anchors_reproduced"], 8)
        self.assertEqual(report["combined_supplement"]["pending_links"], 7203)
        self.assertEqual(report["combined_supplement"]["links_with_passages"], 126)
        self.assertFalse(report["independent_human_validation"])
        self.assertEqual(report["scientific_claims_approved"], 0)

    def test_duplicate_historical_identity_cannot_replace_a_row(self):
        changed = copy.deepcopy(self.supplement)
        changed["reviews"][0]["id"] = self.baseline["reviews"][0]["id"]
        with self.assertRaisesRegex(ValueError, "duplicate passage ID"):
            self.combine(changed)

    def test_unlinked_source_and_concept_pair_is_rejected(self):
        changed = copy.deepcopy(self.supplement)
        changed["reviews"][0]["concept_id"] = 577
        with self.assertRaisesRegex(ValueError, "unknown or unlinked"):
            self.combine(changed)

    def test_passage_cannot_promote_science_whole_work_or_human_review(self):
        for key, value in (("scientific_support_for_concept", True), ("whole_work_reviewed", True),
                           ("review_method", "human_source_review")):
            with self.subTest(key=key):
                changed = copy.deepcopy(self.supplement)
                changed["reviews"][0][key] = value
                with self.assertRaises(ValueError):
                    self.combine(changed)

    def test_wrong_registered_doi_is_rejected(self):
        changed = copy.deepcopy(self.supplement)
        changed["reviews"][-1]["doi"] = "10.1371/journal.pcbi.1002389"
        with self.assertRaisesRegex(ValueError, "DOI differs"):
            self.combine(changed)

    def test_rebound_manifest_cannot_invent_source_checks(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            manifest = json.loads((followup.ROOT / followup.DIRECTORY / "manifest.json").read_bytes())
            manifest["files_sha256"]["source-checks.json"] = "0" * 64
            (directory / "manifest.json").write_bytes(followup.encoded(manifest))
            with self.assertRaisesRegex(ValueError, "manifest changed"):
                followup.calculate(directory=directory)


if __name__ == "__main__":
    unittest.main()
