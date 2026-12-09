"""Pinned laboratory photodata in SI units, with explicit domain diagnostics.

No network or NetCDF reader is needed at runtime. The data are a compact
conversion of NCAR TUV-x, not a replacement for TUV's Schumann–Runge band
solver. See data/source-provenance.json and NCAR_TUV_LICENSE.txt.

Actinic flux is the integral over solid angle, in photons m-2 s-1 nm-1;
there is deliberately no solar-zenith cosine in the photolysis integral.
"""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import warnings

import numpy as np

H_PLANCK = 6.62607015e-34
C_LIGHT = 299792458.0
K_BOLTZMANN = 1.380649e-23
DATA = Path(__file__).with_name("data")

PHOTOLYSIS_CHANNELS = {
    "J_O2_O_O": "O2", "J_O2_O_O1D": "O2",
    "J_O3_O2_O1D": "O3", "J_O3_O2_O": "O3",
    "J_NO2_NO_O": "NO2", "J_NO3_NO_O2": "NO3", "J_NO3_NO2_O": "NO3",
    "J_H2O_H_OH": "H2O", "J_H2O_H2_O1D": "H2O", "J_H2O_2H_O": "H2O",
    "J_H2O2_2OH": "H2O2", "J_HO2_OH_O": "HO2", "J_HONO_OH_NO": "HONO",
    "J_HNO3_OH_NO2": "HNO3", "J_HO2NO2_HO2_NO2": "HO2NO2",
    "J_N2O_N2_O1D": "N2O", "J_N2O5_NO2_NO3": "N2O5",
}


class PhotodataDomainError(ValueError):
    """Requested conditions exceed a measured or parameterized data domain."""


@lru_cache(maxsize=4)
def _read(name):
    return json.loads((DATA / name).read_text())


def _wave(wavelengths_nm):
    w = np.asarray(wavelengths_nm, dtype=float)
    if w.ndim != 1 or len(w) < 2 or not np.isfinite(w).all() or np.any(w <= 0) or np.any(np.diff(w) <= 0):
        raise ValueError("wavelengths_nm must be a finite, positive, strictly ascending 1D grid of at least two points")
    return w


def _temperatures(T_K):
    t = np.atleast_1d(np.asarray(T_K, dtype=float))
    if t.ndim != 1 or not np.isfinite(t).all() or np.any(t <= 0):
        raise ValueError("T_K must be a finite positive 1D array")
    return t


def _temperature(t, limits, policy, key, diagnostics):
    if policy not in ("raise", "clip"):
        raise ValueError("temperature_policy must be 'raise' or 'clip'")
    if limits is None:
        return t
    lo, hi = limits
    bad = (t < lo) | (t > hi)
    if bad.any():
        entry = {"dataset": key, "valid_T_K": [float(lo), float(hi)], "layer_indices": np.flatnonzero(bad).tolist(),
                 "requested_T_K": t[bad].tolist(), "policy": policy}
        if policy == "raise":
            raise PhotodataDomainError(f"{key}: T outside [{lo}, {hi}] K; explicitly choose temperature_policy='clip' to use endpoint values")
        diagnostics["temperature_clipping"].append(entry)
    return np.clip(t, lo, hi)


def _diag():
    return {"temperature_clipping": [], "approximations": [], "coverage": [],
            "upstream_revision": "2b4367ea88aebf3234f3cdaac741e930f61946ad"}


def _finish(result, diagnostics, return_diagnostics):
    if return_diagnostics:
        return result, diagnostics
    if diagnostics["temperature_clipping"]:
        warnings.warn(f"Photodata temperature clipped in {len(diagnostics['temperature_clipping'])} data sets; request return_diagnostics=True for affected layers", RuntimeWarning, stacklevel=3)
    return result


