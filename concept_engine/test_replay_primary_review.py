import copy
import gzip
import hashlib
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from concept_engine import replay_primary_review as module
from concept_engine import test_replay_phyllotaxis_followup as previous_tests
from concept_engine.import_reviewed_bibliography import stage
from concept_engine.metadata_conflicts import digest, reviewed_extraction
from concept_engine.primary_author_evidence import canonical_digest
from concept_engine.replay_phyllotaxis_followup import EXISTING_DOI, EXISTING_ID, canonical_bytes
from concept_engine.verify_bibliography_batch import message_digest


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def passage(identifier, concept=1, reference="OLD", index=0, doi=None):
    row = {"id": identifier, "status": "verified", "reference_id": reference, "concept_id": concept,
           "edition": "Synthetic test edition", "statement": "A bounded synthetic passage", "excerpt": "synthetic anchor",
           "reviewer": "Synthetic fixture", "reviewed_at": "2026-12-04T10:00:00Z",
           "scope_note": "Synthetic located passage only", "source_identity_note": "Synthetic identity",
           "source_url": "https://author.example/book.pdf", "source_sha256": "c" * 64,
           "relation": "mathematical_definition", "review_method": "ai_assisted_source_review",
           "evidence_scope": "located_passage_only", "scientific_support_for_concept": False,
           "whole_work_reviewed": False, "visual_locator_checked": True,
           "locator": {"kind": "pdf_page", "pdf_page_index": index, "pdf_page_count": 4,
                       "printed_page": str(index + 1), "section": "Synthetic section"}}
    if doi:
        row["doi"] = doi
    return row


def source_check(rows):
    results = []
    for row in rows:
        results.append({"review_id": row["id"], "reference_id": row["reference_id"], "concept_id": row["concept_id"],
            "locator_kind": "pdf_page", "source_url": row["source_url"], "source_version_pinned": True,
            "passage_anchor_representation": "short_excerpt", "scientific_support_established": False,
            "whole_work_reviewed": False, "ledger_modified": False, "observed_sha256": row["source_sha256"],
            "source_origin": "local_cache", "source_bytes": 1024, "digest_match": True,
            "status": "matched_page_excerpt", "actual_pdf_page_count": row["locator"]["pdf_page_count"],
            "pdf_page_index": row["locator"]["pdf_page_index"], "excerpt_match": "exact_normalized_text_on_declared_page",
            "printed_page_label_verified": False, "section_locator_verified": False, "paragraph_locator_verified": False})
    return {"schema": "keum.page-attribution-initial-check.v1",
            "review_sha256": {row["id"]: sha(canonical_bytes(row)) for row in rows},
            "source_check": {"schema": "keum.page-source-checks.v1", "mode": "offline",
                "checked_reviews": len(rows), "results": results, "status_counts": {"matched_page_excerpt": len(rows)},
                "matched_count": len(rows), "blocked_count": 0, "unique_source_representations": 1,
                "failed_source_representations": 0, "ledger_modified": False,
                "scientific_claims_approved": 0, "new_passage_reviews": 0}}


