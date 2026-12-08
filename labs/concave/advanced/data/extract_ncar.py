"""Rebuild the compact, pinned NCAR TUV-x data (development only).

Usage: python extract_ncar.py /path/to/NCAR/tuv-x
Requires numpy and netCDF4 ONLY for this conversion, not at model runtime.
The upstream checkout must be the revision recorded below. No network access.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import netCDF4
import numpy as np

REVISION = "2b4367ea88aebf3234f3cdaac741e930f61946ad"
ROOT = Path(sys.argv[1]).resolve()
DEST = Path(__file__).parent
if subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip() != REVISION:
    raise SystemExit("The upstream checkout is not the pinned NCAR TUV-x revision")
sources: dict[str, dict] = {}


def source(path: str) -> Path:
    p = ROOT / path
    sources[path] = {
        "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
        "url": f"https://github.com/NCAR/tuv-x/blob/{REVISION}/{path}",
    }
    return p


def rounded(a):
    return np.asarray(a).round(14).tolist() if np.max(np.abs(a)) > 1e-8 else [float(f"{v:.9g}") for v in np.asarray(a).ravel()]


def plain(a):
    a = np.asarray(a)
    if a.ndim == 1:
        return [float(f"{v:.10g}") for v in a]
    return [plain(row) for row in a]


def write(name, data):
    (DEST / name).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")


def table(name, kind="cross_sections", interval=None, step=None):
    path = f"data/{kind}/{name}.nc"
    with netCDF4.Dataset(source(path)) as d:
        key = "cross_section_parameters" if kind == "cross_sections" else "quantum_yield_parameters"
        x = np.asarray(d.variables["wavelength"][:])
        a = np.asarray(d.variables[key][:])
        temp = np.asarray(d.variables["temperature"][:]) if "temperature" in d.variables else np.array([])
        header = getattr(d.variables[key], "hdr", "")
    if name.startswith("O3_"):
        # Same air-to-vacuum conversion as NCAR o3_tint.F90 (Edlen 1966).
        s2 = (1000 / np.clip(x, 200, 2000)) ** 2
        n = 1 + 1e-8 * (8342.13 + 2406030 / (130 - s2) + 15997 / (38.9 - s2)) * 2.45e19 / (2.69e19 * 273.15 / 288.15)
        x = x * n
    if interval:
        keep = (x >= interval[0]) & (x <= interval[1])
        x, a = x[keep], a[:, keep]
    reduction = "All native points retained"
    if step and len(x) > 2:
        # Bin means retain integrated cross sections; preserve both endpoints.
        centers = np.arange(np.ceil(x[0] / step) * step, x[-1], step)
        edges = np.clip(np.r_[centers[0]-step/2, centers+step/2], x[0], x[-1])
        cum = np.c_[np.zeros(len(a)), np.cumsum((a[:, 1:]+a[:, :-1]) * np.diff(x) / 2, axis=1)]
        means = []
        for row, integ in zip(a, cum):
            vals = []
            for lo, hi in zip(edges[:-1], edges[1:]):
                # Integrate the original piecewise-linear table exactly.
                xx = np.r_[lo, x[(x > lo) & (x < hi)], hi]
                vals.append(np.trapezoid(np.interp(xx, x, row), xx)/(hi-lo))
            means.append(vals)
        a = np.c_[a[:, 0], np.array(means), a[:, -1]]
        x = np.r_[x[0], centers, x[-1]]
        unique = np.r_[True, np.diff(x) > 1e-9]
        x, a = x[unique], a[:, unique]
        reduction = f"Native piecewise-linear cross section averaged in {step} nm bins; endpoints retained"
    if temp.size > 1:
        order = np.argsort(temp)
        temp, a = temp[order], a[order]
    return {"source_path": path, "wavelengths_nm": plain(x), "temperature_K": plain(temp),
            "parameters": plain(a), "parameter_units": "cm2" if kind == "cross_sections" else "1",
            "original_header": header, "reduction": reduction}


spectra = {"schema_version": 1, "upstream_revision": REVISION, "tables": {}}
for name in ["O2_1", "NO2_1", "H2O2_1", "H2O2_JPL19", "H2O_1", "H2O_2", "H2O_3", "HO2_1",
             "NO3_1", "HNO2_1", "HNO3_1", "HNO4_1", "N2O5_1", "N2O5_2", "N2O_JPL19"]:
    spectra["tables"][name] = table(name)
for name, interval, step in [("O3_1", (345, 831), .25), ("O3_2", (195, 346), .1),
                              ("O3_3", (0, 186), None), ("O3_4", (184, 197), None)]:
    spectra["tables"][name] = table(name, interval=interval, step=step)
for name in ["NO2_1", "NO3-NO+O2_1", "NO3-NO2+O(3P)_1", "H2O_H_OH", "H2O_H2_O1D", "H2O_2H_O3P"]:
    spectra["tables"]["qy_"+name] = table(name, "quantum_yields")
write("photochemical_spectra.json", spectra)

h, c = 6.62607015e-34, 299792458.0
solar = []
for path, lo, hi, units in [
    ("data/profiles/solar/susim_hi.flx", 120.5, 150.01, "W"),
    ("data/profiles/solar/atlas3_1994_317_a.dat", 150.01, 330.5, "W"),
    ("data/profiles/solar/neckel.flx", 330.5, 1247.51, "photons_cm2"),
]:
    arr = np.loadtxt(source(path))
    arr = arr[(arr[:, 0] >= lo) & (arr[:, 0] < hi)]
    if units != "W":
        arr[:, 1] *= 1e4 * h*c / (arr[:, 0]*1e-9)
    solar.append(arr)
solar = np.vstack(solar)
write("solar_reference.json", {"wavelengths_nm": plain(solar[:, 0]), "solar_irradiance_W_m2_nm": plain(solar[:, 1]),
    "coverage_nm": [float(solar[0, 0]), float(solar[-1, 0])], "distance_AU": 1.0,
    "description": "Historical composite, not a contemporaneous solar measurement or an EUV model.",
    "segments": ["SUSIM SL2 120.5–150.01 nm (0.15 nm instrumental resolution)",
                 "ATLAS3-SUSIM 13 November 1994, 150.01–330.5 nm", "Neckel and Labs 1984, 330.5–1247.5 nm"],
    "seam_policy": "No fitted renormalization: adjacent historical data sets joined at 150.01 and 330.5 nm."})

arr = np.loadtxt(source("data/profiles/atmosphere/atmmod.afglmw.100"), comments="!")[::-1]
verification_file = DEST / "AFGL1986_table1c_verification.csv"
verification = np.genfromtxt(verification_file, delimiter=",", names=True)
comparison = []
for row in verification:
    match = arr[arr[:, 0] == row["z"]]
    if len(match):
        value = float(match[0, 8]/match[0, 3]*1e6)
        comparison.append({"z_km":float(row["z"]), "AFGL_N2O_ppmv":float(row["N2O"]),
                           "NCAR_last_column_over_air_ppmv":value,
                           "relative_difference":abs(value/float(row["N2O"])-1)})
if max(r["relative_difference"] for r in comparison) > .005:
    raise ValueError("Upstream final column no longer matches the independently digitized AFGL N2O profile")
column_correction = {
    "upstream_header": (ROOT/"data/profiles/atmosphere/atmmod.afglmw.100").read_text().splitlines()[1],
    "correction": "The upstream ninth-column label 'no2' is inconsistent with its values. They reproduce the AFGL midlatitude-winter N2O profile; this column is assigned to N2O. NO2 is initialized explicitly to zero, not inferred from this column.",
    "verification_repository": "https://github.com/rayference/afgl1986",
    "verification_revision": "9d170bb3e52bbebf8341e6682c12dd611ddc08da",
    "verification_url": "https://github.com/rayference/afgl1986/blob/9d170bb3e52bbebf8341e6682c12dd611ddc08da/tables/1c.csv",
    "verification_sha256": hashlib.sha256(verification_file.read_bytes()).hexdigest(),
    "verification_license": "MIT, copyright 2021 Yvan Nollet; retained as AFGL1986_MIT_LICENSE.txt",
    "original_report": "Anderson et al. 1986, AFGL-TR-86-0110, Table 1c; https://ntrl.ntis.gov/NTRL/dashboard/searchResults/titleDetail/ADA175173.xhtml",
    "comparison_at_shared_levels": comparison,
}
write("atmosphere_reference.json", {
    "name": "AFGL midlatitude winter reference atmosphere, AFGL-TR-86-0110, as distributed by NCAR TUV-x",
    "interpretation": "Climatological reference profile, not a measured atmosphere for a chosen place/date.",
    "altitude_m": plain(arr[:, 0]*1000), "pressure_Pa": plain(arr[:, 1]*100), "T_K": plain(arr[:, 2]),
    "air_number_density_m3": plain(arr[:, 3]*1e6),
    "concentrations_m3": {name: plain(arr[:, i]*1e6) for i, name in [(4,"O3"),(5,"O2"),(6,"H2O"),(7,"CO2"),(8,"N2O")]},
    "upstream_column_correction": column_correction,
    "initialization": "N2O is corrected from the mislabeled upstream ninth column, independently checked against AFGL Table 1c. Remaining bath gas assigned to N2; argon is not separately resolved. NO2 and other unprovided reactive species/excited states default to zero. This is an initial-value experiment, not chemical equilibrium."})

for p in ["data/photolysis_rate_constants.json", "src/cross_sections/o3_tint.F90", "src/cross_sections/h2o2-oh_oh.F90",
          "src/cross_sections/hno3-oh_no2.F90", "src/cross_sections/n2o-n2_o1d.F90", "src/cross_sections/n2o5-no2_no3.F90",
          "src/quantum_yields/o3-o2_o1d.F90", "src/quantum_yields/ho2-oh_o.F90"]:
    source(p)
shutil.copyfile(source("LICENSE"), DEST / "NCAR_TUV_LICENSE.txt")
write("source-provenance.json", {"upstream": "https://github.com/NCAR/tuv-x", "revision": REVISION,
    "license": "Apache-2.0", "copyright": "Copyright (C) 2020–2026 University Corporation for Atmospheric Research",
    "retrieved_UTC_date": "2026-12-08", "conversion": "extract_ncar.py; cm2 retained until runtime SI conversion; source hashes refer to exact upstream bytes.",
    "source_files": sources, "upstream_column_correction": column_correction})
print(f"Converted {len(sources)} pinned source files into {DEST}")
