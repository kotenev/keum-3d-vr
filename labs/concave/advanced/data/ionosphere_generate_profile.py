"""Generate a reproducible *model scenario*, not an observed atmosphere.

Optional offline dependency: python -m pip install nrlmsise00==0.1.2
Run this file to regenerate ionosphere_reference.json. The application reads
the numeric JSON without importing this GPLv2 Python/C wrapper. No wrapper or
NRLMSISE source is redistributed by this generator.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import importlib.metadata
import json
from pathlib import Path

import numpy as np


def generate_profile(*, time_utc="2020-03-20T12:00:00Z", latitude_deg=0.0,
                     longitude_deg=0.0, f107_sfu=80.0, f107a_sfu=80.0,
                     ap=4.0, z_edges_m=None):
    from nrlmsise00 import msise_model
    version = importlib.metadata.version("nrlmsise00")
    if version != "0.1.2":
        raise ValueError(f"Reference generator requires nrlmsise00==0.1.2, got {version}")
    if not time_utc.endswith("Z"):
        raise ValueError("An explicit UTC ISO time ending in Z is required")
    time = datetime.fromisoformat(time_utc[:-1])
    params = np.asarray([latitude_deg, longitude_deg, f107_sfu, f107a_sfu, ap])
    if not np.isfinite(params).all() or abs(latitude_deg) > 90 or abs(longitude_deg) > 180 or min(f107_sfu, f107a_sfu) <= 0 or ap < 0:
        raise ValueError("Invalid MSIS location or solar/geomagnetic indices")
    edges = np.arange(100_000.0, 500_000.1, 10_000.0) if z_edges_m is None else np.asarray(z_edges_m, float)
    if edges.ndim != 1 or len(edges) < 2 or not np.isfinite(edges).all() or (np.diff(edges) <= 0).any() or edges[0] < 80_000 or edges[-1] > 1_000_000:
        raise ValueError("Profile edges must increase within 80-1000 km")
    centers = .5 * (edges[:-1] + edges[1:])
    flags = [0] + [1] * 23  # output in source CGS units, daily ap mode
    outputs = [msise_model(time, z / 1000, latitude_deg, longitude_deg,
                           f107a_sfu, f107_sfu, ap, flags=flags, method="gtd7")
               for z in centers]
    densities = np.asarray([d for d, t in outputs])
    temperatures = np.asarray([t for d, t in outputs])
    if not np.isfinite(densities).all() or (densities < 0).any() or not np.isfinite(temperatures).all() or (temperatures <= 0).any():
        raise RuntimeError("NRLMSISE returned an invalid state")
    # These are neutral thermal populations. No ion/electron temperature or
    # density is inferred from this neutral-atmosphere model.
    tracked = {name: (densities[:, i] * 1e6).tolist()
               for name, i in {"O": 1, "N2": 2, "O2": 3, "N": 7}.items()}
    tracked["NO"] = np.zeros(len(centers)).tolist()
    bath = {name: (densities[:, i] * 1e6).tolist()
            for name, i in {"He": 0, "Ar": 4, "H": 6, "anomalous_O": 8}.items()}
    return {
        "schema_version": 1,
        "name": "NRLMSISE-00 quiet equatorial equinox scenario, 100-500 km",
        "z_edges_m": edges.tolist(), "z_m": centers.tolist(),
        "temperature_K": temperatures[:, 1].tolist(),
        "exospheric_temperature_K": temperatures[:, 0].tolist(),
        "number_density_m3": (densities[:, [0, 1, 2, 3, 4, 6, 7]].sum(axis=1) * 1e6).tolist(),
        "mass_density_kg_m3": (densities[:, 5] * 1000).tolist(),
        "concentrations_m3": tracked,
        "untracked_background_m3": bath,
        "model_inputs": {"time_utc": time_utc, "latitude_deg": latitude_deg,
                         "longitude_deg": longitude_deg, "f107_previous_day_sfu": f107_sfu,
                         "f107_81_day_average_sfu": f107a_sfu, "daily_ap": ap,
                         "local_solar_time": "calculated by backend from UTC and longitude",
                         "flags": flags, "method": "gtd7"},
        "provenance": {
            "backend": "nrlmsise00", "backend_version": version,
            "backend_repository": "https://github.com/st-bender/pynrlmsise00",
            "science_reference": "https://doi.org/10.1029/2002JA009430",
            "wrapper_license": "GPLv2; external offline tool, not bundled or imported by runtime",
            "model_core_notice": "NRL public-domain Fortran model / Dominik Brodowski public-domain C translation; no endorsement by NRL is implied",
            "generated_with_actual_backend": True,
            "generator_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "source_units": "Number densities cm^-3, mass density g cm^-3; converted to SI",
            "scenario_not_measurement": "F107=F107A=80 and ap=4 are deliberately prescribed quiet inputs, not retrieved observations for this date.",
            "initial_NO": "Zero initial NO is a declared initial condition; NRLMSISE-00 does not supply NO. Ion chemistry can produce NO; no SNOE climatology is implied.",
            "initial_ions": "Absent initially unless caller supplies them; time-dependent ionization creates ions/electrons.",
            "limitations": ["No plasma temperatures from MSIS: caller supplies Ti and Te.",
                            "He, H, Ar and anomalous oxygen are retained for audit but not included in this reduced N/O photoionization network.",
                            "Density above 500 km is omitted; the top boundary is vacuum.",
                            "No dynamics or measured space weather is inferred from this reference scenario."]
        }
    }


if __name__ == "__main__":
    profile = generate_profile()
    target = Path(__file__).with_name("ionosphere_reference.json")
    target.write_text(json.dumps(profile, indent=2) + "\n")
    print(f"Generated {len(profile['z_m'])} layers using nrlmsise00==0.1.2")
