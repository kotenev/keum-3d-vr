"""Reanalyse archived SURFRAD components without running atmospheric physics.

The model's 400--700 nm direct flux is a lower bound for any nonnegative
extension of that model spectrum to the nominal 280--3000 nm instrument band.
It is not a computed broadband prediction. Comparing that lower bound with a
minute-mean observation is conditional on matching time, state and response;
those conditions are explicitly unverified here. No scientific gate is set.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
from pathlib import Path, PurePosixPath
import zipfile

from . import atmosphere_observations, atmosphere_surfrad
from .atmosphere_observations import (
    ValidationError, _model, _no_duplicate_keys, canonical_sha256,
)
from .atmosphere_surfrad import (
    SHA, _integral, compare_par, par_ppfd, parse_surfrad, select_sample,
)

SCHEMA = "keum.surfrad-component-diagnostics.v1"
MANIFEST_SCHEMAS = {
    "keum.surfrad-calculation-archive.v1",
    "keum.surfrad-recalculation-archive.v1",
}
RAW_MEMBER = "noaa-surfrad/bon20173.dat"
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 128 * 1024 * 1024


def _require(condition, message):
    if not condition:
        raise ValidationError(message)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _json(raw, label):
    try:
        value = json.loads(raw, object_pairs_hook=_no_duplicate_keys,
                           parse_constant=lambda value: (_ for _ in ()).throw(
                               ValidationError(f"{label}: nonfinite JSON {value}")))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValidationError(f"{label}: invalid JSON") from exc
    _require(isinstance(value, dict), f"{label}: expected a JSON object")
    canonical_sha256(value)
    return value


def _digest(value, label):
    _require(isinstance(value, str) and SHA.fullmatch(value),
             f"{label}: expected a lowercase SHA-256")
    return value


def _safe_member(name):
    return (isinstance(name, str) and bool(name) and "\\" not in name
            and not PurePosixPath(name).is_absolute()
            and ".." not in PurePosixPath(name).parts
            and str(PurePosixPath(name)) == name)


def verified_archive(archive_path, manifest_path, *, expected_manifest_sha256):
    """Verify the externally pinned manifest, ZIP bytes, CRC and every member.

    No archive member is executed or extracted. A manifest hash establishes
    identity relative to the supplied pin, not third-party scientific review.
    """
    manifest_raw = Path(manifest_path).read_bytes()
    _require(_sha(manifest_raw) == _digest(expected_manifest_sha256, "manifest pin"),
             "manifest bytes differ from the expected SHA-256")
    manifest = _json(manifest_raw, "manifest")
    _require(manifest.get("schema") in MANIFEST_SCHEMAS
             and manifest.get("status") == "completed",
             "a completed supported SURFRAD archive manifest is required")
    archive = manifest.get("archive")
    _require(isinstance(archive, dict), "manifest archive metadata missing")
    raw = Path(archive_path).read_bytes()
    _require(len(raw) <= MAX_ARCHIVE_BYTES, "archive exceeds diagnostic size limit")
    _require(len(raw) == archive.get("bytes")
             and _sha(raw) == _digest(archive.get("sha256"), "archive digest"),
             "archive bytes or SHA-256 differ from the manifest")
    entries = manifest.get("members")
    _require(isinstance(entries, list) and bool(entries), "manifest members missing")
    expected = {}
    for entry in entries:
        _require(isinstance(entry, dict) and _safe_member(entry.get("path")),
                 "invalid archive member path in manifest")
        name = entry["path"]
        _require(name not in expected, "duplicate archive member in manifest")
        _require(type(entry.get("bytes")) is int and entry["bytes"] >= 0,
                 "invalid archive member byte count")
        _digest(entry.get("sha256"), "member digest")
        expected[name] = entry
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zipped:
            members = zipped.infolist()
            names = [entry.filename for entry in members]
            _require(len(names) == len(set(names)), "duplicate ZIP member")
            _require(set(names) == set(expected), "ZIP members differ from manifest")
            _require(sum(entry.file_size for entry in members) <= MAX_UNCOMPRESSED_BYTES,
                     "uncompressed archive exceeds diagnostic size limit")
            contents = {}
            for entry in members:
                _require(not entry.is_dir() and entry.file_size == expected[entry.filename]["bytes"],
                         "archive member size differs from manifest")
                payload = zipped.read(entry)  # zipfile also verifies CRC.
                _require(_sha(payload) == expected[entry.filename]["sha256"],
                         "archive member SHA-256 differs from manifest")
                contents[entry.filename] = payload
    except (zipfile.BadZipFile, RuntimeError, EOFError) as exc:
        raise ValidationError(f"invalid or corrupted ZIP archive: {exc}") from exc
    required = {"snapshot.json", "parameters.json", "plan.json", "comparison.json"}
    _require(required <= set(contents), "required SURFRAD calculation members missing")
    return manifest, contents, {
        "manifest_sha256": _sha(manifest_raw),
        "archive_sha256": _sha(raw), "archive_bytes": len(raw),
        "all_member_bytes_sha256_and_crc_verified": True,
        "member_count": len(contents),
        "members_sha256": {name: _sha(contents[name]) for name in sorted(contents)},
        "manifest_identity_scope": "exact caller-supplied hash; not independent scientific authentication",
    }


def component_diagnostics(daily, experiment, plan):
    """Compute PAR components and a conditional direct-band containment bound."""
    # This checks the frozen parameters, surface, final time, observation
    # identity, PPFD conversion, PAR QC and exterior horizontal geometry.
    comparison = compare_par(daily, experiment, plan)
    sample = select_sample(daily, plan["observation_end_utc"])
    zenith = sample["solar_zenith_deg_at_midpoint"]
    _require(0 <= zenith < 90, "direct-component diagnostic requires daylight geometry")
    models = {name: _model(experiment, name)
              for name in ("total_down", "direct_down", "diffuse_down")}
    radiation = experiment["radiation"]
    total = radiation["down_flux_W_m2_nm"]
    direct = radiation["direct_down_flux_W_m2_nm"]
    diffuse = radiation["diffuse_down_flux_W_m2_nm"]
    _require(all(math.isclose(t, d + s, rel_tol=1e-12, abs_tol=1e-12)
                 for row_t, row_d, row_s in zip(total, direct, diffuse)
                 for t, d, s in zip(row_t, row_d, row_s)),
             "model total spectrum does not equal direct plus diffuse")
    components = {}
    for name, model in models.items():
        components[name] = {
            "field": model["field"],
            "energy_W_m2": _integral(model["x"], model["y"], 400, 700),
            "ppfd_umol_m2_s": par_ppfd(model["x"], model["y"]),
        }
    for channel in ("dw_solar", "direct_n", "diffuse"):
        _require(sample["qc"][channel] == 0 and sample["values"][channel] is not None,
                 f"{channel}: missing observation or nonzero QC")
        value = sample["values"][channel]
        _require(not isinstance(value, bool) and math.isfinite(value),
                 f"{channel}: nonfinite observation")
    cosine = math.cos(math.radians(zenith))
    observed_direct = sample["values"]["direct_n"] * cosine
    observed_diffuse = sample["values"]["diffuse"]
    observed_global = sample["values"]["dw_solar"]
    observed_sum = observed_direct + observed_diffuse
    par_direct = components["direct_down"]["energy_W_m2"]
    positive_reference = observed_direct > 0
    bound = par_direct - observed_direct if positive_reference else None
    result = {
        "schema": SCHEMA,
        "status": "computed_descriptive_component_diagnostics",
        "observational_validation": False,
        "scientific_gate_passed": None,
        "scientific_acceptance_threshold": None,
        "new_physical_solver_runs": 0,
        "parameters_fitted": [],
        "source": daily["source"], "station": daily["station"],
        "sample_identity": {"time": sample["time"], "source_line": sample["source_line"],
                            "source_line_sha256": sample["source_line_sha256"],
                            "solar_zenith_deg_at_midpoint": zenith},
        "model_identity": {"canonical_sha256": canonical_sha256(experiment),
                           "source_binding_sha256": models["total_down"]["binding_sha256"],
                           "parameters_canonical_sha256": canonical_sha256(experiment["parameters"]),
                           "plan_sha256": plan["plan_sha256"],
                           "model_snapshot_utc": plan["model_snapshot_utc"]},
        "historical_ppfd_comparison_recomputed": comparison["comparison"],
        "model_par_components": {
            "band_nm": [400, 700], "measurement_plane": "horizontal",
            "method": "analytic integration of piecewise-linear spectral irradiance; exact photon weighting",
            "components": components,
            "diffuse_photon_fraction": components["diffuse_down"]["ppfd_umol_m2_s"] /
                components["total_down"]["ppfd_umol_m2_s"]
                if components["total_down"]["ppfd_umol_m2_s"] > 0 else None,
        },
        "observed_broadband_components": {
            "nominal_band_nm": [280, 3000],
            "direct_normal_W_m2": sample["values"]["direct_n"],
            "direct_horizontal_midpoint_proxy_W_m2": observed_direct,
            "diffuse_horizontal_W_m2": observed_diffuse,
            "global_horizontal_W_m2": observed_global,
            "component_sum_W_m2": observed_sum,
            "component_sum_minus_global_W_m2": observed_sum - observed_global,
            "diffuse_fraction": observed_diffuse / observed_sum
                if observed_sum > 0 and observed_diffuse >= 0 and observed_direct >= 0 else None,
            "negative_offsets_preserved": True,
            "qc": {channel: sample["qc"][channel] for channel in ("dw_solar", "direct_n", "diffuse")},
            "direct_plane_conversion": "mean(DNI) * cos(midpoint zenith); not mean(DNI * cos(zenith))",
        },
        "conditional_direct_band_bound": {
            "status": "computed_nominal_bound" if positive_reference else "not_evaluated_nonpositive_direct_reference",
            "model_subband_nm": [400, 700], "nominal_observation_band_nm": [280, 3000],
            "model_subband_direct_horizontal_W_m2": par_direct,
            "nominal_observed_full_band_direct_horizontal_proxy_W_m2": observed_direct,
            "lower_bound_model_full_band_minus_nominal_observation_W_m2": bound,
            "model_subband_to_nominal_observed_full_band_ratio": par_direct / observed_direct
                if positive_reference else None,
            "nominal_bound_exceeds_zero": bound > 0 if bound is not None else None,
            "model_full_band_integral_computed": False,
            "unmodelled_spectrum_filled_or_extrapolated": False,
            "inequality": "integral_280_3000(E_direct) >= integral_400_700(E_direct) for any nonnegative extension",
            "interpretation": "Conditional diagnostic of the prescribed atmospheric state and nominal direct component; not a measured full-band model residual or statistical rejection.",
            "assumptions_not_established": [
                "The snapshot and minute-mean observation represent the same atmospheric state and time.",
                "The nominal broadband band and direct-beam angular response are sufficiently comparable to the model definition.",
                "Actual instrument calibration, spectral response and uncertainty are adequate; no sample-specific values are available.",
                "The uncomputed extension of model irradiance outside 400--700 nm remains nonnegative.",
            ],
        },
        "limits": [
            "The archived clear-atmosphere inputs are prescribed, not independent measurements of clouds or aerosol.",
            "Model diffuse fraction is a PAR photon fraction; observed diffuse fraction is a broadband energy fraction. Their numerical difference is not a matched-band residual.",
            "Solar geometry uses the recorded midpoint. Subminute covariance and temporal averaging of model flux are unavailable.",
            "The bound does not determine whether clouds, aerosol, model physics or other unmatched conditions cause the discrepancy.",
            "The original PPFD comparison and all archived evidence remain unchanged.",
        ],
    }
    canonical_sha256(result)
    return result


def analyze_archive(archive_path, manifest_path, *, expected_manifest_sha256, raw_path=None):
    manifest, members, inputs = verified_archive(
        archive_path, manifest_path, expected_manifest_sha256=expected_manifest_sha256)
    plan = _json(members["plan.json"], "plan")
    experiment = _json(members["snapshot.json"], "snapshot")
    parameters = _json(members["parameters.json"], "parameters")
    archived_comparison = _json(members["comparison.json"], "comparison")
    _require(parameters == experiment.get("parameters") == plan.get("model_parameters"),
             "archive parameters, experiment and plan disagree")
    _require(manifest.get("plan_sha256") == plan.get("plan_sha256"), "manifest plan identity differs")
    if raw_path is not None:
        raw = Path(raw_path).read_bytes()
        _require(RAW_MEMBER not in members or members[RAW_MEMBER] == raw,
                 "external observation bytes differ from the archive")
        inputs["observation_container"] = "external_verified_input"
    else:
        _require(RAW_MEMBER in members, "this archive needs an explicit --raw observation file")
        raw = members[RAW_MEMBER]
        inputs["observation_container"] = RAW_MEMBER
    _require(isinstance(plan.get("source"), dict), "plan observation source missing")
    daily = parse_surfrad(raw, source_uri=plan["source"]["uri"],
                         expected_sha256=plan["source"]["sha256"])
    report = component_diagnostics(daily, experiment, plan)
    _require(manifest.get("source_binding_sha256") == report["model_identity"]["source_binding_sha256"],
             "snapshot source binding differs from the archive manifest")
    replayed = compare_par(daily, experiment, plan)
    _require(replayed == archived_comparison, "archived PAR comparison does not reproduce exactly")
    inputs["raw_observation_sha256"] = _sha(raw)
    inputs["historical_comparison_exactly_reproduced"] = True
    report["inputs"] = inputs
    sources = (Path(__file__), Path(atmosphere_surfrad.__file__), Path(atmosphere_observations.__file__))
    report["analysis_files_sha256"] = {"research_tools/" + path.name: _sha(path.read_bytes())
                                       for path in sources}
    report["analysis_file_sha256"] = report["analysis_files_sha256"]["research_tools/" + Path(__file__).name]
    report["analysis_binding_scope"] = "postprocessing only; historical numerical source binding is retained"
    canonical_sha256(report)
    return report


def render_markdown(report):
    components = report["model_par_components"]["components"]
    observed = report["observed_broadband_components"]
    bound = report["conditional_direct_band_bound"]
    comparison = report["historical_ppfd_comparison_recomputed"]
    rows = "\n".join(f"| {label} | {components[key]['energy_W_m2']:.9f} | {components[key]['ppfd_umol_m2_s']:.9f} |"
                     for key, label in (("total_down", "Полный"), ("direct_down", "Прямой"), ("diffuse_down", "Рассеянный")))
    lower = bound["lower_bound_model_full_band_minus_nominal_observation_W_m2"]
    ratio = bound["model_subband_to_nominal_observed_full_band_ratio"]
    bound_text = (f"Условная нижняя граница разности равна **{lower:.9f} Вт/м²**; отношение модельного прямого потока только в PAR к номинальному наблюдаемому полному прямому потоку — **{ratio:.9f}**."
                  if lower is not None else "При неположительном прямом измерении условная граница и отношение не вычисляются; инструментальное смещение сохранено.")
    return f"""# Дополнительная диагностика NOAA SURFRAD по сохранённому спектру

