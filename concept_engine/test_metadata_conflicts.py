import copy
import hashlib
import json
from pathlib import Path
import tempfile
import shutil
import subprocess
import sys
import unittest

from concept_engine.metadata_conflicts import (
    RESOLUTION_SCHEMA, ROOT, apply_resolutions, audit_observations, build_audit,
    collect_observations, default_sources, digest, field_assertions, load_source,
    source, verify_resolution, EVIDENCE_SCHEMA, reviewed_extraction, verify_review_evidence,
)
from concept_engine.verify_bibliography_batch import message_digest
from concept_engine.test_check_page_sources import minimal_pdf


def row(author="Alice Smith", title="A Study of Crystals", year=2009, identifier="10.1234/one", **extra):
    return {"id": "fixture", "doi": identifier, "url": "https://doi.org/" + identifier,
            "title": title, "author": author, "year": year, "type": "journal-article",
            "provider": "fixture", "provider_id": "fixture:one", **extra}


def discovery(variants, **extra):
    return source("discovery.json", {"schema": "keum.discovery.v2", "candidate_count": 1,
        "candidates": [{"id": "candidate-fixture", "metadata_variants": variants,
                        "source_observations": [{"metadata_variant": i, "queries": ["test query"]}
                                                for i in range(len(variants))],
                        "identity_conflicts": [{"field": "author"}]}], **extra})


def primary_fixture(root):
    raw = b'<meta name="citation_doi" content="10.1234/one"><meta name="citation_title" content="A Study of Crystals"><meta name="citation_author" content="Alice Smith">'
    (root / "primary.html").write_bytes(raw)
    entry = {"evidence_id": "fixture-evidence", "doi": "10.1234/one", "title": "A Study of Crystals",
        "source_url": "https://publisher.example/article/one", "source_representation": "raw_html",
        "raw_source_path": "primary.html", "raw_source_sha256": hashlib.sha256(raw).hexdigest(),
        "reviewer": "fixture reviewer", "reviewed_at": "2026-12-03",
        "identity_locators": [{"type": "html_meta", "name": "citation_doi", "expected": ["10.1234/one"],
            "identity_field": "doi", "identity_value": "10.1234/one"},
            {"type": "html_meta", "name": "citation_title", "expected": ["A Study of Crystals"],
            "identity_field": "title", "identity_value": "A Study of Crystals"}],
        "assertions": [{"field": "author", "value": ["Alice Smith"], "qualifier": "author",
            "locator": {"type": "html_meta", "name": "citation_author", "expected": ["Alice Smith"]}}]}
    entry["extraction_sha256"] = digest(reviewed_extraction(entry))
    return entry


