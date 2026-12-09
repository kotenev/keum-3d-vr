"""Analytic kinetics and conservation for the explicitly limited carbon box."""
import math
from copy import deepcopy
import unittest
import numpy as np
from labs.concave.advanced import chemistry
from . import atmosphere_v22_carbon as carbon


class CarbonTests(unittest.TestCase):
    def test_all_equations_conserve_carbon_and_other_nuclei(self):
        m=chemistry.compile_mechanism(carbon.build_mechanism())
        self.assertEqual(len(m.species),29);self.assertEqual(len(m.reactions),81)
        np.testing.assert_array_equal(m.element_matrix@m.stoichiometry,0)

    def test_bimolecular_solution_matches_independent_closed_form(self):
        raw=carbon.build_mechanism();raw['reactions']=[raw['reactions'][-6]]
        a0=1e16;t=1000.;k=1.85e-18*math.exp(-1690/298)
        result=chemistry.integrate_chemistry({'CH4':[a0],'OH':[a0]},[298],{},t,
                                           mechanism=raw,rtol=1e-8)
        expected=a0/(1+k*a0*t)
        self.assertLess(abs(result['concentrations_m3']['CH4'][0]/expected-1),2e-7)
        self.assertAlmostEqual(result['concentrations_m3']['CH3'][0]/(a0-expected),1,places=5)

    def test_source_si_values_match_independent_298_kelvin_rates(self):
        values={r['id']:chemistry._arr(r['rate'],298.) for r in carbon.extension_reactions() if r['kind']=='arrhenius'}
        # Rounded independent preferred values at 298 K, not copied SI constants.
        for name,value in [('C_OH_CH4',6.4e-21),('C_CH3O2_NO',7.7e-18),
                           ('C_CH3O_O2',1.9e-21),('C_OH_HCHO',8.5e-18),('C_HCO_O2',5.1e-18)]:
            self.assertLess(abs(values[name]/value-1),.015)
        r=carbon.extension_reactions()[1]
        self.assertEqual(r['collider'],'N2');self.assertAlmostEqual(r['low_rate']['A_SI']/1e-42,1)
        self.assertAlmostEqual(r['high_rate']['A_SI']/1.8e-18,1)

    def test_actual_box_retains_carbon_and_changes_methane_without_input_mutation(self):
        initial={'CH4':[4e19],'OH':[1e12],'NO':[2e16],'N2':[1.9e25],'O2':[5e24],'H2O':[2.5e23]}
        saved=deepcopy(initial);result=carbon.box(initial,298.,20.)
        self.assertEqual(initial,saved)
        final=result['concentrations_m3'];self.assertLess(final['CH4'][0],initial['CH4'][0])
        self.assertGreater(final['HCHO'][0],0)
        total=sum(final[s][0] for s in carbon.CARBON_SPECIES)
        self.assertLess(abs(total/initial['CH4'][0]-1),1e-10)
        self.assertEqual(result['diagnostics']['temperature_clipping'],[])

    def test_source_domain_and_boolean_values_are_rejected(self):
        for t in (289.,301.,True,float('nan')):
            with self.assertRaises(ValueError):carbon.box({'CH4':[1.]},t,1.)
        for duration in (-1.,3601.,True,float('inf')):
            with self.assertRaises(ValueError):carbon.box({'CH4':[1.]},298.,duration)

if __name__=='__main__':unittest.main()
