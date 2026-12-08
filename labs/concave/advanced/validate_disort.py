"""Reproducible independent comparison against PythonicDISORT 1.9.

Run: python -m labs.concave.advanced.validate_disort --output PATH
Optional validation dependency: PythonicDISORT==1.9. It is not imported by the
application. Reference: Ho (2024), doi:10.21105/joss.06442. This validates only
scalar plane-parallel transfer for the specified cases, not spherical geometry,
photochemical kinetics, heterogeneous clouds or vector/polarised transport.
"""
from __future__ import annotations

import argparse
import importlib.metadata
import json
from pathlib import Path

import numpy as np
import scipy

from .radiation import LIGHT_SPEED, PLANCK, solve_column


CASES = [
    dict(name="pure_absorption", tau=[1.3], omega=[0], phase="isotropic", mu0=.5, albedo=0),
    dict(name="isotropic_multiple_scattering", tau=[1], omega=[.9], phase="isotropic", mu0=.8, albedo=0),
    dict(name="nearly_conservative_rayleigh_reflecting_ground", tau=[3], omega=[.999], phase="rayleigh", mu0=.35, albedo=.2),
    dict(name="layered_rayleigh_reflecting_ground", tau=[.2, .8, 2], omega=[.95, .7, .999], phase="rayleigh", mu0=.65, albedo=.6),
    dict(name="moderate_forward_hg", tau=[1.5], omega=[.95], phase="hg", g=.6, mu0=.6, albedo=.1),
]


def reference_solution(case, n_streams=64):
    import PythonicDISORT

    dtau, omega = np.array(case["tau"]), np.array(case["omega"])
    edges = np.r_[0, np.cumsum(dtau)]
    if case["phase"] == "hg":
        moments = case["g"]**np.arange(n_streams)
    elif case["phase"] == "rayleigh":
        moments = np.array([1., 0, .1])
    else:
        moments = np.array([1.])
    mu, upward, downward, u0 = PythonicDISORT.pydisort(
        edges[1:], omega, n_streams, np.tile(moments, (len(dtau), 1)),
        case["mu0"], 1., 0., NLeg=len(moments), only_flux=True,
        BDRF_Fourier_modes=[case["albedo"]])
    # Version 1.9's True requests an analytic tau antiderivative. It has a
    # different argument name from the unreleased 2.0 documentation.
    act_up, act_down = PythonicDISORT.subroutines.generate_diff_act_flux_funcs(u0)
    # Each layer has its own integration constant: subtract antiderivatives
    # within the SAME layer, not across the boundary's two one-sided values.
    lower = np.nextafter(edges[:-1], np.inf)
    upper = np.nextafter(edges[1:], -np.inf)
    diffuse_mean = (act_up(upper, True)-act_up(lower, True)
                    +act_down(upper, True)-act_down(lower, True))/dtau
    direct_mean = case["mu0"]*(np.exp(-edges[:-1]/case["mu0"])-np.exp(-edges[1:]/case["mu0"]))/dtau
    return {"down_W_m2_nm": np.sum(downward(edges), axis=0)[::-1],
            "up_W_m2_nm": np.asarray(upward(edges))[::-1],
            "actinic_W_m2_nm": (diffuse_mean+direct_mean)[::-1],
            "n_streams": n_streams}


def validate():
    version = importlib.metadata.version("PythonicDISORT")
    if version != "1.9":
        raise RuntimeError(f"This reproducibility adapter requires PythonicDISORT==1.9, found {version}")
    report = {"reference": {"package": "PythonicDISORT", "version": version,
                            "doi": "10.21105/joss.06442", "n_streams": 64},
              "environment": {"numpy": np.__version__, "scipy": scipy.__version__},
              "scope": "Independent scalar plane-parallel flux and layer-mean actinic comparison; no pseudo-spherical, vector or chemistry validation implied",
              "solar_normal_irradiance_W_m2_nm": 1., "wavelength_nm": 550.,
              "case_order": "Input optical depths and single scattering albedos top to bottom; result arrays bottom to top",
              "acceptance": {"finest_max_flux_error_divided_by_incident_horizontal": 5e-4,
                             "finest_max_layer_actinic_relative_error": 2e-3},
              "cases": []}
    passed = True
    for case in CASES:
        ref = reference_solution(case)
        # 32→64-stream reference refinement is itself checked, so matching an
        # under-resolved reference cannot be mistaken for angular convergence.
        ref32 = reference_solution(case, 32)
        entry = {"input": case, "reference": ref,
                 "reference_32_to_64_max_actinic_relative_change": float(np.max(np.abs(ref32["actinic_W_m2_nm"]-ref["actinic_W_m2_nm"])/np.maximum(1e-12, ref["actinic_W_m2_nm"]))),
                 "refinements": []}
        for streams, target in ((8, .5), (16, .1), (32, .01)):
            tau, omega = np.array(case["tau"])[::-1], np.array(case["omega"])[::-1]
            r = solve_column(z_edges_m=np.arange(len(tau)+1)*1000,
                             wavelengths_nm=[550], solar_irradiance_W_m2_nm=[1],
                             absorption_m_inv=(tau*(1-omega)/1000)[:, None],
                             scattering_m_inv=(tau*omega/1000)[:, None],
                             solar_zenith_deg=np.degrees(np.arccos(case["mu0"])),
                             phase=case["phase"], asymmetry=case.get("g", 0),
                             surface_albedo=case["albedo"], n_streams=streams,
                             max_layer_optical_depth=target, max_subdivisions=512)
            actinic = r["actinic_photon_flux_m2_s_nm"][:, 0]*PLANCK*LIGHT_SPEED/(550e-9)
            flux_error = max(np.max(np.abs(r["down_flux_W_m2_nm"][:, 0]-ref["down_W_m2_nm"])),
                             np.max(np.abs(r["up_flux_W_m2_nm"][:, 0]-ref["up_W_m2_nm"]))) / case["mu0"]
            actinic_error = np.max(np.abs(actinic-ref["actinic_W_m2_nm"])/np.maximum(ref["actinic_W_m2_nm"], 1e-12))
            entry["refinements"].append({"n_streams": streams, "target_sub_layer_tau": target,
                                         "down_W_m2_nm": r["down_flux_W_m2_nm"][:, 0],
                                         "up_W_m2_nm": r["up_flux_W_m2_nm"][:, 0],
                                         "actinic_W_m2_nm": actinic,
                                         "max_flux_error_divided_by_incident_horizontal": float(flux_error),
                                         "max_layer_actinic_relative_error": float(actinic_error),
                                         "energy_closure_W_m2_nm": float(r["budget"]["plane_parallel_closure_error"][0])})
        finest = entry["refinements"][-1]
        entry["passed"] = (finest["max_flux_error_divided_by_incident_horizontal"] <= 5e-4
                           and finest["max_layer_actinic_relative_error"] <= 2e-3
                           and entry["reference_32_to_64_max_actinic_relative_change"] <= 2e-4)
        passed &= entry["passed"]
        report["cases"].append(entry)
    report["passed"] = bool(passed)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = validate()
    payload = json.dumps(report, indent=2, default=lambda value: value.tolist())+"\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload)
    else:
        print(payload)
    for case in report["cases"]:
        fine = case["refinements"][-1]
        print(f'{case["input"]["name"]}: flux {fine["max_flux_error_divided_by_incident_horizontal"]:.3g}, actinic {fine["max_layer_actinic_relative_error"]:.3g}, passed={case["passed"]}')
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
