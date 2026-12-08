"""Dimensional, temperature-domain and spectral-quadrature regression checks."""
import json
import unittest

import numpy as np

from .photodata import (
    C_LIGHT, DATA, H_PLANCK, PHOTOLYSIS_CHANNELS, PhotodataDomainError,
    absorption_coefficients, cross_sections, integrate_photolysis,
    photolysis_rates, quantum_yields, reference_atmosphere, solar_spectrum,
)


class PhotonIntegralTests(unittest.TestCase):
    def test_constant_integrand_has_correct_units_without_cosine(self):
        w=np.array([200.,225.,300.])
        # sigma=2e-22 m2; yield .5; F=3e16 photons/m2/s/nm; band=100nm.
        j=integrate_photolysis(w,np.full(3,2e-22),np.full(3,.5),np.full(3,3e16))
        self.assertAlmostEqual(float(j),3e-4,places=16)
        self.assertEqual(float(integrate_photolysis(w,np.ones(3),np.ones(3),np.zeros(3))),0)

    def test_absorption_is_number_density_times_cross_section(self):
        w=np.arange(250,401,1.)
        sigma=cross_sections(w,[270],species=["NO2"])["NO2"]
        beta=absorption_coefficients(w,[270],{"NO2":np.array([2e15])})
        np.testing.assert_allclose(beta,2e15*sigma,rtol=1e-15)
        beta2=absorption_coefficients(w,[270],{"NO2":np.array([4e15])})
        np.testing.assert_allclose(beta2,2*beta)
        self.assertLess(float(sigma.max()),1e-20)

    def test_solar_energy_to_photon_conversion_and_coverage(self):
        w=np.array([121.6,150.,300.,550.,830.])
        sun=solar_spectrum(w)
        np.testing.assert_allclose(sun["photon_flux_m2_s_nm"]*H_PLANCK*C_LIGHT/(w*1e-9),sun["solar_irradiance_W_m2_nm"])
        farther=solar_spectrum(w,distance_AU=2)
        np.testing.assert_allclose(farther["solar_irradiance_W_m2_nm"],sun["solar_irradiance_W_m2_nm"]/4)
        with self.assertRaises(PhotodataDomainError):solar_spectrum([10,100])

    def test_zero_actinic_flux_has_no_photochemistry(self):
        w=np.arange(150,831,2.)
        rates=photolysis_rates(w,[270],np.zeros((1,len(w))))
        self.assertEqual(set(rates),set(PHOTOLYSIS_CHANNELS))
        self.assertTrue(all(np.all(v==0) for v in rates.values()))


class DataDomainTests(unittest.TestCase):
    def test_strict_temperature_and_explicit_clip(self):
        w=np.arange(250,351,1.)
        with self.assertRaises(PhotodataDomainError):cross_sections(w,[150],species=["O3"])
        cold,d=cross_sections(w,[150],species=["O3"],temperature_policy="clip",return_diagnostics=True)
        boundary=cross_sections(w,[218],species=["O3"])
        np.testing.assert_array_equal(cold["O3"],boundary["O3"])
        self.assertTrue(d["temperature_clipping"])
        self.assertEqual(d["temperature_clipping"][0]["requested_T_K"],[150.])

    def test_yields_respect_branching(self):
        w=np.array([121.4,121.6,130.,135.,140.,150.,175.4,200.,300.,310.,340.,500.])
        q,d=quantum_yields(w,[270],return_diagnostics=True)
        self.assertTrue(all(np.all((v>=0)&(v<=1)) for v in q.values()))
        np.testing.assert_allclose(q["J_O3_O2_O1D"]+q["J_O3_O2_O"],1)
        np.testing.assert_allclose(q["J_H2O_H_OH"]+q["J_H2O_H2_O1D"]+q["J_H2O_2H_O"],1)
        self.assertEqual(q["J_O2_O_O1D"][0,5],1)
        self.assertAlmostEqual(q["J_O2_O_O1D"][0,1],.44)

    def test_hno3_uses_exponential_temperature_parameter_not_sigma(self):
        w=np.array([300.,302.])
        cold=cross_sections(w,[250],species=["HNO3"])["HNO3"]
        warm=cross_sections(w,[298],species=["HNO3"])["HNO3"]
        # Burkholder 1993 B(300nm)=3.1e-3 K-1, source table.
        self.assertAlmostEqual(cold[0,0]/warm[0,0],np.exp(.0031*(250-298)),places=12)
        self.assertLess(warm.max(),1e-20)

    def test_reference_profile_has_units_bounds_and_explicit_initial_state(self):
        r=reference_atmosphere([0,1000,20000,60000,100000])
        n=sum(r["concentrations_m3"].values())
        np.testing.assert_allclose(n,r["air_number_density_m3"],rtol=1e-14)
        self.assertGreater(r["air_number_density_m3"][0],1e25)
        self.assertTrue(np.all(r["concentrations_m3"]["O1S"]==0))
        # Regression for a real upstream header error: the ninth column is
        # 0.32 ppmv N2O, not 320 ppbv NO2.
        self.assertAlmostEqual(r["concentrations_m3"]["N2O"][0]/r["air_number_density_m3"][0],3.2e-7,delta=1e-12)
        self.assertTrue(np.all(r["concentrations_m3"]["NO2"]==0))
        self.assertIn("ninth-column",r["diagnostics"]["upstream_column_correction"]["correction"])
        self.assertIn("not a measured",r["diagnostics"]["interpretation"])
        with self.assertRaises(ValueError):reference_atmosphere([0,120000])

    def test_pinned_source_hashes_and_license_present(self):
        provenance=json.loads((DATA/"source-provenance.json").read_text())
        self.assertEqual(provenance["revision"],"2b4367ea88aebf3234f3cdaac741e930f61946ad")
        self.assertGreaterEqual(len(provenance["source_files"]),30)
        for source in provenance["source_files"].values():
            self.assertRegex(source["sha256"],r"^[0-9a-f]{64}$")
        self.assertIn("Apache License",(DATA/"NCAR_TUV_LICENSE.txt").read_text())


class SpectralResolutionTests(unittest.TestCase):
    def test_refined_quadrature_against_independent_fine_grid(self):
        # A smooth supplied flux makes this a quadrature test, not a claim that
        # coarse radiation can resolve Fraunhofer/Schumann–Runge structure.
        coarse=np.arange(150,831,10.)
        fine=np.arange(150,830.0001,.05)
        flux=lambda w:1e16*(1+.1*np.sin(w/70))
        jc,d=photolysis_rates(coarse,[270],flux(coarse)[None,:],return_diagnostics=True)
        jf=photolysis_rates(fine,[270],np.interp(fine,coarse,flux(coarse))[None,:],refine=False)
        for key in ["J_O3_O2_O1D","J_NO2_NO_O","J_HNO3_OH_NO2"]:
            np.testing.assert_allclose(jc[key],jf[key],rtol=.015)
        self.assertGreater(d["spectral_grid"]["max_coarse_relative_difference"],.001)
        self.assertTrue(d["spectral_grid"]["needs_finer_input_spectrum"])


if __name__=="__main__":
    unittest.main()
