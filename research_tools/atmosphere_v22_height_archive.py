"""Package/audit the executed four-level height study without new solver calls."""
from __future__ import annotations

import argparse
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
import zipfile

from labs.concave.advanced import study
from .atmosphere_convergence import analyze_study


def encoded(value):
    return (json.dumps(value, indent=2, allow_nan=False)+'\n').encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return sha(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode())


def preserve(path, value):
    raw = encoded(value)
    if path.exists():
        if json.loads(path.read_bytes()) != value:
            raise ValueError('Refusing to overwrite different evidence: ' + str(path))
    else:
        with path.open('xb') as stream:
            stream.write(raw)


def package(study_dir, spectral_dir, output):
    output.mkdir(parents=True, exist_ok=True)
    convergence = analyze_study(study_dir)
    plan = json.loads((study_dir/'plan.json').read_bytes())
    # Completed resume must only validate preserved checkpoints. Installing a
    # guard here tests that boundary; this guard is not a physical-model mock.
    original = study.run_experiment
    calls = []
    def forbidden(*args, **kwargs):
        calls.append(True)
        raise AssertionError('Completed study attempted a new physical run')
    study.run_experiment = forbidden
    try:
        report = study.run_study(plan, study_dir, resume=True)
    finally:
        study.run_experiment = original
    if calls:
        raise AssertionError('Completed resume unexpectedly ran a solver')
    a = json.loads(gzip.decompress((spectral_dir/'results/source_02.json.gz').read_bytes()))
    b = json.loads((study_dir/'baseline.json').read_bytes())['result']
    raw_hashes, scientific_hashes = [canonical(a), canonical(b)], []
    for value in (a, b):
        normalized = deepcopy(value)
        del normalized['diagnostics']['elapsed_wall_s']
        scientific_hashes.append(canonical(normalized))
    repeat = {'schema': 'keum.actual-coupled-repeat.v1',
        'first': 'spectral-campaign/results/source_02.json.gz',
        'second': 'height-study/study.zip::baseline.json::result',
        'source_binding_sha256': a['source_binding']['sha256'],
        'exact_parameter_equality': a['parameters'] == b['parameters'],
        'full_result_canonical_sha256': raw_hashes,
        'only_excluded_path': 'diagnostics.elapsed_wall_s',
        'scientific_payload_canonical_sha256': scientific_hashes,
        'scientific_payloads_exactly_equal': scientific_hashes[0] == scientific_hashes[1],
        'separate_solver_executions': 2, 'new_calls_in_this_audit': 0,
        'independent_implementation': False, 'observational_validation': False}
    members = {p.name: p.read_bytes() for p in sorted(study_dir.iterdir()) if p.is_file()}
    path = output/'study.zip'
    if path.exists():
        with zipfile.ZipFile(path) as archive:
            if set(archive.namelist()) != set(members) or any(archive.read(k) != v for k, v in members.items()):
                raise ValueError('Existing height archive differs')
    else:
        with zipfile.ZipFile(path, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for name, raw in members.items():
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, raw, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(path) as archive:
        if archive.testzip() is not None or any(archive.read(k) != v for k, v in members.items()):
            raise ValueError('Height archive failed CRC or exact-byte replay')
    manifest = {'schema': 'keum.v22-height-study-archive.v1',
        'source_binding_sha256': plan['source_binding']['sha256'], 'plan_sha256': plan['plan_sha256'],
        'archive': {'path': path.name, 'bytes': path.stat().st_size, 'sha256': sha(path.read_bytes())},
        'members': {name: {'bytes': len(raw), 'sha256': sha(raw)} for name, raw in members.items()},
        'complete_coupled_runs': len(plan['variants']), 'zip_crc_and_all_bytes_verified': True,
        'completed_resume_solver_guard_installed': True, 'new_solver_calls_in_packaging': len(calls),
        'packager_sha256': sha(Path(__file__).read_bytes())}
    for name, value in (('study-report.json', report), ('convergence.json', convergence),
                         ('repeat-verification.json', repeat), ('archive-manifest.json', manifest)):
        preserve(output/name, value)
    return manifest, convergence


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study', type=Path, required=True)
    parser.add_argument('--spectral', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    manifest, convergence = package(args.study, args.spectral, args.output)
    print(json.dumps({'complete_coupled_runs': manifest['complete_coupled_runs'],
                      'conditional_convergence_gate_passed': convergence['conditional_convergence_gate_passed'],
                      'archive_sha256': manifest['archive']['sha256']}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
