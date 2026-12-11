"""Adversarial checks on exact publisher container distinctions."""
import copy
import gzip
import hashlib
import html
import json
from pathlib import Path
import tempfile
import unittest

from bibliography_tools import primary_container_followup as containers
from bibliography_tools import primary_metadata_followup as followup
from concept_engine.metadata_conflicts import digest, reviewed_extraction


class PublisherContainerFollowupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = followup.ROOT
        base = root / followup.DIRECTORY
        cls.primary = {r["evidence_id"]: r for r in followup.read_json(base / "publisher-evidence.json")["records"]}
        cls.records = followup.read_json(base / "container-evidence.json")["records"]
        cls.decisions = followup.read_json(base / "container-resolutions.json")["decisions"]
        before = followup.read_json(root / followup.DEFAULT_INPUT)
        cls.findings = {f["conflict_id"]: f for f in before["findings"]}

    def test_three_pairs_preserve_manifestations_without_work_counts(self):
        self.assertEqual(len(self.decisions), 3)
        for decision in self.decisions:
            result = containers.verify_container_resolution(decision, self.findings[decision["conflict_id"]])
            self.assertFalse(result["merge_permitted"])
            self.assertFalse(result["content_reuse_assessed"])
            self.assertFalse(result["raw_source_revalidated"])
            self.assertIsNone(result["independent_work_count"])
            self.assertEqual(len({r["parent_doi"] for r in result["containers"]}), 2)

    def test_unknown_edition_does_not_become_first_edition(self):
        record = next(r for r in self.records if r["edition_label"] is None)
        result = containers.verify_container_record(record, self.primary)
        self.assertIsNone(result["edition_label"])
        forged = copy.deepcopy(record)
        forged["edition_label"] = "First Edition"
        forged["extraction_sha256"] = digest(containers.container_extraction(forged))
        with self.assertRaisesRegex(ValueError, "container_edition_must_be_literal"):
            containers.verify_container_record(forged, self.primary)

    def test_changed_page_number_cannot_reuse_old_extraction_digest(self):
        record = copy.deepcopy(self.records[0])
        record["last_page"] = "9-999"
        with self.assertRaisesRegex(ValueError, "container_extraction_digest_mismatch"):
            containers.verify_container_record(record, self.primary)

    def test_locator_cannot_assert_a_different_page_range(self):
        record = copy.deepcopy(self.records[0])
        record["locators"]["page_range"]["exact_text"] = "Pages 9-1 to 9-999"
        record["extraction_sha256"] = digest(containers.container_extraction(record))
        with self.assertRaisesRegex(ValueError, "container_locator_value_mismatch"):
            containers.verify_container_record(record, self.primary)

    def test_doi_merge_and_selected_doi_are_out_of_scope(self):
        for key, value in (("merge_permitted", True), ("selected_value", "10.1234/choose-one")):
            decision = copy.deepcopy(self.decisions[0])
            decision[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "doi_identity_scope_invalid"):
                containers.verify_container_resolution(decision, self.findings[decision["conflict_id"]])

    def test_new_provider_assertion_invalidates_old_review(self):
        decision = self.decisions[0]
        finding = copy.deepcopy(self.findings[decision["conflict_id"]])
        observation = copy.deepcopy(finding["observed_values"][0])
        observation.update(provider="new_provider", source_identity="https://unreviewed.example/record")
        finding["observed_values"].append(observation)
        with self.assertRaisesRegex(ValueError, "field_observations_changed"):
            containers.verify_container_resolution(decision, finding)

    def test_ai_review_cannot_claim_human_review_status(self):
        decision = copy.deepcopy(self.decisions[0])
        decision["reviewer_kind"] = "human_review"
        with self.assertRaisesRegex(ValueError, "reviewer_kind_must_be_explicit"):
            containers.verify_container_resolution(decision, self.findings[decision["conflict_id"]])

    def test_bibliographic_decision_cannot_add_approvals_or_edit_canonical_data(self):
        for key in ("human_reviews_added", "canonical_records_changed", "scientific_claims_approved"):
            decision = copy.deepcopy(self.decisions[0])
            decision[key] = 1
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "followup_nonbibliographic_action_not_permitted"):
                containers.verify_container_resolution(decision, self.findings[decision["conflict_id"]])

    def _bound_fixture(self, directory, decision):
        decision = copy.deepcopy(decision)
        for binding in decision["required_bindings"]:
            source = followup.ROOT / binding["path"]
            target = Path(directory) / binding["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
        return decision

    def _replace_bound(self, directory, decision, path, value):
        raw = followup.json_bytes(value)
        target = Path(directory) / path
        target.write_bytes(gzip.compress(raw, mtime=0) if target.suffix == ".gz" else raw)
        for binding in decision["required_bindings"]:
            if binding["path"] == path:
                binding["sha256"] = hashlib.sha256(raw).hexdigest()

    def _change_snapshot(self, directory, decision, change):
        path = decision["verification"]["snapshot"]
        document = followup.read_json(Path(directory) / path)
        change(document)
        for claim in decision["verification"]["doi_records"]:
            snapshot = document["snapshots"][claim["doi"]]
            snapshot["message_sha256"] = digest(snapshot["message"])
            claim["message_sha256"] = snapshot["message_sha256"]
        self._replace_bound(directory, decision, path, document)

    def test_primary_file_modification_breaks_binding(self):
        with tempfile.TemporaryDirectory() as temporary:
            decision = self._bound_fixture(temporary, self.decisions[0])
            path = Path(temporary) / decision["verification"]["container_evidence"]
            path.write_bytes(path.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "binding_hash_mismatch"):
                containers.verify_container_resolution(decision, self.findings[decision["conflict_id"]], temporary)

    def test_matching_titles_without_explicit_part_relation_are_insufficient(self):
        with tempfile.TemporaryDirectory() as temporary:
            decision = self._bound_fixture(temporary, self.decisions[0])
            identifier = decision["verification"]["chapter_dois"][0]
            def remove_relation(document):
                document["snapshots"][identifier]["message"]["relation"] = {}
            self._change_snapshot(temporary, decision, remove_relation)
            with self.assertRaisesRegex(ValueError, "container_explicit_part_relation_missing"):
                containers.verify_container_resolution(decision, self.findings[decision["conflict_id"]], temporary)

    def test_registry_pagination_disagreement_is_blocked(self):
        with tempfile.TemporaryDirectory() as temporary:
            decision = self._bound_fixture(temporary, self.decisions[0])
            identifier = decision["verification"]["chapter_dois"][0]
            def change_page(document):
                document["snapshots"][identifier]["message"]["page"] = "99-1-99-9"
            self._change_snapshot(temporary, decision, change_page)
            with self.assertRaisesRegex(ValueError, "container_deposit_page_disagrees_with_primary"):
                containers.verify_container_resolution(decision, self.findings[decision["conflict_id"]], temporary)

    def test_same_parent_cannot_be_declared_distinct(self):
        with tempfile.TemporaryDirectory() as temporary:
            decision = self._bound_fixture(temporary, self.decisions[0])
            path = decision["verification"]["container_evidence"]
            document = followup.read_json(Path(temporary) / path)
            pair = decision["verification"]["chapter_dois"]
            left = next(r for r in document["records"] if r["doi"] == pair[0])
            right = next(r for r in document["records"] if r["doi"] == pair[1])
            right.update(parent_doi=left["parent_doi"], parent_evidence_id=left["parent_evidence_id"],
                         parent_title=left["parent_title"], edition_label=left["edition_label"])
            right["locators"]["parent_title"] = copy.deepcopy(left["locators"]["parent_title"])
            right["locators"].pop("edition_label", None)
            if "edition_label" in left["locators"]:
                right["locators"]["edition_label"] = copy.deepcopy(left["locators"]["edition_label"])
            right["extraction_sha256"] = digest(containers.container_extraction(right))
            self._replace_bound(temporary, decision, path, document)
            def same_parent(snapshot):
                message = snapshot["snapshots"][pair[1]]["message"]
                message["relation"] = {"is-part-of": [{"id-type": "doi", "id": left["parent_doi"], "asserted-by": "object"}]}
                message["container-title"] = [left["parent_title"]]
            self._change_snapshot(temporary, decision, same_parent)
            with self.assertRaisesRegex(ValueError, "distinct_publisher_containers_not_established"):
                containers.verify_container_resolution(decision, self.findings[decision["conflict_id"]], temporary)

    def _raw_fixture(self, directory):
        record = copy.deepcopy(self.records[0])
        primary = copy.deepcopy(self.primary)
        for identifier in (record["publisher_evidence_id"], record["parent_evidence_id"]):
            entry = primary[identifier]
            locators = entry["identity_locators"] + [c["locator"] for c in entry["assertions"]]
            metadata, visible = {}, []
            for loc in locators:
                if loc["type"] == "html_meta":
                    metadata[loc["name"]] = loc["expected"]
                elif loc["type"] == "html_text":
                    visible.append(loc["exact_text"])
            if identifier == record["publisher_evidence_id"]:
                metadata["citation_inbook_title"] = [record["parent_title"]]
                visible.extend([f"Chapter {record['chapter_number']}", f"Pages {record['first_page']} to {record['last_page']}"])
            raw = ("<html><head>" + "".join(f'<meta name="{html.escape(name)}" content="{html.escape(value, quote=True)}">' for name, values in metadata.items() for value in values)
                   + "</head><body>" + " ".join(html.escape(v) for v in visible) + "</body></html>").encode()
            path = Path(directory) / (identifier + ".html")
            path.write_bytes(raw)
            entry["raw_source_path"] = path.name
            entry["raw_source_sha256"] = hashlib.sha256(raw).hexdigest()
            entry["extraction_sha256"] = digest(reviewed_extraction(entry))
        record["publisher_extraction_sha256"] = primary[record["publisher_evidence_id"]]["extraction_sha256"]
        record["extraction_sha256"] = digest(containers.container_extraction(record))
        return record, primary

    def test_initial_raw_validation_really_reads_chapter_pagination(self):
        with tempfile.TemporaryDirectory() as temporary:
            record, primary = self._raw_fixture(temporary)
            self.assertTrue(containers.verify_container_record(record, primary, temporary, "raw_source")["raw_source_revalidated"])
            chapter = primary[record["publisher_evidence_id"]]
            path = Path(temporary) / chapter["raw_source_path"]
            raw = path.read_bytes().replace(b"Pages 9-1 to 9-10", b"Pages 9-1 to 9-99")
            path.write_bytes(raw)
            chapter["raw_source_sha256"] = hashlib.sha256(raw).hexdigest()
            chapter["extraction_sha256"] = digest(reviewed_extraction(chapter))
            record["publisher_extraction_sha256"] = chapter["extraction_sha256"]
            record["extraction_sha256"] = digest(containers.container_extraction(record))
            with self.assertRaisesRegex(ValueError, "container_raw_text_mismatch"):
                containers.verify_container_record(record, primary, temporary, "raw_source")


if __name__ == "__main__":
    unittest.main()
