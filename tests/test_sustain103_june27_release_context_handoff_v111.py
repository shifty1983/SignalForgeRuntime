from __future__ import annotations
import hashlib
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/batches/batch_manifest_june27_v110_55d7136cb714.json"

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

class ReleaseContextHandoffTests(unittest.TestCase):
    def child(self, code: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-B", "-c", code], cwd=ROOT,
            text=True, capture_output=True, check=False, timeout=60)

    def test_fresh_windows_child_rebuilds_accepted_context(self) -> None:
        before = sha(MANIFEST)
        code = r'''from pathlib import Path
import json
from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v110 as adapter
from tools.workflow.historical_replay import sustain103_successor_runtime_release_resolver_v111 as resolver
from tools.workflow.historical_replay import sustain103_june27_release_context_handoff_v111 as handoff
repo=Path.cwd(); p=repo/'artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/batches/batch_manifest_june27_v110_55d7136cb714.json'
m=adapter._read(p,'INVALID')['manifest']; c=m['plan']['permit']['governance_context']
try: resolver.qualification('2023-06-27')
except Exception as e: assert str(e)=='RELEASE_QUALIFICATION_CONTEXT_REQUIRED'
else: raise AssertionError('fresh process inherited context')
r=handoff.bind_child_context(manifest_path=p,plan_sha256=m['plan_sha256'],authorization_path=Path(c['authorization_path']),registry_root=Path(c['registry_root']),prefix_reference_path=Path(c['prefix_reference_path']),repo=repo,allowed_phases=('PREFLIGHT_READY',),validator=adapter.validate_one_date_manifest,release_resolver=resolver,batch_module=adapter.batch)
a=resolver.qualification('2023-06-27'); b=adapter.batch.release_qualification('2023-06-27')
assert a==b and len(a)==10 and r['accepted_prefix_count']==443
print('CONTEXT_BOUND payloads=10 prefix=443')
'''
        result = self.child(code)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("CONTEXT_BOUND payloads=10 prefix=443", result.stdout)
        self.assertEqual(sha(MANIFEST), before)

    def test_original_controller_reaches_no_launch_fixture_boundary(self) -> None:
        before = sha(MANIFEST)
        code = r'''from pathlib import Path
import copy
from types import SimpleNamespace
from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v110 as adapter
from tools.workflow.historical_replay import sustain103_successor_runtime_release_resolver_v111 as resolver
from tools.workflow.historical_replay import sustain103_june27_release_context_handoff_v111 as handoff
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as batch
from signalforge.runtime.storage_governance_v100 import process_identity
repo=Path.cwd(); p=repo/'artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/batches/batch_manifest_june27_v110_55d7136cb714.json'
m=copy.deepcopy(adapter._read(p,'INVALID')['manifest']); c=m['plan']['permit']['governance_context']
handoff.bind_child_context(manifest_path=p,plan_sha256=m['plan_sha256'],authorization_path=Path(c['authorization_path']),registry_root=Path(c['registry_root']),prefix_reference_path=Path(c['prefix_reference_path']),repo=repo,allowed_phases=('PREFLIGHT_READY',),validator=adapter.validate_one_date_manifest,release_resolver=resolver,batch_module=batch)
batch.__file__=str(repo/'tools/workflow/historical_replay/sustain103_june27_one_date_successor_v110.py')
class G:
 def __init__(self): self.leases={}; self.policy=SimpleNamespace(sha256='fixture-policy')
 def snapshot(self): return {'leases':self.leases}
 def admit_batch(self,permit,*,accepted_permit_sha256,owned_root,peak_cap):
  self.leases['fixture']={'permit':permit,'owned_root':owned_root,'status':'ADMITTED','owner':process_identity(),'dates':{},'active_date':None,'run_id':permit['run_id']}; return 'fixture'
 def resume_reconcile(self,*a,**k): pass
 def reserve_date(self,lease,date): self.leases[lease]['dates'][date]={'state':'RESERVED','attempt_id':'fixture'}; self.leases[lease]['active_date']=date
 def safe_stop(self,lease,detail): self.leases[lease]['status']='FAILED_BLOCKED'
g=G(); saves=[]; calls=[]
def stop(*a): calls.append(1); raise RuntimeError('NO_PROCESS_LAUNCH_FIXTURE')
controller=batch.BatchController(g,m,p,worker_runner=stop,save=lambda x:saves.append(copy.deepcopy(x)))
try: controller.execute(m['plan_sha256'])
except RuntimeError as e: assert str(e)=='NO_PROCESS_LAUNCH_FIXTURE'
else: raise AssertionError('fixture stop not reached')
assert len(calls)==1 and g.leases['fixture']['status']=='FAILED_BLOCKED' and saves[-1]['phase']=='FAILED_BLOCKED'
print('CONTROLLER_GUARDS_PASSED in_memory_only=True worker_subprocess=False durable_write=False')
'''
        result = self.child(code)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("CONTROLLER_GUARDS_PASSED", result.stdout)
        self.assertEqual(sha(MANIFEST), before)

    def test_wrong_plan_or_registry_locator_fails_before_binding(self) -> None:
        code = r'''from pathlib import Path
from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v110 as adapter
from tools.workflow.historical_replay import sustain103_successor_runtime_release_resolver_v111 as resolver
from tools.workflow.historical_replay import sustain103_june27_release_context_handoff_v111 as handoff
repo=Path.cwd(); p=repo/'artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/batches/batch_manifest_june27_v110_55d7136cb714.json'
m=adapter._read(p,'INVALID')['manifest']; c=m['plan']['permit']['governance_context']
try:
 handoff.bind_child_context(manifest_path=p,plan_sha256='0'*64,authorization_path=Path(c['authorization_path']),registry_root=repo/'wrong-registry',prefix_reference_path=Path(c['prefix_reference_path']),repo=repo,allowed_phases=('PREFLIGHT_READY',),validator=adapter.validate_one_date_manifest,release_resolver=resolver,batch_module=adapter.batch)
except Exception: assert resolver._CONTEXT.get() is None
else: raise AssertionError('wrong context was accepted')
print('WRONG_CONTEXT_REJECTED')
'''
        result = self.child(code)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("WRONG_CONTEXT_REJECTED", result.stdout)

if __name__ == "__main__":
    unittest.main()
