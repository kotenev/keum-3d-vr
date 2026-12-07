"""Audit v9's deterministic guard/policy against immutable v8 responses.

This never runs a model. Baseline and candidate imports are isolated in separate
processes, each denying network and further subprocesses before evaluation.
The candidate prompt is constructed with an intercepted transport only; its
influence on actual model choices cannot be measured by this experiment.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile
from unittest import mock

MODULES = (
    'grounded_answer.py', 'knowledge_platform.py', 'knowledge_graph.py',
    'lexical_retrieval.py', 'selection_policy.py', 'evaluate_selection.py',
)
GUARD_KEYS = ('missing_literal_fields', 'missing_literal_calibration')
INPUTS = (
    'data/catalog.json', 'data/references.json', 'data/entity_geometry_index.json',
    'data/new_concepts_mathematics.json',
    'reconstruction/results/concept_image_links_581.json',
)
GAPS = {'holdout': ('h21', 'h28'), 'challenge': ('n33', 'n34')}
ANALYSIS = 'data/selector_v8_error_analysis_2026-12-06/analysis.json'
ARCHIVE = 'data/selector_v8_ci_2026-12-06'


def sha_bytes(value):
    return hashlib.sha256(value).hexdigest()


def sha_file(path):
    return sha_bytes(path.read_bytes())


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def offline_only(event, _args):
    if event.startswith('socket.') or event in {
            'subprocess.Popen', 'os.system', 'os.posix_spawn', 'os.fork', 'os.exec'}:
        raise RuntimeError('Network and further child processes are forbidden during retained-response analysis')


def run_phase(args):
    repo = args.repo.resolve()
    root = args.baseline_root.resolve() if args.phase == 'baseline' else repo
    sys.path.insert(0, str(root))
    sys.path.insert(0, str(root / 'concept_engine'))
    sys.addaudithook(offline_only)
    from evaluate_selection import build, digest, fixture_context, score_ids
    from grounded_answer import evidence, grounded_answer
    from knowledge_graph import retrieve
    from selection_policy import selection_contract, selector_request_hints, visible_records
    import knowledge_platform

    historical_path = repo / ANALYSIS
    historical_bytes = historical_path.read_bytes()
    history = json.loads(historical_bytes)
    implementation_before = {
        'concept_engine/' + name: sha_file(root / 'concept_engine' / name)
        for name in MODULES
    }
    input_before = {name: sha_file(root / name) for name in INPUTS}
    if args.phase == 'baseline':
        assert implementation_before == history['source_files_sha256']
        from knowledge_service.evaluation_acceptance import verify_report, FIXTURE_GATES
        for name, value in history['audit_helper_files_sha256'].items():
            assert sha_file(root / name) == value, ('baseline audit helper mismatch', name)
    else:
        for name in INPUTS:
            assert input_before[name] == sha_file(args.baseline_root / name), ('changed input', name)

    graph = build()
    suites = {}
    for suite, recorded_analysis in history['suites'].items():
        source = recorded_analysis['source']
        zip_path = repo / ARCHIVE / source['collection_relative_zip_path']
        archive_bytes = zip_path.read_bytes()
        assert sha_bytes(archive_bytes) == source['original_zip_sha256']
        assert len(archive_bytes) == source['original_zip_size_bytes']
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
            report_bytes = archive.read(source['report_member'])
        assert sha_bytes(report_bytes) == source['report_sha256']
        report = json.loads(report_bytes)
        benchmark_bytes = (root / source['benchmark']).read_bytes()
        assert sha_bytes(benchmark_bytes) == source['benchmark_sha256']
        benchmark = json.loads(benchmark_bytes)
        cases = {case['id']: case for case in benchmark['cases']}
        historical_scores = {case['id']: case for case in recorded_analysis['case_scores']}
        exact_source_audit = None
        if args.phase == 'baseline':
            thresholds = FIXTURE_GATES if suite == 'fixture' else benchmark['pre_registration']['thresholds']
            exact_source_audit = verify_report(report, benchmark, graph, thresholds, report['retrieval_mode'])
            assert exact_source_audit == recorded_analysis['exact_source_recorded_response_replay']

        rows = []
        for original in report['cases']:
            case = cases[original['id']]
            assert original['query'] == case['query']
            assert original['expected_ids'] == case['relevant_ids']
            ctx = (fixture_context(graph, case) if report['retrieval_mode'] == 'fixture'
                   else retrieve(graph, original['query'], 8))
            observed = evidence(ctx)
            context_digest = digest({'query': original['query'], 'evidence': observed})
            assert original['selector_context_sha256'] == context_digest
            assert original['visible_ids'] == [hit['concept_id'] for hit in observed]
            assert original['retrieved_ids'] == [hit['concept']['id'] for hit in ctx['results']]
            hints = selector_request_hints(ctx)
            contract = selection_contract(ctx)
            if args.phase == 'baseline':
                assert original['selector_request_analysis_sha256'] == digest(hints)

            captured_response = original['selector_response']
            assert captured_response['status'] in {'response', 'not_attempted'}
            raw = captured_response.get('response')
            select = (lambda _ctx, response=raw: response) if captured_response['status'] == 'response' else None
            answer = grounded_answer(ctx, select)
            assert answer['selected_concept_ids'] == original['selected_ids']
            assert answer['selection_status'] == original['selection_status']
            candidate_exact = score_ids(answer['effective_concept_ids'], original['expected_ids'])['exact_match']
            if args.phase == 'baseline':
                assert answer['effective_concept_ids'] == original['effective_selected_ids']
                assert candidate_exact == original['end_to_end_scores']['exact_match']

            original_raw_exact = (original['selection_scores'] or {}).get('exact_match')
            saved = historical_scores[original['id']]
            assert saved['raw_exact'] == original_raw_exact
            assert saved['pipeline_exact'] == original['end_to_end_scores']['exact_match']
            assert saved['selector_response'] == captured_response
            blocking = {key: hints[key] for key in GUARD_KEYS if hints.get(key)}
            payload_proof = None
            if captured_response['status'] == 'response':
                captured = []
                def transport(request, **_kwargs):
                    captured.append(json.loads(request.data))
                    return io.StringIO(json.dumps({'choices': [{'message': {'content': raw}}]}))
                with mock.patch.dict(os.environ, {
                    'KEUM_LLM_BASE_URL': 'http://retained-response.invalid/v1',
                    'KEUM_LLM_MODEL': report['model'], 'KEUM_LLM_RETRIES': '0',
                    'KEUM_LLM_RESPONSE_FORMAT': report['model_configuration']['response_format'],
                }, clear=True), mock.patch.object(knowledge_platform.urllib.request, 'urlopen', side_effect=transport):
                    assert knowledge_platform.synthesize(ctx, selection_only=True) == raw
                assert len(captured) == 1
                payload = captured[0]
                user = json.loads(payload['messages'][1]['content'])
                visible = visible_records(ctx)
                ids = list(dict.fromkeys(row['id'] for row in visible))
                assert user['question'] == original['query']
                assert user['records'] == visible
                assert user['request_analysis'] == hints
                expected_schema = {
                    'type': 'json_schema', 'json_schema': {
                        'name': 'keum_evidence_selection', 'strict': True,
                        'schema': {'type': 'object', 'additionalProperties': False,
                            'required': ['concept_ids'], 'properties': {
                                'concept_ids': {'type': 'array', 'items': {'type': 'string', 'enum': ids},
                                                'maxItems': len(ids)}}}}}
                assert payload['response_format'] == expected_schema
                assert payload['temperature'] == report['model_configuration']['temperature']
                assert payload['max_tokens'] == report['model_configuration']['max_tokens']
                prompt = payload['messages'][0]['content']
                if args.phase == 'candidate':
                    guard, rest = prompt.split('2. SUBJECT:', 1)
                    assert '1. REQUIRED-DATA CHECK:' in guard
                    assert 'missing_literal_fields or missing_literal_calibration' in guard
                    assert 'return {"concept_ids":[]} immediately' in guard
                    assert 'Empty or absent blocker lists do not establish support' in guard
                    assert '3. FACTS:' in rest
                payload_proof = {
                    'transport_intercepted': True,
                    'original_raw_response_returned_unchanged': True,
                    'all_original_records_and_schema_ids_retained': True,
                    'response_schema_sha256': digest(expected_schema),
                    'records_sha256': digest(visible),
                    'system_prompt_sha256': sha_bytes(prompt.encode()),
                    'user_payload_sha256': digest(user),
                    'request_payload_sha256': digest(payload),
                    'original_raw_response_sha256': sha_bytes(raw.encode()),
                    'reconstructed_payload_not_contemporaneous_traffic': True,
                }
            rows.append({
                'id': original['id'], 'query': original['query'],
                'expected_ids': original['expected_ids'],
                'original_raw_ids': original['selected_ids'], 'original_raw_exact': original_raw_exact,
                'original_pipeline_ids': original['effective_selected_ids'],
                'original_pipeline_exact': original['end_to_end_scores']['exact_match'],
                'original_selection_status': original['selection_status'],
                'original_selector_response': captured_response,
                'policy_ids': answer['effective_concept_ids'], 'policy_exact': candidate_exact,
                'policy_reason': answer['selection_policy'].get('reason'),
                'request_analysis': hints, 'requested_fields': contract['requested_fields'],
                'mandatory_missing_flags': blocking,
                'original_context_sha256_verified': context_digest,
                'original_hint_sha256': original['selector_request_analysis_sha256'],
                'current_hint_sha256': digest(hints),
                'constructed_request': payload_proof,
            })
        assert len(rows) == recorded_analysis['case_count']
        assert sum(row['original_raw_exact'] == 1 for row in rows) == recorded_analysis['raw_exact_count']
        assert sum(row['original_pipeline_exact'] == 1 for row in rows) == recorded_analysis['pipeline_exact_count']
        suites[suite] = {
            'source': source, 'case_count': len(rows),
            'original_selection_quality': report['selection_quality'],
            'original_end_to_end_quality': report['end_to_end_quality'],
            'original_gates_passed': report['gates_passed'],
            'original_gate_failures': report['gate_failures'],
            'original_configured_gates': report['configured_gates'],
            'original_model_configuration': report['model_configuration'],
            'original_evaluation_timeout_seconds': report['evaluation_timeout_seconds'],
            'exact_source_audit': exact_source_audit,
            'raw_completed_count': report['selection_quality']['completed_responses'],
            'original_raw_exact_count': sum(row['original_raw_exact'] == 1 for row in rows),
            'original_pipeline_exact_count': sum(row['original_pipeline_exact'] == 1 for row in rows),
            'policy_exact_count': sum(row['policy_exact'] == 1 for row in rows),
            'positive_count': sum(bool(row['expected_ids']) for row in rows),
            'positive_guard_hits': [row['id'] for row in rows if row['expected_ids'] and row['mandatory_missing_flags']],
            'negative_guard_hits': [row['id'] for row in rows if not row['expected_ids'] and row['mandatory_missing_flags']],
            'raw_negative_errors': [row['id'] for row in rows if not row['expected_ids'] and row['original_raw_exact'] == 0],
            'raw_negative_errors_with_guard': [row['id'] for row in rows if not row['expected_ids'] and row['original_raw_exact'] == 0 and row['mandatory_missing_flags']],
            'false_policy_abstentions': [row['id'] for row in rows if row['expected_ids'] and not row['policy_ids']],
            'cases': rows,
        }
    implementation_after = {name: sha_file(root / name) for name in implementation_before}
    input_after = {name: sha_file(root / name) for name in input_before}
    assert implementation_before == implementation_after
    assert input_before == input_after
    assert historical_path.read_bytes() == historical_bytes
    output = {
        'phase': args.phase, 'source_head_sha': history['source_head_sha'],
        'historical_analysis_sha256': sha_bytes(historical_bytes),
        'source_files_sha256': implementation_before,
        'input_files_sha256': input_before,
        'sources_and_history_unchanged': True,
        'new_model_inference': False, 'model_prompt_executed': False,
        'network_and_subprocesses_denied_during_analysis': True,
        'suites': suites,
    }
    write_json(args.output, output)
    print(json.dumps({'phase': args.phase, 'cases': sum(row['case_count'] for row in suites.values()),
                      'output': str(args.output), 'sha256': sha_file(args.output)}))


def combine(args):
    output = args.output.resolve()
    children = {}
    for phase in ('baseline', 'candidate'):
        path = output.with_name(output.stem + '.' + phase + '.json')
        subprocess.run([
            sys.executable, str(Path(__file__).resolve()), '--phase', phase,
            '--repo', str(args.repo.resolve()), '--baseline-root', str(args.baseline_root.resolve()),
            '--output', str(path),
        ], check=True)
        children[phase] = json.loads(path.read_bytes())
    baseline, candidate = children['baseline'], children['candidate']
    assert baseline['historical_analysis_sha256'] == candidate['historical_analysis_sha256']
    assert baseline['input_files_sha256'] == candidate['input_files_sha256']
    positive_hits, regressions, changed, guarded_errors, original_errors = [], [], [], [], []
    preserved_count = 0
    gap_observations = []
    for suite, current in candidate['suites'].items():
        old = baseline['suites'][suite]
        for key in ('source', 'case_count', 'original_selection_quality', 'original_end_to_end_quality',
                    'original_gates_passed', 'original_gate_failures', 'original_configured_gates',
                    'original_model_configuration', 'original_evaluation_timeout_seconds',
                    'raw_completed_count', 'original_raw_exact_count', 'original_pipeline_exact_count'):
            assert old[key] == current[key], ('historical field changed', suite, key)
        old_rows = {row['id']: row for row in old['cases']}
        for row in current['cases']:
            previous = old_rows[row['id']]
            for key in ('query', 'expected_ids', 'original_raw_ids', 'original_raw_exact',
                        'original_pipeline_ids', 'original_pipeline_exact', 'original_selection_status',
                        'original_selector_response', 'original_context_sha256_verified', 'original_hint_sha256'):
                assert row[key] == previous[key], ('historical case field changed', suite, row['id'], key)
            if row['constructed_request']:
                for key in ('response_schema_sha256', 'records_sha256', 'original_raw_response_sha256'):
                    assert row['constructed_request'][key] == previous['constructed_request'][key]
                preserved_count += 1
            detail = {'suite': suite, 'id': row['id'], 'query': row['query'],
                      'baseline_flags': previous['mandatory_missing_flags'],
                      'candidate_flags': row['mandatory_missing_flags'],
                      'original_pipeline_ids': row['original_pipeline_ids'],
                      'candidate_policy_ids': row['policy_ids']}
            if row['expected_ids'] and row['mandatory_missing_flags']:
                positive_hits.append(detail)
            if row['expected_ids'] and row['original_pipeline_exact'] == 1 and row['policy_exact'] != 1:
                regressions.append(detail)
            if row['policy_ids'] != previous['policy_ids']:
                changed.append(detail)
            if not row['expected_ids'] and row['original_raw_exact'] == 0:
                original_errors.append(detail)
                if row['mandatory_missing_flags']:
                    guarded_errors.append(detail)
            if row['id'] in GAPS.get(suite, ()):
                gap_observations.append(detail)
    total = sum(row['case_count'] for row in candidate['suites'].values())
    positive_total = sum(row['positive_count'] for row in candidate['suites'].values())
    assert total == 216 and positive_total == 148 and preserved_count == 215
    gaps_covered = len(gap_observations) == 4 and all(row['candidate_flags'] for row in gap_observations)
    report = {
        'schema': 'keum.v9-offline-guard-and-policy-on-retained-v8.v1',
        'status': 'passed' if not positive_hits and not regressions and gaps_covered else 'attention_required',
        'scope': 'Candidate deterministic policy and mandatory missing-data flags evaluated on exact retained v8 contexts and raw responses. The prompt was constructed with intercepted transport, never sent to or executed by a model. This cannot measure any improvement in raw model choices.',
        'source_head_sha': baseline['source_head_sha'],
        'runner_sha256': sha_file(Path(__file__)),
        'historical_analysis_sha256': baseline['historical_analysis_sha256'],
        'baseline_source_files_sha256': baseline['source_files_sha256'],
        'candidate_source_files_sha256': candidate['source_files_sha256'],
        'input_files_sha256': candidate['input_files_sha256'],
        'sources_and_history_unchanged': baseline['sources_and_history_unchanged'] and candidate['sources_and_history_unchanged'],
        'original_contexts_verified': total, 'original_response_schema_records_and_raw_return_preserved': preserved_count,
        'positive_context_count': positive_total, 'positive_guard_hits': positive_hits,
        'new_positive_policy_regressions': regressions,
        'original_raw_negative_error_count': len(original_errors),
        'candidate_guarded_original_raw_negative_error_count': len(guarded_errors),
        'changed_pipeline_cases': changed, 'previously_missing_requirements': gap_observations,
        'all_four_previously_missing_requirements_covered': gaps_covered,
        'new_model_inference': False, 'model_prompt_executed': False,
        'historical_raw_metrics_changed': False, 'historical_quality_gates_changed': False,
        'independent_holdout': False, 'independent_human_validation': False,
        'scientific_validation': False, 'gold_used_only_for_analysis_classification': True,
        'baseline_exact_source_audits': {name: row['exact_source_audit'] for name, row in baseline['suites'].items()},
        'baseline_phase_sha256': sha_file(output.with_name(output.stem + '.baseline.json')),
        'candidate_phase_sha256': sha_file(output.with_name(output.stem + '.candidate.json')),
        'suites': candidate['suites'],
    }
    write_json(output, report)
    print(json.dumps({
        'status': report['status'], 'contexts': total, 'positive_contexts': positive_total,
        'positive_guard_hits': len(positive_hits), 'new_positive_policy_regressions': len(regressions),
        'guarded_original_raw_negative_errors': len(guarded_errors),
        'original_raw_negative_errors': len(original_errors),
        'changed_pipeline_cases': len(changed), 'gaps_covered': gaps_covered,
        'suites': {name: {key: row[key] for key in ('case_count', 'original_raw_exact_count',
            'raw_completed_count', 'original_pipeline_exact_count', 'policy_exact_count',
            'original_gates_passed')} for name, row in candidate['suites'].items()},
        'output': str(output), 'sha256': sha_file(output),
    }, ensure_ascii=False))
    return 0 if report['status'] == 'passed' else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, required=True)
    parser.add_argument('--baseline-root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--phase', choices=('baseline', 'candidate'))
    args = parser.parse_args()
    return run_phase(args) if args.phase else combine(args)


if __name__ == '__main__':
    raise SystemExit(main())
