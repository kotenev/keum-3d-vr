"""Reproduce v4 on disclosed challenges and audited retained model responses.

Every output is new. The sealed second-author failure is preserved and its v3
results are reproduced before the separate development adapter is scored. This
runner makes no model calls and provides no hidden or human-independent test.
"""
from __future__ import annotations

import argparse
import copy
from datetime import datetime, timezone
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'concept_engine'))
from scripts import selector_independent_challenge as first
from research_tools import selector_literal_fields as baseline
from research_tools import selector_explicit_constraints as candidate
from research_tools import selector_referent_replay as runner
from knowledge_graph import retrieve

SECOND = ROOT/'data/research_followup_2026-12-11/selector-second-challenge'
spec = importlib.util.spec_from_file_location('keum_disclosed_second_evaluator', SECOND/'evaluate.py')
second = importlib.util.module_from_spec(spec)
spec.loader.exec_module(second)


def now():
    return datetime.now(timezone.utc).isoformat()


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as handle:
        handle.write(encoded(value))


def sources():
    paths = {Path(__file__).resolve(), SECOND/'evaluate.py'}
    for module in list(sys.modules.values()):
        name = getattr(module, '__file__', None)
        if name:
            path = Path(name).resolve()
            if path.suffix == '.py' and path.is_relative_to(ROOT):
                paths.add(path)
    return {str(path.relative_to(ROOT)): {'sha256': sha(path), 'bytes': path.stat().st_size}
            for path in sorted(paths)}


def evaluate_second(suite):
    rows = []
    for case in suite['cases']:
        context = copy.deepcopy(case['context'])
        for hit in context['results']:
            hit['concept']['label'] = hit['concept']['name']
        raw = list(case['raw_selected_ids'])
        graph = {'schema': 'keum.knowledge_graph.v1',
                 'nodes': [copy.deepcopy(hit['concept']) for hit in context['results']], 'edges': []}
        retrieved = retrieve(copy.deepcopy(graph), context['query'], k=8)
        visible = [hit['concept']['id'] for hit in retrieved['results']]
        outputs = {'v3': second.call_policy(baseline.apply_policy, context, raw),
                   'v4': second.call_policy(candidate.apply_policy, context, raw),
                   'v4_after_synthetic_retrieval': second.call_policy(candidate.apply_policy, retrieved, visible)}
        rows.append({'case_id': case['case_id'], 'pair_id': case['pair_id'], 'language': case['language'],
                     'feature': case['feature'], 'context': context, 'raw_selected_ids': raw,
                     'expected_ids': case['expected_ids'], 'expected_topology_asserted': case.get('expected_topology_asserted', {}),
                     'outputs': outputs, 'scores': {name: second.score(case, value) for name, value in outputs.items()},
                     'synthetic_retrieval': {'context': retrieved, 'graph': graph,
                                             'expected_positive_evidence_in_context': set(case['expected_ids']) <= set(visible)}})
    return rows


