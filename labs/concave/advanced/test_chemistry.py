"""Independent analytic kinetics, photon budgets and stiff conservation tests."""
import copy
import unittest
from unittest.mock import patch

import numpy as np
from scipy.integrate import solve_ivp

from .chemistry import (
    ChemistryIntegrationError, _LayerRates, compile_mechanism, element_totals, emission_from_concentrations,
    integrate_chemistry, load_mechanism,
)
from .photodata import C_LIGHT, H_PLANCK


def subset(ids):
    raw=load_mechanism()
    raw["reactions"]=[r for r in raw["reactions"] if r["id"] in ids]
    return compile_mechanism(raw)


class CompilerTests(unittest.TestCase):
    def test_entire_mechanism_balances_atoms_and_charge(self):
        m=compile_mechanism()
        np.testing.assert_array_equal(m.element_matrix@m.stoichiometry,0)
        self.assertEqual(len(m.species),22)
        self.assertEqual(len(m.reactions),75)
        self.assertIn("CO2",m.species)

    def test_rejects_atom_and_charge_mismatch(self):
        raw=load_mechanism()
        raw["reactions"][0]["products"]={"O2":1}
        with self.assertRaisesRegex(ValueError,"conservation"):
            compile_mechanism(raw)
        raw=load_mechanism()
        raw["species"]["O1D"]["charge"]=1
        with self.assertRaisesRegex(ValueError,"charge"):
            compile_mechanism(raw)

    def test_reference_rate_and_si_conversion(self):
        m=subset(["R_O_O3"])
        diagnostics={"temperature_clipping":[]}
        e=_LayerRates(m,298,{},0,"raise",diagnostics,{},None)
        n=np.zeros(len(m.species));n[m.species_index["O"]]=2e12;n[m.species_index["O3"]]=3e14
        expected=8e-18*np.exp(-2060/298)*2e12*3e14
        self.assertAlmostEqual(e.evaluate(n)[0]/expected,1,places=14)


