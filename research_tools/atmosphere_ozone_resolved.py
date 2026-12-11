"""Append-only ozone refinement campaign with unchanged order/GCI criteria.

The 19/38/76/152-cell negative result remains historical evidence. This plan
extends the SAME grid family to 304 and 608 cells, and separately checks step
and chemistry-tolerance sensitivity. Every prescribed run is retained. A fresh
19-cell run compares the batched backend with the archived original backend.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import time

import numpy as np
import scipy
from research_tools import atmosphere_grouped_radiation as backend
from research_tools import atmosphere_convergence as convergence
from research_tools import atmosphere_ode_controls as controls
from research_tools import atmosphere_error_budget as budget

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 'keum.ozone-refinement.v2-grouped'
UPSTREAM = ROOT/'data/atmosphere_followup_2026-12-11'
LEVELS = [4,8,16,32]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return sha(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode())


def write(path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='utf-8') as stream:
        json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)
        stream.write('\n')


def sources():
    paths = [Path(__file__),Path(backend.__file__),Path(backend.batched.__file__),Path(convergence.__file__),Path(budget.__file__)]
    return {p.relative_to(ROOT).as_posix():sha(p.read_bytes()) for p in paths}


def upstream(level):
    directory = UPSTREAM/('ode-height-extension' if level==1 else 'ode-controls')
    plan=json.loads((directory/'plan.json').read_text())
    name=controls.task_name(level)
    result, receipt=controls.previous.load_task(directory,plan,name)
    return result, {'directory':directory.relative_to(ROOT).as_posix(), 'task':name,
        'receipt_file_sha256':sha((directory/'receipts'/f'{name}.json').read_bytes()),
        'result_sha256':receipt['result_sha256']}


def prepare(directory):
    require(not directory.exists() or not any(directory.iterdir()),'New evidence requires an empty directory')
    source_plan=json.loads((UPSTREAM/'ode-controls/plan.json').read_text())
    base=source_plan['tasks'][controls.task_name(4)]
    tasks={}
    for level,dt,tol,role in [(1,2.5,1e-8,'backend-equivalence'),
        (16,2.5,1e-8,'height'),(32,2.5,1e-8,'height'),
        (16,1.25,1e-8,'time-control'),(32,1.25,1e-8,'time-control'),
        (16,2.5,1e-9,'ode-control'),(32,2.5,1e-9,'ode-control')]:
        name=f'r{level}_{role}'
        params={**base,'vertical_refinement':level,'coupling_step_s':dt,'chemistry_rtol':tol}
        backend.ResearchExperiment.from_dict(params)
        tasks[name]={'parameters':params,'role':role}
    plan={'schema':SCHEMA,'created_at_utc':datetime.now(timezone.utc).isoformat(),
        'sources_sha256':sources(),'physical_sources':backend.coupled.source_binding(),
        'runtime':{'python':platform.python_version(),'numpy':np.__version__,'scipy':scipy.__version__},
        'tasks':tasks,'height_levels':LEVELS,'upstream':[upstream(r)[1] for r in (1,4,8)],
        'policy':dict(convergence.POLICY),'backend_equivalence_relative_tolerance':3e-10,
        'backend_equivalence_absolute_tolerance_m3':.1,
        'control_contamination_limit_fraction':.1,
        'historical_results_replaced':False,'observational_validation':False,
        'scope':'20-second prescribed clear-sky exterior atmospheric column and its coordinate inversion; fixed spectral/angular settings; no hollow-Earth validation',
        'profile_error':'L1 difference of conservative common-cell number columns, normalized by finer O3 column',
        'thread_environment':{'OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1'}}
    plan['plan_sha256']=canonical(plan)
    for name in plan['sources_sha256']:
        target=directory/'executed-sources'/name
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes((ROOT/name).read_bytes())
    write(directory/'plan.json',plan)
    return plan


def read_plan(directory):
    plan=json.loads((directory/'plan.json').read_text())
    require(plan['schema']==SCHEMA and plan['plan_sha256']==canonical({k:v for k,v in plan.items() if k!='plan_sha256'}),'Plan digest changed')
    require(plan['sources_sha256']==sources(),'Campaign implementation changed')
    require(plan['physical_sources']==backend.coupled.source_binding(),'Physical implementation changed')
    require(plan['policy']==convergence.POLICY,'Convergence policy changed')
    require(plan['runtime']=={'python':platform.python_version(),'numpy':np.__version__,'scipy':scipy.__version__},'Runtime changed')
    for name,digest in plan['sources_sha256'].items():
        require(sha((directory/'executed-sources'/name).read_bytes())==digest,'Executed source archive changed')
    return plan


def execute(directory, name):
    directory=Path(directory);plan=read_plan(directory)
    require(name in plan['tasks'],'Task is absent from fixed plan')
    if (directory/'receipts'/f'{name}.json').exists():
        load(directory,name)
        return {'task':name,'status':'verified-existing'}
    require(all(os.environ.get(k)==v for k,v in plan['thread_environment'].items()),'Thread environment differs')
    started=time.monotonic()
    log=directory/'progress'/f'{name}.jsonl';log.parent.mkdir(exist_ok=True)
    try:
        with log.open('x') as stream:
            def progress(event):
                stream.write(json.dumps({'elapsed_seconds':time.monotonic()-started,**event})+'\n');stream.flush()
            result=backend.run_experiment(plan['tasks'][name]['parameters'],progress=progress)
        require(read_plan(directory)==plan,'Plan changed during execution')
        raw=json.dumps(result,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
        packed=gzip.compress(raw,compresslevel=6,mtime=0)
        path=directory/'results'/f'{name}.json.gz';path.parent.mkdir(exist_ok=True)
        with path.open('xb') as stream:stream.write(packed)
        receipt={'task':name,'parameters':plan['tasks'][name]['parameters'],'plan_sha256':plan['plan_sha256'],
            'compressed_sha256':sha(packed),'result_sha256':sha(raw),
            'result_path':path.relative_to(directory).as_posix(),'elapsed_seconds':time.monotonic()-started,
            'completed_at_utc':datetime.now(timezone.utc).isoformat(),'source_unchanged_during_run':result['diagnostics']['source_unchanged_during_run']}
        write(directory/'receipts'/f'{name}.json',receipt)
        return receipt
    except Exception as exc:
        write(directory/'failures'/f'{name}-{time.time_ns()}.json',{'task':name,'error':str(exc),'type':type(exc).__name__,'elapsed_seconds':time.monotonic()-started})
        raise


def load(directory,name):
    plan=read_plan(directory)
    receipt=json.loads((directory/'receipts'/f'{name}.json').read_text())
    require(receipt['plan_sha256']==plan['plan_sha256'] and receipt['task']==name,'Receipt plan binding differs')
    require(receipt['parameters']==plan['tasks'][name]['parameters'],'Receipt parameters differ')
    path=directory/'results'/f'{name}.json.gz'
    require(receipt['result_path']==path.relative_to(directory).as_posix(),'Result path differs')
    packed=path.read_bytes();require(sha(packed)==receipt['compressed_sha256'],'Compressed result changed')
    raw=gzip.decompress(packed);require(sha(raw)==receipt['result_sha256'],'Result bytes changed')
    result=json.loads(raw)
    require(result['parameters']==receipt['parameters'] and result['source_binding']==plan['physical_sources'],'Result identity differs')
    require(result['execution_backend']['source_sha256']==plan['sources_sha256']['research_tools/atmosphere_grouped_radiation.py'],'Backend differs')
    require(result['diagnostics']['source_unchanged_during_run'] and receipt['source_unchanged_during_run'],'Sources changed during run')
    return result


def _metrics(result):
    return convergence._raw_metrics(result)


def _profile_difference(a,b):
    ea=np.array(a['grid']['z_edges_m']);eb=np.array(b['grid']['z_edges_m'])
    common=ea if len(ea)<len(eb) else eb
    row=budget.common_grid_ozone_budget(a,b,common_edges_m=common.tolist())
    return {'common_cells':len(common)-1,**row['final']}


def analyze(directory):
    plan=read_plan(directory)
    results={name:load(directory,name) for name in plan['tasks']}
    old={r:upstream(r)[0] for r in (1,4,8)}
    require(plan['upstream']==[upstream(r)[1] for r in (1,4,8)],'Upstream provenance changed')
    fresh=results['r1_backend-equivalence']; reference=old[1]
    equivalence={}
    for species, values in reference['concentrations_m3'].items():
        a=np.array(values);b=np.array(fresh['concentrations_m3'][species])
        allowance=plan['backend_equivalence_absolute_tolerance_m3']+plan['backend_equivalence_relative_tolerance']*np.maximum(np.abs(a),np.abs(b))
        equivalence[species]={'maximum_scaled_difference':float(np.max(np.abs(a-b)/allowance)),
                              'passed':bool(np.all(np.abs(a-b)<=allowance))}
    metrics={name:_metrics(result) for name,result in results.items()}
    series={4:old[4],8:old[8],16:results['r16_height'],32:results['r32_height']}
    height={key:convergence.analyze_sequence(LEVELS,[_metrics(series[r])[key] for r in LEVELS]) for key in convergence.METRIC_UNITS}
    profile={f'r{a}_minus_r{b}':_profile_difference(series[a],series[b]) for a,b in zip(LEVELS,LEVELS[1:])}
    norm=[v['l1_cell_difference_m2'] for v in profile.values()]
    profile_orders=[math.log(a/b,2) for a,b in zip(norm,norm[1:])]
    profile_spread=(max(profile_orders)-min(profile_orders))/max(profile_orders) if min(profile_orders)>0 else None
    controls_result={}
    base_difference=metrics['r16_height']['O3_column_m2']-metrics['r32_height']['O3_column_m2']
    for kind in ('time-control','ode-control'):
        change={str(r):metrics[f'r{r}_{kind}']['O3_column_m2']-metrics[f'r{r}_height']['O3_column_m2'] for r in (16,32)}
        pair=metrics[f'r16_{kind}']['O3_column_m2']-metrics[f'r32_{kind}']['O3_column_m2']
        interaction=abs(pair-base_difference)/abs(base_difference) if base_difference else None
        controls_result[kind]={'column_changes_m2':change,'controlled_r16_minus_r32_m2':pair,
            'change_in_spatial_difference_relative':interaction,
            'below_declared_contamination_limit':interaction is not None and interaction<=plan['control_contamination_limit_fraction'],
            'strict_error_bound':False}
    passed_backend=all(v['passed'] for v in equivalence.values())
    passed_profile=profile_spread is not None and profile_spread<=plan['policy']['order_spread_relative_tolerance']
    report={'schema':SCHEMA,'plan_sha256':plan['plan_sha256'],'status':'completed',
        'new_coupled_runs':len(results),'reused_grid_runs':2,'historical_negative_result_preserved':True,
        'backend_equivalence':equivalence,'backend_equivalence_passed':passed_backend,
        'metrics':metrics,'height_analysis':height,'profile_differences':profile,
        'profile_observed_orders':profile_orders,'profile_order_spread_relative':profile_spread,
        'profile_order_consistency_passed':passed_profile,'sensitivity_controls':controls_result,
        'ozone_conditional_height_gate_passed':height['O3_column_m2']['conditional_convergence_gate_passed'],
        'ozone_supported_by_profile_and_controls':passed_backend and passed_profile
            and height['O3_column_m2']['conditional_convergence_gate_passed']
            and all(v['below_declared_contamination_limit'] for v in controls_result.values()),
        'conditional_height_gate_all_metrics':all(v['conditional_convergence_gate_passed'] for v in height.values()),
        'full_multidimensional_convergence_established':False,'observational_validation':False,'rigorous_error_bound':False,
        'limitations':['Fixed two-stream angular discretization and fixed source-adaptive spectral grid.',
            'Step/tolerance differences measure sensitivity, not a rigorous bound.',
            'The atmosphere is prescribed, short-time and not a climatological equilibrium.',
            'Coordinate inversion is a representation of exterior physics, not a validated hollow-Earth geometry.']}
    report['report_sha256']=canonical(report)
    return report


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['prepare','run','analyze','verify'])
    p.add_argument('--directory',type=Path,required=True);p.add_argument('--jobs',type=int,default=3);p.add_argument('--tasks',nargs='*')
    args=p.parse_args(argv)
    if args.command=='prepare':
        plan=prepare(args.directory);output={'plan_sha256':plan['plan_sha256'],'tasks':list(plan['tasks'])}
    elif args.command=='run':
        plan=read_plan(args.directory);names=args.tasks or list(plan['tasks'])
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            for future in as_completed([pool.submit(execute,args.directory,name) for name in names]):
                print(json.dumps(future.result()),flush=True)
        output={'completed':names}
    else:
        report=analyze(args.directory)
        if args.command=='analyze':write(args.directory/'report.json',report)
        else:require(json.loads((args.directory/'report.json').read_text())==report,'Stored report differs from independently recomputed fields')
        output={key:report[key] for key in ('status','report_sha256','ozone_conditional_height_gate_passed','ozone_supported_by_profile_and_controls','conditional_height_gate_all_metrics')}
    print(json.dumps(output,indent=2),flush=True)


if __name__=='__main__':main()