def run(directory):
    directory.mkdir(parents=True, exist_ok=False)
    first_suite, first_seal = first.load_sealed(first.DEFAULT_DIR/'challenge-sealed.json', first.DEFAULT_DIR/'seal.json')
    second_seal = json.loads((SECOND/'seal.json').read_bytes())
    if sha(SECOND/'suite.json') != second_seal['suite_sha256']:
        raise ValueError('Second challenge was modified')
    original = json.loads((SECOND/'results-compatible.json').read_bytes())
    baseline_bindings = json.loads((SECOND/'runtime_source_hashes_before.json').read_bytes())
    for path, binding in baseline_bindings.items():
        if sha(ROOT/path) != binding['sha256']:
            raise ValueError('Sealed v3 runtime source changed: ' + path)
    bound_sources = sources()
    bound_inputs = {str(path.relative_to(ROOT)): {'sha256': sha(path), 'bytes': path.stat().st_size}
                    for path in (first.DEFAULT_DIR/'challenge-sealed.json', first.DEFAULT_DIR/'seal.json',
                                 SECOND/'suite.json', SECOND/'seal.json', SECOND/'results-compatible.json',
                                 SECOND/'runtime_source_hashes_before.json')}
    registration = {'schema': 'keum.explicit-constraints-replay-registration.v1',
                    'registered_at_utc': now(), 'sources': bound_sources, 'inputs': bound_inputs,
                    'new_model_inference': False, 'independent_human_validation': False,
                    'hidden_holdout': False, 'production_policy_promoted': False,
                    'stage': 'development_after_disclosure_of_second_author_challenge'}
    save(directory/'registration.json', registration)
    for path in bound_sources:
        destination = directory/'executed-sources'/path
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open('xb') as handle:
            handle.write((ROOT/path).read_bytes())
    second_suite = json.loads((SECOND/'suite.json').read_bytes())
    second_rows = evaluate_second(second_suite)
    second_summary = {name: second.summarize(second_rows, name)
                      for name in ('v3', 'v4', 'v4_after_synthetic_retrieval')}
    original_by_id = {row['case_id']: row for row in original['results']}
    for row in second_rows:
        old = original_by_id[row['case_id']]
        if row['outputs']['v3']['ids'] != old['outputs']['v3']['ids'] or row['scores']['v3'] != old['scores']['v3']:
            raise ValueError('Original v3 failure does not reproduce: ' + row['case_id'])
    first_rows = first.evaluate(first_suite, baseline.apply_policy, candidate.apply_policy, retrieve)
    first_summary = first.summarize(first_rows)
    for name, value in (('second-challenge-results.json.gz', second_rows), ('first-challenge-results.json.gz', first_rows)):
        with (directory/name).open('xb') as handle:
            handle.write(gzip.compress(encoded(value), mtime=0))

    # The original archived-input verifier continues checking every context,
    # response, baseline decision and expected label before scoring the adapter.
    runner.candidate = SimpleNamespace(VERSION=candidate.VERSION, literal=candidate.spatial,
                                       render=candidate.render, apply_policy=candidate.apply_policy)
    runner.CODE_PATHS = (*runner.CODE_PATHS, 'research_tools/selector_literal_fields.py',
                         'research_tools/selector_explicit_constraints.py',
                         'scripts/selector_explicit_constraints_replay.py')
    retained, documents = runner.replay()
    for path, binding in retained['source_bindings'].items():
        if sha(ROOT/path) != binding['sha256']:
            raise ValueError('Archived replay input changed during execution: ' + path)
    retained_dir = directory/'retained-replay'
    retained_dir.mkdir()
    for name, payload in documents.items():
        with (retained_dir/name).open('xb') as handle:
            handle.write(payload)
    for path, binding in {**bound_sources, **bound_inputs}.items():
        if sha(ROOT/path) != binding['sha256']:
            raise ValueError('Bound source/input changed during execution: ' + path)
    acceptance = (first_summary['contract_acceptance'] and
                  second_summary['v4']['contract_pass'] == len(second_rows) and
                  second_summary['v4_after_synthetic_retrieval']['contract_pass'] == len(second_rows) and
                  retained['no_regressions_on_exposed_inputs'] and
                  retained['synthetic_contrasts']['cases'] == retained['synthetic_contrasts']['passed'])
    summary = {'schema': 'keum.explicit-constraints-development-replay.v1',
               'completed_at_utc': now(), 'version': candidate.VERSION,
               'registration_sha256': sha(directory/'registration.json'),
               'first_exposed_challenge': first_summary, 'second_exposed_challenge': second_summary,
               'retained_cohorts': retained['cohorts'], 'retained_synthetic_contrasts': retained['synthetic_contrasts'],
               'original_v3_negative_result_reproduced': True,
               'no_regressions_on_retained_inputs': retained['no_regressions_on_exposed_inputs'],
               'acceptance': acceptance, 'scope': {
                   'new_model_calls': 0, 'independent_human_validation': False,
                   'hidden_holdout': False, 'production_policy_promoted': False,
                   'fresh_independent_post_fix_challenge': False,
                   'statement': 'Exposed regression repair and retained-input replay; no generalization estimate.'}}
    save(directory/'summary.json', summary)
    inventory = {str(path.relative_to(directory)): {'sha256': sha(path), 'bytes': path.stat().st_size}
                 for path in sorted(directory.rglob('*')) if path.is_file()}
    save(directory/'artifact-index.json', {'schema': 'keum.explicit-constraints-artifacts.v1', 'files': inventory})
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, required=True)
    args = parser.parse_args(argv)
    summary = run(args.directory)
    print(json.dumps({key: value for key, value in summary.items() if key != 'second_exposed_challenge'}, ensure_ascii=False))
    print(json.dumps({'second_exposed_challenge': summary['second_exposed_challenge']}, ensure_ascii=False))
    return int(not summary['acceptance'])


if __name__ == '__main__':
    raise SystemExit(main())
