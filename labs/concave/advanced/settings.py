"""Validated, bounded input contract for the coupled atmosphere laboratory."""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields
import math
import numbers

import numpy as np

SCHEMA = "keum.atmosphere-experiment.v2"
PRESETS = {
    "clear": {"solar_elevation_deg": 35.0},
    "overcast": {"solar_elevation_deg": 35.0, "cloud_liquid_water_g_m3": 0.08},
    "sunset": {"solar_elevation_deg": 3.0, "end_solar_elevation_deg": 0.0,
               "aerosol_optical_depth_550": 0.18},
    "twilight": {"solar_elevation_deg": -4.0, "end_solar_elevation_deg": -6.0},
    "night": {"solar_elevation_deg": -18.0},
    "airglow": {"solar_elevation_deg": -18.0, "preillumination_s": 600.0},
    "chemistry": {"solar_elevation_deg": 55.0, "duration_s": 600.0,
                  "coupling_step_s": 60.0},
}
LABELS = {
    "clear": "Ясный день", "overcast": "Солнце за облаком",
    "sunset": "Закат", "twilight": "Сумерки", "night": "Ночь",
    "airglow": "Свечение после освещения", "chemistry": "Эволюция фотохимии",
}


@dataclass(frozen=True)
class Experiment:
    case: str = "clear"
    geometry: str = "exterior"
    solar_elevation_deg: float = 35.0
    end_solar_elevation_deg: float | None = None
    duration_s: float = 120.0
    coupling_step_s: float = 60.0
    preillumination_s: float = 0.0
    preillumination_elevation_deg: float = 35.0
    uv_step_nm: float = 5.0
    visible_step_nm: float = 10.0
    spectral_grid_policy: str = "legacy"
    source_relative_tolerance: float = 0.01
    vertical_refinement: int = 2
    vertical_profile_policy: str = "legacy_midpoint"
    n_streams: int = 4
    direct_geometry: str = "spherical"
    upper_boundary_screen: str = "none"
    surface_altitude_m: float = 0.0
    surface_albedo: float = 0.08
    solar_scale: float = 1.0
    eddy_diffusivity_m2_s: float = 10.0
    aerosol_optical_depth_550: float = 0.05
    aerosol_angstrom: float = 1.3
    aerosol_single_scattering_albedo: float = 0.94
    aerosol_asymmetry: float = 0.7
    cloud_liquid_water_g_m3: float = 0.0
    cloud_base_m: float = 2000.0
    cloud_thickness_m: float = 1000.0
    droplet_radius_um: float = 10.0
    temperature_policy: str = "clip"
    chemistry_rtol: float = 1e-5
    display_exposure: float = 1.0

    @classmethod
    def from_dict(cls, value=None):
        if value is None:
            return cls()
        if not isinstance(value, dict):
            raise ValueError("Experiment must be a JSON object")
        known = {f.name for f in fields(cls)}
        unknown = set(value) - known
        if unknown:
            raise ValueError("Unknown experiment fields: " + ", ".join(sorted(unknown)))
        case = value.get("case", "clear")
        if case not in PRESETS:
            raise ValueError("Unknown experiment case")
        supplied = {**PRESETS[case], **value}
        result = cls(**supplied)
        result.validate()
        return result

    def validate(self):
        if self.geometry not in {"exterior", "inversion"}:
            raise ValueError(
                "The coupled atmospheric column supports exterior physics and its "
                "coordinate inversion. A hollow shell has no self-generated inward "
                "hydrostatic support; use the separate conditional geometry laboratory."
            )
        if self.direct_geometry not in {"spherical", "plane_parallel"}:
            raise ValueError("Unknown direct-beam geometry")
        if self.upper_boundary_screen not in {"none", "reference_o2"}:
            raise ValueError("upper_boundary_screen must be none or reference_o2")
        if self.spectral_grid_policy not in {"legacy", "source_adaptive"}:
            raise ValueError("spectral_grid_policy must be legacy or source_adaptive")
        if (not isinstance(self.vertical_profile_policy, str)
                or self.vertical_profile_policy not in {"legacy_midpoint", "conservative"}):
            raise ValueError("vertical_profile_policy must be legacy_midpoint or conservative")
        if self.temperature_policy not in {"raise", "clip"}:
            raise ValueError("Temperature policy must be raise or clip")
        bounds = {
            "solar_elevation_deg": (-90, 90),
            "duration_s": (0, 3600),
            "coupling_step_s": (0.25, 600),
            "preillumination_s": (0, 3600),
            "preillumination_elevation_deg": (1, 90),
            "uv_step_nm": (0.5, 20),
            "visible_step_nm": (1, 25),
            "source_relative_tolerance": (0.00001, 0.1),
            "surface_altitude_m": (0, 5000),
            "surface_albedo": (0, 0.98),
            "solar_scale": (0, 3),
            "eddy_diffusivity_m2_s": (0, 1e5),
            "aerosol_optical_depth_550": (0, 3),
            "aerosol_angstrom": (0, 3),
            "aerosol_single_scattering_albedo": (0, 1),
            "aerosol_asymmetry": (-0.8, 0.95),
            "cloud_liquid_water_g_m3": (0, 1),
            "cloud_base_m": (0, 18000),
            "cloud_thickness_m": (100, 10000),
            "droplet_radius_um": (0.1, 30),
            "chemistry_rtol": (1e-8, 1e-3),
            "display_exposure": (0.001, 100),
        }
        for name, (low, high) in bounds.items():
            item = getattr(self, name)
            if (isinstance(item, bool) or not isinstance(item, numbers.Real)
                    or not math.isfinite(item) or not low <= item <= high):
                raise ValueError(f"{name} must be finite and in [{low}, {high}]")
        end = self.end_solar_elevation_deg
        if end is not None and (isinstance(end, bool) or not isinstance(end, numbers.Real)
                                or not math.isfinite(end) or not -90 <= end <= 90):
            raise ValueError("end_solar_elevation_deg must be null or a finite angle")
        for name, allowed in {"vertical_refinement": set(range(1, 9)), "n_streams": {2, 4, 8, 16, 32}}.items():
            item = getattr(self, name)
            if isinstance(item, bool) or not isinstance(item, numbers.Integral) or item not in allowed:
                raise ValueError(f"{name} must be one of {sorted(allowed)}")
        if math.ceil((self.duration_s+self.preillumination_s)/self.coupling_step_s) > 160:
            raise ValueError("More than 160 coupled time steps; increase coupling_step_s")
        if self.cloud_liquid_water_g_m3 and self.cloud_base_m < self.surface_altitude_m:
            raise ValueError("Cloud base must be at or above the declared surface altitude")

    def to_dict(self):
        value = asdict(self)
        # Historical v2 receipts retain their original complete parameter
        # dictionaries; new opt-in settings are recorded only when active.
        if self.spectral_grid_policy == "legacy":
            value.pop("spectral_grid_policy")
            value.pop("source_relative_tolerance")
        if self.vertical_profile_policy == "legacy_midpoint":
            value.pop("vertical_profile_policy")
        return value

    def grids(self):
        # Preserve UV features and emission-line wavelengths explicitly. The
        # resolved solar/absorption fine grid is documented by photodata.
        wavelength = np.unique(np.concatenate([
            np.arange(120.5, 400, self.uv_step_nm),
            np.arange(120.5, 122.50001, .05),
            np.arange(130, 181.00001, .5),
            [135, 139, 145, 175.4, 177.7, 178.6, 180.2],
            [123, 124, 125, 127.5, 130],
            np.arange(400, 830, self.visible_step_nm),
            [120.5, 121.6, 150, 200, 297.229, 400, 557.734, 630.0304, 636.3776, 639.1733, 830],
        ]))
        if self.spectral_grid_policy == "source_adaptive":
            from .spectral import protected_solar_grid
            wavelength, _ = protected_solar_grid(wavelength, self.source_relative_tolerance)
        coarse = np.array([0, .5, 1, 2, 3, 5, 8, 12, 16, 22, 30, 40,
                           50, 60, 70, 80, 85, 90, 95, 100], float)*1000
        if self.cloud_liquid_water_g_m3:
            coarse = np.unique(np.r_[coarse, self.cloud_base_m,
                                      self.cloud_base_m+self.cloud_thickness_m])
        coarse = np.r_[self.surface_altitude_m, coarse[coarse > self.surface_altitude_m]]
        refined = np.concatenate([
            np.linspace(a, b, self.vertical_refinement+1)[:-1]
            for a, b in zip(coarse[:-1], coarse[1:])
        ])
        return np.r_[refined, coarse[-1]], wavelength

    def elevation_at(self, elapsed_s):
        if self.end_solar_elevation_deg is None or self.duration_s == 0:
            return self.solar_elevation_deg
        fraction = min(1.0, max(0.0, elapsed_s/self.duration_s))
        return self.solar_elevation_deg + fraction*(self.end_solar_elevation_deg-self.solar_elevation_deg)


def spectral_weights(wavelengths_nm):
    """Trapezoidal integration weights, with explicit nonuniform-grid validation."""
    w = np.asarray(wavelengths_nm, dtype=float)
    if w.ndim != 1 or len(w) < 2 or not np.all(np.isfinite(w)) or np.any(np.diff(w) <= 0):
        raise ValueError("Wavelengths must be a finite increasing one-dimensional grid")
    result = np.empty_like(w)
    result[0], result[-1] = (w[1]-w[0])/2, (w[-1]-w[-2])/2
    result[1:-1] = (w[2:]-w[:-2])/2
    return result


def json_ready(value):
    """Convert NumPy results, refusing NaN/Infinity rather than hiding a failed solve."""
    if isinstance(value, np.ndarray):
        return json_ready(value.tolist())
    if isinstance(value, np.generic):
        return json_ready(value.item())
    if isinstance(value, dict):
        return {str(k): json_ready(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [json_ready(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Nonfinite numerical result cannot be exported")
    return value