Новых физических расчётов: **0**. Архив, manifest и все его файлы проверены по байтам, SHA-256 и ZIP CRC. Основное сравнение PAR повторено точно: модель **{comparison['model']:.9f}** против наблюдения **{comparison['observed']:.9f} мкмоль/(м²·с)**. Наблюдательная валидация не установлена; `scientific_gate_passed: null`.

## Разложение модельного потока 400–700 нм

Это нисходящий поток на горизонтальную плоскость. Энергия интегрируется по полосе, PPFD — с точным энергетическим весом фотона для кусочно-линейного спектра.

| Компонент | Энергия, Вт/м² | PPFD, мкмоль/(м²·с) |
|---|---:|---:|
{rows}

## Номинальная широкополосная прямая составляющая наблюдения

DNI NOAA = **{observed['direct_normal_W_m2']:.9f} Вт/м²**. При зените середины минуты {report['sample_identity']['solar_zenith_deg_at_midpoint']:.2f}° его горизонтальная проекция равна **{observed['direct_horizontal_midpoint_proxy_W_m2']:.9f} Вт/м²**. Это приближение `mean(DNI) × cos(zenith_midpoint)`; среднее произведения за минуту недоступно.

Номинальная полоса прибора — 280–3000 нм. Любое неотрицательное продолжение модельного прямого спектра на эту полосу имеет интеграл не меньше уже вычисленного интеграла в 400–700 нм. {bound_text}

