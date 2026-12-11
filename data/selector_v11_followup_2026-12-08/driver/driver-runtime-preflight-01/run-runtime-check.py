from pathlib import Path
from types import SimpleNamespace
import sys
from scripts import selector_v11_repeats as d
base=Path('.').resolve()
output=base/'build/selector-v11-max/driver-runtime-preflight-01'
args=SimpleNamespace(plan=d.DEFAULT_PLAN, baseline=base/'build/selector-v11-max/baseline-v10', candidate=base, python=str(Path(sys.executable).resolve()), docker=str(base/'build/selector-v11-max/runtime-investigation/bin/docker'), container='keum-selector-v11-ollama', endpoint='http://127.0.0.1:11434')
plan=d.read(args.plan)
registration_path=base/'build/selector-v11-max/driver-preflight-03/driver-registration.json'
d.check_registration(args,plan,d.read(registration_path))
result={'schema':'keum.selector-repeat-runtime-preflight-observation.v1','started_at':d.now(),'mode':'runtime_preflight_only','plan_sha256':d.protocol.canonical_sha(plan),'source_preflight_registration_sha256':d.file_sha(registration_path),'driver_sha256':d.file_sha(Path(d.__file__)),'docker_executable':args.docker,'docker_executable_sha256':d.file_sha(args.docker),'container':args.container,'endpoint':args.endpoint,'model_inference_performed':False,'warmup_performed':False,'attempts_started':0,'ledger_created':False}
try:
    runtime=d.capture_runtime(args,plan,output/'observations')
    result.update(status='runtime_available_no_inference_performed',runtime=runtime)
except Exception as exc:
    result.update(status='blocked_before_first_attempt',error=type(exc).__name__+': '+str(exc))
result['finished_at']=d.now()
d.write_new(output/'runtime-preflight-result.json',result)
d.write_artifact_manifest(output)
print(__import__('json').dumps(result,indent=2))
