"""Local policy experiment on original v7 outputs; never a new model run."""
import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', type=Path, default=Path('build/selector-v8-policy-replay.json'))
args = parser.parse_args()
destination = args.output if args.output.is_absolute() else REPO / args.output
if destination.exists():
    parser.error('Output already exists; choose a new path: ' + str(destination))
sys.path.insert(0, str(REPO / 'concept_engine'))
from evaluate_selection import build, digest, fixture_context, score_ids
from grounded_answer import evidence, grounded_answer
from knowledge_graph import retrieve
from selection_policy import selection_contract, selector_request_hints


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def deny(event, _args):
    if event.startswith('socket.') or event in {'subprocess.Popen', 'os.system', 'os.posix_spawn', 'os.fork', 'os.exec'}:
        raise RuntimeError('No network or child process permitted in a retained-response policy experiment')


sys.addaudithook(deny)
analysis_path = REPO / 'data/selector_v7_error_analysis_2026-12-06/analysis.json'
original = json.loads(analysis_path.read_bytes())
graph = build()
results = {}
new_positive_regressions = []
changed = []
for suite, analysis in original['suites'].items():
    source = analysis['source']
    archive = REPO / source['original_zip_path']
    assert sha(archive) == source['original_zip_sha256']
    with zipfile.ZipFile(archive) as z:
        raw = z.read(source['report_member'])
    assert hashlib.sha256(raw).hexdigest() == source['report_sha256']
    report = json.loads(raw)
    benchmark = json.loads((REPO / source['benchmark']).read_bytes())
    assert sha(REPO / source['benchmark']) == source['benchmark_sha256']
    cases = {case['id']: case for case in benchmark['cases']}
    scores = []
    for row in report['cases']:
        ctx = fixture_context(graph, cases[row['id']]) if report['retrieval_mode'] == 'fixture' else retrieve(graph, row['query'], 8)
        assert row['visible_ids'] == [hit['concept_id'] for hit in evidence(ctx)]
        assert row['selector_context_sha256'] == digest({'query': row['query'], 'evidence': evidence(ctx)})
        captured = row['selector_response']
        assert captured['status'] in {'response', 'not_attempted'}
        choose = (lambda _context, response=captured.get('response'): response) if captured['status'] == 'response' else None
        answer = grounded_answer(ctx, choose)
        assert answer['selected_concept_ids'] == row['selected_ids']
        assert answer['selection_status'] == row['selection_status']
        raw_exact = (row['selection_scores'] or {}).get('exact_match')
        current_exact = score_ids(answer['effective_concept_ids'], row['expected_ids'])['exact_match']
        old_exact = row['end_to_end_scores']['exact_match']
        info = {
            'id': row['id'], 'query': row['query'], 'expected_ids': row['expected_ids'],
            'original_raw_ids': row['selected_ids'], 'original_raw_exact': raw_exact,
            'original_pipeline_ids': row['effective_selected_ids'], 'original_pipeline_exact': old_exact,
            'local_policy_ids': answer['effective_concept_ids'], 'local_policy_exact': current_exact,
            'local_policy_reason': answer['selection_policy'].get('reason'),
            'original_context_sha256_verified': row['selector_context_sha256'],
            'local_requested_fields': selection_contract(ctx)['requested_fields'],
            'local_request_analysis': selector_request_hints(ctx),
        }
        scores.append(info)
        if row['effective_selected_ids'] != answer['effective_concept_ids'] or old_exact != current_exact:
            changed.append({'suite': suite, **info})
        if row['expected_ids'] and old_exact == 1 and current_exact != 1:
            new_positive_regressions.append({'suite': suite, **info})
    results[suite] = {
        'case_count': len(scores), 'raw_completed_count': report['selection_quality']['completed_responses'],
        'original_raw_exact_count': sum(row['original_raw_exact'] == 1 for row in scores),
        'original_pipeline_exact_count': sum(row['original_pipeline_exact'] == 1 for row in scores),
        'local_pipeline_exact_count': sum(row['local_policy_exact'] == 1 for row in scores),
        'original_raw_correct_abstention_rate': report['selection_quality']['correct_abstention_rate'],
        'original_raw_false_abstention_rate': report['selection_quality']['false_abstention_rate'],
        'original_gates_passed': report['gates_passed'],
        'local_false_policy_abstentions_on_answerable_cases': sum(bool(row['expected_ids']) and not row['local_policy_ids'] for row in scores),
        'cases': scores,
    }
output = {
    'schema': 'keum.local-policy-experiment-on-retained-v7.v1',
    'status': 'verified' if not new_positive_regressions else 'positive_regression',
    'source_head_sha': original['source_head_sha'],
    'historical_analysis_sha256': sha(analysis_path),
    'local_implementation_sha256': {str(path.relative_to(REPO)): sha(path) for name in (
        'grounded_answer.py', 'knowledge_platform.py', 'knowledge_graph.py', 'lexical_retrieval.py',
        'selection_policy.py', 'evaluate_selection.py') for path in [REPO / 'concept_engine' / name]},
    'new_model_inference': False, 'model_prompt_executed': False,
    'original_context_and_raw_selection_verified_case_count': sum(row['case_count'] for row in results.values()),
    'historical_raw_metrics_changed': False, 'historical_analysis_rewritten': False,
    'scope': 'Local prepublication v8 deterministic policy applied to exact visible contexts and original v7 responses. This is not a v8 model evaluation, not independent holdout, and does not change original v7 gates or history.',
    'new_positive_regressions': new_positive_regressions,
    'changed_pipeline_cases': changed,
    'suites': results,
}
destination.parent.mkdir(parents=True, exist_ok=True)
output['runner_sha256'] = sha(Path(__file__))
with destination.open('x', encoding='utf-8') as stream:
    stream.write(json.dumps(output, ensure_ascii=False, indent=2) + '\n')
print(json.dumps({
    'status': output['status'],
    'verified_cases': output['original_context_and_raw_selection_verified_case_count'],
    'positive_regressions': len(new_positive_regressions), 'changed_cases': len(changed),
    'suites': {suite: {key: value for key, value in row.items() if key != 'cases'} for suite, row in results.items()},
    'report': str(destination), 'sha256': sha(destination),
}, ensure_ascii=False))
assert not new_positive_regressions
assert output['original_context_and_raw_selection_verified_case_count'] == 216
