"""Recompute the published gallery with a frozen plan and retained raw evidence.

The existing gallery supplies parameters only. Every scenario, refinement and
component is newly calculated; no result is relabelled with a current hash.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import time

from labs.concave.advanced import artifacts
from labs.concave.advanced.coupled import ROOT, run_experiment, source_binding
from labs.concave.advanced.settings import Experiment, LABELS, json_ready
from labs.concave.advanced.validate_coupled import metrics
from labs.concave.advanced.viewer import render_viewer


def encoded(value):
    return (json.dumps(json_ready(value), ensure_ascii=False, sort_keys=True, indent=2,
                       allow_nan=False)+'\n').encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def save(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as stream:
        stream.write(raw)


def validate_task_result(result, task, binding):
    """Check physical evidence and the task-specific execution parameters."""
    if task['kind'] == 'components':
        artifacts.validate_components(result, expected_binding=binding)
        if (result['monte_carlo']['summary']['n_packets'] != task['n_packets']
                or result.get('source_unchanged_during_run') is not True):
            raise ValueError('Component checkpoint does not match frozen packet count/source status')
    elif task['kind'] == 'experiment':
        artifacts.validate_experiment(result, expected_binding=binding,
                                      expected_parameters=task['parameters'])
    else:
        raise ValueError('Unknown publication task kind')
    return result


def validate_checkpoint(name, task, record, compressed, plan):
    """Bind every resumed byte stream to its exact registered task and plan."""
    if record.get('task') != name or record.get('plan_sha256') != plan['plan_sha256']:
        raise ValueError('Checkpoint task or plan identity changed: '+name)
    if record.get('compressed_sha256') != digest(compressed):
        raise ValueError('Checkpoint compressed bytes changed: '+name)
    raw = gzip.decompress(compressed)
    if (type(record.get('result_bytes')) is not int or record['result_bytes'] != len(raw)
            or record.get('result_sha256') != digest(raw)):
        raise ValueError('Checkpoint result bytes changed: '+name)
    result = json.loads(raw)
    return validate_task_result(result, task, plan['source_binding'])


def worker(task, binding):
    if source_binding() != binding:
        raise ValueError('Sources differ from frozen publication plan')
    if task['kind'] == 'components':
        from labs.concave.advanced.components import run_components
        result = run_components(n_packets=task['n_packets'])
        result.update(source_binding=binding, source_unchanged_during_run=binding == source_binding())
    else:
        result = run_experiment(task['parameters'])
    validate_task_result(result, task, binding)
    if source_binding() != binding:
        raise ValueError('Sources changed during publication calculation')
    return result


def run(directory, workers, publish):
    directory.mkdir(parents=True, exist_ok=True)
    plan_path = directory/'plan.json'
    if plan_path.exists():
        plan = json.loads(plan_path.read_bytes())
        expected = digest(encoded({k:v for k,v in plan.items() if k != 'plan_sha256'}))
        if plan.get('plan_sha256') != expected or plan['source_binding'] != source_binding():
            raise ValueError('Publication plan hash or sources changed')
    else:
        raw = (ROOT/'demos/atmosphere-gallery.json').read_bytes()
        original = json.loads(raw)
        artifacts.validate_gallery(original)
        tasks = {'gallery-'+case: {'kind':'experiment','parameters':result['parameters']}
                 for case,result in original['results'].items()}
        base = dict(case='clear',duration_s=20,coupling_step_s=20,uv_step_nm=20,
                    visible_step_nm=25,n_streams=2,vertical_refinement=1,eddy_diffusivity_m2_s=10)
        variants = {'baseline':{}, 'time_step_half':{'coupling_step_s':10},
                    'spectral_step_half':{'uv_step_nm':10,'visible_step_nm':12.5},
                    'angular_double':{'n_streams':4},'vertical_double':{'vertical_refinement':2}}
        for name, changes in variants.items():
            tasks['refinement-'+name] = {'kind':'experiment',
                                         'parameters':Experiment.from_dict({**base,**changes}).to_dict()}
        tasks['components'] = {'kind':'components','n_packets':20000}
        plan = {'schema':'keum.atmosphere-v22-publication-plan.v1',
                'created_at_utc':datetime.now(timezone.utc).isoformat(),
                'source_binding':source_binding(),'tasks':tasks,
                'original_gallery_sha256':digest(raw),
                'historical_archive':'data/atmosphere_limits_2026-12-08/campaign.zip',
                'observational_validation':False,'asymptotic_convergence_established':False}
        plan['plan_sha256'] = digest(encoded(plan))
        save(plan_path,encoded(plan))
    binding = plan['source_binding']
    results, records, pending = {}, {}, {}
    for name, task in plan['tasks'].items():
        record_path, result_path = directory/'records'/f'{name}.json',directory/'results'/f'{name}.json.gz'
        if record_path.exists():
            record = json.loads(record_path.read_bytes())
            compressed = result_path.read_bytes()
            result = validate_checkpoint(name, task, record, compressed, plan)
            results[name],records[name] = result,record
        else:
            if result_path.exists():
                raise ValueError('Unrecorded partial result: '+str(result_path))
            pending[name] = task
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures={pool.submit(worker,task,binding):(name,time.monotonic()) for name,task in pending.items()}
        for future in as_completed(futures):
            name,started=futures[future]
            result=future.result()
            raw=encoded(result);compressed=gzip.compress(raw,mtime=0)
            save(directory/'results'/f'{name}.json.gz',compressed)
            record={'task':name,'plan_sha256':plan['plan_sha256'],'result_sha256':digest(raw),
                    'compressed_sha256':digest(compressed),'result_bytes':len(raw),
                    'completed_at_utc':datetime.now(timezone.utc).isoformat(),
                    'submission_to_collection_s':time.monotonic()-started}
            save(directory/'records'/f'{name}.json',encoded(record))
            results[name],records[name]=result,record
            print(json.dumps({'completed':name,'count':len(results),'total':len(plan['tasks'])}),flush=True)
    if source_binding()!=binding:
        raise ValueError('Sources changed before publication assembly')
    runs={}
    for name,result in results.items():
        if not name.startswith('refinement-'):continue
        runs[name.removeprefix('refinement-')]={'parameters':result['parameters'],'metrics':metrics(result),
             'maximum_atom_relative_drift':max(abs(v) for v in result['diagnostics']['relative_element_column_drift'].values()),
             'diffuse_relative_balance_error':result['history'][-1]['diffuse_balance_relative_error'],
             'source_unchanged_during_run':True,'wall_seconds':result['diagnostics']['elapsed_wall_s']}
    baseline=runs['baseline']['metrics']
    for run in runs.values():
        run['relative_change_from_baseline']={key:(value-baseline[key])/max(abs(value),abs(baseline[key]),1e-30)
                                             for key,value in run['metrics'].items()}
    refinement={'schema':'keum.atmosphere-refinement.v1','source_binding':binding,
                'source_unchanged_during_study':True,'runs':runs,
                'purpose':'Fresh one-axis sensitivity; no asymptotic or observational accuracy claim.'}
    packet={'schema':'keum.atmosphere-gallery.v2','labels':LABELS,
            'mode':'v2.2 recalculation of preserved gallery parameters',
            'results':{name.removeprefix('gallery-'):value for name,value in results.items() if name.startswith('gallery-')},
            'components':results['components'],'observational_validation':False,
            'validation':{'coupled':refinement,'disort':json.loads(artifacts.DISORT_PATH.read_bytes())}}
    artifacts.validate_gallery(packet,expected_binding=binding)
    gallery_bytes=(json.dumps(json_ready(packet),ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()
    html, viewer_metadata = render_viewer(packet)
    summary={'schema':'keum.atmosphere-v22-publication.v1','plan_sha256':plan['plan_sha256'],
             'source_binding_sha256':binding['sha256'],'completed_tasks':len(results),
             'assembly_script_sha256':digest(Path(__file__).read_bytes()),
             'gallery_sha256':digest(gallery_bytes),'standalone_sha256':digest(html),
             'refinement':refinement,'records':records,
             'disort_note':'Gallery embeds the unchanged explicitly historical benchmark; a fresh v2.2 benchmark is retained in validation/disort-final.json.'}
    target=directory/'summary.json'
    if target.exists():
        if target.read_bytes()!=encoded(summary):raise ValueError('Publication summary changed')
    else:save(target,encoded(summary))
    if publish:
        # These are generated publication targets. Historical raw data remain
        # in their original archive and in the new compressed checkpoints.
        (ROOT/'demos/atmosphere-gallery.json').write_bytes(gallery_bytes)
        (ROOT/'mkdocs/labs/atmosphere.html').write_bytes(html)
    print(json.dumps({'completed_tasks':len(results),'published':publish,'source_binding':binding['sha256']}),flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--directory',type=Path,required=True)
    p.add_argument('--workers',type=int,choices=(1,2),default=2)
    p.add_argument('--publish',action='store_true')
    a=p.parse_args();run(a.directory,a.workers,a.publish)


if __name__=='__main__':main()
