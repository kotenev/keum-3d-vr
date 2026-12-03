import copy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import unittest

from concept_engine.editorial_review import (
    ROOT, append_decisions, build_packet, check_packet, decision_template,
    digest, encoded, prepare, raw_digest, read_inputs, read_ledger,
    validate_decisions, validate_packet,
)


CREATED = "2026-01-01T10:00:00+00:00"
REVIEWED = "2026-01-02T10:00:00+00:00"
NOW = datetime(2026, 1, 2, 11, tzinfo=timezone.utc)


class EditorialReviewTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        passage = {"id": "PAGE-ONE", "status": "verified", "reference_id": "REF-ONE", "concept_id": 1,
            "review_method": "ai_assisted_source_review", "reviewer": "Fixture AI", "reviewed_at": CREATED,
            "evidence_scope": "located_passage_only", "scientific_support_for_concept": False,
            "whole_work_reviewed": False, "edition": "Fixture print edition", "source_url": "https://example.org/source.pdf",
            "source_sha256": "a" * 64, "source_identity_note": "Fixture identity only", "visual_locator_checked": True,
            "locator": {"kind": "pdf_page", "pdf_page_index": 0, "pdf_page_count": 2, "printed_page": "1", "section": "Definition"},
            "excerpt_digest": {"method": "sha256_nfkc_whitespace_dehyphenated_tokens_v1", "sha256": "b" * 64, "word_count": 5},
            "statement": "The author defines a sequence.", "relation": "mathematical_definition", "scope_note": "Definition only."}
        self.documents = {
            "catalog": [{"id": 1, "name": "Fixture concept", "description": "A thematic comparison.",
                "bibliography": {"reference_ids": ["REF-ONE"], "relation": "thematic only", "scientific_evidence_for_claim": False}}],
            "references": {"schema": "fixture.references", "records": [{"id": "REF-ONE", "title": "Fixture Work", "author": "A. Writer",
                "year": "2000", "url": "https://example.org/source", "source_type": "scientific", "scope": "Fixture only"}]},
            "passages": {"schema": "keum.page-attributions.v1", "reviews": [passage]},
            "claims": {"schema": "keum.claims.v2", "claims": [{"id": "CLAIM-ONE", "concept_id": 1, "source_id": "REF-ONE",
                "subject": "The author", "predicate": "defines", "object": "a sequence", "scope": "A definition, not an empirical claim",
                "polarity": "affirm", "claim_kind": "source_statement", "review_status": "pending", "evidence_ids": ["PAGE-ONE"],
                "normalization_method": "ai_assisted", "raw_text": "The author defines a sequence."}]}}
        self.paths = {name: self.root / (name + ".json") for name in self.documents}
        self.write_inputs()
        self.inputs = read_inputs(self.paths)
        self.packet = build_packet(self.inputs, CREATED)
        self.packet_sha = raw_digest(encoded(self.packet))

    def write_inputs(self):
        for name, value in self.documents.items():
            self.paths[name].write_bytes(encoded(value))

    def completed(self, index=0, outcome="accept_as_scoped", keep_blanks=False):
        document = decision_template(self.packet, self.packet_sha)
        document["reviewer"].update(reviewer_id="fixture-reviewer", display_name="Synthetic Test Reviewer",
            human_self_attested=True, independence_self_attested=True, independence_statement="Synthetic test fixture; no real review claimed.")
        item = self.packet["items"][index]
        decision = document["decisions"][index]
        decision.update(decision=outcome, reviewed_at=REVIEWED, rationale="Fixture review bounded to the stated definition.")
        decision["attestation"].update(scope_acknowledged=True, no_scientific_promotion=True,
            source_examined_at_declared_locator=outcome != "defer", statement_and_limits_checked=outcome != "defer",
            source_versions=[] if outcome == "defer" else [{"passage_id": source["id"], "source_url": source["source_url"],
                "source_sha256": source.get("source_sha256") or "c" * 64} for source in item["sources"]])
        if not keep_blanks:
            document["decisions"] = [decision]
        return document

    def append(self, document, ledger=None, **extra):
        return append_decisions(ledger or self.root / "decisions.jsonl", encoded(self.packet),
            encoded(document), self.inputs, now=NOW, **extra)

    def test_packet_and_template_contain_bound_material_but_no_approvals(self):
        self.assertEqual(self.packet["summary"], {"passage_tasks": 1, "pending_claim_tasks": 1,
            "total_tasks": 2, "decisions_completed_by_generation": 0, "canonical_records_changed": 0})
        template = decision_template(self.packet, self.packet_sha)
        self.assertTrue(all(row["decision"] is None for row in template["decisions"]))
        self.assertIsNone(template["reviewer"]["human_self_attested"])
        self.assertFalse(template["reviewer"]["identity_authenticated"])
        for item in self.packet["items"]:
            self.assertEqual(item["item_sha256"], digest({key: value for key, value in item.items() if key != "item_sha256"}))
            self.assertEqual(item["sources"][0]["locator"]["pdf_page_index"], 0)
            self.assertIn("excerpt_digest", item["sources"][0])
            self.assertFalse(item["canonical_promotion_permitted"])

    def test_actual_repository_packet_covers_passages_and_pending_claims_without_network(self):
        inputs = read_inputs()
        packet = build_packet(inputs, CREATED)
        self.assertEqual(packet["summary"]["passage_tasks"], len(inputs["passages"]["data"]["reviews"]))
        self.assertEqual(packet["summary"]["pending_claim_tasks"], sum(row["review_status"] == "pending" for row in inputs["claims"]["data"]["claims"]))
        self.assertEqual(packet["summary"]["total_tasks"], packet["summary"]["passage_tasks"] + packet["summary"]["pending_claim_tasks"])
        self.assertEqual(check_packet(encoded(packet), inputs)["current_packet_self_attested_decisions"], 0)

    def test_each_of_the_four_input_files_makes_packet_stale_when_changed(self):
        for name in self.documents:
            with self.subTest(name=name):
                original = self.paths[name].read_bytes()
                self.paths[name].write_bytes(original + b"\n")
                with self.assertRaisesRegex(ValueError, "stale_or_modified"):
                    validate_packet(self.packet, read_inputs(self.paths), NOW)
                self.paths[name].write_bytes(original)
        modified = copy.deepcopy(self.packet)
        modified["items"][0]["scope"] = "All scientific claims are proven"
        modified["items"][0]["item_sha256"] = digest({key: value for key, value in modified["items"][0].items() if key != "item_sha256"})
        with self.assertRaises(ValueError):
            validate_packet(modified, self.inputs, NOW)

    def test_api_computes_file_hashes_from_required_original_bytes(self):
        document = self.completed()
        forged = copy.deepcopy(document); forged["packet_sha256"] = "c" * 64
        with self.assertRaisesRegex(ValueError, "packet_binding_mismatch"):
            self.append(forged)
        with self.assertRaisesRegex(ValueError, "original_packet_bytes_required"):
            append_decisions(self.root / "decisions.jsonl", self.packet, encoded(document), self.inputs, now=NOW)
        with self.assertRaisesRegex(ValueError, "original_decision_bytes_required"):
            append_decisions(self.root / "decisions.jsonl", encoded(self.packet), document, self.inputs, now=NOW)
        with self.assertRaisesRegex(ValueError, "original_packet_bytes_required"):
            check_packet(self.packet, self.inputs)
        # Preserve the exact input representation, including harmless whitespace.
        packet_raw = encoded(self.packet) + b"\n"
        document["packet_sha256"] = raw_digest(packet_raw)
        decision_raw = encoded(document) + b"\n\n"
        append_decisions(self.root / "decisions.jsonl", packet_raw, decision_raw, self.inputs, now=NOW)
        entry = read_ledger((self.root / "decisions.jsonl").read_bytes())[0]
        self.assertEqual(entry["packet_sha256"], raw_digest(packet_raw))
        self.assertEqual(entry["decision_document_sha256"], raw_digest(decision_raw))

    def test_cached_input_objects_or_hashes_cannot_replace_current_source_bytes(self):
        forged = copy.deepcopy(self.inputs)
        forged["references"]["data"]["records"][0]["title"] = "Unreviewed replacement title"
        with self.assertRaisesRegex(ValueError, "input_bytes_hash_or_parsed_value_changed"):
            build_packet(forged, CREATED)
        with self.assertRaisesRegex(ValueError, "input_bytes_hash_or_parsed_value_changed"):
            check_packet(encoded(self.packet), forged)
        self.paths["references"].write_bytes(self.paths["references"].read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "input_bytes_hash_or_parsed_value_changed"):
            check_packet(encoded(self.packet), self.inputs)
        with self.assertRaisesRegex(ValueError, "input_bytes_hash_or_parsed_value_changed"):
            self.append(self.completed())
        self.assertFalse((self.root / "decisions.jsonl").exists())

    def test_unknown_duplicate_ids_wrong_scope_and_changed_row_hash_are_rejected(self):
        for change in ("unknown", "duplicate", "scope", "row_hash", "item_hash", "packet_hash", "extra_field"):
            with self.subTest(change=change):
                document = self.completed(); row = document["decisions"][0]
                if change == "unknown": row["item_id"] = "claim:UNKNOWN"
                if change == "duplicate": document["decisions"].append(copy.deepcopy(row))
                if change == "scope": row["scope"] = "whole_theory_verified"
                if change == "row_hash": row["source_row_sha256"] = "0" * 64
                if change == "item_hash": row["item_sha256"] = "0" * 64
                if change == "packet_hash": document["packet_sha256"] = "0" * 64
                if change == "extra_field": row["scientific_support_for_concept"] = True
                with self.assertRaises(ValueError): self.append(document)
                self.assertFalse((self.root / "decisions.jsonl").exists())

    def test_date_window_and_human_independence_attestations_are_explicit(self):
        for date in ("2025-12-31T12:00:00+00:00", "2026-01-02T12:00:00+00:00", "2026-01-02T10:00:00", None):
            with self.subTest(date=date):
                document = self.completed(); document["decisions"][0]["reviewed_at"] = date
                with self.assertRaises(ValueError): self.append(document)
        for key, value in [("human_self_attested", False), ("human_self_attested", "true"),
                           ("independence_self_attested", None), ("identity_authenticated", True)]:
            with self.subTest(key=key, value=value):
                document = self.completed(); document["reviewer"][key] = value
                with self.assertRaises(ValueError): self.append(document)
        document = self.completed(); document["reviewer"]["independence_self_attested"] = False
        self.append(document)
        report = check_packet(encoded(self.packet), self.inputs, (self.root / "decisions.jsonl").read_bytes())
        self.assertEqual(report["independence_self_attested_decisions"], 0)
        self.assertFalse(report["identity_authenticated"])

    def test_exact_source_url_and_hash_are_required_for_non_deferred_decisions(self):
        for change in ("hash", "url", "missing", "false_attestation", "duplicate", "unknown"):
            with self.subTest(change=change):
                document = self.completed(); attestation = document["decisions"][0]["attestation"]
                if change == "hash": attestation["source_versions"][0]["source_sha256"] = "c" * 64
                if change == "url": attestation["source_versions"][0]["source_url"] = "https://example.org/another.pdf"
                if change == "missing": attestation["source_versions"] = []
                if change == "false_attestation": attestation["source_examined_at_declared_locator"] = False
                if change == "duplicate": attestation["source_versions"].append(copy.deepcopy(attestation["source_versions"][0]))
                if change == "unknown": attestation["source_versions"][0]["passage_id"] = "another-passage"
                with self.assertRaises(ValueError): self.append(document)
        document = self.completed(outcome="defer")
        self.append(document)
        report = check_packet(encoded(self.packet), self.inputs, (self.root / "decisions.jsonl").read_bytes())
        self.assertEqual(report["items_with_non_deferred_decision"], 0)

    def test_unpinned_html_hash_remains_explicitly_self_reported(self):
        row = self.documents["passages"]["reviews"][0]
        row.pop("source_sha256")
        row["source_url"] = "https://example.org/source#definition"
        row["locator"] = {"kind": "html_section", "section": "Definition", "paragraph_hint": "First paragraph"}
        self.write_inputs(); self.inputs = read_inputs(self.paths)
        self.packet = build_packet(self.inputs, CREATED); self.packet_sha = raw_digest(encoded(self.packet))
        self.append(self.completed())
        entry = read_ledger((self.root / "decisions.jsonl").read_bytes())[0]
        self.assertEqual(entry["source_version_bindings"][0]["hash_binding"], "reviewer_self_reported_unbound_sha256")
        self.assertFalse(entry["source_version_bindings"][0]["source_bytes_revalidated"])
        self.assertNotIn("pdf_page_index", self.packet["items"][0]["sources"][0]["locator"])

    def test_append_is_atomic_and_never_promotes_canonical_records(self):
        before = {name: path.read_bytes() for name, path in self.paths.items()}
        document = self.completed(keep_blanks=True)
        result = self.append(document)
        self.assertEqual(result["entries_appended"], 1)
        self.assertEqual(result["canonical_records_changed"], 0)
        self.assertEqual(before, {name: path.read_bytes() for name, path in self.paths.items()})
        self.assertEqual(self.documents["claims"]["claims"][0]["review_status"], "pending")
        untouched = self.root / "another.jsonl"
        bad_batch = self.completed(keep_blanks=True)
        bad_batch["decisions"][1]["rationale"] = "Edited but no decision"
        with self.assertRaisesRegex(ValueError, "partially_filled"):
            self.append(bad_batch, untouched)
        self.assertFalse(untouched.exists())

    def test_supersession_appends_without_rewriting_and_rejects_repeated_decisions(self):
        document = self.completed(); first = self.append(document)
        path = self.root / "decisions.jsonl"; original = path.read_bytes()
        with self.assertRaisesRegex(ValueError, "explicit_latest_supersession"):
            self.append(document)
        self.assertEqual(path.read_bytes(), original)
        revised = self.completed(outcome="request_changes")
        revised["decisions"][0]["supersedes_entry_sha256"] = first["entry_sha256"][0]
        self.append(revised, expected_ledger_sha256=raw_digest(original))
        self.assertTrue(path.read_bytes().startswith(original))
        self.assertEqual(len(read_ledger(path.read_bytes())), 2)
        with self.assertRaisesRegex(ValueError, "explicit_latest_supersession"):
            self.append(revised)
        with self.assertRaisesRegex(ValueError, "ledger_changed_since_expected_hash"):
            self.append(self.completed(index=1), expected_ledger_sha256="0" * 64)

    def test_ledger_checks_tampering_chain_and_actual_packet_binding(self):
        self.append(self.completed())
        raw = (self.root / "decisions.jsonl").read_bytes()
        entry = json.loads(raw)
        entry["decision"]["scope"] = "whole_work"
        with self.assertRaisesRegex(ValueError, "hash_mismatch"):
            read_ledger((json.dumps(entry) + "\n").encode())
        entry["entry_sha256"] = digest({key: value for key, value in entry.items() if key != "entry_sha256"})
        with self.assertRaisesRegex(ValueError, "scope_binding_mismatch"):
            check_packet(encoded(self.packet), self.inputs, (json.dumps(entry) + "\n").encode())
        with self.assertRaises(ValueError): read_ledger(raw.rstrip())
        with self.assertRaises(ValueError): read_ledger(raw + raw)

    def test_outputs_cannot_alias_input_via_path_hardlink_or_symlink(self):
        for name, path in self.paths.items():
            with self.subTest(name=name):
                before = path.read_bytes()
                with self.assertRaises(ValueError): self.append(self.completed(), path)
                self.assertEqual(path.read_bytes(), before)
        target = self.root / "linked.jsonl"
        os.link(self.paths["references"], target)
        with self.assertRaises(ValueError): self.append(self.completed(), target)
        target.unlink(); target.symlink_to(self.paths["references"])
        with self.assertRaises(ValueError): self.append(self.completed(), target)
        output = self.root / "packet-dir"; output.mkdir()
        os.link(self.paths["catalog"], output / "packet.json")
        with self.assertRaises(ValueError): prepare(self.inputs, output)
        with self.assertRaises(ValueError): prepare(self.inputs, ROOT / "data")

    def test_refresh_never_overwrites_edited_decision_template(self):
        output = self.root / "prepared"
        packet_path, template_path, _ = prepare(self.inputs, output)
        first = packet_path.read_bytes()
        prepare(self.inputs, output)
        self.assertEqual(first, packet_path.read_bytes())
        template = json.loads(template_path.read_bytes())
        template["decisions"][0]["rationale"] = "Actual review notes must survive"
        template_path.write_bytes(encoded(template))
        with self.assertRaisesRegex(ValueError, "overwrite_edited"):
            prepare(self.inputs, output, refresh=True)
        self.assertEqual(template["decisions"][0]["rationale"], json.loads(template_path.read_bytes())["decisions"][0]["rationale"])

    def test_claim_cannot_borrow_unrelated_evidence_or_duplicate_item_identity(self):
        for change in ("concept", "source", "duplicate"):
            with self.subTest(change=change):
                documents = copy.deepcopy(self.documents)
                if change == "concept": documents["claims"]["claims"][0]["concept_id"] = 2
                if change == "source": documents["claims"]["claims"][0]["source_id"] = "REF-OTHER"
                if change == "duplicate": documents["passages"]["reviews"].append(copy.deepcopy(documents["passages"]["reviews"][0]))
                inputs = copy.deepcopy(self.inputs)
                for name, value in documents.items(): inputs[name]["data"] = value
                with self.assertRaises(ValueError): build_packet(inputs, CREATED)


if __name__ == "__main__":
    unittest.main()
