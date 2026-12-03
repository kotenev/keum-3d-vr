import copy
import hashlib
import json
from pathlib import Path
import tempfile
import subprocess
import sys
import unittest

from concept_engine.metadata_conflicts import (
    RESOLUTION_SCHEMA, ROOT, apply_resolutions, audit_observations, build_audit,
    collect_observations, default_sources, digest, field_assertions, load_source,
    source, verify_resolution,
)
from concept_engine.verify_bibliography_batch import message_digest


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


class MetadataConflictTest(unittest.TestCase):
    def field(self, report, name):
        return next(f for f in report["findings"] if f["field"] == name)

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
        self.assertEqual(self.field(broad, "type")["classification"], "possible_variant")
        alias = build_audit(discovery([row(type="journal-article"), row(type="article")]))
        self.assertEqual(self.field(alias, "type")["classification"], "documented_variant")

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