**Полный широкополосный модельный поток не вычислен.** Полученная граница условна: совпадение состояния атмосферы, времени и фактического спектрального и углового отклика не установлено. Она помогает исследовать несовпадение заданного модельного состояния и наблюдаемой прямой составляющей; сама по себе не устанавливает вклад облаков, аэрозоля или ошибки физики и не является статистическим тестом.

Модельная доля рассеянных фотонов в PAR и измеренная доля рассеянной широкополосной энергии относятся к разным полосам и величинам. Их разность не используется как ошибка модели. Исходные параметры, результаты и планы сохранены без изменения.

## Идентичность входов

- Manifest SHA-256: `{report['inputs']['manifest_sha256']}`.
- ZIP SHA-256: `{report['inputs']['archive_sha256']}`.
- Исходный NOAA SHA-256: `{report['inputs']['raw_observation_sha256']}`.
- Историческая привязка физических исходников: `{report['model_identity']['source_binding_sha256']}`.
- SHA-256 нового анализатора: `{report['analysis_file_sha256']}`.

Определения измерений: [официальный README NOAA](https://gml.noaa.gov/aftp/data/radiation/surfrad/bon/README_SURFRAD.txt), сохранённый в исходном архиве; [описание независимых компонентов SURFRAD](https://gml.noaa.gov/grad/surfrad/overview.html).
"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--expected-manifest-sha256", required=True)
    parser.add_argument("--raw", type=Path, help="Required for historical archives without the raw NOAA member")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--markdown", type=Path)
    args = parser.parse_args(argv)
    try:
        protected = {path.resolve() for path in (args.archive, args.manifest, args.raw) if path is not None}
        outputs = [path for path in (args.output, args.markdown) if path is not None]
        _require(len({path.resolve() for path in outputs}) == len(outputs), "output paths must differ")
        _require(all(path.resolve() not in protected for path in outputs), "output must not overwrite an input")
        report = analyze_archive(args.archive, args.manifest,
                                 expected_manifest_sha256=args.expected_manifest_sha256, raw_path=args.raw)
        rendered = [(args.output, (json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode())]
        if args.markdown:
            rendered.append((args.markdown, render_markdown(report).encode()))
        for path, payload in rendered:
            _require(not path.exists() or path.read_bytes() == payload,
                     f"refusing to alter an existing output: {path}")
        for path, payload in rendered:
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as handle:
                    handle.write(payload)
    except (ValidationError, OSError) as exc:
        parser.exit(2, f"SURFRAD diagnostic rejected: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
