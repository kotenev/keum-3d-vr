"""Regression guards for the archived failure and nonlinear profile cancellation."""
import json
from pathlib import Path
import unittest
import numpy as np
from research_tools import atmosphere_convergence as convergence
from research_tools.atmosphere_ozone_refinement import _profile_difference


class OzoneRefinementTests(unittest.TestCase):
    def test_archived_failure_stays_failure(self):
        path=Path(__file__).resolve().parents[1]/'data/atmosphere_followup_2026-12-11/ode-height-extension/report.json'
        archived=json.loads(path.read_text())['height_analysis']['O3_column_m2']
        current=convergence.analyze_sequence(archived['refinements'],archived['values'])
        self.assertFalse(current['conditional_convergence_gate_passed'])
        self.assertAlmostEqual(current['order_spread_relative'],.9458587454868247)
        self.assertEqual(convergence.POLICY['order_spread_relative_tolerance'],.25)

    def test_zero_column_difference_does_not_hide_profile_error(self):
        a={'grid':{'z_edges_m':[0.,1.,2.]},'concentrations_m3':{'O3':[9.,11.]},'initial_concentrations_m3':{'O3':[10.,10.]}}
        b={'grid':{'z_edges_m':[0.,.5,1.,1.5,2.]},'concentrations_m3':{'O3':[10.]*4},'initial_concentrations_m3':{'O3':[10.]*4}}
        result=_profile_difference(a,b)
        self.assertEqual(result['net_signed_difference_m2'],0.)
        self.assertEqual(result['l1_cell_difference_m2'],2.)

    def test_four_resolved_levels_must_agree_without_changing_policy(self):
        exact=10.
        values=[exact+3/r**2 for r in (4,8,16,32)]
        result=convergence.analyze_sequence([4,8,16,32],values)
        self.assertTrue(result['conditional_convergence_gate_passed'])
        self.assertAlmostEqual(result['finest_estimate']['extrapolated_zero_spacing_value'],exact)
        noisy=[exact+3/r**2 for r in (4,8,16,32)]
        noisy[-1]=noisy[-2]+.01
        self.assertFalse(convergence.analyze_sequence([4,8,16,32],noisy)['conditional_convergence_gate_passed'])

if __name__=='__main__':unittest.main()
