"""Adversarial checks for metadata exceptions, never live publication claims."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from concept_engine.import_reviewed_bibliography import stage
from concept_engine.metadata_conflicts import reviewed_extraction, verify_review_evidence
from concept_engine.primary_author_evidence import canonical_digest
from concept_engine.primary_metadata_review import canonical_primary_review
from concept_engine.review_identity import REVIEW_SCHEMA, bound_candidates
from concept_engine.verify_bibliography_batch import message_digest


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


class PrimaryMetadataReviewTest(unittest.TestCase):
    def setUp(self):
        self.row = {"id": "synthetic-candidate", "doi": "10.5555/fixture", "title": "Shoot phyllotaxis fixture",
                    "author": "Bihai Shi; Teva Vernoux", "year": 2018, "type": "book-chapter",
                    "url": "https://doi.org/10.5555/fixture", "identity_conflicts": [],
                    "status": "manual_review_required", "metadata_variants": []}
        self.message = {"DOI": self.row["doi"], "title": [self.row["title"]], "type": "book-chapter",
                        "published-print": {"date-parts": [[2019]]}, "issued": {"date-parts": [[2019]]},
                        "publisher": "Fixture Publisher", "container-title": ["Fixture Volume"],
                        "page": "81-107", "ISBN": ["9780128098042"], "URL": self.row["url"]}
        self.snapshot = {"doi": self.row["doi"], "metadata_source": "https://api.crossref.org/works/10.5555/fixture",
                         "message": self.message, "response_sha256": "a" * 64, "retrieved_at": "2026-12-04T10:00:00Z"}
        self.review = {"candidate_id": self.row["id"], "status": "approved", "reviewer": "Synthetic test review",
                       "reviewed_at": "2026-12-04", "source_type": "academic-chapter", "domain": "botany",
                       "relevance_note": "Metadata and thematic relevance only; no passage attribution",
                       "concept_ids": [1], "full_text_reviewed": False, "scientific_evidence_for_claim": False,
                       "metadata_note": "Ordered indexed authors and explicitly distinct date roles",
                       "reviewed_metadata": {"year": "2019", "publication_type": "book-chapter",
                                             "publisher": "Fixture Publisher", "pages": "81-107",
                                             "container_title": "Fixture Volume", "container_isbn": ["9780128098042"]}}
        self.xml = (b'<?xml version="1.0"?>\n'
                    b'<!DOCTYPE PubmedArticleSet PUBLIC "-//NLM//DTD PubMedArticle, 1st January 2025//EN" '
                    b'"https://dtd.nlm.nih.gov/ncbi/pubmed/out/pubmed_250101.dtd">\n'
                    b'<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>12345</PMID>'
                    b'<Article PubModel="Print-Electronic"><Journal><JournalIssue><PubDate><Year>2019</Year>'
                    b'</PubDate></JournalIssue></Journal><ArticleTitle>Shoot phyllotaxis fixture.</ArticleTitle>'
                    b'<ELocationID EIdType="doi">10.5555/fixture</ELocationID><AuthorList CompleteYN="Y">'
                    b'<Author ValidYN="Y"><LastName>Shi</LastName><ForeName>Bihai</ForeName></Author>'
                    b'<Author ValidYN="Y"><LastName>Vernoux</LastName><ForeName>Teva</ForeName></Author></AuthorList>'
                    b'<ArticleDate DateType="Electronic"><Year>2018</Year><Month>11</Month><Day>27</Day>'
                    b'</ArticleDate></Article></MedlineCitation><PubmedData><ArticleIdList>'
                    b'<ArticleId IdType="doi">10.5555/fixture</ArticleId></ArticleIdList></PubmedData>'
                    b'</PubmedArticle></PubmedArticleSet>')
        self.raw_source = self.xml
        self.source = {"evidence_id": "nlm-fixture", "doi": self.row["doi"], "title": self.row["title"],
                       "source_url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pubmed&id=12345&rettype=xml",
                       "source_representation": "raw_pubmed_xml", "source_authority": "bibliographic_index",
                       "pubmed_id": "12345", "pubmed_model": "Print-Electronic", "raw_source_path": "fixture.xml",
                       "reviewer": self.review["reviewer"], "reviewed_at": "2026-12-04T10:01:00Z",
                       "identity_locators": [self.xml_identity("pmid", "12345"),
                                             self.xml_identity("doi", self.row["doi"]),
                                             self.xml_identity("title", self.row["title"] + ".")],
                       "assertions": [self.xml_claim("author", "author", "authors", ["Bihai Shi", "Teva Vernoux"]),
                                      self.xml_claim("year", "published-print", "print_year", "2019"),
                                      self.xml_claim("year", "published-online", "online_year", "2018")]}
        self.document = {"schema": "keum.bibliography.primary-metadata-review.v1", "reason": "Fixture metadata exception",
                         "reviewer": self.review["reviewer"], "reviewed_at": self.review["reviewed_at"], "concept_ids": [1],
                         "full_text_reviewed": False, "scientific_evidence_for_claim": False, "independent_work_verified": False,
                         "sources": [self.source], "decisions": {
                             "author": {"kind": "supply_missing_crossref_authors", "selected_authors": ["Bihai Shi", "Teva Vernoux"],
                                        "evidence_ids": ["nlm-fixture"]},
                             "publication_dates": {"kind": "distinguish_publication_date_roles", "selected_year": "2019",
                                                   "selected_role": "published-print", "roles": [
                                                       {"role": "published-print", "year": "2019", "evidence_ids": ["nlm-fixture"]},
                                                       {"role": "published-online", "year": "2018", "evidence_ids": ["nlm-fixture"]}]}}}
        self.references = {"count": 1, "records": [{"id": "old", "title": "Unrelated fixture", "author": "Other Author",
                           "year": "2000", "url": "https://example.test/old", "source_type": "book", "verification": "metadata-only"}]}
        self.catalog = [{"id": n, "bibliography": {"reference_ids": ["old"], "primary_source_verified": False,
                         "scientific_evidence_for_claim": False}} for n in range(1, 582)]
        self.bind()

    @staticmethod
    def xml_identity(selector, value):
        return {"type": "pubmed_xml", "selector": selector, "identity_field": selector,
                "identity_value": value, "expected": [value]}

    @staticmethod
    def xml_claim(field, role, selector, value):
        return {"field": field, "qualifier": role, "value": value,
                "locator": {"type": "pubmed_xml", "selector": selector,
                            "expected": value if isinstance(value, list) else [value]}}

    def bind(self):
        """Rebind intentional fixture edits; validators still need literal support."""
        self.snapshot["message_sha256"] = message_digest(self.message)
        self.raw = encoded({"candidate_count": 1, "candidates": [self.row]})
        self.metadata_bytes = encoded({self.row["doi"]: self.snapshot})
        self.source["raw_source_sha256"] = sha(self.raw_source)
        self.source["extraction_sha256"] = canonical_digest(reviewed_extraction(self.source))
        self.document.update(candidate_id=self.row["id"], candidate_sha256=canonical_digest(self.row), discovery_sha256=sha(self.raw),
                             crossref={key: self.snapshot[key] for key in ("doi", "metadata_source", "response_sha256", "message_sha256", "retrieved_at")})
        self.evidence_raw = encoded(self.document)
        self.review.update({"expected_" + key: self.row[key] for key in ("doi", "title", "author", "year")})
        self.review.update(metadata_sources=[self.snapshot["metadata_source"], self.source["source_url"]],
                           metadata_response_sha256=self.snapshot["response_sha256"], metadata_message_sha256=self.snapshot["message_sha256"],
                           metadata_retrieved_at=self.snapshot["retrieved_at"],
                           primary_metadata_review={"snapshot_sha256": sha(self.evidence_raw), "reason": "Fixture exception"})
        self.manifest = {"schema": REVIEW_SCHEMA, "snapshot": {"discovery_sha256": sha(self.raw)},
                         "metadata_snapshot": {"sha256": sha(self.metadata_bytes)}, "reviews": [self.review]}

    def run_stage(self, mode="raw_source", **overrides):
        options = {"metadata_bytes": self.metadata_bytes, "primary_evidence_bytes": {sha(self.evidence_raw): self.evidence_raw},
                   "primary_source_bytes": {sha(self.raw_source): self.raw_source} if mode == "raw_source" else None,
                   "primary_mode": mode}
        options.update(overrides)
        return stage(self.catalog, self.references, self.raw, self.manifest, **options)

    def identity_fixture(self):
        self.row.update(author="D.W. Roberts", year=1987, type="journal-article", status="blocked_identity_conflict",
                        identity_conflicts=[{"field": "author", "values": ["D.W. Roberts", "David W. Roberts"]}])
        self.row["metadata_variants"] = [{"doi": self.row["doi"], "title": self.row["title"], "year": 1987,
                                         "author": name, "type": kind} for name, kind in
                                        (("D.W. Roberts", "journal-article"), ("David W. Roberts", "article"))]
        self.message.update(author=[{"given": "D.W.", "family": "Roberts"}], type="journal-article",
                            **{"published-print": {"date-parts": [[1987]]}, "issued": {"date-parts": [[1987]]}})
        self.message.pop("ISBN")
        self.review["reviewed_metadata"] = {"year": "1987", "publication_type": "journal-article"}
        self.raw_source = ('<html><head><meta name="citation_doi" content="10.5555/fixture">'
                           '<meta name="citation_title" content="Shoot phyllotaxis fixture">'
                           '<meta name="citation_author" content="D.W. Roberts"></head></html>').encode()
        self.source = {"evidence_id": "byline-fixture", "doi": self.row["doi"], "title": self.row["title"],
                       "source_url": "https://publisher.example/fixture", "source_representation": "raw_html",
                       "reviewer": self.review["reviewer"], "reviewed_at": "2026-12-04T10:01:00Z",
                       "identity_locators": [{"type": "html_meta", "name": "citation_" + field,
                                              "expected": [self.row[field]], "identity_field": field,
                                              "identity_value": self.row[field]} for field in ("doi", "title")],
                       "assertions": [{"field": "author", "qualifier": "author", "value": ["D.W. Roberts"],
                                       "locator": {"type": "html_meta", "name": "citation_author", "expected": ["D.W. Roberts"]}}]}
        self.document["sources"] = [self.source]
        self.document["decisions"] = {"identity": {"kind": "prefer_source_byline_without_person_identity_merge",
            "expected_conflicts_sha256": canonical_digest(self.row["identity_conflicts"]), "selected_authors": ["D.W. Roberts"],
            "unverified_name_variants": ["David W. Roberts"], "evidence_ids": ["byline-fixture"], "person_identity_verified": False}}
        self.bind()

    def test_raw_and_pinned_replay_have_identical_canonical_outputs_and_no_mutation(self):
        before = copy.deepcopy((self.catalog, self.references, self.row, self.snapshot, self.manifest, self.document))
        raw_catalog, raw_refs, raw_report = self.run_stage()
        pinned_catalog, pinned_refs, pinned_report = self.run_stage("pinned_metadata_extraction")
        self.assertEqual(encoded((raw_catalog, raw_refs)), encoded((pinned_catalog, pinned_refs)))
        self.assertEqual(before, (self.catalog, self.references, self.row, self.snapshot, self.manifest, self.document))
        self.assertEqual(raw_report["accepted_count"], 1)
        first = raw_report["primary_metadata_review_verification"][0]
        self.assertTrue(first["raw_source_revalidated"])
        self.assertFalse(first["source_validations"][0]["publisher_source_revalidated"])
        self.assertEqual(first["source_validations"][0]["source_authority"], "bibliographic_index")
        self.assertFalse(pinned_report["primary_metadata_review_verification"][0]["raw_source_revalidated"])
        record = raw_refs["records"][-1]
        self.assertEqual(record["author"], "Bihai Shi; Teva Vernoux")
        self.assertEqual(record["year"], "2019")
        self.assertNotIn("mode", record["review"]["primary_metadata_decision"])
        self.assertFalse(record["review"]["scientific_evidence_for_claim"])
        with self.assertRaisesRegex(ValueError, "actual matching raw"):
            self.run_stage(primary_source_bytes={})
        with self.assertRaisesRegex(ValueError, "cannot imply"):
            self.run_stage("pinned_metadata_extraction", primary_source_bytes={sha(self.raw_source): self.raw_source})

    def test_all_byte_bindings_and_complete_original_remain_required(self):
        for option, value in (("primary_source_bytes", {sha(self.raw_source): self.raw_source + b"\n"}),
                              ("primary_evidence_bytes", {sha(self.evidence_raw): self.evidence_raw + b"\n"}),
                              ("metadata_bytes", self.metadata_bytes + b"\n")):
            with self.subTest(option=option), self.assertRaises(ValueError):
                self.run_stage(**{option: value})
        self.row["provider_note"] = "Changed the complete candidate while keeping its DOI"
        self.raw = encoded({"candidates": [self.row]})
        self.manifest["snapshot"]["discovery_sha256"] = sha(self.raw)
        with self.assertRaisesRegex(ValueError, "complete original candidate binding"):
            self.run_stage()

    def test_missing_author_exception_cannot_replace_deposited_author_or_editor(self):
        for role in ("author", "editor"):
            with self.subTest(role=role):
                self.setUp()
                self.message[role] = [{"given": "Another", "family": "Person"}]
                self.bind()
                with self.assertRaisesRegex(ValueError, "absent deposited"):
                    self.run_stage()
        self.setUp()
        self.document["decisions"]["author"]["selected_authors"] = ["Teva Vernoux", "Bihai Shi"]
        self.bind()
        with self.assertRaisesRegex(ValueError, "discovery byline"):
            self.run_stage()

    def test_typed_date_roles_do_not_waive_uncovered_or_provider_failures(self):
        for change in ({"title": ["Different title"]}, {"type": "editorial"},
                       {"published-print": {"date-parts": [[2018]]}}, {"update-to": [{"DOI": "10.5555/other"}]}):
            with self.subTest(change=change):
                self.setUp()
                self.message.update(change)
                self.bind()
                with self.assertRaises(ValueError):
                    self.run_stage()
        self.setUp()
        self.snapshot["error"] = "author_or_contributor_mismatch"
        self.bind()
        with self.assertRaisesRegex(ValueError, "uncovered metadata failures"):
            self.run_stage()
        self.setUp()
        self.document["decisions"].pop("publication_dates")
        self.bind()
        with self.assertRaisesRegex(ValueError, "publication_year_mismatch"):
            self.run_stage()

    def test_legacy_paths_and_rich_metadata_cannot_bypass_the_new_contract(self):
        for field in ("metadata_correction", "primary_author_evidence"):
            self.review[field] = {}
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "cannot combine"):
                self.run_stage()
            self.review.pop(field)
        for field, value in (("title", "Different title"), ("author", "Another Person"), ("year", "2099"),
                             ("doi", "10.5555/other"), ("publisher", "Other Publisher"), ("pages", "1-1000"),
                             ("volume", "999"), ("issue", "99"), ("article_number", "x"),
                             ("container_title", "Other book"), ("publication_type", "book"),
                             ("url", "https://example.test/another"), ("isbn", "9780128098042"),
                             ("container_isbn", ["9781107191983"]), ("editor", "Another Person"),
                             ("contributor_role", "editor")):
            with self.subTest(field=field):
                self.setUp()
                self.review["reviewed_metadata"][field] = value
                with self.assertRaises(ValueError):
                    self.run_stage()

    def test_identity_default_stays_closed_and_source_byline_preserves_unverified_variant(self):
        self.identity_fixture()
        with self.assertRaisesRegex(ValueError, "unresolved identity"):
            bound_candidates(self.raw, self.manifest, REVIEW_SCHEMA, "reviews")
        with self.assertRaises(ValueError):
            bound_candidates(self.raw, self.manifest, REVIEW_SCHEMA, "reviews", primary_metadata_context={"resolved": True})
        before = copy.deepcopy(self.row)
        catalog, references, report = self.run_stage()
        pinned_catalog, pinned_refs, _ = self.run_stage("pinned_metadata_extraction")
        self.assertEqual(encoded((catalog, references)), encoded((pinned_catalog, pinned_refs)))
        self.assertEqual(self.row, before)
        proof = references["records"][-1]["review"]["primary_metadata_decision"]
        self.assertEqual(proof["original_identity_conflicts"], before["identity_conflicts"])
        self.assertEqual(proof["original_metadata_variants"], before["metadata_variants"])
        self.assertEqual(proof["decisions"]["identity"]["unverified_name_variants"], ["David W. Roberts"])
        self.assertFalse(proof["person_identity_verified"])
        self.assertTrue(report["primary_metadata_review_verification"][0]["identity_conflicts_resolved"])

    def test_identity_preference_never_resolves_other_conflicts_or_person_identity(self):
        for field in ("doi", "title", "year", "type"):
            with self.subTest(conflict=field):
                self.setUp()
                self.identity_fixture()
                self.row["identity_conflicts"].append({"field": field, "values": ["first", "second"]})
                self.document["decisions"]["identity"]["expected_conflicts_sha256"] = canonical_digest(self.row["identity_conflicts"])
                self.bind()
                with self.assertRaisesRegex(ValueError, "only explicit author conflicts"):
                    self.run_stage()
        for field, value in (("title", "Different title"), ("year", 1988), ("type", "book"), ("doi", "10.5555/other")):
            with self.subTest(variant=field):
                self.setUp()
                self.identity_fixture()
                self.row["metadata_variants"][1][field] = value
                self.bind()
                with self.assertRaisesRegex(ValueError, "variant disagreements"):
                    self.run_stage()
        for key, value in (("person_identity_verified", True), ("selected_authors", ["David W. Roberts"]),
                           ("unverified_name_variants", [])):
            with self.subTest(decision=key):
                self.setUp()
                self.identity_fixture()
                self.document["decisions"]["identity"][key] = value
                self.bind()
                with self.assertRaises(ValueError):
                    self.run_stage()

    def test_xml_cannot_substitute_history_dates_arbitrary_xpath_or_incomplete_byline(self):
        for old, new in ((b'DateType="Electronic"', b'DateType="Entrez"'),
                         (b'CompleteYN="Y"', b'CompleteYN="N"'),
                         (b'<PMID>12345</PMID>', b'<PMID>54321</PMID>'),
                         (b'<ForeName>Bihai</ForeName>', b'<ForeName>Other</ForeName>'),
                         (b'PubModel="Print-Electronic"', b'PubModel="Electronic"')):
            with self.subTest(change=new):
                self.setUp()
                self.raw_source = self.xml.replace(old, new)
                self.bind()
                with self.assertRaises(ValueError):
                    self.run_stage()
        self.setUp()
        self.source["assertions"][2]["locator"]["selector"] = ".//History/PubMedPubDate/Year"
        self.bind()
        for mode in ("raw_source", "pinned_metadata_extraction"):
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "typed_publication_year"):
                self.run_stage(mode)

    def test_xml_blocks_entities_multiple_records_and_unofficial_or_multiple_pmids(self):
        variants = [self.xml.replace(b'<PubmedArticleSet>', b'<!ENTITY malicious "2018"><PubmedArticleSet>'),
                    self.xml.replace(b'PUBLIC "-//NLM', b'[ <!ENTITY x "2018"> ] PUBLIC "-//NLM'),
                    self.xml.replace(b'</PubmedArticleSet>', b'<PubmedArticle/></PubmedArticleSet>'),
                    self.xml.replace(b'https://dtd.nlm.nih.gov', b'https://attacker.example'),
                    self.xml.decode().encode("utf-16")]
        for raw in variants:
            with self.subTest(prefix=raw[:90]):
                self.setUp()
                self.raw_source = raw
                self.bind()
                with self.assertRaises(ValueError):
                    self.run_stage()
        for change in ("https://attacker.example/efetch?db=pubmed&id=12345&rettype=xml",
                       self.source["source_url"] + "&id=54321", self.source["source_url"] + "&api_key=secret"):
            with self.subTest(url=change):
                self.setUp()
                self.source["source_url"] = change
                self.bind()
                with self.assertRaisesRegex(ValueError, "official_single_pmid"):
                    self.run_stage()

    def test_shared_audit_xml_adapter_and_pinned_extraction_use_the_same_contract(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "fixture.xml").write_bytes(self.raw_source)
            initial = verify_review_evidence(self.source, root=root)
            (root / "fixture.xml").unlink()
            pinned = verify_review_evidence(self.source, root=root, mode="pinned_metadata_extraction")
            self.assertTrue(initial["raw_source_revalidated"])
            self.assertFalse(pinned["raw_source_revalidated"])
            self.assertFalse(initial["publisher_source_revalidated"])
            self.assertEqual(initial["extraction_sha256"], pinned["extraction_sha256"])
        self.source["source_authority"] = "publisher"
        self.bind()
        with self.assertRaisesRegex(ValueError, "index_authority_required"):
            self.run_stage("pinned_metadata_extraction")

    def test_pdf_runtime_page_checks_never_change_canonical_metadata_provenance(self):
        proof = self.run_stage()[2]["primary_metadata_review_verification"][0]
        raw = copy.deepcopy(proof)
        raw["source_validations"] = [{"evidence_id": "pdf-fixture", "raw_source_sha256": "a" * 64,
            "extraction_sha256": "b" * 64, "source_representation": "raw_pdf", "mode": "raw_source",
            "raw_source_revalidated": True, "pdf_pages_checked": [1],
            "scope": "Exact bibliographic metadata text locators only"}]
        pinned = copy.deepcopy(raw)
        pinned.update(mode="pinned_metadata_extraction", raw_source_revalidated=False)
        pinned["source_validations"][0].update(mode="pinned_metadata_extraction", raw_source_revalidated=False,
                                               scope="Explicitly reviewed bibliographic metadata only")
        pinned["source_validations"][0].pop("pdf_pages_checked")
        self.assertEqual(canonical_primary_review(raw), canonical_primary_review(pinned))


if __name__ == "__main__":
    unittest.main()