def _table(name, w, t, diagnostics, policy, *, left=0., right=0., parameter=0, scale=1e-4):
    tab = _read("photochemical_spectra.json")["tables"][name]
    x = np.asarray(tab["wavelengths_nm"])
    a = np.asarray(tab["parameters"])
    temps = np.asarray(tab["temperature_K"])
    diagnostics["coverage"].append({"dataset": name, "wavelength_nm": [float(x[0]), float(x[-1])], "outside_policy": "zero unless explicitly documented quantum-yield boundary"})
    if temps.size > 1:
        tt = _temperature(t, (temps[0], temps[-1]), policy, name, diagnostics)
        rows = np.array([np.interp(w, x, row, left=left, right=right) for row in a])
        upper = np.searchsorted(temps, tt, side="right").clip(1, len(temps)-1)
        lower = upper - 1
        f = ((tt-temps[lower])/(temps[upper]-temps[lower]))[:, None]
        return scale * (rows[lower]*(1-f)+rows[upper]*f)
    row = np.interp(w, x, a[parameter], left=left, right=right)
    if scale == 1e-4:
        diagnostics["approximations"].append(f"{name}: fixed reference cross section; temperature dependence not measured/represented outside its listed parameterization")
    return np.broadcast_to(row*scale, (len(t), len(w))).copy()


def cross_sections(wavelengths_nm, T_K, *, species=None, temperature_policy="raise", return_diagnostics=False):
    """Return species -> sigma[Nz,Nlambda] in m2 molecule-1.

    Outside each tabulated wavelength range the coefficient is zero, meaning
    missing/unrepresented absorption, not evidence that the gas is transparent.
    The diagnostics identify these ranges and every clipped temperature.
    """
    w, t, d = _wave(wavelengths_nm), _temperatures(T_K), _diag()
    if temperature_policy not in ("raise", "clip"):
        raise ValueError("temperature_policy must be 'raise' or 'clip'")
    requested = set(PHOTOLYSIS_CHANNELS.values()) if species is None else set(species)
    out = {}
    simple = {"O2":"O2_1", "HO2":"HO2_1", "HONO":"HNO2_1", "HO2NO2":"HNO4_1", "NO3":"NO3_1", "NO2":"NO2_1"}
    for gas, tab in simple.items():
        if gas in requested:
            out[gas] = _table(tab, w, t, d, temperature_policy)
    if "O2" in requested:
        d["approximations"].append("O2 is the tabulated broad-band absorption approximation: unresolved Schumann–Runge lines and their column-dependent self-shielding are not represented")
    if "NO3" in requested:
        d["approximations"].append("NO3 absorption uses NCAR's fixed JPL2011 spectrum; measured peak temperature correction is not applied to the entire spectrum")
    if "O3" in requested:
        out["O3"] = np.zeros((len(t), len(w)))
        # Boundaries transformed consistently with the original TUV air/vacuum convention.
        for name, lo, hi in [("O3_3", 0, 185.06), ("O3_4", 185.06, 195.06),
                             ("O3_2", 195.06, 345.1), ("O3_1", 345.1, np.inf)]:
            mask = (w >= lo) & (w < hi)
            if mask.any():
                out["O3"][:, mask] = _table(name, w[mask], t, d, temperature_policy)
        d["approximations"].append("O3 195–345 nm retained as 0.1 nm bin means; visible spectrum as 0.25 nm bin means; visible temperature dependence held at 295 K")
    if "H2O" in requested:
        out["H2O"] = np.zeros((len(t), len(w)))
        for name, lo, hi in [("H2O_1", 0, 183), ("H2O_2", 183, 193), ("H2O_3", 193, np.inf)]:
            mask = (w >= lo) & (w < hi)
            if mask.any():
                out["H2O"][:, mask] = _table(name, w[mask], t, d, temperature_policy)
    if "H2O2" in requested:
        sigma = _table("H2O2_1", w, t, d, temperature_policy)
        mask = (w >= 260) & (w < 350)
        if mask.any():
            tt = _temperature(t, (200, 400), temperature_policy, "H2O2 JPL94 polynomial", d)
            a = [6.4761e4,-9.2170972e2,4.535649,-4.4589016e-3,-4.035101e-5,1.6878206e-7,-2.652014e-10,1.5534675e-13]
            b = [6.8123e3,-5.1351e1,1.1522e-1,-3.0493e-5,-1.0924e-7]
            chi = (1/(1+np.exp(-1265/tt)))[:, None]
            sigma[:, mask] = (chi*np.polynomial.polynomial.polyval(w[mask], a)+(1-chi)*np.polynomial.polynomial.polyval(w[mask], b))*1e-25
        out["H2O2"] = np.maximum(sigma, 0)
    if "HNO3" in requested:
        # Laboratory range: Burkholder et al. 1993, 240–360 K.
        tt = _temperature(t, (240, 360), temperature_policy, "HNO3 Burkholder1993", d)
        a = _table("HNO3_1", w, tt, d, temperature_policy)
        b = _table("HNO3_1", w, tt, d, temperature_policy, parameter=1, scale=1)
        out["HNO3"] = a*np.exp(b*(tt[:, None]-298))
    if "N2O5" in requested:
        tt = _temperature(t, (233, 295), temperature_policy, "N2O5 JPL2011", d)
        a = _table("N2O5_1", w, tt, d, temperature_policy)
        b = _table("N2O5_2", w, tt, d, temperature_policy, scale=1)
        out["N2O5"] = a*10**(1000*b*(300-tt[:, None])/(300*tt[:, None]))
    if "N2O" in requested:
        tt = _temperature(t, (194, 320), temperature_policy, "N2O NCAR/JPL parameterization", d)
        out["N2O"] = np.zeros((len(t), len(w)))
        mask = (w >= 173) & (w <= 240)
        a = np.polynomial.polynomial.polyval(w[mask], [68.21023,-4.071805,4.301146e-2,-1.777846e-4,2.520672e-7])
        b = np.polynomial.polynomial.polyval(w[mask], [123.4014,-2.116255,1.111572e-2,-1.881058e-5])
        out["N2O"][:, mask] = np.exp(a+(tt[:, None]-300)*np.exp(b))*1e-4
        d["coverage"].append({"dataset":"N2O parameterization", "wavelength_nm":[173,240], "outside_policy":"zero"})
    if any(not np.isfinite(v).all() or (v < 0).any() for v in out.values()):
        raise FloatingPointError("Invalid cross section from photodata")
    return _finish(out, d, return_diagnostics)


