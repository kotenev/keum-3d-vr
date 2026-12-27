"""Both run-104 reviews are exact, and later drift must still fail closed."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from bibliography_tools import metadata_review_104 as revision
from concept_engine.metadata_conflicts import ROOT, digest, field_assertions, field_evidence_digest


class MetadataReview104Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = []
        for stage, count in (("audit", 3), ("remediation", 12)):
            active = revision.registry(stage)
            packet = json.loads((ROOT / active["review"]["path"]).read_bytes())
            base = json.loads((ROOT / packet["predecessor"]["path"]).read_bytes())
            cls.cases.append((count, packet, base, active))

    def test_only_the_reviewed_assertions_are_added(self):
        for count, packet, base, active in self.cases:
            cases = {r["conflict_id"]: r for r in packet["reviews"]}
            self.assertEqual(len(cases), count)
            self.assertEqual(base.get("withdrawals", []), active["withdrawals"])
            for old, new in zip(base["decisions"], active["decisions"], strict=True):
                cid = old["conflict_id"]
                self.assertEqual(cid, new["conflict_id"])
                if cid not in cases:
                    self.assertEqual(old, new)
                    continue
                finding = cases[cid]["finding"]
                self.assertEqual(digest(old), new["supersedes"]["decision_sha256"])
                self.assertNotEqual(old["resolution_id"], new["resolution_id"])
                self.assertEqual(old["selected_value"], new["selected_value"])
                self.assertEqual(old["verification"], new["verification"])
                self.assertEqual(old["required_bindings"], new["required_bindings"][:-2])
                union = old["reviewed_field_assertions"] + field_assertions(finding["observed_values"])
                self.assertCountEqual(set(map(digest, union)), map(digest, new["reviewed_field_assertions"]))
                with self.assertRaisesRegex(ValueError, "field_observations_changed"):
                    revision.check(old, finding, ROOT)
                proof = revision.check(new, finding, ROOT)
                self.assertFalse(proof["raw_source_revalidated"])
                if finding["field"] == "doi":
                    self.assertIsNone(new["selected_value"])
                    self.assertFalse(proof["merge_permitted"])

    def test_the_three_raw_bylines_match_the_citation_and_publisher(self):
        for row in self.cases[0][1]["reviews"]:
            observed = row["finding"]["observed_values"]
            for source in ("canonical_record", "reviewed_publisher_metadata", "discovery_provider"):
                matches = [v["value"] for v in observed if v["source_kind"] == source and
                           (source != "discovery_provider" or v.get("representation") == "openalex_raw_author_name")]
                self.assertEqual(matches, [row["selected_value"]])

    def test_another_change_in_identity_order_or_context_reopens_the_case(self):
        for _, packet, _, active in self.cases:
            decisions = {d["conflict_id"]: d for d in active["decisions"]}
            for row in packet["reviews"]:
                for mutation in ("source", "field"):
                    finding = copy.deepcopy(row["finding"])
                    obs = next(v for v in finding["observed_values"] if v["provider"] == "openalex")
                    if mutation == "source":
                        obs["source_identity"] = "https://openalex.org/W0000000"
                    elif finding["field"] == "author":
                        obs["value"].reverse()
                        obs["normalized"].reverse()
                    else:
                        obs["identity_context"]["type"] = ["unreviewed"]
                    finding["evidence_sha256"] = field_evidence_digest(finding["observed_values"])
                    with self.subTest(case=row["subject"], mutation=mutation):
                        with self.assertRaisesRegex(ValueError, "field_observations_changed"):
                            revision.check(decisions[row["conflict_id"]], finding, ROOT)

    def test_changed_review_and_output_collision_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for _, packet, _, active in self.cases:
                path = root / active["review"]["path"]
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((ROOT / active["review"]["path"]).read_bytes() + b" ")
                with self.assertRaisesRegex(ValueError, "binding_hash_mismatch"):
                    revision.registry(packet["stage"], root)
            out = revision.store(root, "fixture.json", {"test": 1})
            self.assertEqual(out, revision.store(root, "fixture.json", {"test": 1}))
            with self.assertRaisesRegex(ValueError, "already exists"):
                revision.store(root, "fixture.json", {"test": 2})
