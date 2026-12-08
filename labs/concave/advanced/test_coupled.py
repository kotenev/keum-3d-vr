"""Independent checks of the coupling boundaries, not visual snapshots.

Two short, four-layer column experiments exercise the real radiation, chemistry
and transport solvers. Other checks isolate source provenance and spectral transfer
so that failures identify distinct scientific or serialization risks.
"""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from . import chemistry, coupled, photodata
from .settings import Experiment, json_ready, spectral_weights


class EmissionDepositionTests(unittest.TestCase):
    def test_irregular_grid_preserves_photons_and_energy_for_each_layer(self):
        waves=np.array([290.,300.,400.,550.,600.,630.,640.,700.])
        photons=[np.array([3e8,5e6]),np.array([7e7,2e9]),np.array([11.,43.]),np.array([31.,19.])]
        wavelengths=[557.734,630.0304,290.,700.]
        lines=[{"name":str(i),"wavelength_nm":w,"photons_m3_s":p}
               for i,(w,p) in enumerate(zip(wavelengths,photons))]
        spectrum,outside=coupled.emission_spectrum(lines,waves,2)
        weights=spectral_weights(waves)
        expected_photons=sum(photons)
        expected_energy=sum(p*coupled.H*coupled.C/(w*1e-9) for w,p in zip(wavelengths,photons))
        np.testing.assert_allclose(spectrum@weights,expected_photons,rtol=3e-15)
        np.testing.assert_allclose((spectrum*(coupled.H*coupled.C/(waves*1e-9)))@weights,expected_energy,rtol=3e-15)
        self.assertEqual(outside,[])
        self.assertTrue(np.all(spectrum>=0))

    def test_outside_lines_are_reported_without_relocation(self):
        lines=[{"name":"outside_uv","wavelength_nm":250.,"photons_m3_s":np.array([9.])},
               {"name":"outside_ir","wavelength_nm":900.,"photons_m3_s":np.array([7.])}]
        spectrum,outside=coupled.emission_spectrum(lines,np.array([300.,500.,800.]),1)
        np.testing.assert_array_equal(spectrum,0)
        self.assertEqual({line["name"] for line in outside},{"outside_uv","outside_ir"})

    def test_bad_line_population_and_grid_fail_explicitly(self):
        for photons in ([float("nan")],[-1.],[1.,2.]):
            with self.subTest(photons=photons),self.assertRaises(ValueError):
                coupled.emission_spectrum([{"name":"bad","wavelength_nm":500.,"photons_m3_s":photons}],[400,600],1)
        with self.assertRaises(ValueError):
            coupled.emission_spectrum([],np.array([400.,400.,600.]),1)


class ProvenanceAndSpectralInputTests(unittest.TestCase):
    def test_binding_changes_with_physics_data_and_viewer_but_not_build_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            module=root/"labs/concave/advanced/physics.py"
            data=root/"labs/concave/advanced/data/reference.json"
            viewer=root/"demos/atmosphere-lab.mjs"
            for path,text in [(module,"value = 1\n"),(data,'{"cross_section":1}\n'),(viewer,"export const value = 1;\n")]:
                path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text)
            with patch.object(coupled,"ROOT",root):
                initial=coupled.source_binding()
                mapping=initial["files_sha256"]
                for path in (module,data,viewer):
                    self.assertEqual(mapping[path.relative_to(root).as_posix()],hashlib.sha256(path.read_bytes()).hexdigest())
                expected=hashlib.sha256(json.dumps(mapping,sort_keys=True,separators=(",",":")).encode()).hexdigest()
                self.assertEqual(initial["sha256"],expected)
                output=root/"build/advanced-atmosphere/result.json"
                output.parent.mkdir(parents=True);output.write_text('{"generated":true}')
                self.assertEqual(coupled.source_binding(),initial)
                for path in (module,data,viewer):
                    previous=coupled.source_binding()
                    path.write_text(path.read_text()+"\n")
                    self.assertNotEqual(coupled.source_binding()["sha256"],previous["sha256"])

    def test_lyman_alpha_energy_is_not_spread_across_coarse_uv_bins(self):
        fine=np.arange(120.5,130.000001,.01)
        reference=photodata.solar_spectrum(fine)["solar_irradiance_W_m2_nm"]
        reference_integral=np.trapezoid(reference,fine)
        for step in (5.,20.):
            with self.subTest(uv_step_nm=step):
                _,waves=Experiment(uv_step_nm=step).grids()
                sampled=photodata.solar_spectrum(waves)["solar_irradiance_W_m2_nm"]
                actual=np.trapezoid(np.interp(fine,waves,sampled),fine)
                # This checks the measured narrow line, not arbitrary grid literals.
                self.assertLess(abs(actual/reference_integral-1),.03)

    def test_json_export_refuses_nonfinite_nested_state(self):
        valid=json_ready({"array":np.array([1,2]),"nested":[np.float64(3)]})
        self.assertEqual(json.loads(json.dumps(valid,allow_nan=False)),{"array":[1,2],"nested":[3.]})
        with self.assertRaises(ValueError):
            json_ready({"spectrum":[np.array([0.,float("nan")])]})


class RealCoupledColumnTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Source hashing is tested independently above. The controlled bindings
        # avoid false failures if a developer edits the viewer during these runs.
        binding={"sha256":"a"*64,"files_sha256":{}}
        common={"duration_s":.25,"coupling_step_s":.25,"uv_step_nm":20.,
                "visible_step_nm":25.,"n_streams":2,"eddy_diffusivity_m2_s":10.,
                "cloud_liquid_water_g_m3":0.,"temperature_policy":"clip"}
        waves=Experiment.from_dict(common).grids()[1]
        # A controlled small column preserves all real module boundaries and the
        # measured-line spectral grid. It is not a vertical-convergence study.
        miniature_grid=(np.array([0.,1000.,12000.,50000.,100000.]),waves)
        cls.progress=[]
        with patch.object(Experiment,"grids",return_value=miniature_grid):
            with patch.object(coupled,"source_binding",return_value=binding):
                cls.light=coupled.run_experiment(common,progress=cls.progress.append)
            changed={"sha256":"b"*64,"files_sha256":{}}
            with patch.object(coupled,"source_binding",side_effect=[binding,changed]):
                cls.dark=coupled.run_experiment({**common,"duration_s":0.,"solar_scale":0.})

    def test_full_step_preserves_atomic_columns_through_transport_and_chemistry(self):
        r=self.light
        dz=np.diff(r["grid"]["z_edges_m"])
        before=chemistry.element_totals(r["initial_concentrations_m3"])
        after=chemistry.element_totals(r["concentrations_m3"])
        for element in ("C","H","N","O"):
            initial=float(np.dot(before[element],dz));final=float(np.dot(after[element],dz))
            self.assertLess(abs(final-initial)/max(initial,1),2e-10,element)
        self.assertTrue(r["diagnostics"]["transport_steps"])
        self.assertTrue(r["diagnostics"]["chemistry_steps"])
        self.assertTrue(all(np.all(np.asarray(v)>=0) for v in r["concentrations_m3"].values()))
        self.assertGreater(sum(r["concentrations_m3"]["O1D"]),0.)
        self.assertEqual(r["history"][-1]["time_s"],.25)

    def test_zero_solar_initial_state_has_zero_actinic_flux_photolysis_and_emission(self):
        r=self.dark
        np.testing.assert_array_equal(r["radiation"]["actinic_photon_flux_m2_s_nm"],0)
        for value in r["photolysis_rates_s1"].values():np.testing.assert_array_equal(value,0)
        for line in r["emission_lines"]:np.testing.assert_array_equal(line["photons_m3_s"],0)
        self.assertEqual(r["history"][0]["surface_direct_W_m2"],0)
        self.assertEqual(r["history"][0]["surface_diffuse_W_m2"],0)

    def test_accepted_diffuse_budget_and_export_are_finite(self):
        r=self.light
        self.assertLess(r["history"][-1]["diffuse_balance_relative_error"],1e-9)
        self.assertGreater(r["history"][-1]["surface_diffuse_W_m2"],0)
        encoded=json.dumps(r,allow_nan=False)
        self.assertEqual(json.loads(encoded)["schema"],r["schema"])
        self.assertFalse(r["diagnostics"]["observational_validation"])
        self.assertFalse(r["diagnostics"]["resolution_convergence_tested"])
        self.assertEqual(self.progress[-1]["fraction"],1.)

    def test_source_change_during_run_is_identified(self):
        self.assertTrue(self.light["diagnostics"]["source_unchanged_during_run"])
        self.assertFalse(self.dark["diagnostics"]["source_unchanged_during_run"])
        self.assertEqual(self.dark["source_binding"]["sha256"],"a"*64)

    def test_unsupported_parameters_rejected_before_solving(self):
        for value in ({"geometry":"concave"},{"n_streams":3},{"solar_scale":float("inf")},
                      {"cloud_liquid_water_g_m3":-1},{"typo_in_parameter":2}):
            with self.subTest(value=value),self.assertRaises(ValueError):coupled.run_experiment(value)


if __name__=="__main__":
    unittest.main()
