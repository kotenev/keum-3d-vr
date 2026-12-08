"""Rebuild the packaged EUV data from an independently checked EUVpy checkout.

Usage: python ionosphere_extract.py /path/to/EUVpy
No third-party executable code is imported or evaluated. The upstream MIT
notice is retained; numeric conversions and the O-ion rounding correction are
recorded in the output. This script is an offline data preparation utility.
"""
from __future__ import annotations

import ast
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys


REVISION = "52f72d874a616f4e75b2d2f37424b0c2e6de9eac"


def build(checkout):
    root = Path(checkout)
    revision = subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "HEAD"], text=True
    ).strip()
    if revision != REVISION:
        raise ValueError(f"Expected EUVpy {REVISION}; got {revision}")
    solar_path = root / "src/EUVpy/empiricalModels/models/EUVAC/euvac.py"
    cross_path = root / "src/EUVpy/data/euv_59_reference.csv"
    tree = ast.parse(solar_path.read_text())
    table = next(
        ast.literal_eval(node.value.args[0]) for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "euvacTable" for t in node.targets)
    )
    rows = list(csv.reader(cross_path.open()))
    keyed = {
        tuple(c.strip() for c in row[:3]): [float(v) for v in row[5:-1]]
        for row in rows
    }
    lower, upper = keyed[("Short", "", "wave")], keyed[("Long", "", "wave")]
    indices = [i for i in range(len(lower)) if lower[i] >= 50 and upper[i] <= 1050]
    if len(indices) != len(table) or len(table) != 37:
        raise ValueError("The expected 37 EUVAC bins are absent")
    # Tiny wavelength label differences occur between upstream files; their
    # ordinal bin identity and matching reference flux are checked explicitly.
    for solar, i in zip(table, indices):
        assert abs(solar[1] - lower[i]) <= .051
        assert abs(solar[2] - upper[i]) <= .051
        assert abs(solar[3] - keyed[("F74113", "", "")][i]) < 1e-10
    def values(key, factor=1):
        return [keyed[key][i] * factor for i in indices]
    absorption = {s: values((s, s, "abs"), 1e-22) for s in ("O", "O2", "N2", "NO")}
    ionization = {s: values((s, s + "+", "ion"), 1e-22) for s in ("O2", "N2", "NO")}
    raw_o = [sum(keyed[("O", ion, "ion")][i] for ion in ("O+", "O+2D", "O+2P")) * 1e-22 for i in indices]
    # Electronic ion states are collapsed in this deliberately reduced model.
    # Rounded partial cross sections exceed total absorption by <=0.2% in some
    # rows. Enforce the single-ionization photon bound, retaining raw data.
    ionization["O"] = [min(a, b) for a, b in zip(raw_o, absorption["O"])]
    output = {
        "schema_version": 1,
        "name": "EUVAC37 with EUVpy/GITM cross-section compilation",
        "wavelength_lower_nm": [r[1] / 10 for r in table],
        "wavelength_upper_nm": [r[2] / 10 for r in table],
        "reference_photons_m2_s_per_bin": [r[3] * 1e13 for r in table],
        "activity_coefficient_per_sfu": [r[4] for r in table],
        "absorption_cross_section_m2": absorption,
        "ionization_cross_section_m2": ionization,
        "raw_O_ionization_partial_sum_m2": raw_o,
        "source_cross_section_lower_A": [lower[i] for i in indices],
        "source_cross_section_upper_A": [upper[i] for i in indices],
        "provenance": {
            "upstream": "https://github.com/DanBrandt/EUVpy",
            "revision": revision,
            "solar_file": str(solar_path.relative_to(root)),
            "solar_file_sha256": hashlib.sha256(solar_path.read_bytes()).hexdigest(),
            "cross_sections_file": str(cross_path.relative_to(root)),
            "cross_sections_file_sha256": hashlib.sha256(cross_path.read_bytes()).hexdigest(),
            "license": "MIT; see ionosphere_EUVpy_LICENSE.txt",
            "scientific_spectrum_reference": "https://doi.org/10.1029/94JA00518",
            "cross_section_version": "Upstream table marked 'from GITM'; retained as its own version, not represented as the newer AIM-E table.",
            "conversions": "Angstrom /10 to nm; flux 1e9 cm^-2 s^-1 times 1e13 to m^-2 s^-1; Mb times 1e-22 to m2.",
            "O_state_reduction": "O+ ground/2D/2P cross sections summed; only rounded excess above total absorption is removed.",
            "bin_semantics": "Flux integrated over each continuum bin or isolated line. Overlapping line/band labels do not imply double counting; never divide a line by its zero width.",
            "flux_extrapolation": "The nonnegative clipping of EUVpy is retained, with clipped bin IDs exposed. It is an empirical proxy, not a measured spectrum or flare model.",
            "limitations": [
                "Only 5-105 nm; X rays below 5 nm and 105-120.5 nm are not provided.",
                "NO cross sections are sparse in this compilation; zero entries must not be interpreted as measured physical zeros.",
                "No secondary photoelectron ionization, dissociative-ionization products, atomic N photoionization, or excited ion-state kinetics.",
                "Cross-section tabulation and solar proxy uncertainties are not a calibrated probability distribution."
            ],
        },
    }
    target = Path(__file__).parent
    (target / "ionosphere_euvac37.json").write_text(json.dumps(output, indent=2) + "\n")
    (target / "ionosphere_EUVpy_LICENSE.txt").write_text((root / "LICENSE").read_text())
    return output


if __name__ == "__main__":
    data = build(sys.argv[1])
    print(f"Extracted {len(data['wavelength_lower_nm'])} EUVAC bins with provenance")
