"""Locate archived spectral sensitivity and audit incident-source sampling.

No radiation, chemistry, or coupled-atmosphere solver is called. The archive
comparison only reintegrates saved fields. The separate incident-light audit
does execute new one-dimensional quadratures of the packaged solar spectrum,
cross sections, and quantum yields. Its reference is a numerical definition
for those data, not a measured atmosphere or a physical validation standard.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import sys
import zipfile

import numpy as np

from labs.concave.advanced import artifacts, photodata
from labs.concave.advanced.settings import Experiment


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "keum.atmosphere-spectral-residual-audit.v1"
STEPS_NM = (20., 10., 5., 2.5, 1., .5)
# The bundled API evaluates all quantum-yield tables together. This interval
# lies inside their shared measured domains and avoids any clipping policy.
TEMPERATURES_K = (250., 255., 265., 273.)
REFERENCE_STEPS_NM = (.1, .05, .025)
REFERENCE_RELATIVE_TOLERANCE = 1e-5
BAND_EDGES_NM = (120.5, 181., 200., 240., 280., 300., 340., 400.)
# Include piecewise definitions as well as native solar knots. Remaining
# discontinuity-integration effects are exposed by the reference refinement.
BREAKPOINTS_NM = (121.35, 122., 130., 135., 139., 145., 175.4, 177.7,
                  178.6, 180.2, 183., 185.06, 193., 195.06, 242.3, 260.,
                  305., 328., 345.1, 350.)
CHANNELS = ("J_O2_O_O1D", "J_O3_O2_O1D")
METRICS = ("surface_direct_W_m2", "surface_diffuse_W_m2", "O3_column_m2",
           "O1D_column_m2", "red_6300_R")
DEPENDENCIES = (
    "labs/concave/advanced/artifacts.py", "labs/concave/advanced/settings.py",
    "labs/concave/advanced/photodata.py",
    "labs/concave/advanced/data/solar_reference.json",
    "labs/concave/advanced/data/photochemical_spectra.json",
)


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(payload):
    return hashlib.sha256(payload).hexdigest()


def canonical_sha256(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=True, allow_nan=False).encode())


def strict_json(payload):
    def pairs(items):
        result = {}
        for key, value in items:
            _require(key not in result, "Duplicate JSON key: " + key)
            result[key] = value
        return result

    def constant(value):
        raise ValueError("Nonfinite JSON constant: " + value)

    def finite_float(value):
        result = float(value)
        _require(math.isfinite(result), "Nonfinite JSON number: " + value)
        return result

    return json.loads(payload, object_pairs_hook=pairs, parse_constant=constant,
                      parse_float=finite_float)


def _numeric_array(values, name, *, nonnegative=True):
    raw = np.asarray(values)
    _require(raw.dtype.kind in "fiu" and raw.size > 0
             and not any(isinstance(v, (bool, np.bool_)) for v in np.asarray(values, dtype=object).flat),
             name + " must be numeric, not boolean")
    result = raw.astype(float)
    _require(np.isfinite(result).all() and (not nonnegative or (result >= 0).all()),
             name + " must be finite" + (" and nonnegative" if nonnegative else ""))
    return result


def _grid(values, name):
    result = _numeric_array(values, name)
    _require(result.ndim == 1 and len(result) >= 2 and np.all(np.diff(result) > 0),
             name + " must be a strictly increasing one-dimensional grid")
    return result


def _close(actual, expected, description):
    _require(math.isfinite(actual) and math.isfinite(expected)
             and math.isclose(actual, expected, rel_tol=1e-10, abs_tol=1e-20),
             description + " disagrees with independently integrated fields")


def symmetric_change(before, after):
    """The unchanged historical max-magnitude normalization, with zero closure."""
    _require(all(type(v) in (int, float) and math.isfinite(v) for v in (before, after)),
             "Changes require finite numeric scalars")
    scale = max(abs(before), abs(after))
    return 0. if scale == 0 else (after-before)/scale


def integrate_samples(wavelengths_nm, kernel, photon_flux):
    """Integrate a nonnegative sampled sigma*yield*photon-flux product in nm.

    A constant kernel with piecewise-linear photon flux is integrated exactly
    at its knots. General products have a discretization error; the reference
    audit therefore refines the evaluation grid explicitly.
    """
    w = _grid(wavelengths_nm, "integration grid")
    k = _numeric_array(kernel, "kernel")
    f = _numeric_array(photon_flux, "photon flux")
    _require(k.shape[-1] == len(w) and f.shape == (len(w),),
             "Kernel and photon flux must match the integration grid")
    return np.trapezoid(k*f, w, axis=-1)


def reconstruct_flux(sample_wavelengths_nm, sampled_photon_flux, evaluation_wavelengths_nm):
    """Reconstruct the information actually present in the input samples."""
    sampled = _grid(sample_wavelengths_nm, "sample grid")
    evaluation = _grid(evaluation_wavelengths_nm, "evaluation grid")
    values = _numeric_array(sampled_photon_flux, "sampled photon flux")
    _require(values.shape == sampled.shape, "Photon samples do not match their grid")
    _require(sampled[0] <= evaluation[0] and sampled[-1] >= evaluation[-1],
             "Evaluation would extrapolate outside the sampled spectrum")
    return np.interp(evaluation, sampled, values)


def _raw_metrics(result):
    artifacts.validate_experiment(result)
    edges = np.asarray(result["grid"]["z_edges_m"], float)
    dz = np.diff(edges)
    waves = result["grid"]["wavelengths_nm"]
    last = result["history"][-1]
    values = {
        "surface_direct_W_m2": float(integrate_samples(
            waves, np.ones(len(waves)), result["radiation"]["direct_down_flux_W_m2_nm"][0])),
        "surface_diffuse_W_m2": float(integrate_samples(
            waves, np.ones(len(waves)), result["radiation"]["diffuse_down_flux_W_m2_nm"][0])),
    }
    for gas in ("O3", "O1D"):
        _require(gas in result["concentrations_m3"], "Missing " + gas + " raw concentrations")
        values[gas + "_column_m2"] = float(np.dot(result["concentrations_m3"][gas], dz))
        _close(values[gas + "_column_m2"], last["species_columns_m2"][gas], gas + " column")
    lines = [line for line in result.get("emission_lines", []) if line.get("name") == "A_6300"]
    _require(len(lines) == 1, "Exactly one raw A_6300 emission line is required")
    photons = _numeric_array(lines[0].get("photons_m3_s"), "A_6300 photons")
    _require(photons.shape == dz.shape, "Emission must match the vertical grid")
    values["red_6300_R"] = float(np.dot(photons, dz)/1e10)
    _close(values["red_6300_R"], last["emission_lines"]["A_6300"]["vertical_R"], "A_6300")
    for key in ("surface_direct_W_m2", "surface_diffuse_W_m2"):
        _close(values[key], last[key], key)
    _require(all(channel in result["photolysis_rates_s1"] for channel in CHANNELS),
             "The archived O2 and O3 excited-oxygen photolysis channels are required")
    return values


def compare_archived_pair(baseline, refined):
    """Reintegrate final fields and localize the archived difference by altitude."""
    before, after = _raw_metrics(baseline), _raw_metrics(refined)
    _require(baseline["source_binding"] == refined["source_binding"], "Archive source bindings differ")
    left, right = baseline["parameters"], refined["parameters"]
    _require(set(left) == set(right), "Archive parameter contracts differ")
    changed = {key for key in left if left[key] != right[key]}
    _require(bool(changed) and changed <= {"uv_step_nm", "visible_step_nm"}
             and all(right[key] < left[key] for key in changed),
             "Comparison must change only spectral resolution in the finer direction")
    for field in ("z_edges_m", "z_centres_m"):
        _require(baseline["grid"][field] == refined["grid"][field], "Vertical grids differ")
    _require(baseline["initial_concentrations_m3"] == refined["initial_concentrations_m3"],
             "Initial concentration fields differ")
    _require(baseline["background"] == refined["background"], "Prescribed backgrounds differ")
    _require(baseline["grid"]["wavelengths_nm"] != refined["grid"]["wavelengths_nm"],
             "Declared refinement did not change the wavelength grid")
    edges = np.array(baseline["grid"]["z_edges_m"])
    dz = np.diff(edges)
    layers = []
    for i, thickness in enumerate(dz):
        a = float(baseline["concentrations_m3"]["O1D"][i]*thickness)
        b = float(refined["concentrations_m3"]["O1D"][i]*thickness)
        rates = {}
        for channel in CHANNELS:
            ja, jb = [float(result["photolysis_rates_s1"][channel][i]) for result in (baseline, refined)]
            rates[channel] = {"baseline_s1": ja, "refined_s1": jb,
                              "refined_to_baseline_ratio": jb/ja if ja > 0 else None,
                              "ratio_unavailable_reason": "zero_baseline" if ja == 0 else None,
                              "symmetric_change_percent": 100*symmetric_change(ja, jb)}
        layers.append({"lower_m": float(edges[i]), "upper_m": float(edges[i+1]),
                       "centre_m": float(baseline["grid"]["z_centres_m"][i]),
                       "baseline_O1D_column_m2": a, "refined_O1D_column_m2": b,
                       "O1D_column_change_m2": b-a, "final_photolysis": rates})
    column_change = after["O1D_column_m2"]-before["O1D_column_m2"]
    _close(math.fsum(row["O1D_column_change_m2"] for row in layers), column_change,
           "Sum of layer changes")
    return {
        "baseline_parameters": left, "refined_parameters": right,
        "source_binding_sha256": baseline["source_binding"]["sha256"],
        "comparison_rule": "100*(refined-baseline)/max(abs(refined),abs(baseline)); zero if both zero",
        "metrics": {key: {"baseline": before[key], "refined": after[key],
                          "difference": after[key]-before[key],
                          "symmetric_change_percent": 100*symmetric_change(before[key], after[key])}
                    for key in METRICS},
        "layers": layers, "layer_sum_closure_verified": True,
        "largest_positive_O1D_layers": sorted(
            [row for row in layers if row["O1D_column_change_m2"] > 0],
            key=lambda row: row["O1D_column_change_m2"], reverse=True)[:4],
        "inference_limit": "Final-state rate differences localize the residual; they do not prove a unique causal decomposition of the nonlinear time evolution.",
        "numerical_calculations_executed": {"coupled_atmosphere_runs": 0,
                                             "raw_field_reintegrations": 2},
    }


def load_archived_pair(archive_path, manifest_path):
    archive_path, manifest_path = Path(archive_path), Path(manifest_path)
    manifest_bytes = manifest_path.read_bytes()
    manifest = strict_json(manifest_bytes)
    _require(manifest.get("schema") == "keum.atmosphere-campaign-archive.v1", "Unknown archive manifest")
    payload = archive_path.read_bytes()
    _require(manifest["archive"]["bytes"] == len(payload)
             and manifest["archive"]["sha256"] == sha256(payload), "Archive bytes disagree with manifest")
    checked = {}
    with zipfile.ZipFile(archive_path) as archive:
        names = archive.namelist()
        _require(len(names) == len(set(names)), "Duplicate ZIP members")
        _require(set(names) == set(manifest["files"]), "ZIP membership differs from manifest")
        for name in names:
            path = PurePosixPath(name)
            _require(not path.is_absolute() and ".." not in path.parts and "\\" not in name,
                     "Unsafe archive member name")

        def read(name):
            info = archive.getinfo(name)
            _require(info.file_size <= 16_000_000, "Selected archive member exceeds analysis bound")
            content = archive.read(name)
            record = manifest["files"][name]
            _require(record["bytes"] == len(content) and record["sha256"] == sha256(content),
                     "Archived member differs from manifest: " + name)
            checked[name] = {"bytes": len(content), "sha256": sha256(content)}
            return strict_json(content)

        plan = read("plan.json")
        _require(plan.get("plan_sha256") == canonical_sha256({
            key: value for key, value in plan.items() if key != "plan_sha256"}), "Plan digest mismatch")
        _require(plan["plan_sha256"] == manifest["plan_sha256"], "Manifest and plan disagree")
        _require(plan["source_binding"]["sha256"] == manifest["source_binding_sha256"],
                 "Manifest and plan source bindings disagree")
        results = []
        for task in ("refinement-baseline", "refinement-spectral_step_half"):
            name = "results/" + task + ".json"
            result, record = read(name), read("records/" + task + ".json")
            _require(record.get("task") == task and record.get("status") == "completed"
                     and record.get("result_path") == name
                     and record.get("result_sha256") == checked[name]["sha256"]
                     and record.get("bytes") == checked[name]["bytes"], "Task receipt mismatch")
            _require(result["source_binding"] == plan["source_binding"]
                     and record["source_binding_sha256"] == manifest["source_binding_sha256"],
                     "Task provenance differs from frozen plan")
            _require(result["parameters"] == plan["tasks"][task]["parameters"], "Task parameters differ from plan")
            _require(plan["tasks"][task]["kind"] == "experiment", "Expected a frozen experiment task")
            _require(canonical_sha256({"kind": "experiment", "parameters": result["parameters"]})
                     == plan["tasks"][task]["parameters_sha256"],
                     "Task parameter digest mismatch")
            raw = _raw_metrics(result)
            for key in METRICS:
                _close(raw[key], record["metrics"][key], "Task receipt " + key)
            results.append(result)
    return results, {"archive_sha256": sha256(payload), "archive_bytes": len(payload),
                     "manifest_sha256": sha256(manifest_bytes), "checked_members": checked,
                     "scope": "Whole archive SHA and membership; selected analysis members checked by SHA, CRC and field closure. No archive extraction."}


def _band_integrals(waves, kernel, flux):
    total = np.atleast_1d(integrate_samples(waves, kernel, flux))
    bands = []
    for lo, hi in zip(BAND_EDGES_NM[:-1], BAND_EDGES_NM[1:]):
        mask = (waves >= lo) & (waves <= hi)
        _require(waves[mask][0] == lo and waves[mask][-1] == hi, "Band endpoints must be explicit")
        bands.append(np.atleast_1d(integrate_samples(waves[mask], kernel[..., mask], flux[mask])))
    _require(np.allclose(np.sum(bands, axis=0), total, rtol=2e-13, atol=1e-25), "Spectral bands do not close")
    return total, np.asarray(bands).T


def audit_incident_source():
    """New cheap quadratures; no atmospheric fields are solved or corrected."""
    raw = strict_json((photodata.DATA/"solar_reference.json").read_bytes())
    native = np.asarray(raw["wavelengths_nm"])
    lo, hi = BAND_EDGES_NM[0], BAND_EDGES_NM[-1]
    levels, arrays = [], []
    boundaries = np.unique(np.r_[BREAKPOINTS_NM, BAND_EDGES_NM])
    one_sided = np.r_[np.nextafter(boundaries, -np.inf), boundaries,
                     np.nextafter(boundaries, np.inf)]
    one_sided = one_sided[(one_sided >= lo) & (one_sided <= hi)]
    for step in REFERENCE_STEPS_NM:
        waves = np.unique(np.r_[native[(native >= lo) & (native <= hi)],
                                np.round(np.arange(lo, hi, step), 10), one_sided])
        sigma, sd = photodata.cross_sections(waves, TEMPERATURES_K, species=["O3"],
                                             temperature_policy="raise", return_diagnostics=True)
        yields, qd = photodata.quantum_yields(waves, TEMPERATURES_K,
                                             temperature_policy="raise", return_diagnostics=True)
        kernel = sigma["O3"]*yields["J_O3_O2_O1D"]
        flux = photodata.solar_spectrum(waves)["photon_flux_m2_s_nm"]
        totals, bands = _band_integrals(waves, kernel, flux)
        levels.append({"maximum_added_grid_step_nm": step, "point_count": len(waves),
                       "J_s1_by_temperature": totals.tolist(), "band_J_s1_by_temperature": bands.tolist()})
        arrays.append((waves, kernel, flux, totals, bands))
    last = arrays[-1]
    differences = []
    for coarse, fine in zip(arrays[:-1], arrays[1:]):
        total_delta = np.abs(coarse[3]-fine[3])/np.maximum(coarse[3], fine[3])
        band_delta = np.abs(coarse[4]-fine[4])/np.maximum(coarse[4], fine[4])
        differences.append({"total_relative_change_by_temperature": total_delta.tolist(),
                            "maximum_total_relative_change": float(total_delta.max()),
                            "maximum_band_relative_change": float(band_delta.max())})
    # The acceptance statement concerns the total only. Discontinuous, tiny
    # intervals can have larger relative changes, which remain in the output.
    reference_stable = all(row["maximum_total_relative_change"] <= REFERENCE_RELATIVE_TOLERANCE
                           for row in differences)
    waves, kernel, flux, reference, reference_bands = last
    ladder = []
    for step in STEPS_NM:
        transport = Experiment.from_dict({"uv_step_nm": step}).grids()[1]
        sampled_flux = photodata.solar_spectrum(transport)["photon_flux_m2_s_nm"]
        reconstructed = reconstruct_flux(transport, sampled_flux, waves)
        total, bands = _band_integrals(waves, kernel, reconstructed)
        ladder.append({"uv_step_nm": step, "transport_uv_point_count": int(np.count_nonzero(transport <= hi)),
                       "J_s1_by_temperature": total.tolist(), "band_J_s1_by_temperature": bands.tolist(),
                       "relative_to_numerical_reference_percent": ((total/reference-1)*100).tolist(),
                       "band_relative_to_reference_percent": ((bands/reference_bands-1)*100).tolist()})
    return {
        "quantity": "J_O3_O2_O1D for unattenuated incident photons; s-1 per O3 molecule",
        "temperatures_K": list(TEMPERATURES_K), "interval_nm": [lo, hi],
        "band_intervals_nm": [list(pair) for pair in zip(BAND_EDGES_NM[:-1], BAND_EDGES_NM[1:])],
        "reference_definition": "Packaged solar energy spectrum linearly interpolated on native solar knots plus explicit piecewise/band boundaries, their adjacent representable values on each side, and an added regular grid rounded to 1e-10 nm; convert E_lambda*lambda/(h*c), multiply packaged sigma_O3(T)*Phi_O1D(T), then trapezoidal integration. One-sided points represent jumps without smearing them over a whole grid cell. No attenuation, cosine or fitted scaling.",
        "reference_levels": levels, "reference_refinement_comparisons": differences,
        "reference_total_relative_tolerance": REFERENCE_RELATIVE_TOLERANCE,
        "reference_total_resolution_check_passed": reference_stable,
        "reference_band_resolution_gate_applied": False,
        "reference_scope": "Stability of this total integral on these reference grids only; no rigorous bound, physical standard or atmospheric convergence claim.",
        "temperature_clipping": sd["temperature_clipping"] + qd["temperature_clipping"],
        "source_sampling_ladder": ladder, "band_sum_closure_verified": True,
        "explanation": "All ladder integrals evaluate sigma and quantum yield on the same finest grid. Linear interpolation of a coarsely sampled solar photon flux cannot recover solar structure absent from its samples. Finer post-processing of sigma and yield does not cure that source-information loss.",
        "candidate_followup": "Evaluate a protected UV transport grid and/or a source-aware solar/emission decomposition in a separately planned coupled experiment. A 0.5 nm source-sampling result is a diagnostic candidate, not an implemented physics fix or an accuracy guarantee.",
        "numerical_calculations_executed": {"coupled_atmosphere_runs": 0, "radiative_transfer_solves": 0,
                                             "chemistry_ode_integrations": 0,
                                             "reference_quadrature_levels": len(levels),
                                             "source_sampling_cases": len(ladder),
                                             "scalar_quadrature_integrals": (len(levels)+len(ladder))*len(TEMPERATURES_K)*len(BAND_EDGES_NM)},
        "observational_validation": False, "atmospheric_spectral_convergence_established": False,
    }


def analyze(archive_path, manifest_path):
    results, inputs = load_archived_pair(archive_path, manifest_path)
    comparison = compare_archived_pair(*results)
    dependencies = {name: sha256((ROOT/name).read_bytes()) for name in DEPENDENCIES}
    for name in DEPENDENCIES:
        _require(results[0]["source_binding"]["files_sha256"].get(name) == dependencies[name],
                 "The selected analysis dependency differs from the archived implementation: " + name)
    report = {
        "schema": SCHEMA, "status": "completed_diagnostic",
        "inputs": inputs, "analysis_dependencies_sha256": dependencies,
        "analysis_script_sha256": sha256(Path(__file__).read_bytes()),
        "runtime": {"python": sys.version.split()[0], "numpy": np.__version__},
        "archive_comparison": comparison, "incident_source_audit": audit_incident_source(),
        "new_coupled_atmosphere_runs": 0, "new_incident_quadrature_analysis_executed": True,
        "historical_artifacts_modified": False, "physics_fix_implemented": False,
        "observational_validation": False, "asymptotic_convergence_established": False,
    }
    report["report_sha256"] = canonical_sha256(report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    root = Path("data/atmosphere_limits_2026-12-08")
    parser.add_argument("--archive", type=Path, default=root/"campaign.zip")
    parser.add_argument("--manifest", type=Path, default=root/"campaign-manifest.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        _require(not args.output.exists(), "Output already exists; preserve the previous audit")
        report = analyze(args.archive, args.manifest)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as output:
            output.write(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    except (ValueError, KeyError, OSError, zipfile.BadZipFile) as exc:
        print("Spectral diagnostic rejected: " + str(exc), file=sys.stderr)
        return 2
    print(json.dumps({"status": report["status"], "output": str(args.output),
                      "new_coupled_atmosphere_runs": 0,
                      "reference_total_resolution_check_passed": report["incident_source_audit"]["reference_total_resolution_check_passed"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
