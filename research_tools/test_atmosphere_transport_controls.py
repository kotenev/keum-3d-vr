"""Closed-form checks of real FV transport and solver-free archive replay."""
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import atmosphere_transport_controls as transport


class TransportControlsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.directory = Path(cls.temporary.name) / "campaign"
        cls.report = transport.execute(cls.directory)

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def test_exact_initial_cell_averages_differ_from_point_samples(self):
        ref = transport.references({"cells": 16, "macro_step_s": .1})
        for i, value in enumerate(ref["cell_average_mode"]):
            expected = 16 / math.pi * (math.sin(math.pi * (i + 1) / 16) - math.sin(math.pi * i / 16))
            self.assertAlmostEqual(value, expected, places=14)
        self.assertNotEqual(ref["cell_average_mode"][0], math.cos(math.pi / 32))
        self.assertLess(abs(math.fsum(ref["cell_average_mode"])), 2e-15)

    def test_real_transport_matches_independent_discrete_cosine_solution(self):
        self.assertLess(self.report["maximum_relative_rms_vs_fully_discrete_reference"], 2e-10)
        self.assertLess(self.report["maximum_absolute_relative_column_drift"], 2e-11)
        self.assertEqual(self.report["component_experiments"], 8)
        self.assertEqual(self.report["transport_calls"], 376)
        self.assertTrue(all(row["minimum_concentration_m3"] > 0 for row in self.report["summaries"].values()))

    def test_two_backward_euler_half_steps_retain_first_time_order(self):
        for order in self.report["observed_orders"]["temporal"]:
            self.assertGreater(order, .95)
            self.assertLess(order, 1.02)
        self.assertFalse(self.report["full_atmosphere_convergence_established"])

    def test_spatial_operator_retains_second_order_in_this_uniform_case(self):
        for order in self.report["observed_orders"]["spatial"]:
            self.assertGreater(order, 1.98)
            self.assertLess(order, 2.02)

    def test_verification_is_solver_free_and_preserves_every_evidence_byte(self):
        before = {p.name: p.read_bytes() for p in self.directory.iterdir()}
        with patch.object(transport.dynamics, "diffuse_column", side_effect=AssertionError("No solver in verify")) as solver:
            value = transport.verify(self.directory)
        self.assertTrue(value["verification_passed"])
        self.assertEqual(value["new_solver_calls"], 0)
        solver.assert_not_called()
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.directory.iterdir()})

    def test_corrupted_component_field_is_rejected(self):
        target = self.directory / "space_n16.json"
        original = target.read_bytes()
        try:
            value = json.loads(original)
            value["final_concentrations_m3"][0] *= 1.00001
            target.write_bytes(transport.encoded(value))
            with self.assertRaisesRegex(ValueError, "bytes changed"):
                transport.verify(self.directory)
        finally:
            target.write_bytes(original)


if __name__ == "__main__":
    unittest.main()
