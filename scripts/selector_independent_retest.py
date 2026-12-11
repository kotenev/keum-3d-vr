"""Retest an exposed challenge after fixes; never call this a hidden holdout."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'concept_engine'))
from scripts import selector_independent_challenge as challenge


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=challenge.DEFAULT_DIR/'development-retest.json')
    parser.add_argument('--registration', type=Path, default=challenge.DEFAULT_DIR/'development-registration.json')
    parser.add_argument('--require-all', action='store_true')
    args = parser.parse_args(argv)
    suite, seal = challenge.load_sealed(challenge.DEFAULT_DIR/'challenge-sealed.json', challenge.DEFAULT_DIR/'seal.json')
    sources = dict(seal['implementation'])
    for path in ('research_tools/selector_literal_fields.py', 'scripts/selector_independent_challenge.py',
                 'scripts/selector_independent_retest.py', 'concept_engine/knowledge_graph.py',
                 'concept_engine/lexical_retrieval.py'):
        sources[path] = challenge.sha256(ROOT/path)
    registration = {'schema': 'keum.synthetic-selector-development-registration.v1',
                    'registered_at': datetime.now(timezone.utc).isoformat(),
                    'challenge_sha256': seal['challenge_sha256'], 'implementation': sources,
                    'status': 'exposed_development_after_baseline',
                    'command_argv': sys.argv, 'new_model_inference': False}
    if args.output.exists() or args.registration.exists():
        raise FileExistsError('Retained experiments cannot be overwritten')
    challenge.save_new(args.registration, registration)
    from research_tools.selector_referent_matching import apply_policy as baseline
    from research_tools.selector_literal_fields import apply_policy as candidate
    from knowledge_graph import retrieve
    results = challenge.evaluate(suite, baseline, candidate, retrieve)
    for path, digest in sources.items():
        if challenge.sha256(ROOT/path) != digest:
            raise ValueError(f'source changed during execution: {path}')
    report = {'schema': 'keum.synthetic-selector-development-retest.v1',
              'completed_at': datetime.now(timezone.utc).isoformat(),
              'execution_completed': True, 'challenge_sha256': seal['challenge_sha256'],
              'registration_sha256': challenge.sha256(args.registration),
              'implementation': sources, 'summary': challenge.summarize(results),
              'scope': {**suite['scope'], 'fresh_hidden_evaluation': False,
                        'independent_human_validation': False,
                        'production_policy_promoted': False,
                        'status': 'exposed_development_regression'},
              'results': results}
    challenge.save_new(args.output, report)
    print(json.dumps({'output': str(args.output), **report['summary']}, ensure_ascii=False))
    return int(args.require_all and not report['summary']['contract_acceptance'])


if __name__ == '__main__':
    raise SystemExit(main())
