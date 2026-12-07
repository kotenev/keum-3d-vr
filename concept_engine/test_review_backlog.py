import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

try:
    from .review_backlog import collect, packet, build, INPUTS, ROOT, DEFAULT_METADATA
except ImportError:
    from review_backlog import collect, packet, build, INPUTS, ROOT, DEFAULT_METADATA


class BacklogTests(unittest.TestCase):
    def fixture(self):
        catalog = [{"id": 1, "name": "Concept", "bibliography": {"reference_ids": ["R1", "R2"]}}]
        refs = {"records": [{"id": "R1", "title": "First", "doi": "10.1/ONE"},
                            {"id": "R2", "title": "Second", "doi": "https://doi.org/10.1/one"}]}
        pages = {"reviews": [{"id": name, "concept_id": 1, "reference_id": "R1", "statement": name}
                              for name in ["P1", "P2"]]}
        claims = {"claims": []}
        images = {"records": [{"concept_id": 1, "status": "not-reviewed"}]}
        metadata = {"findings": [{"conflict_id": "F1", "status": "unresolved", "subject": "doi:10.1/one",
                                  "field": "year", "classification": "conflict", "observed_values": []}],
                    "summary": {"unresolved_findings": 1, "unresolved_contradictions": 1,
                                "stale_resolutions": 0}}
        return [catalog, refs, pages, claims, images, metadata, ["laboratory missing"]]

    def test_multiple_attributions_do_not_erase_two_pairs_or_multiply_sources(self):
        result = collect(*self.fixture())
        self.assertEqual(result["summary"]["passage_rows"], 2)
        self.assertEqual(result["summary"]["located_pairs"], 1)
        self.assertEqual(result["summary"]["pending_passage_pairs"], 1)
        self.assertEqual(result["summary"]["normalized_doi_count"], 1)
        self.assertIsNone(result["summary"]["independent_work_count"])
        self.assertEqual(result["scientific_claims_approved"], 0)

    def test_removed_link_and_duplicate_metadata_findings_fail(self):
        data = self.fixture()
        data[0][0]["bibliography"]["reference_ids"] = ["R2"]
        with self.assertRaisesRegex(ValueError, "no longer linked"):
            collect(*data)
        data = self.fixture()
        data[5]["findings"] *= 2
        data[5]["summary"]["unresolved_findings"] = 2
        with self.assertRaisesRegex(ValueError, "Duplicate metadata"):
            collect(*data)

    def test_task_identity_stable_but_content_and_packet_are_not_approvals(self):
        data = self.fixture()
        first = collect(*data)
        data[1]["records"][1]["title"] = "Corrected title"
        second = collect(*data)
        self.assertEqual([x["id"] for x in first["tasks"]], [x["id"] for x in second["tasks"]])
        first.update(input_manifest={"references": {"sha256": "a" * 64}}, queue_sha256="b" * 64)
        task = packet(first, first["tasks"][0]["id"])
        self.assertIsNone(task["decision"])
        self.assertFalse(task["canonical_promotion_permitted"])
        with self.assertRaises(ValueError):
            packet(first, "absent")

    def test_reference_byte_change_rejects_stale_full_metadata_audit(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in INPUTS.values():
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((ROOT / name).read_bytes())
            target = root / INPUTS["references"]
            target.write_bytes(target.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "stale"):
                build(DEFAULT_METADATA, root)


if __name__ == "__main__":
    unittest.main()
