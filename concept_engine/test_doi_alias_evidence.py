import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from concept_engine.doi_alias_evidence import SCHEMA, extraction, publisher_metadata, registry_metadata, verify_alias
from concept_engine.metadata_conflicts import verify_resolution
from concept_engine.primary_author_evidence import canonical_digest


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def alias_fixture(root):
    """Synthetic metadata only; this fixture makes no real DOI assertion."""
    alias, canonical = "10.1234/alias", "10.1234/canonical"
    metadata = {"citation_doi": [canonical], "citation_title": ["A synthetic article"],
        "citation_author": ["Ada Author"], "citation_journal_title": ["Synthetic Journal"],
        "citation_issn": ["1234-567X"], "citation_volume": ["10"], "citation_issue": ["1"],
        "citation_firstpage": ["29"], "citation_lastpage": ["55"]}
    html = ("<html>" + "".join('<meta name="' + key + '" content="' + value + '">'
                            for key, values in metadata.items() for value in values) + "</html>").encode()
    registry = json.dumps({"status": "ok", "message-type": "work", "message": {
        "DOI": canonical, "title": ["A synthetic article"], "author": [{"given": "Ada", "family": "Author"}],
        "container-title": ["Synthetic Journal: A Retained Subtitle"], "ISSN": ["1234-567X"],
        "volume": "10", "issue": "1", "page": "29-55", "type": "journal-article"}}).encode()
    document = {"schema": SCHEMA, "alias_doi": alias, "canonical_doi": canonical,
        "reviewer": "Synthetic test fixture", "reviewed_at": "2026-12-06T12:00:00Z",
        "rationale": "Explicit synthetic alias; not a publication or human approval.",
        "publisher_responses": [], "registry_responses": []}
    for collection, raw, prefix, final, extractor in (
            ("publisher_responses", html, "https://doi.org/", "https://publisher.example/article", publisher_metadata),
            ("registry_responses", registry, "https://api.crossref.org/works/", "https://api.crossref.org/works/" + canonical, registry_metadata)):
        for i, identifier in enumerate((alias, canonical)):
            path = collection + str(i) + ".raw"
            (root / path).write_bytes(raw)
            document[collection].append({"requested_url": prefix + identifier, "resolved_url": final,
                "retrieved_at": "2026-12-06T11:00:00Z", "http_status": 200,
                "raw_source_path": path, "raw_source_sha256": sha(raw), "metadata": extractor(raw)})
    document["extraction_sha256"] = canonical_digest(extraction(document))
    return document


class AliasEvidenceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.document = alias_fixture(self.root)

    def rehash(self):
        self.document["extraction_sha256"] = canonical_digest(extraction(self.document))

    def test_raw_validation_checks_bytes_and_retains_subtitle_without_merging(self):
        result = verify_alias(self.document, self.root)
        self.assertTrue(result["raw_source_revalidated"])
        self.assertFalse(result["http_requests_reexecuted"])
        self.assertFalse(result["record_merge_permitted"])
        self.assertNotEqual(result["publisher_journal_title"], result["registry_journal_title"])
        self.assertEqual(result["scientific_claims_approved"], 0)

    def test_pinned_mode_is_explicitly_offline_and_does_not_require_cache(self):
        for path in self.root.iterdir():
            path.unlink()
        with patch("urllib.request.urlopen", side_effect=AssertionError("network")), \
             patch("pathlib.Path.read_bytes", side_effect=AssertionError("source read")):
            result = verify_alias(self.document, self.root, "pinned_metadata_extraction")
        self.assertFalse(result["raw_source_revalidated"])

    def test_raw_source_drift_fails(self):
        (self.root / self.document["publisher_responses"][0]["raw_source_path"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "raw_hash_mismatch"):
            verify_alias(self.document, self.root)

    def test_matching_title_and_redirect_are_insufficient_if_article_location_differs(self):
        self.document["registry_responses"][0]["metadata"]["page"] = "90-100"
        self.rehash()
        with self.assertRaisesRegex(ValueError, "location_mismatch"):
            verify_alias(self.document, self.root, "pinned_metadata_extraction")

    def test_unrelated_journal_with_same_title_is_rejected(self):
        self.document["registry_responses"][0]["metadata"]["ISSN"] = ["9999-9999"]
        self.rehash()
        with self.assertRaisesRegex(ValueError, "issn_mismatch"):
            verify_alias(self.document, self.root, "pinned_metadata_extraction")

    def test_both_doi_requests_and_same_publisher_target_are_required(self):
        for mutate, error in (
                (lambda d: d["publisher_responses"].pop(), "two_exact_responses_required"),
                (lambda d: d["publisher_responses"][0].update(requested_url="https://doi.org/10.1234/third"), "both_dois"),
                (lambda d: d["publisher_responses"][0].update(resolved_url="https://publisher.example/other"), "targets_differ")):
            with self.subTest(error=error):
                self.document = alias_fixture(self.root)
                mutate(self.document)
                self.rehash()
                with self.assertRaisesRegex(ValueError, error):
                    verify_alias(self.document, self.root, "pinned_metadata_extraction")

    def test_unknown_promotion_field_is_rejected_even_when_rehashed(self):
        self.document["record_merge_permitted"] = True
        self.rehash()
        with self.assertRaisesRegex(ValueError, "schema_or_fields"):
            verify_alias(self.document, self.root)

    def test_escape_path_cannot_read_outside_repository(self):
        self.document["publisher_responses"][0]["raw_source_path"] = "../publisher.raw"
        self.rehash()
        with self.assertRaisesRegex(ValueError, "relative_cache_path"):
            verify_alias(self.document, self.root)

    def test_rebound_false_extraction_does_not_match_actual_bytes(self):
        for row in self.document["publisher_responses"]:
            row["metadata"]["citation_title"] = ["Forged title"]
        for row in self.document["registry_responses"]:
            row["metadata"]["title"] = ["Forged title"]
        self.rehash()
        with self.assertRaisesRegex(ValueError, "publisher_extraction_mismatch"):
            verify_alias(self.document, self.root)

    def test_duplicate_identity_meta_is_rejected(self):
        self.document["publisher_responses"][0]["metadata"]["citation_doi"].append(self.document["canonical_doi"])
        self.rehash()
        with self.assertRaisesRegex(ValueError, "ambiguous_citation_metadata"):
            verify_alias(self.document, self.root, "pinned_metadata_extraction")

    def resolution(self):
        initial = verify_alias(self.document, self.root)
        bindings = []
        for path, value in (("evidence.json", self.document), ("initial.json", initial)):
            raw = json.dumps(value).encode()
            (self.root / path).write_bytes(raw)
            bindings.append({"path": path, "sha256": sha(raw)})
        finding = {"evidence_sha256": "a" * 64, "field": "doi", "classification": "conflict",
            "subject": "record-with-conflicting-doi:synthetic", "observed_values": [
                {"state": "known", "value": self.document[key]} for key in ("alias_doi", "canonical_doi")]}
        decision = {"evidence_sha256": finding["evidence_sha256"], "reviewer": "Synthetic test",
            "reviewed_at": "2026-12-06T12:00:00Z", "rationale": "Limited synthetic resolution",
            "selected_value": self.document["canonical_doi"], "required_bindings": bindings,
            "verification": {"type": "doi_resolver_alias", "evidence": "evidence.json", "initial_check": "initial.json"}}
        return decision, finding

    def test_resolution_is_scoped_to_exact_doi_finding(self):
        decision, finding = self.resolution()
        self.assertFalse(verify_resolution(decision, finding, self.root, "pinned_metadata_extraction")["record_merge_permitted"])
        for field, value in (("field", "author"), ("subject", "doi:10.1234/canonical"), ("classification", "identity_review")):
            changed = copy.deepcopy(finding)
            changed[field] = value
            with self.assertRaisesRegex(ValueError, "finding_or_selected_value"):
                verify_resolution(decision, changed, self.root, "pinned_metadata_extraction")

    def test_unbound_initial_check_and_new_third_doi_reopen_finding(self):
        decision, finding = self.resolution()
        changed = copy.deepcopy(decision)
        changed["required_bindings"].pop()
        with self.assertRaisesRegex(ValueError, "not_hash_bound"):
            verify_resolution(changed, finding, self.root, "pinned_metadata_extraction")
        finding["observed_values"].append({"state": "known", "value": "10.1234/third"})
        with self.assertRaisesRegex(ValueError, "finding_or_selected_value"):
            verify_resolution(decision, finding, self.root, "pinned_metadata_extraction")

    def test_false_initial_raw_check_cannot_be_substituted(self):
        decision, finding = self.resolution()
        initial = verify_alias(self.document, self.root, "pinned_metadata_extraction")
        raw = json.dumps(initial).encode()
        (self.root / "initial.json").write_bytes(raw)
        decision["required_bindings"][1]["sha256"] = sha(raw)
        with self.assertRaisesRegex(ValueError, "must_revalidate_bytes"):
            verify_resolution(decision, finding, self.root, "pinned_metadata_extraction")


if __name__ == "__main__":
    unittest.main()
