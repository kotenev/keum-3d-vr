"""Lorenz-Mie optical properties of homogeneous spherical particles.

Independent implementation of the spherical-Bessel series described by
Bohren & Huffman (1983), equations 4.56/4.57, and Wiscombe (1980),
doi:10.1364/AO.19.001505. SciPy supplies Bessel functions; no Mie package code
is copied. The supported numerical domain is deliberately bounded. Non-spherical
ice, aggregates, coatings and dependent scattering are not implied.
"""
from __future__ import annotations

from functools import lru_cache
import hashlib
from pathlib import Path

import numpy as np
from scipy.special import spherical_jn, spherical_yn

DATA = Path(__file__).with_name("data")
WATER_PROVENANCE = {
    "reference": "Hale and Querry (1973), Optical constants of water in the 200-nm to 200-micrometre wavelength region",
    "doi": "10.1364/AO.12.000555",
    "source": "https://github.com/polyanskiy/refractiveindex.info-database/blob/master/database/data/main/H2O/nk/Hale.yml",
    "license": "CC0-1.0; original data compilation at 25 degrees C",
    "validity_nm": [200.0, 200000.0],
    "interpolation": "linear n, logarithmic positive k; no extrapolation unless outside='nearest' is explicitly selected",
}


@lru_cache(maxsize=1)
def _water_table():
    raw = (DATA/"water-hale-1973.yml").read_bytes()
    if hashlib.sha256(raw).hexdigest() != "df1af6b4352c3378cf81b149ac2280de30d80e2941d147786d5e7cd5044a8847":
        raise ValueError("Hale water dataset checksum differs from the recorded original")
    rows = []
    for line in raw.decode("utf-8").splitlines():
        parts = line.split()
        if len(parts) != 3:
            continue
        try:
            rows.append([float(value) for value in parts])
        except ValueError:
            continue
    table = np.array(rows)
    if table.ndim != 2 or table.shape[1] != 3 or len(table) < 10 or np.any(np.diff(table[:, 0]) <= 0):
        raise ValueError("Invalid Hale water dataset")
    return table, hashlib.sha256(raw).hexdigest()


def water_refractive_index(wavelengths_nm, *, outside="error"):
    """Passive liquid-water index n+ik. Explicit nearest policy is extrapolation.

    Values below 200 nm are not provided by Hale & Querry. Calling with
    ``outside='nearest'`` imposes a user approximation and must be recorded in
    the experiment metadata; it is not an empirically validated UV spectrum.
    """
    waves = np.asarray(wavelengths_nm, dtype=float)
    if np.any(~np.isfinite(waves)) or np.any(waves <= 0) or outside not in ("error", "nearest"):
        raise ValueError("Invalid wavelengths or extrapolation policy")
    table, _ = _water_table()
    grid = table[:, 0]*1000
    if outside == "error" and (np.any(waves < grid[0]) or np.any(waves > grid[-1])):
        raise ValueError(f"Hale water data cover {grid[0]:g}–{grid[-1]:g} nm; select an explicit outside policy")
    return np.interp(waves, grid, table[:, 1])+1j*np.exp(np.interp(waves, grid, np.log(table[:, 2])))


def water_data_provenance():
    return {**WATER_PROVENANCE, "sha256": _water_table()[1]}


def _amplitudes(cosine, a, b):
    mu = np.asarray(cosine, dtype=float)
    if np.any(~np.isfinite(mu)) or np.any(np.abs(mu) > 1+1e-14):
        raise ValueError("cos_angles must lie in [-1, 1]")
    mu = np.clip(mu, -1, 1)
    previous, current = np.zeros_like(mu), np.ones_like(mu)
    s1, s2 = np.zeros_like(mu, dtype=complex), np.zeros_like(mu, dtype=complex)
    for n, (an, bn) in enumerate(zip(a, b), 1):
        tau = n*mu*current-(n+1)*previous
        factor = (2*n+1)/(n*(n+1))
        s1 += factor*(an*current+bn*tau)
        s2 += factor*(an*tau+bn*current)
        previous, current = current, ((2*n+1)*mu*current-(n+1)*previous)/n
    return s1, s2


