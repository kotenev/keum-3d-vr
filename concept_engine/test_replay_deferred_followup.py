import copy
import gzip
import hashlib
import json
import shutil
import unittest
from unittest.mock import patch

from concept_engine import replay_deferred_followup as module
from concept_engine import test_replay_primary_review as prior_tests
from concept_engine.metadata_conflicts import digest, reviewed_extraction, verify_review_evidence
from concept_engine.primary_author_evidence import canonical_digest
from concept_engine.test_check_page_sources import minimal_pdf


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class DeferredReplayTests(unittest.TestCase):
    def setUp(self):
        prior = prior_tests.PrimaryReviewReplayTests()
        prior.setUp()
        self.addCleanup(prior.doCleanups)
        self.root, self.prior, self.inputs = prior.root, prior, {}
        self.baseline = {name: json.loads(raw) for name, raw in prior.checkpoint().items()}
        self.bind("baseline", self.baseline, compressed=True)
        self.original = self.baseline["references"]["records"][-1]
        doi = self.original["doi"]
        html = ('<html><meta name="citation_doi" content="' + doi + '">'
                '<meta name="citation_title" content="' + self.original["title"] + '">'
                '<p>Published print: 2021</p></html>').encode()
        (self.root / "raw.html").write_bytes(html)
        self.evidence = {"evidence_id": "synthetic-publisher-year", "doi": doi, "title": self.original["title"],
            "source_url": "https://publisher.example/book", "source_representation": "raw_html",
            "source_authority": "publisher", "raw_source_path": "raw.html", "raw_source_sha256": sha(html),
            "reviewer": "Synthetic test fixture", "reviewed_at": "2026-12-04T12:00:00Z",
            "identity_locators": [{"type": "html_meta", "name": "citation_" + field,
                "expected": [self.original[field]], "identity_field": field, "identity_value": self.original[field]}
                for field in ("doi", "title")],
            "assertions": [{"field": "year", "qualifier": "published-print", "value": "2021",
                "locator": {"type": "html_text", "exact_text": "Published print: 2021"}}]}
        self.evidence["extraction_sha256"] = digest(reviewed_extraction(self.evidence))
        self.bind("evidence", self.evidence)
        self.registry = {"status": "ok", "message": {"DOI": doi, "title": [self.original["title"]],
            "type": self.original["publication_type"], "published-print": {"date-parts": [[int(self.original["year"])]]}}}
        self.bind("registry", self.registry)
        self.initial = {"schema": "keum.metadata-initial-check.v1", "evidence_sha256": self.inputs["evidence"]["sha256"],
            "verification": verify_review_evidence(self.evidence, self.root)}
        self.bind("initial_metadata_check", self.initial)
        self.amendment = {"schema": "keum.bibliography.publisher-year-amendment.v1", "id": "TEST-YEAR-AMENDMENT",
            "reference_id": self.original["id"], "doi": doi, "before_record_sha256": canonical_digest(self.original),
            "selected_year": "2021", "selected_role": "published-print", "reviewer": "Synthetic test fixture",
            "reviewed_at": "2026-12-04T12:00:00Z", "reason": "Explicit synthetic provider disagreement; retain old history",
            "evidence_sha256": self.inputs["evidence"]["sha256"], "registry_sha256": self.inputs["registry"]["sha256"]}
        self.bind("amendment", self.amendment)
        refs, _ = module.amend_year(self.baseline["references"], self.amendment, self.evidence,
                                   self.registry, self.inputs, self.initial)
        self.passages = {"schema": "keum.page-attribution-additions.v1", "reviews": [
            prior_tests.passage("ADDITIONAL", concept=2, reference=self.original["id"], doi=doi)]}
        self.bind("passages", self.passages)
        self.page_check = prior_tests.source_check(self.passages["reviews"])
        self.bind("page_source_check", self.page_check)
        ledger = copy.deepcopy(self.baseline["page_attributions"])
        ledger["reviews"].extend(self.passages["reviews"])
        self.outputs = {"catalog": self.baseline["catalog"], "references": refs, "page_attributions": ledger}
        for name, value in self.outputs.items():
            (self.root / ("data/" + name + ".json")).write_bytes(module.canonical_bytes(value))
        self.bundle = {"schema": module.SCHEMA, "previous_bundle": {"path": module.previous.DEFAULT_BUNDLE,
            "sha256": sha((self.root / module.previous.DEFAULT_BUNDLE).read_bytes())}, "inputs": self.inputs,
            "expected": {**{name + "_sha256": sha(module.canonical_bytes(value)) for name, value in self.outputs.items()},
                         "amended_records": 1, "added_passage_count": 1}}
        self.save()

    def bind(self, name, value, compressed=False):
        raw = module.canonical_bytes(value)
        path = self.root / "data/deferred_followup_2026-12-04" / (name + (".json.gz" if compressed else ".json"))
        path.parent.mkdir(parents=True, exist_ok=True)
        stored = gzip.compress(raw, mtime=0) if compressed else raw
        path.write_bytes(stored)
        self.inputs[name] = {"path": str(path.relative_to(self.root)), "sha256": sha(raw)}
        if compressed:
            self.inputs[name].update(compression="gzip", stored_sha256=sha(stored))

    def save(self):
        (self.root / module.DEFAULT_BUNDLE).write_bytes(module.canonical_bytes(self.bundle))

    def test_exact_replay_preserves_history_and_has_no_raw_source_or_write_side_effect(self):
        before = self.prior.files()
        with patch("urllib.request.urlopen", side_effect=AssertionError("network")), \
             patch("subprocess.run", side_effect=AssertionError("source read")):
            catalog, refs, ledger, report = module.replay(self.root)
        self.assertEqual(self.prior.files(), before)
        amended = refs["records"][-1]
        unchanged = copy.deepcopy(amended)
        unchanged["year"] = self.original["year"]
        unchanged.pop("metadata_amendments")
        self.assertEqual(unchanged, self.original)
        self.assertEqual(catalog, self.baseline["catalog"])
        self.assertEqual(ledger["reviews"][:-1], self.baseline["page_attributions"]["reviews"])
        self.assertEqual(amended["metadata_amendments"][-1]["contrary_registry"]["year"], str(self.original["year"]))
        self.assertFalse(report["source_bytes_revalidated"])
        self.assertFalse(report["previous_replay"]["current_canonical_checked"])
        self.assertTrue(report["current_canonical_checked"])
        self.assertEqual(report["scientific_claims_verified"], 0)

    def test_changed_input_or_canonical_bytes_and_invalid_path_fail(self):
        paths = [self.root / b["path"] for b in self.inputs.values()]
        paths += [self.root / ("data/" + name + ".json") for name in self.outputs]
        for path in paths:
            original = path.read_bytes()
            with self.subTest(path=path.name):
                path.write_bytes(original + b"\n")
                with self.assertRaises((ValueError, OSError)):
                    module.replay(self.root)
                path.write_bytes(original)
        self.inputs["evidence"]["path"] = "../raw.html"
        self.save()
        with self.assertRaisesRegex(ValueError, "relative"):
            module.replay(self.root)

    def test_year_choice_cannot_rewrite_identity_original_or_roles(self):
        changes = {"doi": "10.1234/another", "before_record_sha256": "0" * 64,
                   "selected_role": "copyright_year", "selected_year": "2022", "title": "Unapproved title",
                   "human_approved": True, "reviewed_at": "2026-12-04"}
        for key, value in changes.items():
            altered = {**self.amendment, key: value}
            with self.subTest(field=key), self.assertRaises(ValueError):
                module.amend_year(self.baseline["references"], altered, self.evidence,
                                  self.registry, self.inputs, self.initial)

    def test_rebound_checkpoint_cannot_rewrite_old_history(self):
        baseline = copy.deepcopy(self.baseline)
        baseline["references"]["records"][-1]["review"]["reviewer"] = "Substituted reviewer"
        self.bind("baseline", baseline, compressed=True)
        self.save()
        with self.assertRaisesRegex(ValueError, "supplied checkpoint"):
            module.replay(self.root)

    def test_deposit_disagreement_and_initial_source_check_cannot_be_fabricated(self):
        mutations = [lambda d: d["message"].update(DOI="10.1234/another"),
                     lambda d: d["message"].update(type="book"),
                     lambda d: d["message"].update(**{"published-print": {"date-parts": [[2021]]}}),
                     lambda d: d.update(status="error")]
        for mutate in mutations:
            registry = copy.deepcopy(self.registry)
            mutate(registry)
            with self.assertRaises(ValueError):
                module.amend_year(self.baseline["references"], self.amendment, self.evidence, registry, self.inputs, self.initial)
        initial = copy.deepcopy(self.initial)
        initial["verification"].update(mode="pinned_metadata_extraction", raw_source_revalidated=False)
        with self.assertRaisesRegex(ValueError, "actual source"):
            module.amend_year(self.baseline["references"], self.amendment, self.evidence, self.registry, self.inputs, initial)

    def test_passage_substitution_and_human_or_scientific_promotion_fail_even_rebound(self):
        for mutation in ({"whole_work_reviewed": True}, {"human_approved": True},
                         {"review_method": "human_source_review"}, {"excerpt": "Replaced anchor"}):
            value = copy.deepcopy(self.passages)
            value["reviews"][0].update(mutation)
            self.bind("passages", value)
            self.save()
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                module.replay(self.root)

    @unittest.skipUnless(shutil.which("pdftotext") and shutil.which("pdfinfo"), "Poppler required")
    def test_real_pdf_metadata_initial_check_replays_without_rereading_pages(self):
        evidence = copy.deepcopy(self.evidence)
        raw = minimal_pdf([self.original["title"], self.original["doi"] + " Published print: 2021"])
        (self.root / "raw.pdf").write_bytes(raw)
        evidence.update(source_representation="raw_pdf", raw_source_path="raw.pdf", raw_source_sha256=sha(raw))
        evidence["identity_locators"] = [{"type": "pdf_text", "page": page, "exact_text": self.original[field],
            "identity_field": field, "identity_value": self.original[field]} for field, page in (("title", 1), ("doi", 2))]
        evidence["assertions"][0]["locator"] = {"type": "pdf_text", "page": 2, "exact_text": "Published print: 2021"}
        evidence["extraction_sha256"] = digest(reviewed_extraction(evidence))
        self.bind("evidence", evidence)
        initial = {"schema": "keum.metadata-initial-check.v1", "evidence_sha256": self.inputs["evidence"]["sha256"],
                   "verification": verify_review_evidence(evidence, self.root)}
        amendment = {**self.amendment, "evidence_sha256": self.inputs["evidence"]["sha256"]}
        with patch("subprocess.run", side_effect=AssertionError("offline replay must not reread PDF")):
            refs, proof = module.amend_year(self.baseline["references"], amendment, evidence,
                                           self.registry, self.inputs, initial)
        self.assertEqual(refs["records"][-1]["year"], "2021")
        self.assertFalse(proof["raw_source_revalidated"])
        initial["verification"]["pdf_pages_checked"] = [1]
        with self.assertRaisesRegex(ValueError, "PDF metadata pages"):
            module.amend_year(self.baseline["references"], amendment, evidence, self.registry, self.inputs, initial)


if __name__ == "__main__":
    unittest.main()
