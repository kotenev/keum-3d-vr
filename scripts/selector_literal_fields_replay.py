"""Run the new opt-in field guards through the unchanged archived-input audit.

This is exposed regression replay. It generates no model response and establishes
no independently reviewed labels. The complete historical retrieval/context/raw
response audits from the existing replay runner remain enabled.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'concept_engine'))
from scripts import selector_independent_challenge as challenge
from research_tools import selector_literal_fields as candidate
from research_tools import selector_referent_replay as runner


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, default=challenge.DEFAULT_DIR/'retained-replay')
    args = parser.parse_args(argv)
    args.directory.mkdir(parents=True, exist_ok=False)
    added_paths = ('research_tools/selector_literal_fields.py',
                   'scripts/selector_literal_fields_replay.py')
    registration = {'schema': 'keum.literal-field-retained-replay-registration.v1',
                    'registered_at': datetime.now(timezone.utc).isoformat(),
                    'new_model_inference': False, 'independent_holdout': False,
                    'source_bindings': {path: challenge.sha256(ROOT/path) for path in added_paths},
                    'method': 'Run the existing retained-input verifier with an explicitly substituted opt-in adapter. Every context, raw response, gold and frozen baseline is still checked.'}
    challenge.save_new(args.directory/'registration.json', registration)
    runner.candidate = SimpleNamespace(VERSION=candidate.VERSION, literal=candidate.spatial,
                                       render=candidate.render, apply_policy=candidate.apply_policy)
    runner.CODE_PATHS = (*runner.CODE_PATHS, *added_paths)
    report, documents = runner.replay()
    for path, binding in report['source_bindings'].items():
        if challenge.sha256(ROOT/path) != binding['sha256']:
            raise ValueError(f'Source or evidence changed during replay: {path}')
    report['field_guard_extension'] = {
        'version': candidate.VERSION, 'production_policy_promoted': False,
        'fresh_model_calls': 0, 'independent_holdout': False,
        'challenge_used_for_development': 'data/research_followup_2026-12-11/selector/challenge-sealed.json',
        'baseline_failures_preserved': True,
        'registration_sha256': challenge.sha256(args.directory/'registration.json')}
    documents['report.json'] = runner.previous.encoded(report)
    manifest = {'schema': 'keum.literal-field-retained-replay-bundle.v1',
                'files': {name: {'sha256': runner.previous.sha(payload), 'bytes': len(payload)}
                          for name, payload in documents.items()}}
    documents['manifest.json'] = runner.previous.encoded(manifest)
    for name, payload in documents.items():
        with (args.directory/name).open('xb') as handle:
            handle.write(payload)
    print(json.dumps({'status': report['acceptance'], 'cohorts': report['cohorts'],
                      'synthetic_contrasts': report['synthetic_contrasts'],
                      'no_regressions': report['no_regressions_on_exposed_inputs']}, ensure_ascii=False))
    return int(not report['no_regressions_on_exposed_inputs']
               or report['synthetic_contrasts']['cases'] != report['synthetic_contrasts']['passed'])


if __name__ == '__main__':
    raise SystemExit(main())
