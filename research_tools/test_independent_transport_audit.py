"""Adversarial and arithmetic contracts for the finite transport audit."""
import copy
from fractions import Fraction
import gzip
import json
import math
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from . import independent_transport_audit as audit
from . import large_evidence


ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"data/atmosphere_transport_benchmarks_2026-12-11/extended"
PARTS=DATA.parent/"extended-storage/advection_n256-parts.json"


class TransportArithmeticTests(unittest.TestCase):
    def test_exact_reduction_encloses_severe_cancellation(self):
        left=[1e16,1.,-1e16]
        exact=sum((Fraction.from_float(x) for x in left),Fraction())
        self.assertEqual(exact,1)
        interval=audit.dot_interval(left,[1.,1.,1.])
        self.assertTrue(interval.contains(sum(left)))
        self.assertTrue(interval.contains(math.fsum(left)))
        self.assertFalse(interval.contains(100.))

    def test_budget_bound_scales_with_mass_not_tiny_residual(self):
        initial=[1e16,1.,1e16]
        final=[1e16,3.,1e16]
        bound=audit.budget_interval(initial,final,[1.,1.,1.],[2.])
        self.assertTrue(bound.contains(0.))
        self.assertGreater(float(bound.hi-bound.lo),1e-16)
        self.assertFalse(bound.contains(1e-6))

    def test_threshold_straddle_and_touch_fail_closed(self):
        for bound in (audit.Interval(.9,1.1),audit.Interval(.9,1.),audit.Interval(1.,1.1),audit.Interval(1.)):
            with self.subTest(bound=bound),self.assertRaisesRegex(ValueError,"straddles"):
                audit.bounded_decision(bound,upper=1.)
        self.assertTrue(audit.bounded_decision(audit.Interval(.2,.3),upper=1.))
        self.assertFalse(audit.bounded_decision(audit.Interval(1.2,1.3),upper=1.))
        self.assertTrue(audit.bounded_decision(audit.Interval(0.),lower=0.))

    def test_subnormal_nonfinite_and_undefined_gamma_rejected(self):
        for value in (float("nan"),float("inf"),float.fromhex("0x1p-1074"),True):
            with self.subTest(value=value),self.assertRaises(ValueError):
                audit.rational(value)
        with self.assertRaises(ValueError):audit.gamma(2**53)

    def test_fraction_backward_euler_reference_is_exact(self):
        bound=audit.amplification_interval(-2.,.5,4)
        expected=Fraction(4,5)**4
        self.assertEqual((bound.lo,bound.hi),(expected,expected))
        self.assertTrue(audit.unary(audit.Interval(0.),"sqrt").contains(0.))
        self.assertTrue(audit.unary(audit.Interval(0.),"exp").contains(1.))

    def test_faithful_exp_is_checked_between_adjacent_values(self):
        value=math.exp(-1.)
        bound=audit.faithful_exp(-1.,value)
        lower,upper=float(bound.lo),float(bound.hi)
        self.assertEqual(math.nextafter(lower,math.inf),upper)
        self.assertEqual(audit.faithful_exp(-1.,lower),bound)
        self.assertEqual(audit.faithful_exp(-1.,upper),bound)
        with self.assertRaisesRegex(ValueError,"faithful-rounding"):
            audit.faithful_exp(-1.,math.nextafter(upper,math.inf))
        exact=audit.faithful_exp(0.,1.)
        self.assertEqual((exact.lo,exact.hi),(1,1))
        with self.assertRaisesRegex(ValueError,"faithful-rounding"):
            audit.faithful_exp(0.,math.nextafter(1.,math.inf))

    def test_stratified_reference_inputs_are_sealed_before_exp(self):
        inputs=audit.stratified_reference_inputs(128)
        self.assertEqual(audit.reference_input_digest(inputs),audit.STRATIFIED_INPUTS_SHA256[128])
        for field in ("density_arguments","sine"):
            changed=copy.deepcopy(inputs)
            changed["left"][field][3]=math.nextafter(changed["left"][field][3],math.inf)
            with self.subTest(field=field),patch.object(audit,"stratified_reference_inputs",return_value=changed):
                with self.assertRaisesRegex(ValueError,"stratified reference-input drift"):
                    audit.stratified_envelope(128)

    def test_reference_uncertainty_reaches_initial_mass_budget(self):
        point=audit.budget_interval([100.,100.],[100.,100.],[1.,1.],[0.])
        uncertain=audit.budget_interval([100.,100.],[100.,100.],[1.,1.],[0.],
                                       [audit.Interval(99.,101.),audit.Interval(99.,101.)])
        self.assertFalse(point.contains(.009))
        self.assertTrue(uncertain.contains(.009))
        with self.assertRaisesRegex(ValueError,"straddles"):
            audit.bounded_decision(uncertain.absolute(),upper=.005)

    def test_normalized_rms_encloses_reference_error_but_rejects_outlier(self):
        bound=audit.normalized_rms_interval([2.,4.],[audit.Interval(.9,1.1),audit.Interval(2.9,3.1)],
                                          [.25,.75],10.)
        for value in (.09,.1,.11):
            self.assertTrue(bound.contains(value))
        with self.assertRaisesRegex(ValueError,"outside operation envelope"):
            audit.compare_tree({"rms":.1},{"rms":.2},{"$.rms":bound})

    def test_negative_definiteness_has_exact_certificate(self):
        matrix=[[-2. if i==j else 1. if abs(i-j)==1 else 0. for j in range(9)] for i in range(9)]
        self.assertTrue(all(x>0 for x in audit.negative_definite_certificate(matrix)))
        matrix[4][4]=1.
        with self.assertRaisesRegex(ValueError,"certificate"):
            audit.negative_definite_certificate(matrix)

    def test_lower_mirrored_reference_inputs_are_sealed(self):
        inputs=audit.reference_inputs()
        self.assertEqual(audit.reference_input_digest(inputs),audit.REFERENCE_INPUTS_SHA256)
        self.assertEqual(inputs["matrix"],list(map(list,zip(*inputs["matrix"]))))
        changed=copy.deepcopy(inputs)
        changed["x"][0]=math.nextafter(changed["x"][0],math.inf)
        with patch.object(audit,"reference_inputs",return_value=changed):
            with self.assertRaisesRegex(ValueError,"reference-input drift"):
                audit.spectral_envelope()

    def test_metric_outside_independent_envelope_is_rejected(self):
        saved={"value":1.}
        current={"value":1.01}
        with self.assertRaisesRegex(ValueError,"outside operation envelope"):
            audit.compare_tree(saved,current,{"$.value":audit.Interval(.999,1.001)})

    def test_unknown_float_and_semantic_flag_changes_are_rejected(self):
        for saved,current in (({"metric":1.},{"metric":math.nextafter(1.,2.)}),
                               ({"physical":False},{"physical":True}),
                               ({"flag":True},{"flag":1})):
            with self.subTest(current=current),self.assertRaises(ValueError) as caught:
                audit.compare_tree(saved,current,{})
            self.assertIn("archived=",str(caught.exception))
            self.assertIn("recomputed=",str(caught.exception))
        self.assertFalse(audit.strict_equal({"value":1.},{"value":True}))

    def test_duplicated_series_and_order_linkage_are_exactly_checked(self):
        saved=json.loads((DATA/"report.json").read_text())
        audit.check_linkages(saved)
        for series in ("heterogeneous_diffusion_time","stratified_diffusion_joint_h_dt_path"):
            changed=copy.deepcopy(saved)
            changed["error_series"][series][0]=math.nextafter(changed["error_series"][series][0],math.inf)
            with self.subTest(series=series),self.assertRaisesRegex(ValueError,"copy differs"):
                audit.check_linkages(changed)
            changed=copy.deepcopy(saved)
            changed["observed_orders"][series][0]+=1e-8
            with self.subTest(series=series),self.assertRaisesRegex(ValueError,"order linkage"):
                audit.check_linkages(changed)

    def test_resealed_manifest_and_report_are_not_new_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            (root/"manifest.json").write_bytes((DATA/"manifest.json").read_bytes()+b" ")
            with self.assertRaisesRegex(ValueError,"manifest anchor"):
                audit.verify(root)
            (root/"manifest.json").write_bytes((DATA/"manifest.json").read_bytes())
            changed=json.loads((DATA/"report.json").read_text())
            changed["cases"]["advection_n16"]["continuum_relative_rms"]+=.1
            changed["report_sha256"]=audit.frozen.sha(audit.frozen.encoded({k:v for k,v in changed.items() if k!="report_sha256"}))
            (root/"report.json").write_bytes(audit.frozen.encoded(changed))
            with self.assertRaisesRegex(ValueError,"report anchor"):
                audit.verify(root)

    def test_changed_concentration_is_rejected_before_reference_computation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            for name in ("manifest.json","report.json"):
                (root/name).write_bytes((DATA/name).read_bytes())
            changed=json.loads(gzip.decompress((DATA/"advection_n128.json.gz").read_bytes()))
            changed["final"][0][0][0]+=.01
            (root/"advection_n128.json.gz").write_bytes(gzip.compress(audit.frozen.encoded(changed),mtime=0))
            with self.assertRaisesRegex(ValueError,"evidence bytes changed"):
                audit.verify(root)

    def test_complete_campaign_never_calls_production_solver(self):
        # Discovery in other workflows must not require a previously restored
        # untracked archive. Exercise the missing-file path even when a local
        # working copy happens to contain that full archive already.
        inventory=json.loads((DATA/"manifest.json").read_text())["files_sha256"]
        names=["manifest.json",*inventory]
        source_before={name:audit.frozen.sha((DATA/name).read_bytes())
                       for name in names if (DATA/name).is_file()}
        with tempfile.TemporaryDirectory() as temporary:
            campaign=Path(temporary)
            for name in names:
                if name!="advection_n256.json.gz":
                    shutil.copyfile(DATA/name,campaign/name)
            restored=campaign/"advection_n256.json.gz"
            self.assertFalse(restored.exists())
            large_evidence.verify_parts(PARTS,output=restored)
            self.assertEqual(audit.frozen.sha(restored.read_bytes()),inventory[restored.name])
            with patch.object(audit.frozen,"execute_task",side_effect=AssertionError("production solver")):
                result=audit.verify(campaign)
        self.assertEqual(source_before,{name:audit.frozen.sha((DATA/name).read_bytes())
                         for name in names if (DATA/name).is_file()})
        self.assertTrue(result["verification_passed"])
        self.assertEqual(result["new_production_solver_calls"],0)
        self.assertEqual(result["coarse_advection_order_check"]["passed"],False)
        self.assertFalse(result["full_atmosphere_convergence_established"])
        self.assertFalse(result["observational_validation"])
        self.assertFalse(result["external_radiative_transport_validation"])


if __name__=="__main__":
    unittest.main()
