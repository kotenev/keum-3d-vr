"""CIE 1931 integration of spectra; RGB exists only at the display boundary.

Dataset: CIE (2019), doi:10.25039/CIE.DS.xvudnb9b, CC BY-SA 4.0.
sRGB matrix/transfer definitions: https://www.w3.org/TR/css-color-4/
"""
from __future__ import annotations

from functools import lru_cache
import hashlib
from pathlib import Path

import numpy as np

CIE_SHA256 = "fa663e3535a7e0763a745993a1f0a192eb0275ac46ad2d1befd7626841e713c1"


@lru_cache(maxsize=1)
def colour_matching_table():
    path = Path(__file__).with_name("data")/"colour-cie-1931-2deg.csv"
    if hashlib.sha256(path.read_bytes()).hexdigest() != CIE_SHA256:
        raise ValueError("CIE dataset checksum differs from the published original")
    data = np.loadtxt(path, delimiter=",")
    data.setflags(write=False)
    return data


def colour_matching_functions(wavelengths_nm):
    waves = np.asarray(wavelengths_nm, dtype=float)
    if np.any(~np.isfinite(waves)) or np.any(waves <= 0):
        raise ValueError("Wavelengths must be finite and positive")
    table = colour_matching_table()
    return np.stack([np.interp(waves, table[:, 0], table[:, col], left=0, right=0)
                     for col in (1, 2, 3)], axis=-1)


def spectrum_to_xyz(wavelengths_nm, spectral_radiance_W_m2_sr_nm, *, strict_visible_coverage=True):
    """Absolute XYZ; Y is luminance cd m^-2 when the input is radiance.

    The last input axis must match wavelengths. For irradiance input the same
    integration gives tristimulus irradiance and Y illuminance, not radiance.
    No spectral normalisation or image exposure is applied here.
    """
    waves, spectrum = np.asarray(wavelengths_nm, dtype=float), np.asarray(spectral_radiance_W_m2_sr_nm, dtype=float)
    if waves.ndim != 1 or len(waves) < 2 or np.any(~np.isfinite(waves)) or np.any(waves <= 0) or np.any(np.diff(waves) <= 0) or spectrum.shape[-1:] != waves.shape:
        raise ValueError("A sorted spectral grid must match the final spectrum axis")
    if np.any(~np.isfinite(spectrum)) or np.any(spectrum < 0):
        raise ValueError("Spectral radiance must be finite and nonnegative")
    if strict_visible_coverage and (waves[0] > 360 or waves[-1] < 830):
        raise ValueError("Full CIE coverage requires 360–830 nm; explicitly disable strict_visible_coverage for a partial spectrum")
    # Integrate on the union of input and 1nm CIE grid so sparse source grids do
    # not skip or shift the colour-matching functions' narrow features.
    lower, upper = max(360.0, waves[0]), min(830.0, waves[-1])
    if upper <= lower:
        return np.zeros(spectrum.shape[:-1]+(3,))
    fine = np.unique(np.r_[waves[(waves >= lower)&(waves <= upper)], np.arange(np.ceil(lower), np.floor(upper)+1), lower, upper])
    flat = spectrum.reshape(-1, len(waves))
    interpolated = np.array([np.interp(fine, waves, row) for row in flat])
    xyz = 683*np.trapezoid(interpolated[..., None]*colour_matching_functions(fine), fine, axis=1)
    return xyz.reshape(spectrum.shape[:-1]+(3,))


spectra_to_xyz = spectrum_to_xyz


def line_to_xyz(wavelength_nm, line_radiance_W_m2_sr):
    """Integrate a spectrally unresolved delta line without inventing a bandwidth."""
    power = np.asarray(line_radiance_W_m2_sr, dtype=float)
    if np.any(~np.isfinite(power)) or np.any(power < 0):
        raise ValueError("Line radiance must be nonnegative and finite")
    return 683*power[..., None]*colour_matching_functions(wavelength_nm)


def xyz_to_srgb(xyz, *, exposure=1.0, tone_map=False):
    """Display transform only; raw XYZ and raw linear RGB remain available."""
    value = np.asarray(xyz, dtype=float)
    if value.shape[-1:] != (3,) or np.any(~np.isfinite(value)) or not np.isfinite(exposure) or exposure < 0:
        raise ValueError("Finite XYZ triples and nonnegative finite exposure required")
    matrix = np.array([[3.2409699419, -1.5373831776, -.4986107603],
                       [-.9692436363, 1.8759675015, .0415550574],
                       [.0556300797, -.2039769589, 1.0569715142]])
    linear = value @ matrix.T
    display = np.maximum(0, linear*exposure)
    if tone_map:
        display = -np.expm1(-display)
    encoded = np.where(display <= .0031308, 12.92*display, 1.055*display**(1/2.4)-.055)
    clipped = np.any((encoded > 1)|(linear < 0), axis=-1)
    return {"linear_rgb": linear, "srgb": np.clip(encoded, 0, 1), "clipped": clipped,
            "exposure": float(exposure), "tone_map": "exponential" if tone_map else "none"}


def spectrum_to_srgb(wavelengths_nm, spectral_radiance_W_m2_sr_nm, *, exposure=1.0,
                     tone_map=False, strict_visible_coverage=True):
    xyz = spectrum_to_xyz(wavelengths_nm, spectral_radiance_W_m2_sr_nm,
                          strict_visible_coverage=strict_visible_coverage)
    return {"xyz": xyz, **xyz_to_srgb(xyz, exposure=exposure, tone_map=tone_map)}
