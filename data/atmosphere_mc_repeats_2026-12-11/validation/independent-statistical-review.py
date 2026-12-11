import gzip,json,hashlib,math
from pathlib import Path
root=Path.cwd(); base=root/'data/atmosphere_mc_repeats_2026-12-11'
plan=json.loads((base/'plan.json').read_text()); report=json.loads((base/'report.json').read_text())
seeds=[1103,2207,3307,4409]
def digest_bytes(v): return hashlib.sha256(v).hexdigest()
def canonical(v): return digest_bytes((json.dumps(v,ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False)+'\n').encode())
checks={
 'plan_hash':plan['plan_sha256']==canonical({k:v for k,v in plan.items() if k!='plan_sha256'}),
 'report_hash':report['report_sha256']==canonical({k:v for k,v in report.items() if k!='report_sha256'}),
 'source_bytes':all(digest_bytes((root/p).read_bytes())==d for p,d in plan['source_binding']['files_sha256'].items()),
 'archived_driver_bytes':(base/'executed-driver.py').read_bytes()==(root/'research_tools/atmosphere_mc_repeats.py').read_bytes(),
 'scene_hash':canonical(json.loads((base/'scene.json').read_text()))==plan['scene_sha256'],
 'historical_bytes':all(digest_bytes((root/p).read_bytes())==d for p,d in plan['original_files_sha256'].items()),
 'exact_result_inventory':{p.name for p in (base/'results').iterdir()}=={f'{s}.json.gz' for s in seeds},
 'no_failure_directory':not (base/'failures').exists(),
}
raws=[]
for seed in seeds:
 p=base/'results'/f'{seed}.json.gz'; raw=p.read_bytes(); decoded=gzip.decompress(raw); record=json.loads(decoded)
 receipt=json.loads((base/'receipts'/f'{seed}.json').read_text())
 assert digest_bytes(raw)==receipt['sha256'] and digest_bytes(decoded)==receipt['decoded_sha256'] and len(raw)==receipt['bytes']
 attempt=json.loads((base/'attempts'/f'{seed}.json').read_text())
 assert attempt=={'seed':seed,'started_at_utc':record['started_at_utc'],'plan_sha256':plan['plan_sha256'],'attempt':1}
 raws.append(record['result'])
assert all(checks.values()),checks
numerical_checks=0; max_relative_delta=0.; null_ratios=0

def compare(actual,expected,label):
 global numerical_checks,max_relative_delta,null_ratios
 if expected is None:
  assert actual is None,label
  null_ratios+=1;return
 numerical_checks+=1
 scale=max(abs(actual),abs(expected))
 if scale: max_relative_delta=max(max_relative_delta,abs(actual-expected)/scale)
 assert math.isclose(actual,expected,rel_tol=1e-12,abs_tol=32*max(math.ulp(actual),math.ulp(expected))), (label,actual,expected)

def check_variation(values,stored,errors=None,label=''):
 mean=math.fsum(values)/4
 sd=math.sqrt(math.fsum((v-mean)**2 for v in values)/3)
 expected={'mean':mean,'sample_sd':sd,'between_run_standard_error_of_mean':sd/2,'minimum':min(values),'maximum':max(values)}
 if errors is not None:
  rms=math.sqrt(math.fsum(v*v for v in errors)/4)
  expected.update(rms_within_run_standard_error=rms,sd_over_rms_internal_error=sd/rms if rms else None)
 for k,v in expected.items(): compare(stored[k],v,label+'/'+k)

def flat(array):
 if isinstance(array,list): return [v for x in array for v in flat(x)]
 return [array]
for name,stored in report['budget_between_run_variation'].items():
 check_variation([r['budget']['fractions'][name] for r in raws],stored,[r['budget']['fraction_standard_errors'][name] for r in raws],'budget/'+name)
for kind,count,container in [('voxel',480,lambda r:r['voxel_detector']),('shell',20,lambda r:r)]:
 target=report[kind+'_between_run_variation']
 arrays=[flat(container(r)['actinic_photon_flux_m2_s_nm']) for r in raws]
 errors=[flat(container(r)['actinic_standard_error_m2_s_nm']) for r in raws]
 stat_arrays={k:flat(target[k]) for k in ['mean','sample_sd','between_run_standard_error_of_mean','minimum','maximum','rms_within_run_standard_error','sd_over_rms_internal_error']}
 assert all(len(v)==count for v in arrays+errors+list(stat_arrays.values()))
 for index in range(count):
  check_variation([v[index] for v in arrays],{k:v[index] for k,v in stat_arrays.items()},[v[index] for v in errors],kind+'/'+str(index))
 if kind=='voxel':
  visits=flat(target['visited_run_count'])
  assert visits==[sum(v[index]>0 for v in arrays) for index in range(count)]
  wholefield=[math.fsum(values)/480 for values in arrays]
  check_variation(wholefield,report['equal_volume_voxel_mean_between_run_variation'],label='wholefield')
  for index,seed in enumerate(seeds):
   assert report['per_run'][index]['unvisited_cells']==sum(v==0 for v in arrays[index])
   compare(report['per_run'][index]['equal_volume_voxel_mean_photon_flux'],wholefield[index],'per_run/wholefield')
print(json.dumps({'independent_read_only_review':True,'used_only_standard_library':True,'photon_solver_calls':0,'integrity_checks':checks,'arithmetic_checks':numerical_checks,'null_ratio_checks':null_ratios,'maximum_relative_arithmetic_difference':max_relative_delta,'seed_count':report['seed_count'],'total_packets':report['total_packets'],'report_sha256':report['report_sha256'],'all_voxels_visited_all_four_runs':all(v==4 for v in flat(report['voxel_between_run_variation']['visited_run_count'])),'maximum_packet_closure_error':report['maximum_packet_closure_error'],'maximum_fraction_sum_residual':report['maximum_absolute_fraction_sum_residual'],'whole_field':report['equal_volume_voxel_mean_between_run_variation'],'budget':report['budget_between_run_variation']},indent=2))
