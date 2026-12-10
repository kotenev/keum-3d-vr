import copy
import csv
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from concept_engine import editorial_review as editorial
from bibliography_tools import human_review_packets as human


CREATED = "2026-01-01T10:00:00+00:00"
REVIEWED = "2026-01-02T10:00:00+00:00"
NOW = datetime(2026, 1, 2, 11, tzinfo=timezone.utc)
SNAPSHOT = {"id": "human-fixture", "observed_at": CREATED, "source_commit": "a" * 40,
            "source_state": "working_tree_bytes"}


class HumanReviewTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        passage = {"id": "PAGE-ONE", "status": "verified", "reference_id": "REF-ONE", "concept_id": 1,
                   "review_method": "ai_assisted_source_review", "reviewer": "Fixture AI", "reviewed_at": CREATED,
                   "evidence_scope": "located_passage_only", "scientific_support_for_concept": False,
                   "whole_work_reviewed": False, "edition": "Fixture edition", "source_url": "https://example.org/source.pdf",
                   "source_sha256": "b" * 64, "source_identity_note": "Synthetic fixture only", "visual_locator_checked": True,
                   "locator": {"kind": "pdf_page", "pdf_page_index": 0, "pdf_page_count": 2, "printed_page": "1", "section": "Definition"},
                   "excerpt_digest": {"method": "sha256_nfkc_whitespace_dehyphenated_tokens_v1", "sha256": "c" * 64, "word_count": 5},
                   "statement": "The author defines a sequence.", "relation": "mathematical_definition", "scope_note": "Definition only."}
        self.documents = {
            "catalog": [{"id": 1, "name": "Fixture concept", "bibliography": {"reference_ids": ["REF-ONE"]}}],
            "references": {"schema": "keum.references.v1", "records": [{"id": "REF-ONE", "title": "Fixture Work", "year": "2000", "url": "https://example.org/source"}]},
            "passages": {"schema": "keum.page-attributions.v1", "reviews": [passage]},
            "claims": {"schema": "keum.claims.v2", "claims": []}}
        self.paths = {name: self.root / (name + ".json") for name in self.documents}
        self.write_inputs()
        self.inputs = editorial.read_inputs(self.paths)
        self.packet = human.build_packet(self.inputs, SNAPSHOT)
        self.raw = human.encoded(self.packet)

    def write_inputs(self):
        for name, value in self.documents.items():
            self.paths[name].write_bytes(human.encoded(value))

    def completed(self, outcome="accept_as_scoped"):
        doc = human.decision_template(self.packet, human.sha(self.raw))
        doc["review_origin"] = dict(human.ORIGIN)
        base = doc["editorial_decisions"]
        base["reviewer"].update(reviewer_id="fixture-person", display_name="Synthetic Test Reviewer",
                                human_self_attested=True, independence_self_attested=True,
                                independence_statement="Synthetic test fixture; no real person or review claimed.")
        decision = base["decisions"][0]
        decision.update(decision=outcome, reviewed_at=REVIEWED, rationale="Fixture review of the declared definition.")
        source = self.packet["editorial_packet"]["items"][0]["sources"][0]
        decision["attestation"].update(scope_acknowledged=True, no_scientific_promotion=True,
                                       source_examined_at_declared_locator=outcome != "defer", statement_and_limits_checked=outcome != "defer",
                                       source_versions=[] if outcome == "defer" else [{"passage_id": source["id"], "source_url": source["source_url"], "source_sha256": source["source_sha256"]}])
        return doc

    def append(self, doc, **kwargs):
        return human.append_submission(self.root / "ledger.jsonl", self.raw, human.encoded(doc), self.inputs, now=NOW, **kwargs)

    def test_package_is_reproducible_complete_and_has_no_fabricated_reviewer(self):
        a = human.prepare(self.inputs, SNAPSHOT, self.root / "bundle-a")
        b = human.prepare(self.inputs, SNAPSHOT, self.root / "bundle-b")
        self.assertEqual(a, b)
        for row in a["files"]:
            raw = (self.root / "bundle-a" / row["path"]).read_bytes()
            self.assertEqual(human.sha(raw), row["sha256"])
            self.assertEqual(raw, (self.root / "bundle-b" / row["path"]).read_bytes())
        blank = json.loads((self.root / "bundle-a/decisions-template.json").read_bytes())
        self.assertTrue(all(value is None for value in blank["review_origin"].values()))
        self.assertEqual(blank["editorial_decisions"]["reviewer"]["display_name"], "")
        self.assertIsNone(blank["editorial_decisions"]["decisions"][0]["decision"])
        with self.assertRaises(ValueError):
            self.append(blank)
        self.assertFalse((self.root / "ledger.jsonl").exists())

    def test_explicit_import_retains_origin_and_never_authenticates_or_promotes(self):
        receipt = self.append(self.completed())
        raw = (self.root / "ledger.jsonl").read_bytes()
        entry = editorial.read_ledger(raw)[0]
        self.assertEqual(entry["human_review_origin"], human.ORIGIN)
        self.assertEqual(entry["original_submission_sha256"], human.sha(human.encoded(self.completed())))
        result = human.check_packet(self.raw, self.inputs, raw, now=NOW)
        counts = {row["name"]: row["value"] for row in result["metrics"]}
        self.assertEqual(counts["passage_items_with_independent_self_attested_review"], 1)
        self.assertEqual(counts["authenticated_reviewers"], 0)
        self.assertFalse(receipt["identity_authenticated"])
        self.assertEqual(receipt["canonical_records_changed"], 0)
        for name, value in self.documents.items():
            self.assertEqual(json.loads(self.paths[name].read_bytes()), value)

    def test_machine_methods_nonindependence_and_original_author_are_rejected(self):
        for attack in ("method", "actor", "ai", "id", "independence", "original_author", "extra_origin"):
            with self.subTest(attack=attack):
                doc = self.completed()
                if attack == "method": doc["review_origin"]["review_method"] = "ai_assisted_source_review"
                if attack == "actor": doc["review_origin"]["actor_type"] = "model"
                if attack == "ai": doc["review_origin"]["ai_generated_decisions"] = True
                if attack == "id": doc["editorial_decisions"]["reviewer"]["reviewer_id"] = "chatgpt"
                if attack == "independence": doc["editorial_decisions"]["reviewer"]["independence_self_attested"] = False
                if attack == "original_author": doc["editorial_decisions"]["reviewer"]["display_name"] = "Fixture AI"
                if attack == "extra_origin": doc["review_origin"]["override"] = True
                with self.assertRaises(ValueError):
                    self.append(doc)
        self.assertFalse((self.root / "ledger.jsonl").exists())

    def test_duplicate_invalid_hash_and_partial_batch_do_not_append(self):
        doc = self.completed()
        self.append(doc)
        before = (self.root / "ledger.jsonl").read_bytes()
        with self.assertRaisesRegex(ValueError, "duplicate_review"):
            self.append(doc)
        forged = copy.deepcopy(doc)
        forged["editorial_decisions"]["decisions"][0]["attestation"]["source_versions"][0]["source_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            self.append(forged)
        forged = copy.deepcopy(doc)
        forged["editorial_decisions"]["decisions"].append(copy.deepcopy(forged["editorial_decisions"]["decisions"][0]))
        with self.assertRaisesRegex(ValueError, "duplicate_review_item"):
            self.append(forged)
        self.assertEqual(before, (self.root / "ledger.jsonl").read_bytes())

    def test_stale_data_old_packet_and_changed_code_are_rejected(self):
        doc = self.completed()
        self.documents["passages"]["reviews"][0]["scope_note"] = "An updated limitation requiring a fresh review."
        self.write_inputs()
        with self.assertRaises(ValueError):
            self.append(doc)
        current = editorial.read_inputs(self.paths)
        with self.assertRaisesRegex(ValueError, "stale_or_modified"):
            human.append_submission(self.root / "ledger.jsonl", self.raw, human.encoded(doc), current, now=NOW)
        packet = human.build_packet(current, SNAPSHOT)
        packet["code_manifest"][human.CODE_PATHS[0]]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "stale_or_modified"):
            human.validate_packet(packet, current, now=NOW)

    def test_added_passage_is_included_automatically_and_old_decision_not_reused(self):
        self.append(self.completed())
        addition = copy.deepcopy(self.documents["passages"]["reviews"][0])
        addition["id"] = "PAGE-TWO"
        addition["locator"]["pdf_page_index"] = 1
        addition["locator"]["printed_page"] = "2"
        self.documents["passages"]["reviews"].append(addition)
        self.write_inputs()
        current = editorial.read_inputs(self.paths)
        new = human.build_packet(current, SNAPSHOT)
        result = human.check_packet(human.encoded(new), current, (self.root / "ledger.jsonl").read_bytes(), now=NOW)
        counts = {row["name"]: row["value"] for row in result["metrics"]}
        self.assertEqual(len([x for x in new["editorial_packet"]["items"] if x["kind"] == "passage_attribution"]), 2)
        self.assertEqual(counts["passage_items_awaiting_independent_review"], 2)
        self.assertEqual(counts["stale_packet_entries_excluded"], 1)

    def test_deferral_is_preserved_but_does_not_count_as_completed_source_review(self):
        self.append(self.completed("defer"))
        result = human.check_packet(self.raw, self.inputs, (self.root / "ledger.jsonl").read_bytes(), now=NOW)
        counts = {row["name"]: row["value"] for row in result["metrics"]}
        self.assertEqual(counts["current_independent_self_attested_decisions"], 1)
        self.assertEqual(counts["current_non_deferred_independent_decisions"], 0)
        self.assertEqual(counts["passage_items_awaiting_independent_review"], 1)

    def test_valid_supersession_preserves_history_and_locks_expected_hash(self):
        first = self.append(self.completed("defer"))
        doc = self.completed()
        doc["editorial_decisions"]["decisions"][0]["supersedes_entry_sha256"] = first["entry_sha256"][0]
        with self.assertRaisesRegex(ValueError, "ledger_changed"):
            self.append(doc, expected_ledger_sha256="0" * 64)
        second = self.append(doc, expected_ledger_sha256=first["ledger_sha256"])
        self.assertEqual(second["entries_appended"], 1)
        self.assertEqual(len(editorial.read_ledger((self.root / "ledger.jsonl").read_bytes())), 2)

    def test_later_legacy_supersession_does_not_resurrect_old_independent_decision(self):
        first = self.append(self.completed())
        legacy = self.completed("reject")["editorial_decisions"]
        legacy["decisions"][0]["supersedes_entry_sha256"] = first["entry_sha256"][0]
        editorial.append_decisions(self.root / "ledger.jsonl", human.encoded(self.packet["editorial_packet"]),
                                   human.encoded(legacy), self.inputs, now=NOW)
        result = human.check_packet(self.raw, self.inputs, (self.root / "ledger.jsonl").read_bytes(), now=NOW)
        counts = {row["name"]: row["value"] for row in result["metrics"]}
        self.assertEqual(counts["current_independent_self_attested_decisions"], 0)
        self.assertEqual(counts["passage_items_awaiting_independent_review"], 1)

    def test_csv_and_html_preserve_source_context_without_injection(self):
        self.documents["references"]["records"][0]["title"] = '=HYPERLINK("evil") </script><script>alert(1)</script>'
        self.write_inputs()
        packet = human.build_packet(editorial.read_inputs(self.paths), SNAPSHOT)
        csv_rows = list(csv.DictReader(io.StringIO(human.render_csv(packet))))
        self.assertTrue(csv_rows[0]["title"].startswith("'="))
        self.assertEqual(csv_rows[0]["decision"], "")
        self.assertIn('"printed_page": "1"', csv_rows[0]["locator"])
        page = human.render_html(packet, human.decision_template(packet, human.sha(human.encoded(packet))))
        self.assertNotIn('</script><script>alert(1)</script>', page)
        self.assertIn('\\u003c/script>', page)
        self.assertIn(".textContent", page)

    @unittest.skipUnless(shutil.which("node"), "Node is required to parse the generated browser script")
    def test_rendered_browser_script_parses_as_javascript(self):
        page = human.render_html(self.packet, human.decision_template(self.packet, human.sha(self.raw)))
        scripts = re.findall(r"<script>(.*?)</script>", page, re.S)
        self.assertEqual(len(scripts), 1)
        result = subprocess.run(["node", "--check"], input=scripts[0], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
