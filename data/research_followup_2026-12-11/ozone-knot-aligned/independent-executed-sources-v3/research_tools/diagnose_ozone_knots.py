"""Read-only explanation of grid-knot crossings and a prescribed-field probe.

The probe integrates O3(z)*clip(T(z),218,295) for the *initial prescribed*
profile. This is a diagnostic of coefficient sampling, not an atmospheric
observable, reaction-rate attribution, or replacement convergence criterion.
Its independent Decimal integral is split at every native and clipping knot.
"""
from __future__ import annotations

import argparse
from decimal import Decimal, localcontext
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from labs.concave.advanced import photodata
from research_tools.atmosphere_batched_radiation import ResearchExperiment
from research_tools.atmosphere_knot_aligned import (AlignedExperiment,
    aligned_base_edges, decimal_column, temperature_knots, write_new)

ROOT = Path(__file__).resolve().parents[1]


def exact_temperature_weighted_column(profile, low=218, high=295):
    """Closed-form exponential times linear integral, evaluated to 80 digits."""
    with localcontext() as context:
        context.prec = 80
        total = Decimal(0)
        for za, zb, ta, tb, na, nb in zip(profile["altitude_m"], profile["altitude_m"][1:],
                profile["T_K"], profile["T_K"][1:], profile["concentrations_m3"]["O3"],
                profile["concentrations_m3"]["O3"][1:]):
            a,b,t0,t1,n0,n1 = [Decimal.from_float(float(v)) for v in (za,zb,ta,tb,na,nb)]
            fractions = {Decimal(0), Decimal(1)}
            for bound in (Decimal(low), Decimal(high)):
                if min(t0,t1) < bound < max(t0,t1):
                    fractions.add((bound-t0)/(t1-t0))
            fractions = sorted(fractions)
            full_log_slope = (n1/n0).ln()
            for left,right in zip(fractions, fractions[1:]):
                width = (b-a)*(right-left)
                nl = n0*(full_log_slope*left).exp()
                tl = min(Decimal(high), max(Decimal(low), t0+(t1-t0)*left))
                tr = min(Decimal(high), max(Decimal(low), t0+(t1-t0)*right))
                delta = full_log_slope*(right-left)
                if delta == 0:
                    total += width*nl*(tl+tr)/2
                else:
                    e = delta.exp()
                    total += width*nl*(tl*(e-1)/delta+(tr-tl)*(e*(delta-1)+1)/(delta*delta))
        return total


def run():
    profile = photodata._read("atmosphere_reference.json")
    config = AlignedExperiment(vertical_profile_policy="conservative")
    all_knots = aligned_base_edges(config)
    exact = exact_temperature_weighted_column(profile)
    rows = {}
    for family, cls, levels in [("legacy", ResearchExperiment, [4,8,16,32]),
                                ("aligned", AlignedExperiment, [1,2,3,4])]:
        values = []
        for level in levels:
            edges,_ = cls(vertical_refinement=level, vertical_profile_policy="conservative").grids()
            ref = photodata.reference_atmosphere(edges, vertical_profile_policy="conservative")
            weighted = np.asarray(ref["concentrations_m3"]["O3"])*np.clip(ref["T_K"],218,295)
            # Decimal over already multiplied binary64 inputs; the exact
            # mathematical prescribed-profile integral is computed separately.
            probe = decimal_column(edges, weighted)
            absent = lambda candidates: [float(z) for z in candidates
                if not np.any(np.isclose(edges,z,rtol=0,atol=1e-8))]
            values.append({"refinement": level, "cells": len(edges)-1,
                "native_knots_inside_cells": absent(profile["altitude_m"]),
                "all_coefficient_knots_inside_cells": absent(all_knots),
                "initial_O3_column_m2": str(decimal_column(edges,ref["concentrations_m3"]["O3"])),
                "temperature_weighted_probe_K_m2": str(probe),
                "probe_relative_error": float((probe-exact)/exact)})
        rows[family] = values
    old_path = ROOT/"data/ozone_resolved_2026-12-11/report.json"
    old = json.loads(old_path.read_bytes())
    cancellation = {name: {key: value[key] for key in (
        "common_cells", "absolute_net_difference_m2", "l1_cell_difference_m2",
        "cancellation_ratio_l1_over_abs_net", "retained_fraction_abs_net_over_l1")}
        for name,value in old["profile_differences"].items()}
    inputs = [Path(__file__), ROOT/"research_tools/atmosphere_knot_aligned.py",
              photodata.DATA/"atmosphere_reference.json", photodata.DATA/"photochemical_spectra.json",
              photodata.DATA/"mechanism_neutral.json", old_path]
    return {"schema":"keum.ozone-grid-knot-diagnosis.v1",
        "inputs_sha256":{p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs},
        "original_scalar_result":old["height_analysis"]["O3_column_m2"],
        "original_profile_cancellation":cancellation,
        "temperature_knots_K":temperature_knots(), "grid_families":rows,
        "exact_initial_temperature_weighted_probe_K_m2":str(exact),
        "probe_definition":"Integral of prescribed initial O3(z) times clip(T(z),218 K,295 K). Temperature weighting illustrates the branch used by tabulated ozone absorption; it is not the full absorption coefficient.",
        "interpretation":"The legacy grids leave profile/temperature knots inside cells and exhibit vertical cancellation. This establishes a numerical risk and motivates an aligned grid experiment. It does not by itself prove a sole cause of the failed coupled O3 gate.",
        "historical_negative_result_preserved":True, "solver_executed":False,
        "observational_validation":False}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args(argv)
    result=run()
    write_new(args.output,result)
    print(json.dumps({"output":str(args.output),"families":{
        name:[{"cells":r["cells"],"unmatched_native_knots":len(r["native_knots_inside_cells"]),
               "probe_relative_error":r["probe_relative_error"]} for r in rows]
        for name,rows in result["grid_families"].items()}}))


if __name__=="__main__":
    main()
