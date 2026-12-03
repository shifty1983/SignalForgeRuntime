from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

from tools.workflow.governance import signalforge_admin_registry_successor_v107 as registry

ROOT = Path(__file__).resolve().parents[1]
CANONICAL = ROOT / "workflow/governance/decision_registry_v100"
SRJPF = ROOT / "artifacts/srjpf"
V110_ZIP = ROOT / "artifacts/current_run/.isolated/sustain103-postv109-20261029/final/sustain103_june27_successor_runtime_release_v110.zip"
V110_MANIFEST = ROOT / "artifacts/current_run/.isolated/sustain103-postv109-20261029/final/release_manifest_v110.json"
PREFIX = ROOT / "artifacts/current_run/sustain103_june27_successor_runtime_release_v108_final/accepted_prefix_physical_proof_v100.json"
V110_PREPARED = ROOT / "artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/batches/batch_manifest_june27_v110_55d7136cb714.json"
GUIDE = ROOT / "docs/recovery/sustain103_june27_successor_runtime_release_v111.md"
ADDITIONAL_RUNTIME = (
    "tools/workflow/governance/signalforge_admin_registry_successor_v107.py",
    "tools/workflow/historical_replay/sustain103_successor_runtime_release_resolver_v111.py",
    "tools/workflow/historical_replay/sustain103_june27_one_date_successor_v111.py",
    "tools/workflow/historical_replay/sustain103_june27_release_context_handoff_v111.py",
)
V110_RUNTIME = tuple(json.loads(V110_MANIFEST.read_text(encoding="utf-8"))["runtime_sources"])
RUNTIME = tuple(sorted(set(V110_RUNTIME) | set(ADDITIONAL_RUNTIME)))

def sha_bytes(raw: bytes) -> str: return hashlib.sha256(raw).hexdigest()
def sha(path: Path) -> str: return sha_bytes(Path(path).read_bytes())
def canonical(value) -> bytes: return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()
def write_json(path: Path, value): path.write_bytes(canonical(value)+b"\n")

def copy_registry(destination: Path) -> dict[str,str]:
    destination.mkdir(parents=True)
    copied={}
    for seq,event_id,source in registry.v102._event_files(CANONICAL):
        target=destination/source.name
        shutil.copyfile(source,target)
        copied[source.name]=sha(target)
    verified=registry.verify_registry(destination,repo=ROOT,source_root=ROOT)
    assert verified["event_count"]==66 and verified["head_sha256"]=="fc8dd032a2502ca4dcb286e89eb82c4d1d096b03b765cc2c73f19f9647ba3963"
    return copied