def quantum_yields(wavelengths_nm, T_K, *, temperature_policy="raise", return_diagnostics=False):
    """Branch-specific, dimensionless yields, never exceeding one."""
    w, t, d = _wave(wavelengths_nm), _temperatures(T_K), _diag()
    out = {k:np.ones((len(t),len(w))) for k in PHOTOLYSIS_CHANNELS}
    tt = _temperature(t, (200, 320), temperature_policy, "O3 Matsumi2002 quantum yield", d)
    q = np.zeros((len(t),len(w)))
    q[:, w <= 305] = .9
    q[:, (w > 328) & (w <= 340)] = .08
    mask = (w > 305) & (w <= 328)
    if mask.any():
        x = w[mask][None,:]
        q2 = np.exp(-825.518/(.695*tt))[:,None]
        t300 = tt[:,None]/300
        q[:,mask] = .0765+.8036/(1+q2)*np.exp(-((304.225-x)/5.576)**4)+8.9061*t300**2*q2/(1+q2)*np.exp(-((314.957-x)/6.601)**2)+.1192*t300**1.5*np.exp(-((310.737-x)/2.187)**2)
    out["J_O3_O2_O1D"], out["J_O3_O2_O"] = q, 1-q
    out["J_NO2_NO_O"] = _table("qy_NO2_1",w,t,d,temperature_policy,left=1,scale=1)
    out["J_NO3_NO_O2"] = _table("qy_NO3-NO+O2_1",w,t,d,temperature_policy,scale=1)
    out["J_NO3_NO2_O"] = _table("qy_NO3-NO2+O(3P)_1",w,t,d,temperature_policy,left=1,scale=1)
    for key, name in [("J_H2O_H_OH","qy_H2O_H_OH"),("J_H2O_H2_O1D","qy_H2O_H2_O1D"),("J_H2O_2H_O","qy_H2O_2H_O3P")]:
        out[key] = _table(name,w,t,d,temperature_policy,scale=1)
    out["J_HO2_OH_O"][:] = np.clip((1+14*(w-193)/55)/15,0,1)
    # Nee & Lee 1997: unit O(1D) yield 139–175 nm. The small hot-band
    # contributions and far-UV intervals use Table 2, DOI 10.1029/2023JD040610.
    o1d = np.zeros_like(q)
    o1d[:,(w >= 139)&(w < 175.4)] = 1
    o1d[:,(w >= 130)&(w < 135)] = .39
    o1d[:,(w >= 135)&(w < 139)] = .78
    o1d[:,(w >= 121.35)&(w <= 122)] = .44
    tt2 = _temperature(t, (150,300), temperature_policy, "O2 hot-band branching Table2 2024", d)
    for lo,hi,values in [(175.4,177.7,[.074,.130,.189,.247]),(177.7,178.6,[.005,.008,.015,.029]),(178.6,180.2,[.003,.003,.004,.007])]:
        o1d[:,(w>=lo)&(w<hi)] = np.interp(tt2,[150,200,250,300],values)[:,None]
    covered = ((w>=130)&(w<=242.3))|((w>=121.35)&(w<=122))
    out["J_O2_O_O1D"] = o1d
    out["J_O2_O_O"] = np.where(covered[None,:],1-o1d,0)
    if np.any((w < 130)&~((w>=121.35)&(w<=122))):
        d["approximations"].append("O2 photodissociation yields outside the Lyman-alpha band below 130 nm are not provided; those photons can absorb but do not produce modeled O2 photolysis")
    d["approximations"].append("O2 branching uses evaluated interval averages; no O1S direct photodissociation branch or photoionization is invented")
    d["sources"] = ["10.1029/2001JD000510", "10.1021/jp970439m", "10.1029/2023JD040610", "NCAR TUV-x pinned quantum-yield tables"]
    if any((v < -1e-12).any() or (v > 1+1e-12).any() for v in out.values()):
        raise FloatingPointError("Unphysical quantum yield")
    return _finish(out,d,return_diagnostics)


