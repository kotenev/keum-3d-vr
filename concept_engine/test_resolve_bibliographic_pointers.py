import copy
import json
from pathlib import Path
import tempfile
import unittest

from resolve_bibliographic_pointers import canonical_bytes, load_json_bytes, main, sha256, stage, verify_applied


ROOT = Path(__file__).resolve().parents[1]
PLAN_PATH = ROOT / "data/bibliography_pointer_canonical_updates_2026-12-03.json"
EVIDENCE_PATH = ROOT / "data/bibliography_pointer_evidence_2026-12-03.json"


class PointerResolutionTests(unittest.TestCase):
    def setUp(self):
        self.plan = load_json_bytes(PLAN_PATH.read_bytes())
        self.evidence_bytes = EVIDENCE_PATH.read_bytes()
        self.current = load_json_bytes((ROOT / "data/references.json").read_bytes())
        # Replay against the recorded old rows, preserving all unrelated live
        # rows (for example the independent Babbitt page review).
        self.baseline = copy.deepcopy(self.current)
        originals = {r["reference_id"]: r["original_record"]
                     for r in load_json_bytes(self.evidence_bytes)["resolutions"]}
        self.baseline["records"] = [copy.deepcopy(originals.get(row["id"], row))
                                    for row in self.baseline["records"]]

    def run_stage(self, plan=None, evidence_bytes=None, references=None):
        return stage(references if references is not None else self.baseline,
                     plan if plan is not None else self.plan,
                     evidence_bytes=evidence_bytes if evidence_bytes is not None else self.evidence_bytes)

    def test_real_review_replays_36_existing_ids_and_preserves_unrelated_rows(self):
        before = copy.deepcopy(self.baseline)
        result, report = self.run_stage()
        self.assertEqual(self.baseline, before)
        self.assertEqual(report["updated_count"], 36)
        self.assertEqual(report["blocked_ids"], ["ESOT-KATHARA"])
        self.assertEqual(len(result["records"]), len(before["records"]))
        old = {r["id"]: r for r in before["records"]}
        current = {r["id"]: r for r in self.current["records"]}
        ids = set(report["updated_ids"])
        for row in result["records"]:
            rid = row["id"]
            if rid not in ids:
                self.assertEqual(row, old[rid])
            else:
                self.assertEqual(row["scope"], old[rid]["scope"])
                self.assertEqual(row["source_type"], old[rid]["source_type"])
                self.assertEqual(row["domain"], old[rid]["domain"])
                self.assertFalse(row["review"]["full_text_reviewed"])
                self.assertFalse(row["review"]["scientific_evidence_for_claim"])
                # Once the approved plan is integrated, CI also detects any
                # canonical row drifting away from that exact recorded replay.
                if current[rid].get("review", {}).get("metadata_snapshot") == self.plan["evidence_path"]:
                    self.assertEqual(row, current[rid])
        self.assertFalse(report["identity_decisions_applied"])
        self.assertFalse(report["source_bytes_revalidated"])

    def test_exact_snapshot_bytes_are_mandatory_even_for_programmatic_calls(self):
        with self.assertRaises(TypeError):
            stage(self.baseline, self.plan)
        for raw in (None, {}, self.evidence_bytes + b"\n"):
            with self.subTest(raw_type=type(raw).__name__), self.assertRaises(ValueError):
                stage(self.baseline, self.plan, evidence_bytes=raw)

    def test_stale_original_and_last_update_fail_before_mutation(self):
        for change in ("current", "last_expected"):
            with self.subTest(change=change):
                refs, plan = copy.deepcopy(self.baseline), copy.deepcopy(self.plan)
                if change == "current":
                    rid = plan["canonical_updates"][0]["reference_id"]
                    next(r for r in refs["records"] if r["id"] == rid)["title"] = "Different work"
                else:
                    plan["canonical_updates"][-1]["expected_original_record_sha256"] = "0" * 64
                unchanged = copy.deepcopy(refs)
                with self.assertRaises(ValueError):
                    self.run_stage(plan=plan, references=refs)
                self.assertEqual(refs, unchanged)

    def test_duplicate_ids_and_id_only_reviews_are_rejected(self):
        for kind in ("target", "canonical", "id_only"):
            with self.subTest(kind=kind):
                refs, plan = copy.deepcopy(self.baseline), copy.deepcopy(self.plan)
                if kind == "target":
                    plan["canonical_updates"].append(copy.deepcopy(plan["canonical_updates"][0]))
                elif kind == "canonical":
                    refs["records"].append(copy.deepcopy(refs["records"][0]))
                else:
                    plan["canonical_updates"][0].pop("expected_original_record")
                with self.assertRaises(ValueError):
                    self.run_stage(plan=plan, references=refs)

    def test_bound_metadata_cannot_be_substituted_after_review(self):
        for field, value in (("title", "An unrelated work"), ("year", "2099"),
                             ("author", "A different author"), ("url", "https://example.invalid/")):
            with self.subTest(field=field):
                plan = copy.deepcopy(self.plan)
                plan["canonical_updates"][0]["canonical_updates"][field] = value
                with self.assertRaisesRegex(ValueError, "differs from the bound review"):
                    self.run_stage(plan=plan)

    def test_flags_scope_and_new_ids_cannot_be_promoted_or_added(self):
        for field, value in (("scientific_verified", True), ("primary_verified", True),
                             ("id", "NEW-ID"), ("scope", "Scientific proof"),
                             ("concept_ids", [570])):
            with self.subTest(field=field):
                plan = copy.deepcopy(self.plan)
                plan["canonical_updates"][0]["canonical_updates"][field] = value
                with self.assertRaises(ValueError):
                    self.run_stage(plan=plan)
        for field in ("scientific_evidence_for_claim", "full_text_reviewed"):
            plan = copy.deepcopy(self.plan)
            plan["canonical_updates"][0]["canonical_updates"]["review"][field] = True
            with self.assertRaises(ValueError):
                self.run_stage(plan=plan)

    def test_blocked_resolution_and_unknown_source_fail_closed(self):
        evidence = load_json_bytes(self.evidence_bytes)
        for mutate in (lambda d: d["resolutions"][0].update(source_ids=["unknown"]),
                       lambda d: d["resolutions"][0].update(status="blocked_unidentified_materials"),
                       lambda d: d["resolutions"][0].update(page_claim_supported=True)):
            data, plan = copy.deepcopy(evidence), copy.deepcopy(self.plan)
            mutate(data)
            raw = canonical_bytes(data)
            plan["evidence_sha256"] = sha256(raw)
            with self.assertRaises(ValueError):
                self.run_stage(plan=plan, evidence_bytes=raw)

    def test_json_duplicate_keys_and_overflow_are_not_silently_normalized(self):
        for raw in (b'{"a":1,"a":2}', b'{"threshold":1e309}', b'{"x":NaN}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                load_json_bytes(raw)

    def test_verify_applied_is_explicit_and_detects_canonical_drift(self):
        applied, _ = self.run_stage()
        before = copy.deepcopy(applied)
        report = verify_applied(applied, self.plan, evidence_bytes=self.evidence_bytes)
        self.assertEqual(report["status"], "verified_applied")
        self.assertEqual(report["verified_count"], 36)
        self.assertEqual(report["updated_count"], 0)
        self.assertEqual(applied, before)
        # Stage must still reject an attempted second application.
        with self.assertRaises(ValueError):
            self.run_stage(references=applied)
        for field in ("author", "title", "year", "scope"):
            changed = copy.deepcopy(applied)
            target = next(r for r in changed["records"] if r["id"] == "ESOT-BAHIR")
            target[field] = "Tampered after publication"
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "differs from recorded replay"):
                verify_applied(changed, self.plan, evidence_bytes=self.evidence_bytes)
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            verify_applied(applied, self.plan, evidence_bytes=self.evidence_bytes + b"\n")

    def test_cli_separate_output_and_explicit_apply_after_validation(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            refs, plan, evidence, staged = [root / n for n in ("refs.json", "plan.json", "evidence.json", "staged.json")]
            refs.write_bytes(canonical_bytes(self.baseline))
            plan.write_bytes(canonical_bytes(self.plan))
            evidence.write_bytes(self.evidence_bytes)
            old = refs.read_bytes()
            args = ["--references", str(refs), "--plan", str(plan), "--evidence", str(evidence)]
            import contextlib
            import io
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(args), 0)
                self.assertEqual(refs.read_bytes(), old)
                self.assertEqual(main(args + ["--output", str(staged)]), 0)
                self.assertEqual(refs.read_bytes(), old)
                self.assertEqual(main(args + ["--apply"]), 0)
                applied_bytes = refs.read_bytes()
                self.assertEqual(main(args + ["--verify-applied"]), 0)
                self.assertEqual(refs.read_bytes(), applied_bytes)
            self.assertEqual(load_json_bytes(refs.read_bytes()), load_json_bytes(staged.read_bytes()))
            self.assertNotEqual(refs.read_bytes(), old)


if __name__ == "__main__":
    unittest.main()
