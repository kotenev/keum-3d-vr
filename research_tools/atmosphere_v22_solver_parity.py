"""Re-run controlled comparisons with the preserved pre-optimization solver."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import time

import numpy as np

from labs.concave.advanced import radiation

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT/'data/atmosphere_v22_2026-12-09/solver-parity/reference-radiation.py'
# Git blob prior to the 2.2 vectorization; bytes are retained alongside report.
REFERENCE_SHA256 = "bf13e919e3c6fe39f8ac3dbf4798f59db2e99575ebf8ab88427dd34c2fbc0631"
FIELDS = ('actinic_photon_flux_m2_s_nm', 'direct_down_flux_W_m2_nm',
          'diffuse_down_flux_W_m2_nm', 'diffuse_up_flux_W_m2_nm', 'absorbed_W_m2_nm')


def run():
    if hashlib.sha256(REFERENCE.read_bytes()).hexdigest() != REFERENCE_SHA256:
        raise ValueError("Preserved solver bytes differ from the pinned reference")
    spec = importlib.util.spec_from_file_location('preserved_radiation', REFERENCE)
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    rows = []
    for name, changes in (
        ('day_spherical', {}), ('twilight_spherical', {'solar_zenith_deg': 95}),
        ('night_spherical', {'solar_zenith_deg': 110}),
        ('plane_emission', {'direct_geometry': 'plane_parallel', 'emission_photons_m3_s_nm': 1e10}),
        ('mixed_emission_reflection', {'emission_photons_m3_s_nm': 1e10, 'surface_albedo': .8}),
    ):
        parameters = dict(z_edges_m=np.linspace(0, 100000, 20),
            wavelengths_nm=np.arange(200., 601., 20.), solar_irradiance_W_m2_nm=1.,
            absorption_m_inv=1e-5, scattering_m_inv=1e-5, solar_zenith_deg=55.,
            direct_geometry='spherical', max_subdivisions=16, n_streams=2)
        parameters.update(changes)
        results, timings = [], []
        for module in (old, radiation):
            start = time.monotonic()
            results.append(module.solve_column(**parameters))
            timings.append(time.monotonic()-start)
        differences = {}
        for field in FIELDS:
            a, b = [np.asarray(r[field]) for r in results]
            difference = float(np.max(np.abs(b-a)))
            scale = float(max(np.max(np.abs(a)), np.max(np.abs(b))))
            relative = 0. if scale == 0 else difference/scale
            differences[field] = {'maximum_absolute_difference': difference,
                                   'maximum_difference_normalized_by_field_max': relative}
        passed = all(d['maximum_difference_normalized_by_field_max'] <= 2e-12 for d in differences.values())
        if not passed:
            raise AssertionError('Numerical parity failed: ' + name)
        rows.append({'case': name, 'relative_tolerance': 2e-12, 'passed': passed,
                     'differences': differences, 'before_seconds': timings[0],
                     'after_seconds': timings[1], 'observed_speed_ratio': timings[0]/timings[1]})
    return {'schema': 'keum.solver-vectorization-parity.v1',
            'reference_file_sha256': hashlib.sha256(REFERENCE.read_bytes()).hexdigest(),
            'current_file_sha256': hashlib.sha256(Path(radiation.__file__).read_bytes()).hexdigest(),
            'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'cases': rows, 'all_parity_checks_passed': True,
            'scope': 'Equality to preserved discrete solver in these controlled columns; timings from one local run, not a performance guarantee',
            'observational_validation': False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error('Output exists; preserve earlier timing evidence')
    report = run()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    print(json.dumps({'all_parity_checks_passed': True, 'cases': len(report['cases']),
                      'output': str(args.output)}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