class AnalyticKineticsTests(unittest.TestCase):
    def test_initially_neutral_photoionization_preserves_charge_budget(self):
        # A compiler/solver test, not invented ionosphere photodata: two known
        # first-order source rates create equal electron and ion populations.
        raw={"name":"analytic neutral-to-plasma test","species":{
            "N2":{"elements":{"N":2},"charge":0},"N2p":{"elements":{"N":2},"charge":1},
            "O2":{"elements":{"O":2},"charge":0},"O2p":{"elements":{"O":2},"charge":1},
            "e":{"elements":{},"charge":-1}},"reactions":[
                {"id":"JN","kind":"photolysis","reactants":{"N2":1},"products":{"N2p":1,"e":1}},
                {"id":"JO","kind":"photolysis","reactants":{"O2":1},"products":{"O2p":1,"e":1}}]}
        r=integrate_chemistry({"N2":[3e20],"O2":[7e19]},[250],{"JN":[.013],"JO":[.021]},17,mechanism=raw,rtol=1e-9)
        self.assertLess(r["diagnostics"]["element_conservation"]["charge"]["max_relative_error"],1e-12)
        n=r["concentrations_m3"]
        np.testing.assert_allclose(n["e"],n["N2p"]+n["O2p"],rtol=1e-12)

    def test_photolysis_decay_and_integrated_event_budget(self):
        m=subset(["J_O3_O2_O"])
        n0=1e14;j=.02;duration=37.
        r=integrate_chemistry({"O3":[n0]},[270],{"J_O3_O2_O":[j]},duration,mechanism=m,rtol=2e-9,atol_m3=1e-5)
        remaining=n0*np.exp(-j*duration)
        np.testing.assert_allclose(r["concentrations_m3"]["O3"],[remaining],rtol=2e-8)
        np.testing.assert_allclose(r["concentrations_m3"]["O"],[n0-remaining],rtol=2e-8)
        np.testing.assert_allclose(r["integrated_photolysis_events_m3"]["J_O3_O2_O"],[n0-remaining],rtol=2e-8)
        self.assertLess(r["diagnostics"]["max_conservation_relative_error"],1e-12)

    def test_custom_photolysis_reaction_id_retains_event_budget(self):
        raw=load_mechanism()
        raw["reactions"]=[r for r in raw["reactions"] if r["id"]=="J_O3_O2_O"]
        raw["reactions"][0]["id"]="ozone_ground_state_branch"
        n0=1e14;j=.02;duration=37.
        result=integrate_chemistry({"O3":[n0]},[270],{"J_O3_O2_O":[j]},duration,
                                  mechanism=raw,rtol=2e-9,atol_m3=1e-5)
        events=result["integrated_photolysis_events_m3"]
        self.assertEqual(set(events),{"ozone_ground_state_branch"})
        np.testing.assert_allclose(events["ozone_ground_state_branch"],
                                   n0*(-np.expm1(-j*duration)),rtol=2e-8)
        np.testing.assert_allclose(events["ozone_ground_state_branch"],
                                   n0-result["concentrations_m3"]["O3"],rtol=1e-12)

    def test_second_order_identical_reactants_no_hidden_factor_of_two(self):
        # d[OH]/dt=-2*k*[OH]^2, hence [OH]=n0/(1+2*k*n0*t).
        m=subset(["R_OH_OH"])
        n0=2e15;t=295.;duration=200
        rate=m.reactions[0]["rate"]
        k=rate["A_SI"]*(t/298)**2.6*np.exp(945/t)
        r=integrate_chemistry({"OH":[n0]},[t],{},duration,mechanism=m,rtol=1e-8)
        np.testing.assert_allclose(r["concentrations_m3"]["OH"],[n0/(1+2*k*n0*duration)],rtol=1e-6)

    def test_radiative_cascade_and_photon_energy(self):
        m=subset(["A_5577","A_2972","A_6300","A_6364","A_6392"])
        n0=1e12;time=3.;a=1.26+.0754;b=.00563+.00182+8.60e-7
        r=integrate_chemistry({"O1S":[n0]},[270],{},time,mechanism=m,rtol=1e-9)
        np.testing.assert_allclose(r["concentrations_m3"]["O1S"],[n0*np.exp(-a*time)],rtol=1e-7)
        expected_d=1.26*n0*(np.exp(-b*time)-np.exp(-a*time))/(a-b)
        np.testing.assert_allclose(r["concentrations_m3"]["O1D"],[expected_d],rtol=1e-8)
        green=next(v for v in r["emission_lines"] if v["name"]=="A_5577")
        np.testing.assert_allclose(green["integrated_photons_m3"],[n0*1.26/a*(1-np.exp(-a*time))],rtol=1e-8)
        np.testing.assert_allclose(green["power_W_m3"],green["photons_m3_s"]*H_PLANCK*C_LIGHT/(557.734e-9))

    def test_radiative_sensitivity_keeps_population_rate_and_photons_consistent(self):
        mechanism=subset(["A_6300"])
        n0=1e12;duration=37.;rate=.00563
        for multiplier in (0.,.25,2.):
            with self.subTest(multiplier=multiplier):
                result=integrate_chemistry({"O1D":[n0]},[270],{},duration,
                                          mechanism=mechanism,rtol=1e-9,
                                          rate_multipliers={"A_6300":multiplier})
                remaining=n0*np.exp(-rate*multiplier*duration)
                emitted=n0*(-np.expm1(-rate*multiplier*duration))
                line=result["emission_lines"][0]
                np.testing.assert_allclose(result["concentrations_m3"]["O1D"],remaining,rtol=1e-8)
                np.testing.assert_allclose(line["photons_m3_s"],rate*multiplier*remaining,rtol=1e-8)
                np.testing.assert_array_equal(line["photons_m3_s"],result["reaction_rates_m3_s"]["A_6300"])
                np.testing.assert_allclose(line["integrated_photons_m3"],emitted,rtol=1e-8)
                np.testing.assert_allclose(line["power_W_m3"],line["photons_m3_s"]*H_PLANCK*C_LIGHT/(630.0304e-9),rtol=1e-12)
                np.testing.assert_array_equal(line["W_m3"],line["power_W_m3"])

    def test_quenching_suppresses_emitted_photons_without_destroying_atoms(self):
        m=subset(["A_5577","A_2972","R_O1S_O2_quench"])
        low=integrate_chemistry({"O1S":[1e10],"O2":[0]},[250],{},5,mechanism=m)
        high=integrate_chemistry({"O1S":[1e10],"O2":[1e20]},[250],{},5,mechanism=m)
        a=next(v for v in low["emission_lines"] if v["name"]=="A_5577")
        b=next(v for v in high["emission_lines"] if v["name"]=="A_5577")
        self.assertLess(b["integrated_photons_m3"][0],a["integrated_photons_m3"][0]/5)
        self.assertLess(high["diagnostics"]["max_conservation_relative_error"],1e-12)

    def test_fast_quenching_over_billions_of_lifetimes_retains_photon_budget(self):
        # An illuminated population is suddenly left with decay and quenching.
        # O1D lifetime ranges from milliseconds to nanoseconds, while the
        # interval is60s. The exact branching fraction fixes emitted photons.
        m=subset(["A_6300","R_O1D_N2"])
        temperature=250.;initial=np.array([1e6,1e14]);bath=np.array([1e18,1e25])
        a=.00563;k=1.8e-17*np.exp(107/temperature)
        result=integrate_chemistry({"O1D":initial,"N2":bath},[temperature]*2,{},60,mechanism=m,rtol=1e-5)
        self.assertTrue(all(np.all(v>=0) for v in result["concentrations_m3"].values()))
        self.assertTrue(np.all(result["concentrations_m3"]["O1D"]<.1))
        np.testing.assert_allclose(result["concentrations_m3"]["O"],initial,rtol=1e-10,atol=.1)
        photons=initial*a/(a+k*bath)*(-np.expm1(-(a+k*bath)*60))
        np.testing.assert_allclose(result["emission_lines"][0]["integrated_photons_m3"],photons,rtol=2e-5,atol=1e-9)
        self.assertLess(result["diagnostics"]["max_conservation_relative_error"],1e-12)