class MetadataConflictTest(unittest.TestCase):
    def field(self, report, name):
        return next(f for f in report["findings"] if f["field"] == name)

    def test_primary_review_requires_original_bytes_unless_replay_is_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = primary_fixture(root)
            self.assertTrue(verify_review_evidence(entry, root)["raw_source_revalidated"])
            (root / "primary.html").unlink()
            with self.assertRaises(OSError):
                verify_review_evidence(entry, root)
            self.assertFalse(verify_review_evidence(entry, root, "pinned_metadata_extraction")["raw_source_revalidated"])

    def test_primary_review_rejects_tampered_bytes_and_unrelated_identity_locators(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); entry = primary_fixture(root)
            (root / "primary.html").write_text("changed publisher response")
            with self.assertRaisesRegex(ValueError, "primary_raw_source_digest_mismatch"):
                verify_review_evidence(entry, root)
            entry = primary_fixture(root)
            for kind in ("doi", "title", "meta", "extraction", "path"):
                with self.subTest(kind=kind):
                    changed = copy.deepcopy(entry)
                    if kind == "doi": changed["identity_locators"][0]["expected"] = ["10.1234/unrelated"]
                    if kind == "title": changed["identity_locators"][1]["expected"] = ["Another Work"]
                    if kind == "meta": changed["assertions"][0]["locator"]["expected"] = ["Another Author"]
                    if kind == "path": changed["raw_source_path"] = "../outside.html"
                    if kind != "extraction": changed["extraction_sha256"] = digest(reviewed_extraction(changed))
                    else: changed["assertions"][0]["value"] = ["Tampered Author"]
                    with self.assertRaises((ValueError, OSError)):
                        verify_review_evidence(changed, root)

    def test_primary_author_assertion_cannot_borrow_a_correct_but_different_byline(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); entry = primary_fixture(root)
            for value in (["A Completely Different Person"], ["Alice Smith", "Invented Coauthor"]):
                changed = copy.deepcopy(entry)
                changed["assertions"][0]["value"] = value
                changed["extraction_sha256"] = digest(reviewed_extraction(changed))
                for mode in ("raw_source", "pinned_metadata_extraction"):
                    with self.subTest(value=value, mode=mode):
                        with self.assertRaisesRegex(ValueError, "primary_author_assertion_not_supported_by_locator"):
                            verify_review_evidence(changed, root, mode)
            # A title string is not an author simply because it occurs in HTML.
            changed = copy.deepcopy(entry)
            changed["assertions"][0].update(value=[entry["title"]], locator=entry["identity_locators"][1])
            changed["extraction_sha256"] = digest(reviewed_extraction(changed))
            with self.assertRaisesRegex(ValueError, "primary_author_assertion_not_supported_by_locator"):
                verify_review_evidence(changed, root)

    def test_retrieved_excerpt_cannot_claim_original_html_or_implicit_raw_verification(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); entry = primary_fixture(root)
            entry.update(source_representation="retrieved_publisher_excerpt", raw_source_sha256=None,
                         retrieval_reference="fixture-primary-retrieval")
            for loc in entry["identity_locators"]:
                loc.update(type="retrieved_metadata", reported_values=loc.pop("expected"))
            entry["assertions"][0]["locator"] = {"type": "retrieved_metadata", "reported_values": [["Alice Smith"]], "field_label": "author"}
            entry["extraction_sha256"] = digest(reviewed_extraction(entry))
            self.assertFalse(verify_review_evidence(entry, root, "pinned_metadata_extraction")["raw_source_revalidated"])
            with self.assertRaisesRegex(ValueError, "original_publisher_bytes_not_available"):
                verify_review_evidence(entry, root)
            entry["raw_source_sha256"] = "a" * 64
            entry["extraction_sha256"] = digest(reviewed_extraction(entry))
            with self.assertRaisesRegex(ValueError, "retrieval_excerpt_cannot_claim_raw_source_hash"):
                verify_review_evidence(entry, root, "pinned_metadata_extraction")

    def test_source_specific_resolution_is_field_bound_and_reopens_when_proof_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); entry=primary_fixture(root)
            path=root / "evidence.json"; document={"schema": EVIDENCE_SCHEMA, "records": [entry]}
            path.write_text(json.dumps(document))
            report=build_audit(discovery([row(author="Other Writer")]),review_evidence=[source("evidence.json",document)],root=root)
            finding=self.field(report,"author")
            self.assertEqual(finding["status"],"unresolved")
            decision={"conflict_id":finding["conflict_id"],"reviewed_field_assertions":field_assertions(finding["observed_values"]),
                "evidence_sha256":finding["evidence_sha256"],"reviewer":"fixture reviewer","reviewed_at":"2026-12-03", "rationale":"Checked exact primary byline",
                "selected_value":["Alice Smith"],"required_bindings":[{"path":"evidence.json","sha256":hashlib.sha256(path.read_bytes()).hexdigest()}],
                "verification":{"type":"publisher_metadata_review","evidence":"evidence.json","evidence_ids":[entry["evidence_id"]],"outcome":"selected_metadata_value"}}
            result=verify_resolution(decision,finding,root)
            self.assertTrue(result["raw_source_revalidated"])
            for wrong in (["Unsupported Person"],None,2000):
                altered={**decision,"selected_value":wrong}
                with self.assertRaises(ValueError): verify_resolution(altered,finding,root)
            (root/"primary.html").write_text("changed bytes")
            reopened,_=apply_resolutions(report["findings"],{"schema":RESOLUTION_SCHEMA,"decisions":[decision]},root)
            self.assertEqual(self.field({"findings":reopened},"author")["status"],"resolution_stale")
            path.write_text(json.dumps({**document,"new_unreviewed_field":True}))
            with self.assertRaisesRegex(ValueError,"resolution_evidence_hash_mismatch"):
                verify_resolution(decision,finding,root,"pinned_metadata_extraction")

    def test_primary_date_roles_must_explain_every_observed_year(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); entry = primary_fixture(root)
            entry["assertions"] = [{"field": "year", "value": year, "qualifier": role,
                "locator": {"type": "html_text", "exact_text": f"{role} {year}"}}
                for year, role in [(2009, "published-print"), (2022, "published-online")]]
            entry["extraction_sha256"] = digest(reviewed_extraction(entry))
            document = {"schema": EVIDENCE_SCHEMA, "records": [entry]}
            path = root / "evidence.json"; path.write_text(json.dumps(document))
            report = build_audit(discovery([row(), row(year=2022)]), root=root,
                review_evidence=[source("evidence.json", document)], evidence_mode="pinned_metadata_extraction")
            finding = self.field(report, "year")
            decision = {"evidence_sha256": finding["evidence_sha256"], "reviewer": "fixture reviewer",
                "reviewed_at": "2026-12-03", "rationale": "Separate print and online roles", "selected_value": None,
                "required_bindings": [{"path": "evidence.json", "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}],
                "verification": {"type": "publisher_metadata_review", "evidence": "evidence.json",
                    "evidence_ids": [entry["evidence_id"]], "outcome": "documented_date_roles"}}
            result = verify_resolution(decision, finding, root, "pinned_metadata_extraction")
            self.assertFalse(result["raw_source_revalidated"])
            for change in ("unexplained_year", "same_role", "select_year"):
                with self.subTest(change=change):
                    changed = copy.deepcopy(document); altered = copy.deepcopy(decision)
                    if change == "unexplained_year": changed["records"][0]["assertions"][1]["value"] = 2021
                    if change == "same_role": changed["records"][0]["assertions"][1]["qualifier"] = "published-print"
                    if change == "select_year": altered["selected_value"] = 2009
                    changed["records"][0]["extraction_sha256"] = digest(reviewed_extraction(changed["records"][0]))
                    path.write_text(json.dumps(changed))
                    altered["required_bindings"][0]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
                    with self.assertRaises(ValueError):
                        verify_resolution(altered, finding, root, "pinned_metadata_extraction")

    @unittest.skipUnless(shutil.which("pdftotext") and shutil.which("pdfinfo"), "Poppler required")
    def test_exact_pdf_metadata_is_page_bound_and_never_promotes_a_passage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); entry = primary_fixture(root)
            raw = minimal_pdf(["10.1234/one A Study of Crystals", "Published online March 18, 2009"])
            (root / "primary.pdf").write_bytes(raw)
            entry.update(source_representation="raw_pdf", raw_source_path="primary.pdf", raw_source_sha256=hashlib.sha256(raw).hexdigest())
            entry["identity_locators"] = [{"type": "pdf_text", "page": 1, "exact_text": value,
                "identity_field": key, "identity_value": value} for key, value in [("doi", "10.1234/one"), ("title", "A Study of Crystals")]]
            entry["assertions"] = [{"field": "year", "value": 2009, "qualifier": "published-online",
                "locator": {"type": "pdf_text", "page": 2, "exact_text": "Published online March 18, 2009"}}]
            entry["extraction_sha256"] = digest(reviewed_extraction(entry))
            original = copy.deepcopy(entry)
            result = verify_review_evidence(entry, root)
            self.assertEqual(result["pdf_pages_checked"], [1, 2])
            self.assertIn("no scientific passage approval", result["scope"])
            self.assertEqual(entry, original)
            for change in ("year", "role"):
                changed = copy.deepcopy(entry)
                changed["assertions"][0]["value" if change == "year" else "qualifier"] = 2099 if change == "year" else "published-print"
                changed["extraction_sha256"] = digest(reviewed_extraction(changed))
                for mode in ("raw_source", "pinned_metadata_extraction"):
                    with self.subTest(change=change, mode=mode):
                        with self.assertRaisesRegex(ValueError, "primary_year_assertion_not_supported_by_locator"):
                            verify_review_evidence(changed, root, mode)
            for page in (1, 3):
                changed = copy.deepcopy(entry); changed["assertions"][0]["locator"]["page"] = page
                changed["extraction_sha256"] = digest(reviewed_extraction(changed))
                with self.assertRaises(ValueError): verify_review_evidence(changed, root)
            (root / "primary.pdf").write_bytes(raw + b"modified")
            with self.assertRaisesRegex(ValueError, "primary_raw_source_digest_mismatch"):
                verify_review_evidence(entry, root)

    def test_primary_online_and_bound_crossref_print_dates_need_exact_identity_roles_and_hashes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); entry = primary_fixture(root)
            entry["assertions"] = [{"field": "year", "value": 2009, "qualifier": "published-online",
                "locator": {"type": "html_text", "exact_text": "Published online 2009"}}]
            entry["extraction_sha256"] = digest(reviewed_extraction(entry))
            document = {"schema": EVIDENCE_SCHEMA, "records": [entry]}
            proof = root / "evidence.json"; proof.write_text(json.dumps(document))
            msg = {"DOI": "10.1234/one", "title": ["A Study of Crystals"], "published-print": {"date-parts": [[2022, 1, 1]]}}
            snapshot = {"doi": "10.1234/one", "message": msg, "message_sha256": message_digest(msg),
                "metadata_source": "https://api.crossref.org/works/10.1234/one", "response_sha256": "a" * 64}
            path = root / "crossref.json"; path.write_text(json.dumps({"10.1234/one": snapshot}))
            finding = self.field(build_audit(discovery([row(), row(year=2022)]), root=root,
                review_evidence=[source("evidence.json", document)], evidence_mode="pinned_metadata_extraction"), "year")
            decision = {"evidence_sha256": finding["evidence_sha256"], "reviewer": "fixture", "reviewed_at": "2026-12-03",
                "rationale": "Separate publisher online date and unmodified Crossref print date", "selected_value": None,
                "required_bindings": [{"path": "evidence.json", "sha256": hashlib.sha256(proof.read_bytes()).hexdigest()},
                    {"path": "crossref.json", "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}],
                "verification": {"type": "publisher_metadata_review", "evidence": "evidence.json", "evidence_ids": [entry["evidence_id"]],
                    "outcome": "documented_date_roles", "bound_crossref_dates": [{"path": "crossref.json", "role": "published-print",
                        "year": 2022, "message_sha256": message_digest(msg)}]}}
            result = verify_resolution(decision, finding, root, "pinned_metadata_extraction")
            self.assertEqual(result["bound_crossref_date_roles"][0]["year"], 2022)
            for change in ("role", "year", "provider_error", "doi", "title", "message_hash", "unbound"):
                with self.subTest(change=change):
                    altered = copy.deepcopy(decision); snap = copy.deepcopy(snapshot)
                    if change == "role": altered["verification"]["bound_crossref_dates"][0]["role"] = "issued"
                    if change == "year": altered["verification"]["bound_crossref_dates"][0]["year"] = 2021
                    if change == "provider_error": snap["error"] = "HTTP_503"
                    if change == "doi": snap["message"]["DOI"] = "10.1234/other"
                    if change == "title": snap["message"]["title"] = ["Another Work"]
                    if change in {"doi", "title"}:
                        snap["message_sha256"] = message_digest(snap["message"])
                        altered["verification"]["bound_crossref_dates"][0]["message_sha256"] = snap["message_sha256"]
                    if change == "message_hash": snap["message_sha256"] = "b" * 64
                    path.write_text(json.dumps({"10.1234/one": snap}))
                    altered["required_bindings"][1]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
                    if change == "unbound": altered["required_bindings"].pop()
                    with self.assertRaises(ValueError):
                        verify_resolution(altered, finding, root, "pinned_metadata_extraction")

    def test_distinct_edition_review_keeps_dois_separate_and_rejects_same_edition(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); entries = []
            for suffix, edition in [("one", "First online edition"), ("two", "Second online edition")]:
                entry = primary_fixture(root)
                entry.update(evidence_id="edition-" + suffix, doi="10.1234/" + suffix)
                entry["identity_locators"][0].update(expected=[entry["doi"]], identity_value=entry["doi"])
                entry["assertions"] = [{"field": "edition", "value": edition, "qualifier": "publisher_edition",
                    "locator": {"type": "html_text", "exact_text": edition}}]
                entry["extraction_sha256"] = digest(reviewed_extraction(entry)); entries.append(entry)
            document = {"schema": EVIDENCE_SCHEMA, "records": entries}
            path = root / "evidence.json"; path.write_text(json.dumps(document))
            report = build_audit(discovery([row(), row(identifier="10.1234/two")]), root=root,
                review_evidence=[source("evidence.json", document)], evidence_mode="pinned_metadata_extraction")
            finding = next(f for f in report["findings"] if f["classification"] == "identity_review")
            decision = {"conflict_id": finding["conflict_id"], "evidence_sha256": finding["evidence_sha256"],
                "reviewer": "fixture reviewer", "reviewed_at": "2026-12-03", "rationale": "Explicitly separate editions",
                "selected_value": None, "required_bindings": [{"path": "evidence.json", "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}],
                "verification": {"type": "publisher_metadata_review", "evidence": "evidence.json",
                    "evidence_ids": [entry["evidence_id"] for entry in entries], "outcome": "distinct_editions"}}
            result = verify_resolution(decision, finding, root, "pinned_metadata_extraction")
            self.assertFalse(result["merge_permitted"])
            self.assertEqual(report["summary"]["subjects"], 2)
            entries[1]["assertions"][0]["value"] = "First online edition"
            entries[1]["assertions"][0]["locator"]["exact_text"] = "First online edition"
            entries[1]["extraction_sha256"] = digest(reviewed_extraction(entries[1]))
            path.write_text(json.dumps(document))
            decision["required_bindings"][0]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            with self.assertRaisesRegex(ValueError, "publisher_distinct_edition_resolution_invalid"):
                verify_resolution(decision, finding, root, "pinned_metadata_extraction")
            changed_report = build_audit(discovery([row(), row(identifier="10.1234/two")]), root=root,
                review_evidence=[source("evidence.json", document)], evidence_mode="pinned_metadata_extraction",
                resolutions={"schema": RESOLUTION_SCHEMA, "decisions": [decision]})
            self.assertEqual(next(f for f in changed_report["findings"] if f["conflict_id"] == finding["conflict_id"])["status"], "resolution_stale")

    def test_conflicting_doi_fields_are_retained_without_identifier_merge(self):
        report = build_audit(discovery([row(url="https://doi.org/10.1234/two")]))
        finding = self.field(report, "doi")
        self.assertEqual(finding["severity"], "critical")
        self.assertEqual(finding["status"], "unresolved")
        self.assertEqual({v["normalized"] for v in finding["observed_values"]}, {"10.1234/one", "10.1234/two"})
        self.assertIsNone(finding["selected_value"])
        changed = self.field(build_audit(discovery([row(url="https://doi.org/10.1234/three")])), "doi")
        self.assertEqual(finding["conflict_id"], changed["conflict_id"])
        self.assertNotEqual(finding["evidence_sha256"], changed["evidence_sha256"])

    def test_same_title_different_dois_remain_distinct_even_with_same_author(self):
        report = build_audit(discovery([row(), row(identifier="10.1234/two")]))
        self.assertEqual(report["summary"]["subjects"], 2)
        finding = self.field(report, "doi")
        self.assertEqual(finding["classification"], "identity_review")
        self.assertEqual(finding["subjects"], ["doi:10.1234/one", "doi:10.1234/two"])
        self.assertIsNone(report["summary"]["independent_work_count"])

    def test_unknown_and_partial_values_are_not_contradictions(self):
        report = build_audit(discovery([row(author=None, year="n.d."), row(author="Alice Smith et al.")]))
        self.assertFalse(any(f["field"] in {"author", "year"} for f in report["findings"]))
        self.assertTrue(any("author" in item["partial_fields"] for item in report["incomplete_observations"]))
        self.assertTrue(any("year" in item["unknown_fields"] for item in report["incomplete_observations"]))

    def test_explicit_print_online_dates_differ_from_unsupported_year_changes(self):
        print_online = {"published-print": {"date-parts": [[2009, 1]]},
                        "published-online": {"date-parts": [[2022, 1]]}}
        report = build_audit(discovery([row(provider_metadata=print_online), row(year=2022)]))
        finding = self.field(report, "year")
        self.assertEqual(finding["classification"], "documented_variant")
        self.assertIsNone(finding["selected_value"])
        plain = build_audit(discovery([row(), row(year=2022)]))
        self.assertEqual(self.field(plain, "year")["classification"], "conflict")
        third = build_audit(discovery([row(provider_metadata=print_online), row(year=2021)]))
        self.assertEqual(self.field(third, "year")["classification"], "conflict")

    def test_explicit_subtitle_is_not_a_heuristic_subtitle_resolution(self):
        short = row(title="Magic and Mysticism")
        long = row(title="Magic and Mysticism: An Introduction")
        inferred = self.field(build_audit(discovery([short, long])), "title")
        self.assertEqual(inferred["classification"], "possible_variant")
        self.assertEqual(inferred["status"], "unresolved")
        short["provider_metadata"] = {"title": [short["title"]], "subtitle": ["An Introduction"]}
        deposited = self.field(build_audit(discovery([short, long])), "title")
        self.assertEqual(deposited["classification"], "documented_variant")

    def test_book_reviews_and_whole_books_are_not_interchangeable(self):
        report = build_audit(discovery([row(type="book"), row(type="book-review")]))
        self.assertEqual(self.field(report, "type")["classification"], "conflict")
        broad = build_audit(discovery([row(type="journal-article"), row(type="review")]))
        self.assertEqual(self.field(broad, "type")["classification"], "documented_variant")
        alias = build_audit(discovery([row(type="journal-article"), row(type="article")]))
        self.assertEqual(self.field(alias, "type")["classification"], "documented_variant")

    def test_article_subtypes_and_edited_book_only_establish_type_compatibility(self):
        for parent, child in [("journal-article", "editorial"), ("article", "book-review"),
                              ("journal-article", "erratum"), ("book", "edited-book")]:
            with self.subTest(parent=parent, child=child):
                finding = self.field(build_audit(discovery([row(type=parent), row(type=child)])), "type")
                self.assertEqual(finding["classification"], "documented_variant")
                self.assertIsNone(finding["selected_value"])
        for first, second in [("editorial", "review"), ("reference-book", "reference-entry"),
                              ("dataset", "reference-entry"), ("book", "book-review")]:
            with self.subTest(first=first, second=second):
                finding = self.field(build_audit(discovery([row(type=first), row(type=second)])), "type")
                self.assertEqual(finding["status"], "unresolved")

    def test_blank_author_slots_and_structured_contacts_remain_partial(self):
        partial = row(provider_metadata={"author": [{}, {"given": "Alice", "family": "Smith"}]})
        report = build_audit(discovery([partial]))
        self.assertFalse(any(f["field"] == "author" for f in report["findings"]))
        fields = [v for o in report["observations"] for v in o["fields"]["author"]]
        self.assertTrue(any(v["value"] == ["", "Alice Smith"] and v["state"] == "partial" for v in fields))
        card = "<ns0:vcard>BEGIN:vCardVERSION:3.0FN:Alice SmithTITLE:ORG:Example University</ns0:vcard>"
        report = build_audit(discovery([row(author=card)]))
        self.assertFalse(any(f["field"] == "author" for f in report["findings"]))
        self.assertTrue(any("author" in item["partial_fields"] for item in report["incomplete_observations"]))
        self.assertTrue(any(card in v["value"] for o in report["observations"] for v in o["fields"]["author"]))

    def test_multilingual_title_and_deposited_subtitle_are_jointly_preserved(self):
        first, second = "Opções Terapêuticas para Melioidose", "Therapeutic Options for Melioidosis"
        report = build_audit(discovery([row(title=first, provider_metadata={"title": [first, second], "subtitle": [second]})]))
        finding = self.field(report, "title")
        self.assertEqual(finding["classification"], "documented_variant")
        self.assertTrue(any(v["value"] == second for v in finding["observed_values"]))
        self.assertIsNone(finding["selected_value"])
        unrelated = build_audit(discovery([row(title=first, provider_metadata={"title": [first, second], "subtitle": [second]}), row(title="An unrelated study")]))
        self.assertEqual(self.field(unrelated, "title")["classification"], "conflict")

    def test_author_names_roles_and_corporate_authors_are_not_silently_discarded(self):
        initial = build_audit(discovery([row(), row(author="A. Smith")]))
        self.assertEqual(self.field(initial, "author")["classification"], "possible_variant")
        different = build_audit(discovery([row(), row(author="Beatrice Jones")]))
        self.assertEqual(self.field(different, "author")["classification"], "conflict")
        corporate = build_audit(discovery([row(), row(author="Example University; Alice Smith")]))
        finding = self.field(corporate, "author")
        self.assertEqual(finding["classification"], "conflict")
        self.assertTrue(any("Example University" in v["value"] for v in finding["observed_values"]))
        role = build_audit(discovery([row(), row(contributor_role="editor", author="A. Smith")]))
        self.assertIn("roles", self.field(role, "author")["rationale"])

    def test_edition_difference_requires_review_without_merging(self):
        report = build_audit(discovery([row(edition="1"), row(edition="2")]))
        self.assertEqual(self.field(report, "edition")["classification"], "possible_variant")
        self.assertEqual(self.field(report, "edition")["status"], "unresolved")
        different_dates = build_audit(discovery([row(edition="1"), row(edition="2", year=2015)]))
        self.assertEqual(self.field(different_dates, "year")["classification"], "possible_variant")
        same_edition = build_audit(discovery([row(edition="1"), row(edition="1", year=2015)]))
        self.assertEqual(self.field(same_edition, "year")["classification"], "conflict")

    def test_explicit_editor_markers_and_and_separators_are_review_hints(self):
        cases = [
            ("Glenn Alexander Magee (ed.)", "Glenn Alexander Magee"),
            ("Egil Asprem; Julian Strube (eds.)", "Egil Asprem; Julian Strube"),
            ("Stéphane Douady and Yves Couder", "S. Douady; Y. Couder"),
        ]
        for original, alternate in cases:
            with self.subTest(original=original):
                report = build_audit(discovery([row(author=original), row(author=alternate)]))
                finding = self.field(report, "author")
                self.assertEqual(finding["classification"], "possible_variant")
                self.assertEqual(finding["status"], "unresolved")
                self.assertIsNone(finding["selected_value"])
                self.assertTrue(any(original.split(";")[-1].strip() in v["value"] for v in finding["observed_values"]))
        incompatible = build_audit(discovery([row(author="Alice Smith and Bob Jones"), row(author="Alice Smith; Charles Green")]))
        self.assertEqual(self.field(incompatible, "author")["classification"], "conflict")

    def test_diacritic_and_limited_transliteration_hints_never_resolve_identity(self):
        for names in [("Przemysław Prusinkiewicz", "Przemyslaw Prusinkiewicz"),
                      ("S I Vinitskiĭ; Yu P Stepanovskiĭ", "S. I. Vinitskii; Yu. P. Stepanovsky")]:
            with self.subTest(names=names):
                finding = self.field(build_audit(discovery([row(author=name) for name in names])), "author")
                self.assertEqual(finding["classification"], "possible_variant")
                self.assertEqual(finding["status"], "unresolved")
                self.assertIsNone(finding["selected_value"])
        incompatible = build_audit(discovery([row(author="Przemysław Prusinkiewicz"), row(author="Peter Prusinkiewicz")]))
        self.assertEqual(self.field(incompatible, "author")["classification"], "conflict")

    def test_raw_name_order_and_broad_provider_types_are_not_false_conflicts(self):
        raw = row(provider_metadata={"authorships": [{"raw_author_name": "Smith, Alice"}],
                                     "primary_location": {"raw_type": "text"}})
        report = build_audit(discovery([raw]))
        self.assertFalse(any(f["field"] in {"author", "type"} for f in report["findings"]))
        self.assertTrue(any("type" in item["partial_fields"] for item in report["incomplete_observations"]))
        self.assertTrue(any(v["value"] == ["Smith, Alice"] for o in report["observations"] for v in o["fields"]["author"]))

    def test_checked_discovery_artifact_is_preserved_byte_for_byte(self):
        ledger = load_source(ROOT / "data/metadata_conflict_resolutions_2026-12-03.json").data
        expected = {15754870139: (4029, 281), 15755147341: (4023, 284)}
        self.assertEqual({p["artifact_id"] for p in ledger["reviewed_inputs"]}, set(expected))
        for pinned in ledger["reviewed_inputs"]:
            with self.subTest(artifact=pinned["artifact_id"]):
                discovery_input = load_source(ROOT / pinned["path"])
                self.assertEqual(discovery_input.sha256, pinned["decompressed_sha256"])
                count, flags = expected[pinned["artifact_id"]]
                self.assertEqual(discovery_input.data["candidate_count"], count)
                self.assertEqual(sum(bool(c.get("identity_conflicts")) for c in discovery_input.data["candidates"]), flags)

    def test_repository_source_labels_are_portable(self):
        relative = "data/bibliography_primary_author_03885_2026-12-03.json"
        self.assertEqual(load_source(ROOT / relative).label, relative)

    def test_provenance_original_flags_and_alternate_metadata_survive(self):
        variants = [row(provider="openalex", provider_id="openalex:A"),
                    row(author="Other Writer", provider="crossref", provider_id="10.1234/one")]
        report = build_audit(discovery(variants))
        self.assertEqual(report["discovery_input"]["candidate_records_with_original_flags"], 1)
        self.assertEqual(len(report["observations"]), 2)
        self.assertEqual({o["provider"] for o in report["observations"]}, {"openalex", "crossref"})
        for obs in report["observations"]:
            self.assertEqual(len(obs["record_sha256"]), 64)
            self.assertEqual(obs["provenance"][0]["source_observations"][0]["queries"], ["test query"])
        self.assertEqual(report["summary"]["canonical_records_changed"], 0)
        self.assertEqual(report["summary"]["claims_promoted"], 0)

    def test_order_run_timestamp_and_unrelated_field_do_not_change_conflict_identity(self):
        first = [row(), row(author="Other Writer", provider="other", provider_id="other:one")]
        a = self.field(build_audit(discovery(first, generated_at="2026-01-01")), "author")
        second = copy.deepcopy(list(reversed(first)))
        second[0]["year"] = 2020
        second[0]["provider_metadata"] = {"last_updated": "2026-12-03"}
        b = self.field(build_audit(discovery(second, generated_at="2026-12-03")), "author")
        self.assertEqual(a["conflict_id"], b["conflict_id"])
        self.assertEqual(a["evidence_sha256"], b["evidence_sha256"])
        second[0]["author"] = "A Newly Different Writer"
        c = self.field(build_audit(discovery(second)), "author")
        self.assertEqual(a["conflict_id"], c["conflict_id"])
        self.assertNotEqual(a["evidence_sha256"], c["evidence_sha256"])

    def test_crossref_identifier_conflict_is_a_finding_and_corruption_is_an_input_error(self):
        msg = {"DOI": "10.1234/returned", "title": ["A Study of Crystals"], "author": [{"name": "A Corporation"}]}
        snapshot = {"doi": "10.1234/requested", "message": msg, "message_sha256": message_digest(msg)}
        doc = source("metadata.json", {"snapshots": {snapshot["doi"]: snapshot}})
        report = build_audit(metadata=[doc])
        self.assertFalse(report["input_errors"])
        self.assertEqual(self.field(report, "doi")["severity"], "critical")
        snapshot["message_sha256"] = "0" * 64
        corrupted = build_audit(metadata=[source("metadata.json", {snapshot["doi"]: snapshot})])
        self.assertEqual(corrupted["input_errors"][0]["reason"], "crossref_message_digest_mismatch")
        self.assertFalse(corrupted["observations"])

    def test_hash_bound_resolution_reopens_when_author_or_evidence_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            evidence = root / "proof.json"
            evidence.write_text('{"review":"synthetic editorial fixture"}')
            report = build_audit(discovery([row(), row(author="Other Writer", provider="other")]))
            finding = self.field(report, "author")
            supporting = next(v for v in finding["observed_values"] if v["value"] == ["Alice Smith"])
            decision = {"conflict_id": finding["conflict_id"], "resolution_id": "test-resolution",
                "evidence_sha256": finding["evidence_sha256"],
                "reviewed_field_assertions": field_assertions(finding["observed_values"]),
                "reviewer": "Synthetic unit test reviewer", "reviewed_at": "2026-12-03", "rationale": "Explicit test-only decision",
                "selected_value": ["Alice Smith"], "supporting_observation_ids": [supporting["observation_id"]],
                "supporting_field_assertions": field_assertions([supporting]),
                "required_bindings": [{"path": "proof.json", "sha256": hashlib.sha256(evidence.read_bytes()).hexdigest()}],
                "verification": {"type": "explicit_editorial_review"}}
            ledger = {"schema": RESOLUTION_SCHEMA, "decisions": [decision]}
            fixed, _ = apply_resolutions(copy.deepcopy(report["findings"]), ledger, root)
            self.assertEqual(next(f for f in fixed if f["field"] == "author")["status"], "resolved")
            reordered = build_audit(discovery([row(author="Other Writer", provider="other", year=2012), row()], generated_at="new run"))
            still_fixed, _ = apply_resolutions(reordered["findings"], ledger, root)
            self.assertEqual(next(f for f in still_fixed if f["field"] == "author")["status"], "resolved")
            changed = build_audit(discovery([row(), row(author="A Changed Author", provider="other")]))
            reopened, _ = apply_resolutions(changed["findings"], ledger, root)
            self.assertEqual(next(f for f in reopened if f["field"] == "author")["status"], "resolution_stale")
            evidence.write_text('{"review":"changed after approval"}')
            reopened, _ = apply_resolutions(copy.deepcopy(report["findings"]), ledger, root)
            self.assertEqual(next(f for f in reopened if f["field"] == "author")["status"], "resolution_stale")

    def test_unhashed_or_unobserved_resolution_never_counts_as_verified(self):
        report = build_audit(discovery([row(), row(author="Other Writer")]))
        finding = self.field(report, "author")
        decision = {"conflict_id": finding["conflict_id"], "evidence_sha256": finding["evidence_sha256"],
                    "reviewer": "fixture", "reviewed_at": "2026-12-03", "rationale": "test", "required_bindings": []}
        findings, _ = apply_resolutions(report["findings"], {"schema": RESOLUTION_SCHEMA, "decisions": [decision]})
        self.assertEqual(self.field({"findings": findings}, "author")["status"], "resolution_stale")
        decision["conflict_id"] = "not-in-input"
        _, audit = apply_resolutions([], {"schema": RESOLUTION_SCHEMA, "decisions": [decision]})
        self.assertEqual(audit[0]["status"], "not_observed_in_this_input")

    def test_actual_primary_proofs_and_nirenberg_correction_are_verifiable_examples(self):
        path = ROOT / "data/metadata_conflict_resolutions_2026-12-03.json"
        self.assertTrue(path.exists(), "Reviewed resolution examples must be checked in")
        ledger = load_source(path).data
        defaults = default_sources()
        report = build_audit(references=load_source(ROOT / "data/references.json"),
            metadata=[load_source(p) for p in defaults["metadata"]],
            primary=[load_source(p) for p in defaults["primary"]],
            corrections=[load_source(p) for p in defaults["corrections"]], resolutions=ledger)
        resolved = [f for f in report["findings"] if f["status"] == "resolved"]
        self.assertEqual(len(resolved), 4)
        self.assertEqual({f["field"] for f in resolved}, {"author", "year"})
        self.assertTrue(all(f["resolution"]["validation"]["raw_source_revalidated"] is False for f in resolved))
        self.assertFalse(report["summary"]["stale_resolutions"])

    def test_cli_missing_resolution_registry_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing.json"
            output = Path(directory) / "audit.json"
            result = subprocess.run([sys.executable, "-m", "concept_engine.metadata_conflicts",
                "--resolutions", str(missing), "--fail-on-stale-resolutions", "--output", str(output)],
                cwd=ROOT, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 2)
            self.assertIn("required resolution registry is missing", result.stderr)
            self.assertFalse(output.exists())
            result = subprocess.run([sys.executable, "-m", "concept_engine.metadata_conflicts",
                "--no-resolutions", "--fail-on-stale-resolutions", "--output", str(output)],
                cwd=ROOT, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
