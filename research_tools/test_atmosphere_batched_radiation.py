"""Numerically compare distinct implementations on nontrivial transfer cases."""
import unittest
import numpy as np
from labs.concave.advanced import radiation
from labs.concave.advanced import coupled, chemistry, photodata
from research_tools import atmosphere_batched_radiation as fast


class BatchedTests(unittest.TestCase):
    def test_caches_recompute_evolving_absorption(self):
        config=fast.ResearchExperiment(vertical_refinement=1, n_streams=2,
            vertical_profile_policy='conservative',uv_step_nm=20,visible_step_nm=25)
        edges=config.grids()[0]
        waves=np.array([300.,550.,700.])
        reference=photodata.reference_atmosphere(edges,vertical_profile_policy='conservative')
        concentration={k:np.asarray(v).copy() for k,v in reference['concentrations_m3'].items()}
        temperature=np.asarray(reference['T_K']);air=np.asarray(reference['air_number_density_m3'])
        mechanism=chemistry.load_mechanism()
        first=None
        for factor in (1.,.5):
            concentration['O3']*=factor
            args=(config,edges,waves,temperature,air,concentration,np.ones(3),35.,mechanism)
            expected=coupled._radiation_state(*args)[0]
            actual=fast._radiation_state(*args)[0]
            np.testing.assert_allclose(actual['actinic_photon_flux_m2_s_nm'],
                expected['actinic_photon_flux_m2_s_nm'],rtol=3e-12,atol=1.)
            if first is None:
                first=actual['actinic_photon_flux_m2_s_nm'].copy()
            else:
                self.assertGreater(float(np.max(np.abs(actual['actinic_photon_flux_m2_s_nm']/first-1))),.001)
        self.assertTrue(fast._geometry_cache)
        self.assertTrue(any(v.quadratures for v in fast._phase_objects.values()))

    def test_column_equivalence(self):
        rng = np.random.default_rng(20261211)
        original = radiation._solve_wavelength
        for streams in (2, 4, 8):
            for geometry, zenith in (("plane_parallel", 35), ("spherical", 70), ("spherical", 94)):
                for phase in ("isotropic", "rayleigh", "hg", "callable"):
                    edges = np.array([0, 100, 800, 2000, 8000, 25000.])
                    kwargs = dict(z_edges_m=edges, wavelengths_nm=np.array([300., 550., 700.]),
                        solar_irradiance_W_m2_nm=np.array([.5, 1., .8]),
                        absorption_m_inv=10**rng.uniform(-8,-3,(5,3)),
                        scattering_m_inv=10**rng.uniform(-8,-3,(5,3)), solar_zenith_deg=zenith,
                        phase="hg" if phase == "callable" else phase, asymmetry=.61,
                        surface_albedo=.47, emission_photons_m3_s_nm=np.full((5,3),1e9),
                        n_streams=streams, direct_geometry=geometry, max_subdivisions=8)
                    if phase == "callable":
                        kwargs["phase_function"] = lambda cosine, layer, wave: .75*(1+cosine*cosine)
                    expected, actual = radiation.solve_column(**kwargs), fast.solve_column(**kwargs)
                    for key in expected:
                        if isinstance(expected[key], np.ndarray):
                            np.testing.assert_allclose(actual[key],expected[key],rtol=3e-12,atol=1e-12,
                                                       err_msg=f"{streams} {geometry} {phase} {key}")
                    self.assertLess(float(np.max(actual['budget']['diffuse_relative_closure_error'])),1e-10)
        self.assertIs(radiation._solve_wavelength, original)

    def test_expanded_bounds_are_explicit(self):
        self.assertEqual(len(fast.ResearchExperiment(vertical_refinement=32).grids()[0]),609)
        fast.ResearchExperiment(vertical_refinement=64, chemistry_rtol=1e-11).validate()
        for bad in (0, 65, True, 2.5, float('nan')):
            with self.assertRaises(ValueError):
                fast.ResearchExperiment(vertical_refinement=bad).validate()
        with self.assertRaises(ValueError):
            fast.ResearchExperiment(geometry='concave').validate()
        with self.assertRaises(ValueError):
            fast.ResearchExperiment(chemistry_rtol=1e-12).validate()


if __name__ == '__main__':
    unittest.main()
