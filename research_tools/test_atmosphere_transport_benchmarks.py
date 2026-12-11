"""Independent physical limits and failure cases for the transport benchmark."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from numpy.polynomial.legendre import leggauss

from . import atmosphere_transport_benchmarks as transport


class TransportBenchmarkTests(unittest.TestCase):
    def test_stratified_exact_cell_averages_match_independent_quadrature(self):
        z, background, actual, _ = transport.stratified_reference(16, .1)
        x, weights = leggauss(32)
        points = (z[:-1, None] + z[1:, None]) / 2 + np.diff(z)[:, None] * x / 2
        p = transport.DIFFUSION
        n = p["surface_background_m3"] * np.exp(-points / p["density_scale_height_m"])
        a = 1 / (2 * p["density_scale_height_m"])
        k = np.pi / p["length_m"]
        q = (p["baseline_mixing_ratio"] + p["amplitude_mixing_ratio"] * np.exp(a * points)
             * np.sin(k * points) * np.exp(-p["diffusivity_m2_s"] * (k * k + a * a) * .1))
        np.testing.assert_allclose(background, n @ weights / 2, rtol=2e-14)
        np.testing.assert_allclose(actual, (n * q) @ weights / 2, rtol=2e-14)

    def test_independent_spectral_reference_matches_backward_euler(self):
        task = {"kind": "heterogeneous_spectral", "steps": 4}
        metrics = transport.analyze_record(task, transport.execute_task(task))
        self.assertLess(metrics["discrete_reference_relative_rms"], 2e-12)
        self.assertGreater(metrics["semidiscrete_time_relative_rms"], 1e-4)
        self.assertLess(abs(metrics["relative_budget_residual"]), 1e-12)

    def test_heterogeneous_boundaries_preserve_their_actual_mass_budgets(self):
        for kind in ("steady", "flux", "closed"):
            with self.subTest(kind=kind):
                task = {"kind": kind}
                metrics = transport.analyze_record(task, transport.execute_task(task))
                self.assertGreater(metrics["minimum_concentration"], 0)
                self.assertLess(abs(metrics["relative_budget_residual"]), 2e-11)
                if kind == "steady":
                    self.assertLess(metrics["steady_flux_relative_error"], 2e-10)
                if kind == "flux":
                    self.assertEqual(metrics["prescribed_boundary_change_relative_error"], 0)

    def test_three_dimensional_mixed_velocity_matches_fourier_algorithm(self):
        task = {"kind": "advection", "shape": [16, 8, 4]}
        result = transport.execute_task(task)
        metrics = transport.analyze_record(task, result)
        self.assertLess(metrics["discrete_reference_relative_rms"], 2e-14)
        self.assertGreater(metrics["continuum_relative_rms"], .1)
        # A wrong sign in the negative-y transport must be caught independently.
        result["final"] = np.flip(np.asarray(result["final"]), axis=1).tolist()
        changed = transport.analyze_record(task, result)
        self.assertGreater(changed["discrete_reference_relative_rms"], .01)

    def test_reference_evaluation_never_calls_production_transport(self):
        with patch.object(transport.dynamics, "diffuse_column", side_effect=AssertionError("production solver")), \
             patch.object(transport.dynamics, "advect_periodic", side_effect=AssertionError("production solver")):
            transport.stratified_reference(32, .1)
            transport.spectral_reference(.4)
            transport.spectral_reference(.4, 8)
            transport.advection_reference([16, 8, 4], discrete=True)

    def test_nonfinite_negative_and_changed_identity_fail_closed(self):
        task = {"kind": "heterogeneous_spectral", "steps": 4}
        original = transport.execute_task(task)
        for value in (float("nan"), float("inf"), -1.):
            result = copy.deepcopy(original)
            result["final"][0] = value
            with self.assertRaisesRegex(ValueError, "Invalid final"):
                transport.analyze_record(task, result)
        result = copy.deepcopy(original)
        result["task"]["steps"] = 8
        with self.assertRaisesRegex(ValueError, "identity"):
            transport.analyze_record({"kind": "heterogeneous_spectral", "steps": 4}, result)

    def test_nonempty_evidence_directory_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            (path / "existing.txt").write_text("preserve")
            with self.assertRaisesRegex(ValueError, "empty output"):
                transport.execute(path)
            self.assertEqual((path / "existing.txt").read_text(), "preserve")

    def test_missing_case_is_not_accepted_as_verification(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            (path / "manifest.json").write_text(json.dumps({"files_sha256": {}}))
            with self.assertRaisesRegex(ValueError, "inventory"):
                transport.verify(path)


if __name__ == "__main__":
    unittest.main()