class CoupledMechanismTests(unittest.TestCase):
    def test_exact_sunset_layer_is_positive_and_agrees_with_independent_radau(self):
        # Exact first chemistry interval of gallery --quick sunset: AFGL layer
        # 5 (5--8 km), 30 s diffusion, solar elevation 1.5 degrees, duration 60 s,
        # UV 10 nm + resolved Lyman-alpha anchors, visible 20 nm, four streams.
        # Keeping the already computed physical J values makes this regression
        # fast and isolates the stiff solver, instead of re-running radiation.
        # The former BDF implementation returned H=-2.73250398e6 m-3 at rtol1e-5.
        n={"O3":[8.804271753902726e17],"O2":[2.7112142276572455e24],
           "H2O":[4.464911035263121e21],"CO2":[4.2808641236686e21],
           "N2O":[4.151138470349539e18],"N2":[1.0252352420429456e25]}
        j={"J_O2_O_O":[1.9533951191966536e-23],"J_O3_O2_O1D":[1.3518409666857553e-7],
           "J_O3_O2_O":[1.2977853972124116e-4],"J_NO2_NO_O":[7.643031347143223e-4],
           "J_NO3_NO_O2":[.006318991194510399],"J_NO3_NO2_O":[.043517417401655094],
           "J_H2O_H_OH":[1.3019133995905132e-23],"J_H2O2_2OH":[2.3171959230423588e-7],
           "J_HO2_OH_O":[4.35533424049622e-18],"J_HONO_OH_NO":[1.0819104423329099e-4],
           "J_HNO3_OH_NO2":[5.899794641816734e-9],"J_HO2NO2_HO2_NO2":[1.5121206282623636e-7],
           "J_N2O_N2_O1D":[1.9116489405096e-20],"J_N2O5_NO2_NO3":[1.5911609360565755e-6]}
        result=integrate_chemistry(n,[240.7],j,60,temperature_policy="clip",rtol=1e-5)
        d=result["diagnostics"]
        self.assertTrue(all(np.all(v>=0) for v in result["concentrations_m3"].values()))
        self.assertLess(d["max_conservation_relative_error"],1e-12)
        self.assertEqual(d["projection_absolute_m3"],0)
        self.assertEqual(d["negative_acceptance_bound_m3"],-.1)
        self.assertGreater(result["concentrations_m3"]["H"][0],0)
        for rejected in d["layers"][0]["attempts"][:-1]:
            self.assertFalse(rejected["accepted"])
            self.assertIn("negative_state",rejected["rejection_reasons"])
            self.assertEqual(rejected["minimum_state"]["name"],"H")
            self.assertTrue(rejected["domain_violations"])
        # Independent stiff method, tighter tolerances and bounded step; this
        # checks concentrations and integrated photon counts, not merely success.
        def reference(*args,**kwargs):
            kwargs["method"]="Radau"
            return solve_ivp(*args,**kwargs)
        with patch("labs.concave.advanced.chemistry.solve_ivp",side_effect=reference):
            refined=integrate_chemistry(n,[240.7],j,60,temperature_policy="clip",rtol=1e-8,max_step_s=1)
        for name,values in result["concentrations_m3"].items():
            np.testing.assert_allclose(values,refined["concentrations_m3"][name],rtol=2e-5,atol=1e-6,err_msg=name)
        for line,other in zip(result["emission_lines"],refined["emission_lines"]):
            np.testing.assert_allclose(line["integrated_photons_m3"],other["integrated_photons_m3"],rtol=2e-5,atol=1e-8)

    def test_exact_airglow_shutdown_layer_agrees_with_independent_radau(self):
        # Exact gallery--quick airglow layer6 after120s preillumination followed
        # by a60s dark interval, including half-step diffusion and emitted-light
        # photolysis. Clipped Newton RHS formerly failed all4stiff attempts with
        # O1D down to -43.6155 m-3, despite tighter tolerances and Radau fallback.
        n={"O":[51371909958.46084],"O1D":[218325.67103063743],"O1S":[3.030205384740008e-18],
           "O2":[1.7693939999353132e24],"O2star":[6.648803920835008e-6],"O3":[2.006565805882979e18],
           "N2":[6.693555667286114e24],"CO2":[2.793779999852458e21],"H":[1.1055561403349328],
           "H2":[.0006553200502852509],"OH":[609035334690.7885],"HO2":[2261391358342.5806],
           "H2O":[2.5092514391678783e20],"H2O2":[760612369.7626007],"NO":[7656262848.406354],
           "NO2":[2224296553.9356027],"NO3":[64542.81594188659],"HONO":[1347385.6407622746],
           "HNO3":[452845.6200190002],"HO2NO2":[184401.9671156302],"N2O5":[.004814301848679811],
           "N2O":[2.621067902008693e18]}
        j={"J_O3_O2_O1D":[4.669168459238712e-23],"J_O3_O2_O":[7.421532199893142e-14],
           "J_NO2_NO_O":[9.323694416573753e-24],"J_NO3_NO_O2":[3.403403733106102e-12],
           "J_NO3_NO2_O":[9.80547000834795e-13],"J_H2O2_2OH":[6.31430860809705e-25],
           "J_HONO_OH_NO":[4.0819329398442954e-25],"J_HNO3_OH_NO2":[2.6752828079767683e-25],
           "J_HO2NO2_HO2_NO2":[1.904718852084335e-24],"J_N2O5_NO2_NO3":[2.757525197478248e-24]}
        result=integrate_chemistry(n,[219.7],j,60,temperature_policy="clip",rtol=1e-5)
        d=result["diagnostics"]
        self.assertTrue(all(np.all(v>=0) for v in result["concentrations_m3"].values()))
        self.assertLess(result["concentrations_m3"]["O1D"][0],1e-10)
        self.assertLess(d["projection_absolute_m3"],1e-7)
        self.assertEqual(d["negative_acceptance_bound_m3"],-.1)
        self.assertLess(d["max_conservation_relative_error"],1e-12)
        def reference(*args,**kwargs):
            kwargs["method"]="Radau"
            return solve_ivp(*args,**kwargs)
        with patch("labs.concave.advanced.chemistry.solve_ivp",side_effect=reference):
            refined=integrate_chemistry(n,[219.7],j,60,temperature_policy="clip",rtol=1e-8,max_step_s=1)
        # Local rtol is not a global error guarantee over the complete transient:
        # require global species agreement within10times the requested local rtol.
        for name,values in result["concentrations_m3"].items():
            np.testing.assert_allclose(values,refined["concentrations_m3"][name],rtol=1e-4,atol=1e-6,err_msg=name)
        for line,other in zip(result["emission_lines"],refined["emission_lines"]):
            np.testing.assert_allclose(line["integrated_photons_m3"],other["integrated_photons_m3"],rtol=3e-5,atol=1e-8)

    def test_negative_intermediate_node_restarts_original_state_and_is_reported(self):
        m=subset(["J_O3_O2_O"])
        calls=[]
        def failed_first_attempt(*args,**kwargs):
            calls.append(np.array(args[2],copy=True))
            solution=solve_ivp(*args,**kwargs)
            if len(calls)==1:
                # Inject an invalid returned internal-time node while leaving
                # the final state valid: checking only the final state misses it.
                solution.y[m.species_index["O"],1]=-1e-6  # -1 m-3, scale1e6
            return solution
        with patch("labs.concave.advanced.chemistry.solve_ivp",side_effect=failed_first_attempt):
            result=integrate_chemistry({"O3":[1e4]},[270],{"J_O3_O2_O":[.01]},1,mechanism=m,atol_m3=1e-5)
        self.assertEqual(len(calls),2)
        np.testing.assert_array_equal(calls[0],calls[1])
        d=result["diagnostics"]
        self.assertEqual(d["retry_count"],1)
        attempts=d["layers"][0]["attempts"]
        self.assertEqual(attempts[0]["rejection_reasons"],["negative_state"])
        violation=attempts[0]["domain_violations"][0]
        self.assertGreater(violation["time_s"],0)
        self.assertLess(violation["time_s"],1)
        self.assertEqual(violation["components"],[{"name":"O","kind":"concentration","value_m3":-1.0}])
        self.assertTrue(attempts[1]["accepted"])
        self.assertLess(attempts[1]["rtol"],attempts[0]["rtol"])
        self.assertLess(attempts[1]["atol_m3"],attempts[0]["atol_m3"])
        self.assertEqual(d["projection_absolute_m3"],0)
        np.testing.assert_allclose(result["concentrations_m3"]["O"],1e4*(1-np.exp(-.01)),rtol=1e-6)

    def test_exhausted_retries_fail_without_returning_clipped_state(self):
        m=subset(["J_O3_O2_O"])
        def always_negative(*args,**kwargs):
            solution=solve_ivp(*args,**kwargs)
            solution.y[m.species_index["O"],-1]=-1e-6
            return solution
        with patch("labs.concave.advanced.chemistry.solve_ivp",side_effect=always_negative) as solver:
            with self.assertRaises(ChemistryIntegrationError) as failed:
                integrate_chemistry({"O3":[1e4]},[270],{"J_O3_O2_O":[.01]},1,mechanism=m)
        d=failed.exception.diagnostics
        self.assertFalse(d["success"])
        self.assertEqual(solver.call_count,4)
        self.assertEqual(d["projection_absolute_m3"],0)
        attempts=d["layers"][0]["attempts"]
        self.assertEqual([a["method"] for a in attempts],["BDF","BDF","Radau","Radau"])
        self.assertTrue(all(not a["accepted"] and "negative_state" in a["rejection_reasons"] for a in attempts))

    def test_stiff_network_positive_conservative_and_emissive(self):
        n={"N2":np.array([8e22,8e19]),"O2":np.array([2e22,2e19]),"O3":np.array([1e16,1e13]),
           "H2O":np.array([1e17,1e13]),"NO2":np.array([1e13,1e10]),"CO2":np.array([4e19,4e16]),
           "O":np.array([1e13,1e16])}
        r=integrate_chemistry(n,[295,200],{"J_O3_O2_O1D":[1e-3,1e-3],"J_O2_O_O1D":[1e-8,1e-6]},20,temperature_policy="clip")
        self.assertTrue(all(np.all(v>=0) for v in r["concentrations_m3"].values()))
        self.assertLess(r["diagnostics"]["max_conservation_relative_error"],1e-10)
        self.assertGreater(sum(float(v["photons_m3_s"].sum()) for v in r["emission_lines"]),0)
        self.assertTrue(r["diagnostics"]["temperature_clipping"])
        before=element_totals(n);after=element_totals(r["concentrations_m3"])
        np.testing.assert_allclose(after["C"],before["C"],rtol=1e-14)

    def test_analytic_jacobian_matches_independent_directional_derivative(self):
        m=compile_mechanism();d={"temperature_clipping":[]}
        e=_LayerRates(m,295,{},0,"raise",d,{},None)
        n=np.full(len(m.species),1e11)
        n[m.species_index["N2"]]=1e23;n[m.species_index["O2"]]=2e22;n[m.species_index["H2O"]]=2e20
        rates,jac=e.evaluate(n,True)
        direction=n*np.sin(np.arange(len(n))+.3)
        step=1e-5
        fd=(e.evaluate(n+step*direction)-e.evaluate(n-step*direction))/(2*step)
        predicted=jac@direction
        np.testing.assert_allclose(fd,predicted,rtol=1e-7,atol=1e-10*np.max(np.abs(fd)))

    def test_signed_newton_extension_has_matching_derivative_and_restoring_decay(self):
        m=compile_mechanism();d={"temperature_clipping":[]}
        e=_LayerRates(m,295,{},0,"raise",d,{},None)
        n=np.full(len(m.species),1e11)
        n[m.species_index["N2"]]=1e23;n[m.species_index["O2"]]=2e22
        for species in ("H","H2O","OH","O1D"):
            index=m.species_index[species]
            n[index]=-1e10
            _,jac=e.evaluate(n,True)
            plus=n.copy();minus=n.copy();plus[index]+=1e6;minus[index]-=1e6
            fd=(e.evaluate(plus)-e.evaluate(minus))/2e6
            np.testing.assert_allclose(fd,jac[:,index],rtol=1e-6,atol=1e-8*max(1,np.max(np.abs(jac[:,index]))))
            self.assertTrue(np.any(jac[:,index]!=0))
        decay=subset(["A_6300"])
        q=_LayerRates(decay,250,{},0,"raise",{"temperature_clipping":[]},{},None)
        signed=np.zeros(len(decay.species));signed[decay.species_index["O1D"]]=-1
        rhs=decay.stoichiometry@q.evaluate(signed)
        self.assertGreater(rhs[decay.species_index["O1D"]],0)
        np.testing.assert_array_equal(decay.element_matrix@rhs,0)

    def test_negative_falloff_bath_trial_is_explicitly_rejected(self):
        m=subset(["R_O_NO_N2"])
        e=_LayerRates(m,295,{},0,"raise",{"temperature_clipping":[]},{},None)
        n=np.ones(len(m.species));n[m.species_index["N2"]]=-1
        with self.assertRaisesRegex(FloatingPointError,"falloff bath"):
            e.evaluate(n)

    def test_temperature_and_input_errors_are_explicit(self):
        with self.assertRaisesRegex(ValueError,"temperature_policy"):
            integrate_chemistry({"O2":[1e20]},[180],{},1)
        with self.assertRaises(ValueError):
            integrate_chemistry({"O2":[-1]},[295],{},1)
        with self.assertRaises(ValueError):
            integrate_chemistry({"O2":[1]},[295],{"invented_J":[1]},1)
        with self.assertRaises(ValueError):
            integrate_chemistry({"O2":[1]},[295],{},-1)

    def test_emission_helper_does_not_advance(self):
        n={"O1S":np.array([3e8])}
        original=copy.deepcopy(n)
        lines=emission_from_concentrations(n,[270])
        np.testing.assert_array_equal(n["O1S"],original["O1S"])
        green=next(l for l in lines if l["name"]=="A_5577")
        self.assertAlmostEqual(green["photons_m3_s"][0],1.26*3e8)


if __name__=="__main__":
    unittest.main()