def make_package(base: Path) -> tuple[Path,dict,str]:
    package_dir=base/"package"; package_dir.mkdir(parents=True)
    sources={rel:sha(ROOT/rel) for rel in RUNTIME}
    previous=registry.verify_registry(CANONICAL,repo=ROOT,source_root=ROOT)["latest_successor_release_decision"]
    prior_scope=previous["scope"]; prior_ev=prior_scope["evidence_sha256"]
    predecessor={"release_id":prior_scope["release_id"],"release_number":prior_scope["release_number"],
        "release_zip_sha256":prior_ev["release_zip"]["sha256"],"release_manifest_sha256":prior_ev["release_manifest"]["sha256"]}
    release={"format":"SUSTAIN103_JUNE27_SUCCESSOR_RUNTIME_RELEASE_V111","release_number":111,
        "release_id":"sustain103-june27-successor-runtime-v111","predecessor_release":predecessor,
        "historical_source_map_sha256":registry.SOURCE_MAP_SHA256,"runtime_sources":sources,
        "accepted_prefix":{"proof_sha256":registry.PREFIX_PROOF_SHA256,"accepted_date_count":443,
            "source_identity_count":73,"through":"2023-06-26","successor_owns_outputs":False},
        "scope":{"batch_id":registry.BATCH_ID,"dates":[registry.DATE],"max_dates":1,
            "exception_attempt_id":registry.EXCEPTION_ATTEMPT_ID,"original_failed_attempt_id":registry.ORIGINAL_ATTEMPT_ID,
            "stop_before":"2023-06-28"},
        "authority":{"production":False,"permit_issuance":False,"lease_activation":False,
            "worker_launch":False,"reconstruction":False,"publication":False,"continuation":False}}
    release_path=package_dir/"release_manifest_v111.json"; write_json(release_path,release)
    inventory={"format":"SUSTAIN103_SUCCESSOR_RUNTIME_SOURCE_INVENTORY_V111","source_count":len(sources),
        "sources":[{"path":k,"sha256":sources[k]} for k in sorted(sources)]}
    inventory_path=package_dir/"source_inventory_v111.json"; write_json(inventory_path,inventory)
    payload={"release/release_manifest_v111.json":release_path.read_bytes(),
        "release/source_inventory_v111.json":inventory_path.read_bytes(),
        "release/accepted_prefix_physical_proof_v100.json":PREFIX.read_bytes(),
        "release/RECOVERY.md":GUIDE.read_bytes(),
        "predecessor/sustain103_june27_successor_runtime_release_v110.zip":V110_ZIP.read_bytes()}
    for rel in sources: payload["snapshot/"+rel]=(ROOT/rel).read_bytes()
    package={"format":"SUSTAIN103_SUCCESSOR_RELEASE_PACKAGE_MANIFEST_V111",
        "release_manifest_sha256":sha(release_path),"payload_sha256":{k:sha_bytes(payload[k]) for k in sorted(payload)}}
    package_path=package_dir/"package_manifest.json"; write_json(package_path,package)
    zip_path=package_dir/"release_v111.zip"
    with zipfile.ZipFile(zip_path,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=9) as zf:
        entries={**payload,"package_manifest.json":package_path.read_bytes()}
        for name in sorted(entries):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0)); info.compress_type=zipfile.ZIP_DEFLATED
            info.external_attr=0o100644<<16; info.create_system=0
            zf.writestr(info,entries[name],compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
    report={"result":"PASS_ISOLATED_SUCCESSOR_RELEASE","release_manifest_sha256":sha(release_path),
        "release_package_sha256":sha(zip_path),"passed":1,"expected_tests":1,"failed":0}
    report_path=package_dir/"validation_report.json"; write_json(report_path,report)
    evidence={
        "release_zip":{"path":zip_path.relative_to(ROOT).as_posix(),"sha256":sha(zip_path)},
        "release_manifest":{"path":release_path.relative_to(ROOT).as_posix(),"sha256":sha(release_path)},
        "package_manifest":{"path":package_path.relative_to(ROOT).as_posix(),"sha256":sha(package_path)},
        "source_inventory":{"path":inventory_path.relative_to(ROOT).as_posix(),"sha256":sha(inventory_path)},
        "validation_report":{"path":report_path.relative_to(ROOT).as_posix(),"sha256":sha(report_path)},
        "accepted_prefix_proof":{"path":PREFIX.relative_to(ROOT).as_posix(),"sha256":sha(PREFIX)},
        "predecessor_release_zip":{"path":V110_ZIP.relative_to(ROOT).as_posix(),"sha256":sha(V110_ZIP)},
        "release_guide":{"path":GUIDE.relative_to(ROOT).as_posix(),"sha256":sha(GUIDE)}}
    return zip_path,evidence,sha(release_path)

def owner_decision(base: Path,evidence:dict, *, head:str, sequence:int=66, gate:str|None=None,
                   owner:str="Tony Greener", filename:str="owner_decision.json",
                   release_number:int=111) -> Path:
    stamp=hashlib.sha256(os.urandom(32)).hexdigest()[:12].upper()
    scope={"operation":"QUALIFY_SUSTAIN103_JUNE27_SUCCESSOR_RUNTIME_RELEASE","scope_class":"ADMINISTRATIVE_ONLY",
        "gate_id":gate or registry.GATE,"parent_gate_id":registry.PARENT_GATE,"next_admin_gate":registry.NEXT_GATE,
        "registry_sequence":sequence,"registry_head_sha256":head,"release_number":release_number,
        "release_id":f"sustain103-june27-successor-runtime-v{release_number}","batch_id":registry.BATCH_ID,
        "dates":[registry.DATE],"max_dates":1,"exception_attempt_id":registry.EXCEPTION_ATTEMPT_ID,
        "original_failed_attempt_id":registry.ORIGINAL_ATTEMPT_ID,
        "effective_historical_source_map_sha256":registry.SOURCE_MAP_SHA256,
        "accepted_prefix_proof_sha256":registry.PREFIX_PROOF_SHA256,
        "production_authority_granted":False,"live_production_authorized":False,
        "permit_issuance_authorized":False,"lease_activation_authorized":False,"reconstruction_authorized":False,
        "fixture_only":True,"evidence_sha256":evidence,
        "release_package_sha256":evidence["release_zip"]["sha256"],
        "release_manifest_sha256":evidence["release_manifest"]["sha256"],
        "package_manifest_sha256":evidence["package_manifest"]["sha256"],
        "source_inventory_sha256":evidence["source_inventory"]["sha256"],
        "validation_report_sha256":evidence["validation_report"]["sha256"]}
    record={"record_type":"SIGNALFORGE_OWNER_GOVERNANCE_DECISION","decision_type":"SOURCE_QUALIFICATION",
        "decision":"APPROVE","decision_id":f"SG-OWNER-SOURCEQUAL-SUSTAIN103-JUNE27-RELEASE-20261030T120000Z-{stamp}",
        "owner":{"full_identity":owner,"stable_owner_identifier":owner,"role":"System Owner under adopted Single-Owner Charter SHA-256 c9c061e368e6fbe6141db0cfbfeacff272a57a6cd1ebab4568e1fcb426c9042f"},
        "decision_timestamp_utc":"2026-10-30T12:00:00Z","scope":scope,"record_sha256":None}
    record["record_sha256"]=registry.digest(record)
    path=base/filename; write_json(path,record); return path

def make_child_run_fixture(base: Path, registry_root: Path) -> tuple[Path, Path, Path, Path, str]:
    """Clone the accepted prepared manifest into an isolated v111 child fixture."""
    from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v111 as adapter
    from tools.workflow.historical_replay import sustain103_successor_runtime_release_resolver_v111 as resolver
    run = base / "run"
    batch_dir = run / "batches"
    batch_dir.mkdir(parents=True)
    original = adapter._read(V110_PREPARED, "FIXTURE_SOURCE_MANIFEST_INVALID")["manifest"]
    manifest = json.loads(json.dumps(original))
    plan = manifest["plan"]
    permit = plan["permit"]
    context_dir = run / "authority"
    context_dir.mkdir()
    prefix = context_dir / "accepted_prefix_reference.json"
    original_prefix = Path(permit["governance_context"]["prefix_reference_path"])
    shutil.copyfile(original_prefix, prefix)
    controller = context_dir / "sustain103_june27_one_date_successor_v111.py"
    adapter_source = ROOT / "tools/workflow/historical_replay/sustain103_june27_one_date_successor_v111.py"
    shutil.copyfile(adapter_source, controller)
    authorization = context_dir / "fixture_live_authorization.json"
    permit["controller_path"] = str(controller.resolve())
    permit["controller_sha256"] = sha(controller)
    permit["expires_epoch"] = int(__import__("time").time()) + 3600
    permit["governance_context"] = {"authorization_path": str(authorization.resolve()),
        "registry_root": str(registry_root.resolve()), "prefix_reference_path": str(prefix.resolve())}
    for relative in adapter.REQUIRED_EXECUTION_SOURCES:
        source = ROOT / relative
        plan["source_pins"][relative] = sha(source)
    # Refresh every source pin already present. The source map itself remains
    # the accepted historical map and the original 73 bindings remain separate.
    for relative in list(plan["source_pins"]):
        source = ROOT / relative
        if source.is_file() and not source.is_symlink():
            plan["source_pins"][relative] = sha(source)
    plan["permit_sha256"] = adapter.digest(permit)
    manifest["phase"] = "PREFLIGHT_READY"
    manifest["lease"] = None
    manifest["active_date"] = None
    manifest["plan_sha256"] = adapter.digest(plan)
    envelope = {"manifest": manifest, "sha256": adapter.digest(manifest)}
    manifest_path = batch_dir / "june27_manifest.json"
    write_json(manifest_path, envelope)
    authority = resolver.verify_exception_authority(registry_root, repo=ROOT)
    event_sha = authority["exception_decision_event_sha256"]
    auth = {"record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION",
        "decision_type": "LIVE_PRODUCTION_CONTINUATION", "decision": "APPROVE",
        "decision_id": "FIXTURE_ONLY_NO_LIVE_AUTHORITY", "decision_timestamp_utc": "2026-10-30T00:00:00Z",
        "owner": {"full_identity": "Tony Greener", "stable_owner_identifier": "Tony Greener",
            "role": "System Owner under adopted Single-Owner Charter " + adapter.CHARTER},
        "scope": {"fixture_only": True, "operation": "RUN_SUSTAIN103_JUNE27_EXCEPTIONAL_CANARY",
            "scope_class": "LIVE_PRODUCTION_ONLY", "production_authority_granted": True,
            "dates": [adapter.DATE], "plan_sha256": manifest["plan_sha256"],
            "permit_sha256": adapter.digest(permit), "exceptional_decision_event_sha256": event_sha,
            "prefix_reference_sha256": permit["prefix_reference_sha256"],
            "effective_source_map_sha256": adapter.EFFECTIVE_SOURCE_MAP_SHA256}, "record_sha256": None}
    auth["record_sha256"] = adapter.digest(auth)
    write_json(authorization, auth)
    return manifest_path, authorization, prefix, controller, manifest["plan_sha256"]

def make_followup_package(base: Path, previous_evidence: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    """Create a separately bound v112 fixture whose predecessor is v111."""
    package_dir=base/"package_v112"; package_dir.mkdir()
    previous_zip=Path(ROOT/previous_evidence["release_zip"]["path"])
    previous_manifest=Path(ROOT/previous_evidence["release_manifest"]["path"])
    with zipfile.ZipFile(previous_zip) as old:
        payload={name:old.read(name) for name in old.namelist() if name!="package_manifest.json"}
    payload.pop("release/release_manifest_v111.json")
    payload.pop("release/source_inventory_v111.json")
    payload.pop("predecessor/sustain103_june27_successor_runtime_release_v110.zip",None)
    payload["predecessor/sustain103_june27_successor_runtime_release_v111.zip"]=previous_zip.read_bytes()
    release=json.loads((ROOT/previous_evidence["release_manifest"]["path"]).read_text(encoding="utf-8"))
    release["format"]="SUSTAIN103_JUNE27_SUCCESSOR_RUNTIME_RELEASE_V112"
    release["release_number"]=112
    release["release_id"]="sustain103-june27-successor-runtime-v112"
    release["predecessor_release"]={"release_id":"sustain103-june27-successor-runtime-v111",
        "release_number":111,"release_zip_sha256":sha(previous_zip),
        "release_manifest_sha256":sha(previous_manifest)}
    manifest_path=package_dir/"release_manifest_v112.json"; write_json(manifest_path,release)
    inventory={"format":"SUSTAIN103_SUCCESSOR_RUNTIME_SOURCE_INVENTORY_V112",
        "source_count":len(RUNTIME),"sources":[{"path":k,"sha256":sha(ROOT/k)} for k in RUNTIME]}
    inventory_path=package_dir/"source_inventory_v112.json"; write_json(inventory_path,inventory)
    payload["release/release_manifest_v112.json"]=manifest_path.read_bytes()
    payload["release/source_inventory_v112.json"]=inventory_path.read_bytes()
    package={"format":"SUSTAIN103_SUCCESSOR_RELEASE_PACKAGE_MANIFEST_V112",
        "release_manifest_sha256":sha(manifest_path),
        "payload_sha256":{name:sha_bytes(payload[name]) for name in sorted(payload)}}
    package_path=package_dir/"package_manifest.json"; write_json(package_path,package)
    zip_path=package_dir/"release_v112.zip"
    with zipfile.ZipFile(zip_path,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=9) as zf:
        entries={**payload,"package_manifest.json":package_path.read_bytes()}
        for name in sorted(entries):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0)); info.compress_type=zipfile.ZIP_DEFLATED
            info.external_attr=0o100644<<16; info.create_system=0
            zf.writestr(info,entries[name],compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
    report_path=package_dir/"validation_report.json"
    write_json(report_path,{"result":"PASS_ISOLATED_SUCCESSOR_RELEASE","release_manifest_sha256":sha(manifest_path),
        "release_package_sha256":sha(zip_path),"passed":1,"expected_tests":1,"failed":0})
    return {"release_zip":{"path":zip_path.relative_to(ROOT).as_posix(),"sha256":sha(zip_path)},
        "release_manifest":{"path":manifest_path.relative_to(ROOT).as_posix(),"sha256":sha(manifest_path)},
        "package_manifest":{"path":package_path.relative_to(ROOT).as_posix(),"sha256":sha(package_path)},
        "source_inventory":{"path":inventory_path.relative_to(ROOT).as_posix(),"sha256":sha(inventory_path)},
        "validation_report":{"path":report_path.relative_to(ROOT).as_posix(),"sha256":sha(report_path)},
        "accepted_prefix_proof":previous_evidence["accepted_prefix_proof"],
        "predecessor_release_zip":{"path":previous_evidence["release_zip"]["path"],"sha256":sha(previous_zip)},
        "release_guide":previous_evidence["release_guide"]}

class SuccessorRegistryV107Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root=SRJPF/("sfrv107_"+os.urandom(4).hex()); cls.root.mkdir()
        cls.zip_path,cls.evidence,cls.manifest_sha=make_package(cls.root)
        cls.decision=owner_decision(cls.root,cls.evidence,head="fc8dd032a2502ca4dcb286e89eb82c4d1d096b03b765cc2c73f19f9647ba3963")

    def cli(self, registry_root:Path, decision:Path):
        return subprocess.run([sys.executable,"-B","-m","tools.workflow.governance.signalforge_admin_registry_successor_v107",
            "qualify-successor-release","--registry",str(registry_root),"--decision",str(decision),"--repo",str(ROOT),
            "--source-root",str(ROOT)],cwd=ROOT,text=True,capture_output=True,check=False,timeout=90)

    def test_copied_66_event_registry_appends_and_reuses_exact_decision(self):
        target=self.root/"registry_append"; before=copy_registry(target)
        first=self.cli(target,self.decision)
        self.assertEqual(first.returncode,0,first.stdout+first.stderr)
        data=json.loads(first.stdout)
        self.assertEqual((data["status"],data["event_count"]),("APPENDED",72))
        verified=registry.verify_registry(target,repo=ROOT,source_root=ROOT)
        after={p.name:sha(p) for p in target.glob("[0-9]*.json")}
        self.assertEqual({k:v for k,v in after.items() if int(k[:8])<=66},before)
        self.assertEqual((verified["event_count"],verified["next_release_number"],verified["pending_write_count"]),(72,112,0))
        replay=self.cli(target,self.decision)
        self.assertEqual(replay.returncode,0,replay.stdout+replay.stderr)
        self.assertEqual(json.loads(replay.stdout)["status"],"ALREADY_APPENDED")
        self.assertEqual(len(list(target.glob("[0-9]*.json"))),72)
        conflict=owner_decision(self.root,self.evidence,
            head="fc8dd032a2502ca4dcb286e89eb82c4d1d096b03b765cc2c73f19f9647ba3963",
            filename="conflicting_owner_decision.json")
        rejected=self.cli(target,conflict)
        self.assertEqual(rejected.returncode,2,rejected.stdout+rejected.stderr)
        self.assertIn("CONFLICTING_RELEASE_QUALIFICATION_EXISTS",rejected.stdout)
        self.assertEqual(registry.verify_registry(target,repo=ROOT,source_root=ROOT)["event_count"],72)

    def test_next_release_requires_its_own_exact_decision_and_predecessor(self):
        target=self.root/"registry_release_111_then_112"; before=copy_registry(target)
        first=self.cli(target,self.decision)
        self.assertEqual(first.returncode,0,first.stdout+first.stderr)
        first_state=registry.verify_registry(target,repo=ROOT,source_root=ROOT)
        self.assertEqual((first_state["event_count"],first_state["next_release_number"]),(72,112))
        followup_evidence=make_followup_package(self.root,self.evidence)
        second_decision=owner_decision(self.root,followup_evidence,sequence=72,
            head=first_state["head_sha256"],filename="owner_decision_v112.json",release_number=112)
        second=self.cli(target,second_decision)
        self.assertEqual(second.returncode,0,second.stdout+second.stderr)
        final=registry.verify_registry(target,repo=ROOT,source_root=ROOT)
        self.assertEqual((final["event_count"],final["next_release_number"],final["pending_write_count"]),(78,113,0))
        self.assertEqual([d["scope"]["release_id"] for d in final["successor_release_decisions"][-2:]],
            ["sustain103-june27-successor-runtime-v111","sustain103-june27-successor-runtime-v112"])
        after={p.name:sha(p) for p in target.glob("[0-9]*.json")}
        self.assertEqual({k:v for k,v in after.items() if int(k[:8])<=66},before)

    def test_interrupted_append_recovers_idempotently(self):
        target=self.root/"registry_interrupt"; copy_registry(target)
        def stop(stage):
            if stage=="after_pending_fsync_67": raise RuntimeError("FIXTURE_INTERRUPT")
        with self.assertRaisesRegex(RuntimeError,"FIXTURE_INTERRUPT"):
            registry.qualify_successor_release(target,self.decision,repo=ROOT,source_root=ROOT,inject=stop)
        self.assertEqual(len(list(target.glob("[0-9]*.json"))),66)
        self.assertEqual(len(list(target.glob(".pending-*.json"))),1)
        resumed=self.cli(target,self.decision)
        self.assertEqual(resumed.returncode,0,resumed.stdout+resumed.stderr)
        self.assertEqual(registry.verify_registry(target,repo=ROOT,source_root=ROOT)["event_count"],72)

    def test_stale_head_wrong_gate_and_wrong_owner_reject(self):
        for label,kwargs in (("stale",{"head":"0"*64}),
                             ("gate",{"gate":"UNAUTHORIZED_GATE"}),
                             ("owner",{"owner":"Someone Else"})):
            target=self.root/("registry_"+label); copy_registry(target)
            decision=owner_decision(self.root,self.evidence,head=kwargs.get("head","fc8dd032a2502ca4dcb286e89eb82c4d1d096b03b765cc2c73f19f9647ba3963"),
                gate=kwargs.get("gate"),owner=kwargs.get("owner","Tony Greener"))
            result=self.cli(target,decision)
            self.assertEqual(result.returncode,2,label+":"+result.stdout+result.stderr)
            self.assertEqual(len(list(target.glob("[0-9]*.json"))),66)

    def test_changed_physical_source_is_rejected(self):
        target=self.root/"registry_source_tamper"; copy_registry(target)
        mirror=self.root/"source_mirror"; mirror.mkdir()
        with zipfile.ZipFile(V110_ZIP) as zf:
            prior=json.loads(V110_MANIFEST.read_text(encoding="utf-8"))
            for relative in prior["runtime_sources"]:
                out=mirror/relative; out.parent.mkdir(parents=True,exist_ok=True); out.write_bytes(zf.read("snapshot/"+relative))
        release=json.loads((self.root/"package/release_manifest_v111.json").read_text())
        for relative in release["runtime_sources"]:
            out=mirror/relative; out.parent.mkdir(parents=True,exist_ok=True); out.write_bytes((ROOT/relative).read_bytes())
        changed=mirror/RUNTIME[0]; changed.write_bytes(changed.read_bytes()+b"\n# fixture tamper\n")
        result=subprocess.run([sys.executable,"-B","-m","tools.workflow.governance.signalforge_admin_registry_successor_v107",
            "qualify-successor-release","--registry",str(target),"--decision",str(self.decision),"--repo",str(ROOT),
            "--source-root",str(mirror)],cwd=ROOT,text=True,capture_output=True,check=False,timeout=90)
        self.assertEqual(result.returncode,2,result.stdout+result.stderr)
        self.assertIn("RELEASE_SOURCE_HASH_MISMATCH",result.stdout)
        self.assertEqual(len(list(target.glob("[0-9]*.json"))),66)

    def test_changed_release_digest_is_rejected_without_appending(self):
        target=self.root/"registry_release_digest_tamper"; copy_registry(target)
        altered=json.loads(self.decision.read_text(encoding="utf-8"))
        altered["scope"]["evidence_sha256"]["release_zip"]["sha256"]="0"*64
        altered["scope"]["release_package_sha256"]="0"*64
        altered["record_sha256"]=None
        altered["record_sha256"]=registry.digest(altered)
        altered_path=self.root/"altered_release_digest_decision.json"; write_json(altered_path,altered)
        result=self.cli(target,altered_path)
        self.assertEqual(result.returncode,2,result.stdout+result.stderr)
        self.assertIn("RELEASE_EVIDENCE_HASH_MISMATCH",result.stdout)
        self.assertEqual(len(list(target.glob("[0-9]*.json"))),66)

    def test_accepted_release_binds_fresh_controller_and_worker_processes(self):
        target=self.root/"registry_child_handoff"; copy_registry(target)
        appended=self.cli(target,self.decision)
        self.assertEqual(appended.returncode,0,appended.stdout+appended.stderr)
        checked=registry.verify_registry(target,repo=ROOT,source_root=ROOT)
        self.assertEqual((checked["event_count"],checked["next_release_number"],checked["pending_write_count"]),(72,112,0))
        manifest_path,authorization,prefix,controller,plan_sha=make_child_run_fixture(self.root,target)
        controller_code=r'''from pathlib import Path
import copy, json, sys
from types import SimpleNamespace
from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v111 as adapter
from tools.workflow.historical_replay import sustain103_successor_runtime_release_resolver_v111 as resolver
from tools.workflow.historical_replay import sustain103_june27_release_context_handoff_v111 as handoff
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as batch
from signalforge.runtime.storage_governance_v100 import process_identity
repo=Path.cwd(); manifest_path=Path(sys.argv[1]); auth=Path(sys.argv[2]); reg=Path(sys.argv[3]); prefix=Path(sys.argv[4]); plan_sha=sys.argv[5]
m=adapter._read(manifest_path,'BAD')['manifest']
v=handoff.bind_child_context(manifest_path=manifest_path,plan_sha256=plan_sha,authorization_path=auth,registry_root=reg,prefix_reference_path=prefix,repo=repo,allowed_phases=('PREFLIGHT_READY',),validator=adapter.validate_one_date_manifest,release_resolver=resolver,batch_module=batch)
assert v['accepted_prefix_count']==443 and resolver.qualification('2023-06-27')
class G:
 def __init__(self): self.leases={}; self.policy=SimpleNamespace(sha256='fixture-policy')
 def snapshot(self): return {'leases':self.leases}
 def admit_batch(self,permit,*,accepted_permit_sha256,owned_root,peak_cap):
  key='fixture-lease'; self.leases[key]={'permit':permit,'owned_root':owned_root,'status':'ADMITTED','owner':process_identity(),'dates':{},'active_date':None,'run_id':permit['run_id'],'allocated_bytes':0}; return key
 def resume_reconcile(self,*a,**k): pass
 def reserve_date(self,lease,date,*,retry=False):
  self.leases[lease]['dates'][date]={'state':'RUNNING','attempts':1,'attempt_id':'fixture-attempt'}; self.leases[lease]['active_date']=date; self.leases[lease]['status']='RUNNING'
 def safe_stop(self,lease,detail): self.leases[lease]['status']='FAILED_BLOCKED'
g=G(); calls=[]; saved=[]
def no_launch(*a): calls.append(1); raise RuntimeError('NO_PROCESS_LAUNCH_FIXTURE')
batch.__file__=str(Path(m['plan']['permit']['controller_path']).resolve())
controller=batch.BatchController(g,m,manifest_path,worker_runner=no_launch,save=lambda value:saved.append(copy.deepcopy(value)))
try: controller.execute(plan_sha)
except RuntimeError as exc: assert str(exc)=='NO_PROCESS_LAUNCH_FIXTURE'
else: raise AssertionError('controller passed the explicit no-launch boundary')
assert calls==[1] and g.leases['fixture-lease']['status']=='FAILED_BLOCKED' and saved[-1]['phase']=='FAILED_BLOCKED'
print('CONTROLLER_CONTEXT_AND_ADMISSION_VALIDATED; worker subprocess not launched; governance in-memory only')
'''
        child=subprocess.run([sys.executable,"-B","-c",controller_code,str(manifest_path),str(authorization),str(target),str(prefix),plan_sha],
            cwd=ROOT,text=True,capture_output=True,check=False,timeout=120)
        self.assertEqual(child.returncode,0,child.stdout+child.stderr)
        self.assertIn("CONTROLLER_CONTEXT_AND_ADMISSION_VALIDATED",child.stdout)
        worker_manifest=json.loads(manifest_path.read_text(encoding="utf-8"))["manifest"]
        worker_manifest["phase"]="RUNNING"; worker_manifest["lease"]="fixture-lease"; worker_manifest["active_date"]="2023-06-27"
        worker_path=manifest_path.parent/"worker_boundary_manifest.json"
        write_json(worker_path,{"manifest":worker_manifest,"sha256":__import__("tools.workflow.historical_replay.sustain103_june27_one_date_successor_v111",fromlist=["digest"]).digest(worker_manifest)})
        worker_code=r'''from pathlib import Path
import sys
from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v111 as adapter
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as batch
repo=Path.cwd(); manifest=Path(sys.argv[1]); auth=Path(sys.argv[2]); reg=Path(sys.argv[3]); prefix=Path(sys.argv[4]); controller=Path(sys.argv[5])
lease='fixture-lease'; permit=adapter._read(manifest,'BAD')['manifest']['plan']['permit']; attached=[]
class G:
 def __init__(self,state): pass
 def snapshot(self): return {'leases':{lease:{'permit':permit,'active_date':'2023-06-27'}}}
 def attach_worker(self,lease_id): attached.append(lease_id); raise RuntimeError('FIXTURE_STOP_BEFORE_REGISTRATION_WRITE')
batch.OUT=manifest.parents[1]
batch.DispositionVolumeGovernance=G
sys.argv[0]=str(controller)
try:
 result=adapter.main(['worker','--batch',str(manifest),'--state',str(manifest.parent/'no_state_read'),'--lease',lease,'--date','2023-06-27','--repo',str(repo)])
except RuntimeError as exc:
 assert str(exc)=='FIXTURE_STOP_BEFORE_REGISTRATION_WRITE' and attached==[lease]
 print('WORKER_CONTEXT_VALIDATED; actual worker reached attach_worker boundary; fixture stopped before registration write')
else: raise AssertionError('worker registration boundary was not reached: '+str(result))
'''
        worker=subprocess.run([sys.executable,"-B","-c",worker_code,str(worker_path),str(authorization),str(target),str(prefix),str(controller)],
            cwd=ROOT,text=True,capture_output=True,check=False,timeout=120)
        self.assertEqual(worker.returncode,0,worker.stdout+worker.stderr)
        self.assertIn("actual worker reached attach_worker boundary",worker.stdout)

if __name__=="__main__": unittest.main()
