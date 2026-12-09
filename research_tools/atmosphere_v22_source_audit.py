"""Independent incident-source quadratures for a frozen 2.2 spectral plan."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from labs.concave.advanced import photodata
from labs.concave.advanced.settings import Experiment
from labs.concave.advanced.spectral import BAND_EDGES_NM, BREAKPOINTS_NM
from .atmosphere_spectral_diagnostics import integrate_samples, canonical_sha256
from .atmosphere_v22_spectral_campaign import read_plan


def analyze(directory):
    plan = read_plan(directory)
    native = np.asarray(photodata._read('solar_reference.json')['wavelengths_nm'])
    lo, hi = 120.5, 400.
    breaks = np.unique(np.r_[BAND_EDGES_NM, BREAKPOINTS_NM])
    sides = np.r_[breaks, np.nextafter(breaks, -np.inf), np.nextafter(breaks, np.inf)]
    sides = sides[(sides >= lo) & (sides <= hi)]
    temperatures = [250., 255., 265., 273.]
    references = []
    for spacing in (.1, .05, .025):
        waves = np.unique(np.r_[native[(native >= lo) & (native <= hi)],
                                np.arange(lo, hi, spacing), sides, hi])
        sigma, _ = photodata.cross_sections(waves, temperatures, species=['O3'],
            temperature_policy='raise', return_diagnostics=True)
        q, _ = photodata.quantum_yields(waves, temperatures, temperature_policy='raise',
                                       return_diagnostics=True)
        kernel = sigma['O3']*q['J_O3_O2_O1D']
        flux = photodata.solar_spectrum(waves)['photon_flux_m2_s_nm']
        value = integrate_samples(waves, kernel, flux)
        references.append({'added_spacing_nm': spacing, 'points': len(waves),
                           'integrals_s1': value.tolist()})
    reference, cases = value.copy(), []
    for name, parameters in plan['tasks'].items():
        grid = Experiment.from_dict(parameters).grids()[1]
        source = photodata.solar_spectrum(grid)['photon_flux_m2_s_nm']
        restored = np.interp(waves, grid, source)
        total = integrate_samples(waves, kernel, restored)
        cases.append({'task': name, 'points': len(grid), 'integrals_s1': total.tolist(),
                      'relative_difference_percent': (100*(total/reference-1)).tolist()})
    differences = [float(np.max(np.abs(np.asarray(a['integrals_s1'])/b['integrals_s1']-1)))
                   for a, b in zip(references[:-1], references[1:])]
    dependencies = [Path(photodata.__file__), photodata.DATA/'solar_reference.json',
                    photodata.DATA/'photochemical_spectra.json', Path(__file__)]
    report = {'schema': 'keum.v22-protected-source-quadrature.v1',
        'plan_sha256': plan['plan_sha256'], 'temperatures_K': temperatures,
        'reference_levels': references, 'reference_relative_changes': differences,
        'reference_total_relative_tolerance': 1e-5,
        'reference_resolution_check_passed': all(d <= 1e-5 for d in differences),
        'cases': cases, 'dependencies_sha256': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in dependencies},
        'scope': 'New incident-source quadratures only, using the exact planned transport grids; no attenuation, no cosine, no fitted source multiplier',
        'atmospheric_convergence_established': False, 'observational_validation': False}
    report['report_sha256'] = canonical_sha256(report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error('Output exists; preserve the previous audit')
    report = analyze(args.directory)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    print(json.dumps({'reference_resolution_check_passed': report['reference_resolution_check_passed'],
                      'source_cases': len(report['cases']), 'output': str(args.output)}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
