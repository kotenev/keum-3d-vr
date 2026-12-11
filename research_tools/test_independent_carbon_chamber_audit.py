"""Portability, archive mutations and threshold guards without physical solves."""
from __future__ import annotations

from fractions import Fraction
import gzip
import json
import math
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from . import independent_carbon_chamber_audit as audit

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = ROOT / "data/atmosphere_carbon_chamber_2026-12-11/campaign"


class IndependentCarbonAuditTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name) / "campaign"
        shutil.copytree(ORIGINAL, self.directory)

    def read(self, name):
        raw = (self.directory / name).read_bytes()
        return json.loads(gzip.decompress(raw) if name.endswith(".gz") else raw)

    def rewrite_and_rehash(self, name, value):
        """Keep cryptographic envelopes valid, so semantic checks must detect edits."""
        if name == "report.json":
            value["report_sha256"] = audit.sha(audit.encoded({k: v for k, v in value.items() if k != "report_sha256"}))
        raw = audit.encoded(value)
        if name.endswith(".gz"):
            raw = gzip.compress(raw, mtime=0)
        (self.directory / name).write_bytes(raw)
        manifest = self.read("manifest.json")
        manifest["files_sha256"][name] = audit.sha(raw)
        (self.directory / "manifest.json").write_bytes(audit.encoded(manifest))

    def test_real_archive_passes_all_295_arithmetic_fields_without_changes_or_solves(self):
        before = {p.name: audit.sha(p.read_bytes()) for p in self.directory.iterdir()}
        with patch.object(audit.archived, "run_chamber", side_effect=AssertionError("No chamber solve")), \
             patch.object(audit.archived.chemistry, "integrate_chemistry", side_effect=AssertionError("No chemistry solve")), \
             patch.object(audit.archived.radiation, "solve_column", side_effect=AssertionError("No radiation solve")):
            report = audit.verify(self.directory)
        self.assertTrue(report["verification_passed"])
        self.assertEqual(report["cases_verified"], 7)
        self.assertEqual(report["arithmetic_fields_verified"], 295)
        self.assertEqual(report["solver_calls"], 0)
        self.assertFalse(report["archived_evidence_modified"])
        self.assertTrue(all(report["coupling_checks"].values()))
        for flag in audit.NEGATIVE_FLAGS:
            self.assertIs(report[flag], False)
        for margins in report["strict_lower_bounds_on_acceptance_margins"].values():
            self.assertTrue(all(value > 0 for value in margins.values()))
        self.assertEqual(before, {p.name: audit.sha(p.read_bytes()) for p in self.directory.iterdir()})

    def test_default_and_haswell_replay_have_same_independent_decisions(self):
        if platform.machine().lower() not in ("x86_64", "amd64"):
            self.skipTest("Haswell dispatch is specific to x86_64")
        features = audit.archived.np._core._multiarray_umath.__cpu_features__
        if not (features.get("AVX2") and features.get("FMA3")):
            self.skipTest("This CPU cannot safely execute a Haswell kernel")
        program = """
import json,sys
from research_tools.independent_carbon_chamber_audit import verify
r=verify(sys.argv[1])
print(json.dumps({k:r[k] for k in ('verification_passed','coupling_checks','arithmetic_fields_verified',
 'arithmetic_field_enclosures','strict_lower_bounds_on_acceptance_margins','solver_calls',
 'full_atmosphere_photochemistry_complete','convergence_established','observational_validation')}))
"""
        reports = []
        for core in (None, "Haswell"):
            environment = {**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"}
            environment.pop("OPENBLAS_CORETYPE", None)
            if core:
                environment["OPENBLAS_CORETYPE"] = core
            child = subprocess.run([sys.executable, "-c", program, str(self.directory)], cwd=ROOT,
                env=environment, capture_output=True, text=True, timeout=60)
            self.assertEqual(child.returncode, 0, child.stderr)
            reports.append(json.loads(child.stdout))
        self.assertEqual(reports[0], reports[1])

    def test_unrehashed_payload_mutation_is_rejected(self):
        path = self.directory / "dark.json.gz"
        raw = bytearray(path.read_bytes())
        raw[-8] ^= 1
        path.write_bytes(raw)
        with self.assertRaisesRegex(audit.AuditError, "evidence bytes changed"):
            audit.verify(self.directory)

    def test_extra_inventory_is_rejected(self):
        (self.directory / "extra.json").write_text("{}")
        with self.assertRaisesRegex(audit.AuditError, "inventory differs"):
            audit.verify(self.directory)

    def test_symlinked_archive_root_is_rejected_before_path_resolution(self):
        linked = Path(self.temporary.name) / "linked-campaign"
        linked.symlink_to(self.directory, target_is_directory=True)
        with self.assertRaisesRegex(audit.AuditError, "symlink rejected"):
            audit.verify(linked)

    def test_changed_frozen_source_hash_is_rejected(self):
        changed = audit.archived.source_files()
        changed[next(iter(changed))] = "0" * 64
        with patch.object(audit.archived, "source_files", return_value=changed):
            with self.assertRaisesRegex(audit.AuditError, "plan/source_files_sha256"):
                audit.verify(self.directory)

    def test_rehashed_element_drift_outside_roundoff_is_rejected_even_below_physical_limit(self):
        run = self.read("time_dt20p0.json.gz")
        run["relative_element_column_drift"]["C"] += 1e-10
        self.rewrite_and_rehash("time_dt20p0.json.gz", run)
        with self.assertRaisesRegex(audit.AuditError, "roundoff enclosure"):
            audit.verify(self.directory)

    def test_rehashed_column_mutation_is_rejected(self):
        report = self.read("report.json")
        report["cases"]["time_dt20p0"]["final_columns_m2"]["CO"] *= 1 + 1e-9
        self.rewrite_and_rehash("report.json", report)
        with self.assertRaisesRegex(audit.AuditError, "roundoff enclosure"):
            audit.verify(self.directory)

    def test_copied_field_one_ulp_change_is_still_rejected(self):
        report = self.read("report.json")
        row = report["cases"]["time_dt20p0"]
        row["final_surface_direct_W_m2"] = math.nextafter(row["final_surface_direct_W_m2"], math.inf)
        self.rewrite_and_rehash("report.json", report)
        with self.assertRaisesRegex(audit.AuditError, "Copied value differs"):
            audit.verify(self.directory)

    def test_downstream_one_ulp_edit_fails_exact_internal_arithmetic_linkage(self):
        report = self.read("report.json")
        values = report["time_step_relative_changes"]["CH4"]
        values[-1] = math.nextafter(values[-1], math.inf)
        self.rewrite_and_rehash("report.json", report)
        with self.assertRaisesRegex(audit.AuditError, "time arithmetic linkage"):
            audit.verify(self.directory)

    def test_negative_flags_cannot_change_value_or_boolean_type(self):
        pristine = json.loads((ORIGINAL / "report.json").read_bytes())
        for flag in audit.NEGATIVE_FLAGS:
            for value in (True, 0):
                with self.subTest(flag=flag, value=value):
                    report = json.loads(json.dumps(pristine))
                    report[flag] = value
                    self.rewrite_and_rehash("report.json", report)
                    with self.assertRaisesRegex(audit.AuditError, "Copied value differs"):
                        audit.verify(self.directory)

    def test_rehashed_physical_threshold_boundary_is_rejected_end_to_end(self):
        run = self.read("time_dt20p0.json.gz")
        entry = next(iter(run["transport_diagnostics"][0].values()))
        entry["relative_residual"] = audit.archived.CRITERIA["maximum_transport_relative_budget_residual"]
        report = self.read("report.json")
        report["cases"]["time_dt20p0"]["maximum_transport_relative_budget_residual"] = entry["relative_residual"]
        self.rewrite_and_rehash("time_dt20p0.json.gz", run)
        self.rewrite_and_rehash("report.json", report)
        with self.assertRaisesRegex(audit.AuditError, "touches/straddles acceptance threshold"):
            audit.verify(self.directory)

    def test_rehashed_real_threshold_violation_is_rejected(self):
        run = self.read("time_dt20p0.json.gz")
        entry = next(iter(run["transport_diagnostics"][0].values()))
        entry["relative_residual"] = 2 * audit.archived.CRITERIA["maximum_transport_relative_budget_residual"]
        report = self.read("report.json")
        report["cases"]["time_dt20p0"]["maximum_transport_relative_budget_residual"] = entry["relative_residual"]
        self.rewrite_and_rehash("time_dt20p0.json.gz", run)
        self.rewrite_and_rehash("report.json", report)
        with self.assertRaisesRegex(audit.AuditError, "Original acceptance criterion failed"):
            audit.verify(self.directory)

    def test_interval_crossing_threshold_is_rejected_without_widening_it(self):
        bound = audit.exact(1e-8)
        error = bound * audit.UNIT_ROUNDOFF
        touching = audit.Enclosure(bound, bound - error, bound + error)
        with self.assertRaisesRegex(audit.AuditError, "touches/straddles"):
            audit.criterion_passed(touching, 1e-8, "synthetic drift cancellation boundary")
        below = audit.Enclosure(bound / 2, bound / 2 - error, bound / 2 + error)
        self.assertTrue(audit.criterion_passed(below, 1e-8, "clear margin"))
        with self.assertRaisesRegex(audit.AuditError, "criterion failed"):
            audit.criterion_passed(audit.Enclosure.point(2e-8), 1e-8, "real violation")

    def test_signed_cancellation_cannot_hide_intermediate_overflow(self):
        with self.assertRaisesRegex(audit.AuditError, "overflow"):
            audit.dot_enclosure([sys.float_info.max, -sys.float_info.max], [2., 2.])


if __name__ == "__main__":
    unittest.main()
