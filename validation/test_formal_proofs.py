"""Reject coverage drift and fake proof evidence without needing Lean installed."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from validation import formal_proofs as proof


class FormalProofGateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manifest = proof.read_json(proof.ROOT / proof.MANIFEST)
        index_path = "data/research_registry_2026-12-03.json"
        index = proof.read_json(proof.ROOT / index_path)
        paths = set(self.manifest["files_sha256"]) | {proof.MANIFEST, index_path}
        paths.update(row["path"] for row in index["evidence_files"])
        for path in paths:
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(proof.ROOT / path, target)

    def test_source_only_is_not_a_kernel_claim(self):
        report = proof.validate_manifest(self.root, self.manifest)
        self.assertEqual(report["registered_claim_count"], 14)
        self.assertEqual(report["coverage_counts"]["complete_registered_statement"], 10)
        self.assertEqual(report["coverage_counts"]["partial_registered_statement"], 4)
        self.assertFalse(report["kernel_checked"])
        self.assertFalse(report["empirical_validation"])
        self.assertFalse(report["canonical_records_changed"])

    def test_changed_lean_bytes_are_rejected(self):
        path = self.root / "formalization/KEUM/Algebra.lean"
        path.write_text(path.read_text() + "\n")
        with self.assertRaisesRegex(ValueError, "Exact-byte mismatch"):
            proof.validate_manifest(self.root, self.manifest)

    def test_partial_claim_cannot_be_promoted_with_unmet_obligations(self):
        m = deepcopy(self.manifest)
        row = next(c for c in m["claims"] if c["remaining_obligations"])
        row["coverage"] = "complete_registered_statement"
        with self.assertRaisesRegex(ValueError, "contradicts"):
            proof.validate_manifest(self.root, m)

    def test_unknown_or_missing_theorem_rejected(self):
        m = deepcopy(self.manifest)
        m["claims"][0]["theorems"] = ["KEUM.invented"]
        with self.assertRaisesRegex(ValueError, "undeclared theorem"):
            proof.validate_manifest(self.root, m)

    def test_changed_registered_statement_rejected(self):
        m = deepcopy(self.manifest)
        m["claims"][0]["registered_statement_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "statement drift"):
            proof.validate_manifest(self.root, m)

    def test_even_rehashed_source_cannot_add_proof_escape(self):
        path = "formalization/KEUM/Algebra.lean"
        for escape in ("axiom unsafe_assumption : False", "theorem unsafe_goal : False := by sorry",
                       "theorem fast_assertion : True := by native_decide"):
            with self.subTest(escape=escape):
                original = (proof.ROOT / path).read_text()
                altered = original + "\n" + escape + "\n"
                (self.root / path).write_text(altered)
                m = deepcopy(self.manifest)
                m["files_sha256"][path] = proof.sha(altered.encode())
                with self.assertRaisesRegex(ValueError, "Forbidden proof escape"):
                    proof.validate_manifest(self.root, m)

    def test_codebook_source_cannot_be_replaced_by_another_counterexample(self):
        path = "formalization/KEUM/Algebra.lean"
        text = (self.root / path).read_text().replace('"FFLLSSSSYY**CC*W', '"LLLLSSSSYY**CC*W')
        (self.root / path).write_text(text)
        m = deepcopy(self.manifest)
        m["files_sha256"][path] = proof.sha(text.encode())
        with self.assertRaisesRegex(ValueError, "Codebook source mismatch"):
            proof.validate_manifest(self.root, m)

    def test_nested_comments_and_strings_do_not_hide_executable_escape(self):
        clean = proof.strip_lean_comments_and_strings('/- sorry /- axiom -/ -/\n"native_decide"\n-- unsafe\ntheorem x : False := by sorry')
        self.assertEqual(len(proof.FORBIDDEN.findall(clean)), 1)
        self.assertEqual(proof.DECLARATION.findall(clean), ["x"])
        with self.assertRaisesRegex(ValueError, "Unclosed"):
            proof.strip_lean_comments_and_strings('/- missing end')

    def test_no_undeclared_lean_file_is_accepted(self):
        (self.root / "formalization/KEUM/Extra.lean").write_text("theorem extra : True := by trivial\n")
        with self.assertRaisesRegex(ValueError, "Unbound Lean source"):
            proof.validate_manifest(self.root, self.manifest)

    def test_transitive_axiom_audit_rejects_escape_and_missing_output(self):
        def line(name, axioms, severity="information"):
            return json.dumps({"data": f"'{name}' depends on axioms: [{', '.join(axioms)}]", "severity": severity})
        good = line("KEUM.x", ["propext", "Classical.choice", "Quot.sound"])
        self.assertEqual(set(proof.parse_axioms(good, {"KEUM.x"})["KEUM.x"]), proof.ALLOWED_AXIOMS)
        for bad in (line("KEUM.x", ["sorryAx"]), line("KEUM.x", ["Lean.ofReduceBool"]),
                    line("KEUM.y", []), good + "\n" + good, "", line("KEUM.x", [], "warning")):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    proof.parse_axioms(bad, {"KEUM.x"})

    def test_missing_lake_is_blocked_not_successful(self):
        with self.assertRaisesRegex(ValueError, "not installed"):
            proof.run_kernel(self.root, lake="keum-intentionally-absent-lake-command")


if __name__ == "__main__":
    unittest.main()
