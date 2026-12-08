"""Actual-data regression for FUV spectral shielding, independent of the ODE.

A coarse transparent endpoint at180.5nm previously supplied interpolated flux
inside the strongly absorbing O2 continuum below175.4nm. Fine quadrature of
sigma*Phi could not recover the missing radiative-transfer structure. This test
uses the measured datasets, exact spherical direct-ray lengths and48-point
vertical integration, then compares the protected transport grids with0.05nm.
It is a direct-beam numerical diagnostic, not validation of unresolved
Schumann–Runge lines, diffuse transfer, or observed630nm brightness.
"""
from __future__ import annotations

from functools import lru_cache
import unittest

import numpy as np
from numpy.polynomial.legendre import leggauss
from numpy.testing import assert_allclose

from . import chemistry, coupled, photodata, radiation
from .settings import Experiment


@lru_cache(maxsize=1)
def uv_shielding_diagnostic():
    configs = {str(step): Experiment.from_dict(dict(case="clear", duration_s=0,
                uv_step_nm=step, visible_step_nm=vis, n_streams=2))
               for step, vis in ((20, 25), (10, 12.5))}
    edges, _ = configs["20"].grids()
    grids = {key: config.grids()[1][config.grids()[1] <= 200] for key, config in configs.items()}
    boundaries = np.array([121.35, 122, 130, 135, 139, 145, 175.4, 177.7, 178.6, 180.2, 183, 193, 195.06, 200])
    waves = np.unique(np.r_[np.arange(120.5, 200.00001, .05), boundaries, *grids.values()])
    atmosphere = photodata.reference_atmosphere(edges)
    concentrations, temperature = atmosphere["concentrations_m3"], atmosphere["T_K"]
    optics = coupled.build_optics(configs["20"], edges, waves, temperature,
                                 atmosphere["air_number_density_m3"], concentrations)
    beta = optics["absorption_m_inv"]+optics["scattering_m_inv"]
    solar = photodata.solar_spectrum(waves)["photon_flux_m2_s_nm"]
    nodes, weights = leggauss(48)
    dz = np.diff(edges)
    positions = ((edges[:-1]+edges[1:])[:, None]/2+dz[:, None]*nodes/2).ravel()
    radius, mu0 = 6371000., np.cos(np.deg2rad(55))
    paths = np.array([[radiation._shell_length(radius+position, mu0, radius+a, radius+b, radius+edges[-1])
                       for a, b in zip(edges[:-1], edges[1:])] for position in positions])
    direct = (np.exp(-paths @ beta)*solar).reshape(len(temperature), 48, -1)
    direct = np.einsum("zqw,q->zw", direct, weights)/2
    sigma = photodata.cross_sections(waves, temperature, species=["O2"], temperature_policy="clip")["O2"]
    yields, _ = photodata.quantum_yields(waves, temperature, temperature_policy="clip", return_diagnostics=True)
    quantum = yields["J_O2_O_O1D"]
    mechanism = chemistry.compile_mechanism()
    excited = mechanism.species_index["O1D"]
    loss = []
    for layer, temp in enumerate(temperature):
        state = np.array([concentrations[species][layer] for species in mechanism.species])
        state[excited] = 1.
        rates = chemistry._LayerRates(mechanism, temp, {}, layer, "clip",
                    {"temperature_clipping": []}, {}, None).evaluate(state)
        loss.append(np.sum(np.maximum(0, -mechanism.stoichiometry[excited])*rates))
    loss = np.asarray(loss)
    einstein = next(reaction["rate"]["A_SI"] for reaction in mechanism.reactions if reaction["id"] == "A_6300")
    factor = dz*concentrations["O2"]*einstein*(-np.expm1(-20*loss))/loss/1e10
    kernel = sigma*quantum*factor[:, None]
    reference = float(np.trapezoid(np.sum(kernel*direct, axis=0), waves))
    reference_j = np.trapezoid(sigma*quantum*direct, waves, axis=1)
    cases = {}
    for label, grid in grids.items():
        sampled = np.array([np.interp(grid, waves, row) for row in direct])
        restored = np.array([np.interp(waves, grid, row) for row in sampled])
        source = float(np.trapezoid(np.sum(kernel*restored, axis=0), waves))
        rates = np.trapezoid(sigma*quantum*restored, waves, axis=1)
        cases[label] = {"weighted_O2_red_source_R": source,
                       "relative_error": abs(source-reference)/reference,
                       "J_O2_O_O1D_s1": rates.tolist(),
                       "transport_wavelengths_nm": grid.tolist()}
    return {"scope": "Fixed initial atmosphere, direct beam only, linear O1D source/loss over20s; no full chemistry or observational validation",
            "reference_spacing_nm": .05, "vertical_gauss_order": 48,
            "reference_weighted_O2_red_source_R": reference,
            "reference_J_O2_O_O1D_s1": reference_j.tolist(),
            "z_centres_m": ((edges[:-1]+edges[1:])/2).tolist(), "cases": cases}


class UVShieldingTests(unittest.TestCase):
    def test_protected_fuv_grid_resolves_the_actual_o2_shielding_transition(self):
        report = uv_shielding_diagnostic()
        for case in report["cases"].values():
            wavelengths = np.asarray(case["transport_wavelengths_nm"])
            protected = wavelengths[(wavelengths >= 130)&(wavelengths <= 181)]
            self.assertLessEqual(np.max(np.diff(protected)), .5+1e-10)
            for boundary in (130, 135, 139, 145, 175.4, 177.7, 178.6, 180.2):
                self.assertTrue(np.any(wavelengths == boundary), boundary)
            self.assertLessEqual(case["relative_error"], .03)

    def test_ui_coarse_uv_choice_cannot_reintroduce_the_fuv_artifact(self):
        cases = uv_shielding_diagnostic()["cases"]
        assert_allclose(cases["20"]["J_O2_O_O1D_s1"], cases["10"]["J_O2_O_O1D_s1"], rtol=2e-12, atol=1e-25)
        assert_allclose(cases["20"]["weighted_O2_red_source_R"], cases["10"]["weighted_O2_red_source_R"], rtol=2e-12)


if __name__ == "__main__":
    unittest.main()