class PrimaryReviewReplayTests(unittest.TestCase):
    def setUp(self):
        # Reuse the preceding package's synthetic fixture, not repository data.
        prior = previous_tests.PhyllotaxisReplayTests()
        prior.setUp()
        self.addCleanup(prior.doCleanups)
        self.root, self.prior = prior.root, prior
        self.directory = Path(module.DEFAULT_BUNDLE).parent
        self.inputs = {}
        ledger = {"schema": "keum.page-attributions.v1", "policy": "Preserve historical provenance",
                  "reviews": [passage("HISTORICAL")]}
        prior.write("data/page_attributions.json", canonical_bytes(ledger))
        prior.bundle["expected"]["page_attributions_sha256"] = sha(canonical_bytes(ledger))
        prior.write_bundle()
        self.baseline = {name: json.loads((self.root / ("data/" + name + ".json")).read_bytes())
                         for name in module.previous.CHECKPOINT_NAMES}
        self.put("baseline", self.baseline, compressed=True)
        row = {"id": "primary-new", "title": "Synthetic primary publication", "author": "Ada Primary", "year": 2020,
               "doi": "10.1234/primary", "url": "https://doi.org/10.1234/primary", "publication_type": "journal-article"}
        held = {"id": "still-held", "title": "Separate unresolved source", "author": "A. Writer", "year": 1987,
                "doi": "10.1234/held", "url": "https://doi.org/10.1234/held", "status": "blocked_identity_conflict",
                "identity_conflicts": [{"field": "author", "values": ["A. Writer", "Another Writer"]}]}
        self.put("discovery", {"candidate_count": 2, "candidates": [row, held]}, compressed=True)
        message = {"DOI": row["doi"], "title": [row["title"]], "author": [],
                   "issued": {"date-parts": [[2020]]}, "type": "journal-article"}
        snapshot = {"doi": row["doi"], "metadata_source": "https://api.crossref.org/works/" + row["doi"],
                    "message": message, "message_sha256": message_digest(message), "response_sha256": "a" * 64,
                    "retrieved_at": "2026-12-04T10:00:00Z"}
        self.put("metadata", {row["doi"]: snapshot})
        html = ('<html><meta name="citation_doi" content="10.1234/primary">'
                '<meta name="citation_title" content="Synthetic primary publication">'
                '<meta name="citation_author" content="Ada Primary"></html>').encode()
        source = {"evidence_id": "fixture-html", "doi": row["doi"], "title": row["title"],
                  "source_url": "https://publisher.example/primary", "source_representation": "raw_html",
                  "raw_source_sha256": sha(html), "reviewer": "Synthetic fixture", "reviewed_at": "2026-12-04T10:00:00Z",
                  "identity_locators": [{"type": "html_meta", "name": "citation_" + key,
                      "expected": [row[key]], "identity_field": key, "identity_value": row[key]} for key in ("doi", "title")],
                  "assertions": [{"field": "author", "qualifier": "author", "value": ["Ada Primary"],
                      "locator": {"type": "html_meta", "name": "citation_author", "expected": ["Ada Primary"]}}]}
        source["extraction_sha256"] = digest(reviewed_extraction(source))
        document = {"schema": "keum.bibliography.primary-metadata-review.v1", "candidate_id": row["id"],
                    "candidate_sha256": canonical_digest(row), "discovery_sha256": self.inputs["discovery"]["sha256"],
                    "reason": "Supply the absent deposited authors from a typed source", "reviewer": "Synthetic fixture",
                    "reviewed_at": "2026-12-04", "concept_ids": [2], "full_text_reviewed": False,
                    "scientific_evidence_for_claim": False, "independent_work_verified": False,
                    "crossref": {key: snapshot[key] for key in ("doi", "metadata_source", "response_sha256", "message_sha256", "retrieved_at")},
                    "decisions": {"author": {"kind": "supply_missing_crossref_authors", "selected_authors": ["Ada Primary"],
                                             "evidence_ids": ["fixture-html"]}}, "sources": [source]}
        evidence_raw = canonical_bytes(document)
        self.evidence = self.bind("evidence", evidence_raw)
        review = {"status": "approved", "candidate_id": row["id"],
                  **{"expected_" + key: row[key] for key in ("doi", "title", "author", "year")},
                  "concept_ids": [2], "source_type": "scientific-article", "domain": "phyllotaxis",
                  "reviewer": "Synthetic fixture", "reviewed_at": "2026-12-04", "relevance_note": "Bounded thematic comparison",
                  "metadata_sources": [snapshot["metadata_source"], source["source_url"]],
                  "metadata_response_sha256": snapshot["response_sha256"], "metadata_message_sha256": snapshot["message_sha256"],
                  "metadata_retrieved_at": snapshot["retrieved_at"], "full_text_reviewed": False, "scientific_evidence_for_claim": False,
                  "primary_metadata_review": {"snapshot_path": self.evidence["path"], "snapshot_sha256": self.evidence["sha256"],
                                              "reason": document["reason"]}}
        manifest = {"schema": "keum.bibliography.review-manifest.v2",
                    "snapshot": {"path": self.inputs["discovery"]["path"], "discovery_sha256": self.inputs["discovery"]["sha256"]},
                    "metadata_snapshot": self.inputs["metadata"], "reviews": [review], "excluded": [{
                        "candidate_id": held["id"], "expected_doi": held["doi"], "original_candidate_sha256": canonical_digest(held),
                        "status": "held_identity_review", "reason": "Person identity remains unresolved",
                        "unverified_name_variant": "Another Writer", "original_identity_conflicts": held["identity_conflicts"]}]}
        self.put("review_manifest", manifest)
        catalog, references, initial = stage(self.baseline["catalog"], self.baseline["references"], self.read("discovery"), manifest,
            metadata_bytes=self.read("metadata"), primary_evidence_bytes={sha(evidence_raw): evidence_raw},
            primary_source_bytes={sha(html): html})
        self.put("initial_import_report", initial)
        additions = [passage("NEW-" + str(i), 576 if i < 2 else 577, EXISTING_ID, i, EXISTING_DOI) for i in range(3)]
        self.put("passages", {"schema": "keum.page-attribution-additions.v1", "reviews": additions})
        self.put("page_source_check", source_check(additions))
        new_ledger = copy.deepcopy(ledger)
        new_ledger["reviews"].extend(additions)
        outputs = {"catalog": catalog, "references": references, "page_attributions": new_ledger}
        for name, value in outputs.items():
            prior.write("data/" + name + ".json", canonical_bytes(value))
        self.bundle = {"schema": module.SCHEMA, "previous_bundle": {"path": module.previous.DEFAULT_BUNDLE,
                       "sha256": sha((self.root / module.previous.DEFAULT_BUNDLE).read_bytes())},
                       "inputs": self.inputs, "metadata_evidence": [self.evidence], "expected": {
                           **{name + "_sha256": sha(canonical_bytes(value)) for name, value in outputs.items()},
                           "accepted_count": 1, "added_link_count": 1, "added_passage_count": 3}}
        self.save_bundle()

    def bind(self, name, raw, compressed=False):
        path = str(self.directory / (name + (".json.gz" if compressed else ".json")))
        stored = gzip.compress(raw, mtime=0) if compressed else raw
        self.prior.write(path, stored)
        binding = {"path": path, "sha256": sha(raw)}
        if compressed:
            binding.update(compression="gzip", stored_sha256=sha(stored))
        return binding

    def put(self, name, value, compressed=False):
        self.inputs[name] = self.bind(name, canonical_bytes(value), compressed)

    def read(self, name):
        binding = self.inputs[name]
        raw = (self.root / binding["path"]).read_bytes()
        return gzip.decompress(raw) if binding.get("compression") == "gzip" else raw

    def save_bundle(self):
        self.prior.write(module.DEFAULT_BUNDLE, canonical_bytes(self.bundle))

    def rebind(self, name, value):
        compressed = self.inputs[name].get("compression") == "gzip"
        self.put(name, value, compressed)
        self.save_bundle()

    def files(self):
        return {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def checkpoint(self):
        return {name: (self.root / ("data/" + name + ".json")).read_bytes() for name in module.previous.CHECKPOINT_NAMES}

    def test_exact_chain_preserves_history_and_never_rereads_sources_or_writes(self):
        before = self.files()
        with patch("urllib.request.urlopen", side_effect=AssertionError("network read")), \
             patch("subprocess.run", side_effect=AssertionError("PDF extraction")):
            catalog, refs, ledger, report = module.replay(self.root)
        self.assertEqual(self.files(), before)
        self.assertEqual(refs["count"], 5)
        self.assertEqual(ledger["reviews"][:1], self.baseline["page_attributions"]["reviews"])
        self.assertEqual((report["accepted_count"], report["added_link_count"], report["added_passage_count"]), (1, 1, 3))
        self.assertEqual((report["added_concept_reference_pairs"], report["added_referenced_records"]), (2, 1))
        self.assertEqual(report["added_source_locations"]["unique_pdf_pages"], 3)
        self.assertEqual(report["excluded_candidate_ids"], ["still-held"])
        self.assertEqual((report["excluded_count"], report["approved_import_held_count"]), (1, 0))
        self.assertTrue(report["current_canonical_checked"])
        self.assertEqual(report["comparison_scope"], "current_canonical")
        self.assertFalse(report["previous_replay"]["current_canonical_checked"])
        self.assertEqual(report["previous_replay"]["comparison_scope"], "supplied_checkpoint")
        self.assertFalse(report["source_bytes_revalidated"])
        self.assertFalse(report["historical_page_source_check"]["source_bytes_revalidated"])
        self.assertEqual(report["scientific_claims_verified"], 0)
        self.assertEqual(report["canonical_files_written"], 0)

    def test_every_input_previous_bundle_and_evidence_rejects_changed_bytes(self):
        for binding in [*self.inputs.values(), self.evidence, self.bundle["previous_bundle"]]:
            with self.subTest(path=binding["path"]):
                path = self.root / binding["path"]
                original = path.read_bytes()
                path.write_bytes(original + b"\n")
                with self.assertRaises((ValueError, OSError)):
                    module.replay(self.root)
                path.write_bytes(original)

    def test_current_three_files_and_every_expected_result_are_strict(self):
        for name, raw in self.checkpoint().items():
            with self.subTest(name=name):
                path = self.root / ("data/" + name + ".json")
                path.write_bytes(raw + b"\n")
                with self.assertRaisesRegex(ValueError, "current canonical bytes differ"):
                    module.replay(self.root)
                path.write_bytes(raw)
        expected = copy.deepcopy(self.bundle["expected"])
        for key in expected:
            with self.subTest(expected=key):
                self.bundle["expected"] = {**expected, key: "0" * 64 if key.endswith("sha256") else expected[key] + 1}
                self.save_bundle()
                with self.assertRaisesRegex(ValueError, "SHA-256 mismatch|differs from bundle"):
                    module.replay(self.root)

    def test_rebound_historical_rows_cannot_replace_the_previous_checkpoint(self):
        original = json.loads(self.read("baseline"))
        mutations = [lambda b: b["references"]["records"][0].update(title="Substituted old title"),
                     lambda b: b["catalog"][0].update(name="Substituted old concept"),
                     lambda b: b["page_attributions"]["reviews"][0].update(excerpt="Substituted old passage")]
        for mutate in mutations:
            baseline = copy.deepcopy(original)
            mutate(baseline)
            self.rebind("baseline", baseline)
            with self.assertRaisesRegex(ValueError, "supplied checkpoint"):
                module.replay(self.root)

    def test_unknown_bindings_duplicate_evidence_and_path_escapes_fail_closed(self):
        original = copy.deepcopy(self.bundle)
        mutations = [lambda b: b.update(unbound={}), lambda b: b["inputs"].update(extra=b["inputs"]["metadata"]),
                     lambda b: b["inputs"]["baseline"].update(skip_hash=True),
                     lambda b: b["metadata_evidence"].append(copy.deepcopy(b["metadata_evidence"][0])),
                     lambda b: b["previous_bundle"].update(compression=None)]
        mutations += [lambda b, path=path: b["inputs"]["baseline"].update(path=path)
                      for path in ("../outside.json", "/absolute.json", "data\\baseline.json")]
        for mutate in mutations:
            self.bundle = copy.deepcopy(original)
            mutate(self.bundle)
            self.save_bundle()
            with self.assertRaises(ValueError):
                module.replay(self.root)

    def test_rebound_manifest_cannot_substitute_paths_proofs_or_approvals(self):
        original = json.loads(self.read("review_manifest"))
        mutations = [lambda m: m["snapshot"].update(path="data/substituted.json"),
                     lambda m: m["metadata_snapshot"].update(path="data/substituted.json"),
                     lambda m: m["reviews"][0].update(status="pending"),
                     lambda m: m["reviews"][0].update(scientific_evidence_for_claim=True),
                     lambda m: m["reviews"][0].update(primary_author_evidence={}),
                     lambda m: m["reviews"][0]["primary_metadata_review"].update(snapshot_path="../another.json"),
                     lambda m: m["reviews"][0]["primary_metadata_review"].update(unbound_proof=True),
                     lambda m: m["reviews"][0].pop("primary_metadata_review")]
        for mutate in mutations:
            manifest = copy.deepcopy(original)
            mutate(manifest)
            self.rebind("review_manifest", manifest)
            with self.assertRaises(ValueError):
                module.replay(self.root)

    def test_excluded_identity_cannot_be_approved_or_rewritten(self):
        original = json.loads(self.read("review_manifest"))
        mutations = [lambda r: r.update(status="approved"), lambda r: r.update(expected_doi="10.1234/another"),
                     lambda r: r.update(original_candidate_sha256="0" * 64), lambda r: r.update(candidate_id="primary-new"),
                     lambda r: r.update(original_identity_conflicts=[]), lambda r: r.update(unverified_name_variant="Unknown"),
                     lambda r: r.update(primary_metadata_review={})]
        for mutate in mutations:
            manifest = copy.deepcopy(original)
            mutate(manifest["excluded"][0])
            self.rebind("review_manifest", manifest)
            with self.assertRaisesRegex(ValueError, "excluded"):
                module.replay(self.root)

    def test_append_only_guard_rejects_stage_changes_to_existing_content(self):
        real_stage = module.stage
        mutations = [lambda c, r: r["records"][0].update(title="Changed old title"),
                     lambda c, r: r["records"].reverse(), lambda c, r: r.update(policy="Changed root metadata"),
                     lambda c, r: c[0].update(name="Changed old name"), lambda c, r: c.pop(),
                     lambda c, r: c[1]["bibliography"]["reference_ids"].reverse()]
        for mutate in mutations:
            def faulty(*args, **kwargs):
                catalog, refs, report = real_stage(*args, **kwargs)
                mutate(catalog, refs)
                return catalog, refs, report
            with patch.object(module, "stage", side_effect=faulty), self.assertRaisesRegex(
                    ValueError, "existing|registry metadata|catalog|thematic"):
                module.replay(self.root)

    def test_page_additions_need_exact_row_bindings_and_cannot_promote_evidence(self):
        original = json.loads(self.read("passages"))
        mutations = [lambda r: r.update(excerpt="A substituted passage"), lambda r: r.update(source_sha256="d" * 64),
                     lambda r: r["locator"].update(pdf_page_index=3), lambda r: r.update(whole_work_reviewed=True),
                     lambda r: r.update(scientific_support_for_concept=True), lambda r: r.update(human_approved=True),
                     lambda r: r.update(review_method="human_source_review"), lambda r: r.update(id="HISTORICAL")]
        for mutate in mutations:
            passages = copy.deepcopy(original)
            mutate(passages["reviews"][0])
            self.rebind("passages", passages)
            with self.assertRaises(ValueError):
                module.replay(self.root)

    def test_page_source_results_bind_hash_page_count_identity_and_status(self):
        original = json.loads(self.read("page_source_check"))
        changes = {"status": "blocked", "digest_match": False, "observed_sha256": "e" * 64,
                   "pdf_page_index": 3, "actual_pdf_page_count": 5, "reference_id": "OLD", "concept_id": 2,
                   "source_url": "https://other.example/book.pdf", "scientific_support_established": True}
        for key, value in changes.items():
            report = copy.deepcopy(original)
            report["source_check"]["results"][0][key] = value
            self.rebind("page_source_check", report)
            with self.assertRaisesRegex(ValueError, "page-check result mismatch"):
                module.replay(self.root)

    def test_page_check_summary_cannot_hide_missing_duplicate_or_blocked_rows(self):
        original = json.loads(self.read("page_source_check"))
        mutations = [lambda r: r["source_check"].update(blocked_count=1),
                     lambda r: r["source_check"].update(checked_reviews=2),
                     lambda r: r["source_check"]["results"].pop(),
                     lambda r: r["source_check"]["results"][1].update(review_id="NEW-0"),
                     lambda r: r["review_sha256"].update(unbound="0" * 64),
                     lambda r: r["source_check"].update(scientific_claims_approved=1)]
        for mutate in mutations:
            report = copy.deepcopy(original)
            mutate(report)
            self.rebind("page_source_check", report)
            with self.assertRaises(ValueError):
                module.replay(self.root)

    def test_initial_import_report_cannot_swap_accepted_proofs_or_claim_a_raw_replay(self):
        original = json.loads(self.read("initial_import_report"))
        mutations = [lambda r: r.update(accepted=["SUBSTITUTED"]), lambda r: r.update(source_artifact_sha256="0" * 64),
                     lambda r: r.update(scientific_claims_verified=1),
                     lambda r: r["primary_metadata_review_verification"][0].update(mode="pinned_metadata_extraction"),
                     lambda r: r["primary_metadata_review_verification"][0].update(raw_source_revalidated=False),
                     lambda r: r["primary_metadata_review_verification"][0].update(candidate_sha256="0" * 64)]
        for mutate in mutations:
            report = copy.deepcopy(original)
            mutate(report)
            self.rebind("initial_import_report", report)
            with self.assertRaisesRegex(ValueError, "initial"):
                module.replay(self.root)

    def test_initial_and_replay_pubmed_reports_cannot_claim_publisher_revalidation(self):
        initial = json.loads(self.read("initial_import_report"))
        replayed = copy.deepcopy(initial)
        # At this comparison boundary, the two typed NLM results are identical
        # except for runtime mode flags. Publisher access must be checked before
        # canonical_primary_review removes that runtime field from both proofs.
        for report, mode, raw_checked in ((initial, "raw_source", True),
                                          (replayed, "pinned_metadata_extraction", False)):
            proof = report["primary_metadata_review_verification"][0]
            proof.update(mode=mode, raw_source_revalidated=raw_checked)
            for source in proof["source_validations"]:
                source.update(source_representation="raw_pubmed_xml", source_authority="bibliographic_index",
                              pubmed_id="12345678", publisher_source_revalidated=False,
                              mode=mode, raw_source_revalidated=raw_checked)
        module._initial_import(initial, replayed)
        for index in (0, 1):
            with self.subTest(report="initial" if index == 0 else "replay"):
                reports = copy.deepcopy([initial, replayed])
                reports[index]["primary_metadata_review_verification"][0]["source_validations"][0][
                    "publisher_source_revalidated"] = True
                with self.assertRaisesRegex(ValueError, "PubMed XML cannot imply publisher"):
                    module._initial_import(*reports)

    def test_explicit_checkpoint_preserves_history_when_current_files_advance(self):
        checkpoint = self.checkpoint()
        for name, raw in checkpoint.items():
            (self.root / ("data/" + name + ".json")).write_bytes(raw + b"\n")
        before = self.files()
        with self.assertRaisesRegex(ValueError, "current canonical"):
            module.replay(self.root)
        _, _, _, report = module.replay(self.root, checkpoint_bytes=checkpoint)
        self.assertEqual(self.files(), before)
        self.assertFalse(report["current_canonical_checked"])
        self.assertEqual(report["comparison_scope"], "supplied_checkpoint")
        self.assertIn("current canonical files were not checked", report["scope"])
        for name, raw in checkpoint.items():
            with self.assertRaisesRegex(ValueError, "supplied checkpoint"):
                module.replay(self.root, checkpoint_bytes={**checkpoint, name: raw + b"\n"})
        for invalid in ({**checkpoint, "extra": b"{}"}, {"catalog": checkpoint["catalog"]},
                        {**checkpoint, "catalog": "not bytes"}):
            with self.assertRaisesRegex(ValueError, "checkpoint"):
                module.replay(self.root, checkpoint_bytes=invalid)

    def test_cli_explicit_json_and_gzip_checkpoint_remain_readonly_and_paths_are_strict(self):
        values = {name: json.loads(raw) for name, raw in self.checkpoint().items()}
        (self.root / "data/references.json").write_bytes(b'{"later":true}\n')
        for suffix, raw in ((".json", json.dumps(values).encode()),
                            (".json.gz", gzip.compress(json.dumps(values).encode(), mtime=0))):
            name = "data/checkpoint" + suffix
            self.prior.write(name, raw)
            before, output = self.files(), StringIO()
            with patch.object(module, "ROOT", self.root), redirect_stdout(output):
                status = module.main(["--checkpoint", name])
            self.assertEqual(status, 0, output.getvalue())
            self.assertEqual(self.files(), before)
            self.assertFalse(json.loads(output.getvalue())["current_canonical_checked"])
        for name in ("", "../outside.json"):
            output = StringIO()
            with patch.object(module, "ROOT", self.root), redirect_stdout(output):
                self.assertEqual(module.main(["--checkpoint", name]), 2)
            self.assertEqual(json.loads(output.getvalue())["status"], "replay_failed")


if __name__ == "__main__":
    unittest.main()