def absorption_coefficients(wavelengths_nm, T_K, concentrations_m3, *, temperature_policy="raise", return_diagnostics=False):
    """Sum n*sigma in m-1. Unsupported species are explicitly reported."""
    w,t = _wave(wavelengths_nm),_temperatures(T_K)
    sigma,d = cross_sections(w,t,species=list(concentrations_m3),temperature_policy=temperature_policy,return_diagnostics=True)
    beta = np.zeros((len(t),len(w)))
    for gas, value in concentrations_m3.items():
        n = np.asarray(value,dtype=float)
        if n.shape != t.shape or not np.isfinite(n).all() or np.any(n<0):
            raise ValueError(f"Invalid concentrations_m3[{gas!r}]")
        if gas in sigma:
            beta += n[:,None]*sigma[gas]
    d["species_without_absorption_data"] = [s for s in concentrations_m3 if s not in sigma]
    return _finish(beta,d,return_diagnostics)


def integrate_photolysis(wavelengths_nm, cross_section_m2, quantum_yield, actinic_photon_flux_m2_s_nm):
    """The SI photon integral J = integral sigma*Phi*F d(lambda_nm)."""
    w = _wave(wavelengths_nm)
    arrays = [np.asarray(v,dtype=float) for v in (cross_section_m2,quantum_yield,actinic_photon_flux_m2_s_nm)]
    if any(v.shape[-1] != len(w) or not np.isfinite(v).all() or np.any(v<0) for v in arrays):
        raise ValueError("Photolysis integrand must be finite, nonnegative and match wavelength grid")
    return np.trapezoid(arrays[0]*arrays[1]*arrays[2],w,axis=-1)