def mie_sphere(radius_m, wavelength_nm, refractive_index, *, cos_angles=None,
               medium_refractive_index=1.0):
    """Return efficiencies, cross sections, asymmetry and optional phase matrix.

    Positive imaginary refractive index denotes a passive absorber. Phase and
    Mueller matrices are 4π-normalised, with Q=parallel−perpendicular to the
    scattering plane. The size parameter is limited to 4000 and Im(m*x)<500
    because this implementation uses direct complex Bessel functions.
    """
    radius, wave, medium = float(radius_m), float(wavelength_nm), float(medium_refractive_index)
    index = complex(refractive_index)
    if not np.all(np.isfinite([radius, wave, medium, index.real, index.imag])) or radius <= 0 or wave <= 0 or medium <= 0 or index.real <= 0 or index.imag < 0:
        raise ValueError("Positive finite radius, wavelength and passive refractive index required")
    m = index/medium
    x = 2*np.pi*radius*medium/(wave*1e-9)
    if x > 4000 or abs((m*x).imag) > 500:
        raise ValueError("Size/index outside this Bessel implementation's supported numerical domain")
    if x < 1e-3:
        contrast = (m*m-1)/(m*m+2)
        qsca = 8/3*x**4*abs(contrast)**2
        qabs = max(0.0, 4*x*contrast.imag)
        qext = qsca+qabs
        g = 0.0
        qback = 1.5*qsca
        a = np.array([-2j/3*contrast*x**3])
        b = np.array([0j])
        method = "Rayleigh small-size asymptotic (x<1e-3)"
    else:
        nstop = int(np.ceil(x+4*x**(1/3)+2))
        n = np.arange(1, nstop+1)
        jx = spherical_jn(n, x)
        djx = spherical_jn(n, x, derivative=True)
        yx = spherical_yn(n, x)
        dyx = spherical_yn(n, x, derivative=True)
        mx = m*x
        jm = spherical_jn(n, mx)
        djm = spherical_jn(n, mx, derivative=True)
        psi, dpsi = x*jx, jx+x*djx
        psi_m, dpsi_m = mx*jm, jm+mx*djm
        xi, dxi = x*(jx+1j*yx), jx+1j*yx+x*(djx+1j*dyx)
        a = (m*psi_m*dpsi-psi*dpsi_m)/(m*psi_m*dxi-xi*dpsi_m)
        b = (psi_m*dpsi-m*psi*dpsi_m)/(psi_m*dxi-m*xi*dpsi_m)
        if not np.all(np.isfinite(a)) or not np.all(np.isfinite(b)):
            raise ArithmeticError("Mie coefficient evaluation failed")
        qext = float(2/x**2*np.sum((2*n+1)*np.real(a+b)))
        qsca = float(2/x**2*np.sum((2*n+1)*(np.abs(a)**2+np.abs(b)**2)))
        qabs = qext-qsca
        if qabs < -1e-9*max(1.0, qsca):
            raise ArithmeticError("Passive Mie calculation produced materially negative absorption")
        qabs = max(0.0, qabs)
        qback = float(abs(np.sum((2*n+1)*(-1.)**n*(a-b)))**2/x**2)
        if qsca > 0:
            adjacent = np.sum(n[:-1]*(n[:-1]+2)/(n[:-1]+1)*np.real(a[:-1]*np.conj(a[1:])+b[:-1]*np.conj(b[1:])))
            cross = np.sum((2*n+1)/(n*(n+1))*np.real(a*np.conj(b)))
            g = float(4/(x*x*qsca)*(adjacent+cross))
        else:
            g = 0.0
        method = "Lorenz-Mie spherical-Bessel series"
    output = {
        "qext": float(qext), "qsca": float(qsca), "qabs": float(qabs), "qback": float(qback), "g": float(g),
        "size_parameter": float(x), "n_terms": len(a), "method": method,
        "cross_sections_m2": {"extinction": float(np.pi*radius*radius*qext),
                               "scattering": float(np.pi*radius*radius*qsca),
                               "absorption": float(np.pi*radius*radius*qabs)},
        "phase_4pi": None, "mueller_4pi": None,
    }
    if cos_angles is not None:
        mu = np.asarray(cos_angles, dtype=float)
        s1, s2 = _amplitudes(mu, a, b)
        if qsca == 0:
            phase = np.ones_like(mu)
            matrix = np.zeros(mu.shape+(4, 4))
            matrix[..., 0, 0] = phase
        else:
            factor = 2/(x*x*qsca)
            p11 = factor*(np.abs(s1)**2+np.abs(s2)**2)
            p12 = factor*(np.abs(s2)**2-np.abs(s1)**2)
            p33 = 2*factor*np.real(s2*np.conj(s1))
            p34 = 2*factor*np.imag(s2*np.conj(s1))
            matrix = np.zeros(mu.shape+(4, 4))
            matrix[..., 0, 0] = matrix[..., 1, 1] = p11
            matrix[..., 0, 1] = matrix[..., 1, 0] = p12
            matrix[..., 2, 2] = matrix[..., 3, 3] = p33
            matrix[..., 2, 3], matrix[..., 3, 2] = p34, -p34
            phase = p11
        output.update({"cos_angles": mu.copy(), "phase_4pi": phase, "mueller_4pi": matrix})
    return output


def mie_phase_grid(radius_m, wavelength_nm, refractive_index, *, points=1025,
                   tolerance=1e-3, max_points=65537):
    """Nonuniform angular table resolving forward/backward peaks for interpolation.

    Endpoint-clustered angles resolve narrow forward/backward peaks. The grid
    doubles until both its integral and mean cosine agree with the independent
    Mie coefficient sums. No phase renormalisation conceals an unresolved peak.
    Exhausting max_points raises rather than returning an unverified table.
    """
    if int(points) != points or points < 65 or int(max_points) != max_points or max_points < points or not np.isfinite(tolerance) or tolerance <= 0:
        raise ValueError("Invalid phase-table resolution or tolerance")
    x = 2*np.pi*float(radius_m)/(float(wavelength_nm)*1e-9)
    count = min(int(max_points), max(int(points), int(np.ceil(4*x))+1))
    while True:
        t = np.linspace(0, 1, count)
        theta = np.pi/2*(1-np.cos(np.pi*t))
        cosine = np.cos(theta)[::-1]
        result = mie_sphere(radius_m, wavelength_nm, refractive_index, cos_angles=cosine)
        integral = float(np.trapezoid(result["phase_4pi"], cosine)/2)
        mean = float(np.trapezoid(result["phase_4pi"]*cosine, cosine)/2)
        error = max(abs(integral-1), abs(mean-result["g"]))
        if error <= tolerance:
            result.update({"quadrature_integral_over_4pi": integral,
                           "quadrature_mean_cosine": mean,
                           "quadrature_absolute_error": error,
                           "points": count, "tolerance": float(tolerance)})
            return result
        if count == max_points:
            raise ArithmeticError(f"Mie angular table did not converge: error {error:.3g} at {count} points")
        count = min(int(max_points), 2*(count-1)+1)
