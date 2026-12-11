import unittest
import numpy as np
from labs.concave.advanced import radiation
from research_tools import atmosphere_grouped_radiation as grouped
from research_tools import test_atmosphere_batched_radiation as existing

class GroupedTests(existing.BatchedTests):
    def test_grouped_equivalence(self):
        rng=np.random.default_rng(42)
        for streams in (2,4,8):
            for zenith in (0.,55.,91.,100.,180.):
                edges=np.array([0.,400.,2000.,18000.,45000.,100000.])
                waves=np.linspace(200,800,7)
                kwargs=dict(z_edges_m=edges,wavelengths_nm=waves,
                    solar_irradiance_W_m2_nm=np.linspace(.1,1,7),
                    absorption_m_inv=10**rng.uniform(-8,-4,(5,7)),
                    scattering_m_inv=10**rng.uniform(-8,-4,(5,7)),
                    solar_zenith_deg=zenith,n_streams=streams,direct_geometry='spherical',
                    surface_albedo=.3,phase='rayleigh',max_subdivisions=8,
                    emission_photons_m3_s_nm=np.full((5,7),1e8))
                old=radiation.solve_column(**kwargs);new=grouped.solve_column(**kwargs)
                for key in old:
                    if isinstance(old[key],np.ndarray):
                        np.testing.assert_allclose(new[key],old[key],rtol=3e-12,atol=1e-12,err_msg=key)

    def test_blocked_multiband_geometry(self):
        edges=np.linspace(0,100000,77);points=np.linspace(0,100000,2049)
        beta=np.full((76,3),1e-5)*np.array([.1,1,2])
        for zenith in (0,35,90,94,180):
            np.testing.assert_allclose(grouped.spherical_direct_transmittance(points,edges,beta,zenith),
                radiation.spherical_direct_transmittance(points,edges,beta,zenith),rtol=3e-12,atol=1e-15)

if __name__=='__main__':unittest.main()