def photolysis_rates(wavelengths_nm, T_K, actinic_photon_flux_m2_s_nm, *, temperature_policy="raise", return_diagnostics=False, refine=True, discontinuity_policy="legacy"):
    """Compute branch-specific J[s-1], with a quadrature-resolution diagnostic.

    Refinement resolves sigma and Phi on a <=0.25 nm integration grid while
    linearly interpolating the supplied actinic spectrum. It cannot restore
    solar lines, clouds or absorption structure absent from the input spectrum.
    """
    w,t = _wave(wavelengths_nm),_temperatures(T_K)
    if discontinuity_policy not in {"legacy", "one_sided"}:
        raise ValueError("discontinuity_policy must be legacy or one_sided")
    flux = np.asarray(actinic_photon_flux_m2_s_nm,dtype=float)
    if flux.shape != (len(t),len(w)) or not np.isfinite(flux).all() or (flux<0).any():
        raise ValueError("actinic photon flux must have shape (Nz,Nlambda) and be finite/nonnegative")
    sig,d = cross_sections(w,t,temperature_policy=temperature_policy,return_diagnostics=True)
    q,qd = quantum_yields(w,t,temperature_policy=temperature_policy,return_diagnostics=True)
    for key in ("temperature_clipping","approximations","coverage"):
        d[key].extend(qd[key])
    coarse = {k:integrate_photolysis(w,sig[s],q[k],flux) for k,s in PHOTOLYSIS_CHANNELS.items()}
    result = coarse
    if refine:
        dense = np.arange(w[0],w[-1],.25)
        ly = np.arange(max(w[0],121.3),min(w[-1],122.05),.025)
        boundaries = np.array([130,135,139,145,175.4,177.7,178.6,180.2,183,193,195.06,242.3,260,305,328,340,345.1,350,398,422,585,640])
        if discontinuity_policy == "one_sided":
            from .spectral import BREAKPOINTS_NM
            boundaries = np.unique(np.r_[boundaries, BREAKPOINTS_NM])
            boundaries = np.r_[np.nextafter(boundaries, -np.inf), boundaries,
                               np.nextafter(boundaries, np.inf)]
        wf = np.unique(np.r_[w,dense,ly,boundaries[(boundaries>w[0])&(boundaries<w[-1])]])
        sf,_ = cross_sections(wf,t,temperature_policy=temperature_policy,return_diagnostics=True)
        qf,_ = quantum_yields(wf,t,temperature_policy=temperature_policy,return_diagnostics=True)
        ff = np.array([np.interp(wf,w,row) for row in flux])
        result = {k:integrate_photolysis(wf,sf[s],qf[k],ff) for k,s in PHOTOLYSIS_CHANNELS.items()}
    relative = {k:float(np.max(np.abs(coarse[k]-result[k])/np.maximum(result[k],1e-30))) for k in result}
    d["spectral_grid"] = {"input_points":len(w),"max_spacing_nm":float(np.max(np.diff(w))),"refined_quadrature":bool(refine),
        "discontinuity_policy":discontinuity_policy,
        "coarse_relative_difference_by_channel":relative,"max_coarse_relative_difference":max(relative.values()),
        "meaning":"Quadrature diagnostic for the supplied linearly interpolated flux; not an error estimate for missing spectral structure or radiative transfer",
        "needs_finer_input_spectrum":bool(np.max(np.diff(w[w<=420]))>2) if np.count_nonzero(w<=420)>1 else False}
    if w[0] > 121.6:
        d["approximations"].append("Input excludes Lyman-alpha and its water/oxygen photolysis contribution")
    return _finish(result,d,return_diagnostics)


def solar_spectrum(wavelengths_nm, *, distance_AU=1., coverage_policy="raise"):
    """Historical NCAR solar composite, spectral irradiance and photon flux."""
    w = _wave(wavelengths_nm)
    if not np.isfinite(distance_AU) or distance_AU<=0:
        raise ValueError("distance_AU must be finite and positive")
    raw = _read("solar_reference.json")
    x = np.asarray(raw["wavelengths_nm"])
    if coverage_policy not in ("raise","zero"):
        raise ValueError("coverage_policy must be 'raise' or 'zero'")
    outside = (w<x[0])|(w>x[-1])
    if outside.any() and coverage_policy=="raise":
        raise PhotodataDomainError(f"Solar data cover {x[0]}–{x[-1]} nm; no EUV/IR extrapolation is supplied")
    energy = np.interp(w,x,raw["solar_irradiance_W_m2_nm"],left=0,right=0)/distance_AU**2
    return {"wavelengths_nm":w,"solar_irradiance_W_m2_nm":energy,"energy_W_m2_nm":energy,
            "photon_flux_m2_s_nm":energy*(w*1e-9)/(H_PLANCK*C_LIGHT),
            "diagnostics":{"coverage_nm":raw["coverage_nm"],"segments":raw["segments"],"description":raw["description"],
                           "outside_coverage_indices":np.flatnonzero(outside).tolist(),"resampling":"linear point interpolation; narrow solar lines require fine wavelength input"}}


def reference_atmosphere(z_edges_m, *, vertical_profile_policy="legacy_midpoint"):
    """AFGL midlatitude-winter background, layer centers within 0–100 km.

    This initializes an evolving experiment; it does not assert equilibrium.
    Temperature is interpolated linearly, positive densities logarithmically.
    The legacy policy samples every field at the layer centre. The conservative
    policy integrates the same piecewise log-linear number-density profiles
    across all native knots in each layer. Temperature and diagnostic pressure
    remain prescribed centre samples in both policies: no hydrostatic or thermal
    adjustment, equation-of-state fitting, or new climatology is introduced.
    The remaining inert mixture is represented by N2; argon is not resolved.
    """
    z = np.asarray(z_edges_m,dtype=float)
    if z.ndim!=1 or len(z)<2 or not np.isfinite(z).all() or np.any(np.diff(z)<=0) or z[0]<0 or z[-1]>100000:
        raise ValueError("z_edges_m must ascend within the AFGL 0–100000 m domain")
    if (not isinstance(vertical_profile_policy, str)
            or vertical_profile_policy not in {"legacy_midpoint", "conservative"}):
        raise ValueError("Unknown vertical_profile_policy")
    raw = _read("atmosphere_reference.json")
    centers = (z[:-1]+z[1:])/2
    zz = np.asarray(raw["altitude_m"])
    interp = lambda a: np.exp(np.interp(centers,zz,np.log(np.asarray(a))))
    t = np.interp(centers,zz,raw["T_K"])
    density = interp
    if vertical_profile_policy == "conservative":
        from .column_profiles import log_linear_cell_means
        density = lambda values: log_linear_cell_means(zz, values, z)
    air = density(raw["air_number_density_m3"])
    concentrations = {gas:density(values) for gas,values in raw["concentrations_m3"].items()}
    concentrations["N2"] = air-sum(concentrations.values())
    if np.any(concentrations["N2"]<=0):
        raise ValueError("Invalid reference atmosphere mixture")
    # All unmeasured radical/trace initial conditions are explicit zero, not
    # invented climatological observations. Users can supply other profiles.
    for gas in ["O","O1D","O1S","O2star","H","H2","OH","HO2","H2O2","NO","NO2","NO3","HONO","HNO3","HO2NO2","N2O5","N2O"]:
        concentrations.setdefault(gas,np.zeros_like(t))
    result = {"z_edges_m":z,"z_centers_m":centers,"T_K":t,"pressure_Pa":interp(raw["pressure_Pa"]),
            "air_number_density_m3":air,"concentrations_m3":concentrations,
            "diagnostics":{"reference":raw["name"],"interpretation":raw["interpretation"],"initialization":raw["initialization"],
                           "upstream_column_correction":raw.get("upstream_column_correction",{}),
                           "pressure_vs_nkT_relative":float(np.max(np.abs(interp(raw["pressure_Pa"])-air*K_BOLTZMANN*t)/interp(raw["pressure_Pa"])))}}
    if vertical_profile_policy == "conservative":
        result["diagnostics"].update({
            "vertical_profile_policy": vertical_profile_policy,
            "number_density_representation": "Exact cell averages of the prescribed piecewise log-linear AFGL profiles, split at every native knot",
            "temperature_representation": "Linear interpolation at cell centres; no cell averaging or thermal adjustment",
            "pressure_representation": "Log-linear interpolation at cell centres, retained as diagnostic climatology; not reconstructed from cell-mean density",
            "pressure_vs_nkT_scope": "Compares centre pressure with cell-mean number density times centre temperature; not a pointwise equation-of-state closure test",
            "column_conservation_scope": "Each initialized species and background number-density column on the specified domain; nonlinear chemistry and absorption coefficients still require refinement",
        })
    return result
