"""Owner-operated acceptance for the exact package 566 six-item policy."""
from __future__ import annotations
import argparse, datetime as dt, hashlib, json, sys, uuid
from pathlib import Path
from tools.workflow.owner_authorization import owner_authorize_v100 as base

ROOT = Path(__file__).resolve().parents[3]
PKG = Path("artifacts/current_run/566_prepare_sixteen_family_lifecycle_rule_decision_v100")
POLICY = Path("artifacts/current_run/567_prepare_sixteen_family_lifecycle_research_acceptance_v100/sixteen_family_lifecycle_rule_coverage_policy_v100.json")
CHARTER_SHA = "c9c061e368e6fbe6141db0cfbfeacff272a57a6cd1ebab4568e1fcb426c9042f"
PKG566_MANIFEST_SHA = "9e55ab5b6a581023384a07d5040a562cbb2cf6335c7440d1e5920a7de7cd0c0d"
POLICY_ID = "D1_SIXTEEN_FAMILY_LIFECYCLE_RULE_COVERAGE_V1"

class Blocked(RuntimeError): pass

def sha(p: Path) -> str:
    if p.is_symlink() or not p.is_file(): raise Blocked("EVIDENCE_MISSING_OR_LINK:"+str(p))
    return hashlib.sha256(p.read_bytes()).hexdigest()

def jread(p: Path): return json.loads(p.read_text(encoding="utf-8-sig"))

def evidence(root=ROOT):
    adopted=base.verify_adoption(root)
    if sha(root/base.CHARTER_PATH)!=CHARTER_SHA: raise Blocked("CHARTER_HASH_MISMATCH")
    text=(root/base.CHARTER_PATH).read_text(encoding="utf-8")
    if "POLICY_ACCEPTANCE" not in text: raise Blocked("CHARTER_POLICY_ACCEPTANCE_NOT_AUTHORIZED")
    manifest=jread(root/PKG/"evidence_manifest_v100.json")
    manifest_path=root/PKG/"evidence_manifest_v100.json"
    if sha(manifest_path)!=PKG566_MANIFEST_SHA: raise Blocked("PACKAGE566_MANIFEST_HASH_MISMATCH")
    files={}
    for rel, expected in manifest["files"].items():
        got=sha(root/PKG/rel)
        if got!=expected.get("sha256"): raise Blocked("PACKAGE566_EVIDENCE_HASH_MISMATCH:"+rel)
        files[(PKG/rel).as_posix()]=got
    files[(PKG/"evidence_manifest_v100.json").as_posix()]=PKG566_MANIFEST_SHA
    policy_sha=sha(root/POLICY)
    spec=jread(root/POLICY)
    if spec.get("policy_id")!=POLICY_ID or spec.get("policy_status")!="PROPOSED_NOT_ACCEPTED_NOT_ACTIVE":
        raise Blocked("POLICY_IDENTITY_OR_STATUS_INVALID")
    for rel in ("owner_decision_brief.md","source_inventory_v100.json","result_v100.json","evidence_manifest_v100.json"):
        key=(PKG/rel).as_posix()
        if key not in files: raise Blocked("PACKAGE566_BINDING_MISSING:"+key)
    return adopted, files, policy_sha

def make_record(choice, identity, rationale, ev):
    adopted, files, policy_sha=ev
    if choice not in ("APPROVE","REJECT") or identity!=adopted["owner"]["full_identity"] or not rationale.strip():
        raise Blocked("INCOMPLETE_OR_UNATTESTED_OWNER_DECISION")
    rows=[{"path":p,"sha256":h} for p,h in sorted(files.items())]
    rows.append({"path":POLICY.as_posix(),"sha256":policy_sha})
    r={"record_type":"SIGNALFORGE_OWNER_GOVERNANCE_DECISION","record_version":"v100",
       "decision_id":"D1_SIX_FAMILY_POLICY_ACCEPTANCE_"+dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"_"+uuid.uuid4().hex,
       "decision_type":"POLICY_ACCEPTANCE","decision":choice,
       "owner":{"full_identity":identity,"authority":"SYSTEM_OWNER under adopted charter SHA-256 "+CHARTER_SHA},
       "decided_at_utc":dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00","Z"),
       "scope":{"operation":"ACCEPT_D1_SIXTEEN_FAMILY_LIFECYCLE_RULE_COVERAGE_V1",
         "release_identity":{"policy_id":POLICY_ID,"version":"1.0.0","physical_sha256":policy_sha,
          "proven_aliases":["bear_call_credit_spread->call_credit_spread","bull_put_credit_spread->put_credit_spread"],
          "experimental_families":["long_call_butterfly","long_put_butterfly","long_straddle","long_strangle"]},
         "evidence":rows,"artifact_paths":[x["path"] for x in rows],"source_sha256":{},
         "limits_and_exclusions":["research only","no production execution-map change","no full-universe materialization, expectancy, ranking, portfolio selection, orders, or trading","no actual fills or dollar P&L claims"]},
       "validation":{"charter_sha256":CHARTER_SHA,"package566_manifest_verified":True,"policy_spec_sha256":policy_sha},
       "rationale":rationale.strip(),"supersedes_decision_id":None,"record_sha256":None}
    r["record_sha256"]=base.digest({**r,"record_sha256":None})
    return r

def validate_record(r, ev):
    if r.get("decision_type")!="POLICY_ACCEPTANCE" or r.get("decision") not in ("APPROVE","REJECT"):
        raise Blocked("DECISION_TYPE_OR_CHOICE_INVALID")
    if not r.get("rationale","").strip() or r.get("owner",{}).get("full_identity")!=ev[0]["owner"]["full_identity"]:
        raise Blocked("OWNER_IDENTITY_OR_RATIONALE_INVALID")
    if r.get("record_sha256")!=base.digest({**r,"record_sha256":None}): raise Blocked("DECISION_DIGEST_INVALID")
    expected=make_record(r["decision"],r["owner"]["full_identity"],r["rationale"],ev)
    if r.get("scope")!=expected["scope"] or r.get("validation")!=expected["validation"] or r.get("owner",{}).get("authority")!=expected["owner"]["authority"]:
        raise Blocked("DECISION_EVIDENCE_BINDING_INVALID")
    try: t=dt.datetime.fromisoformat(r["decided_at_utc"].replace("Z","+00:00"))
    except Exception as e: raise Blocked("DECISION_TIME_INVALID") from e
    if t.tzinfo!=dt.timezone.utc: raise Blocked("DECISION_TIME_INVALID")
    if not r.get("decision_id","").startswith("D1_SIX_FAMILY_POLICY_ACCEPTANCE_"): raise Blocked("DECISION_ID_INVALID")
    return True

def record(root=ROOT, input_fn=input):
    ev=evidence(root); adopted=ev[0]; owner=adopted["owner"]["full_identity"]
    dest=root/"artifacts/current_run/567_prepare_sixteen_family_lifecycle_research_acceptance_v100/owner_decisions_v100/policy_acceptance_v100.json"
    pending=dest.with_suffix(".json.pending")
    if dest.exists():
        old=jread(dest); validate_record(old,ev)
        return {"status":"EXISTING_IMMUTABLE_DECISION_PRESERVED","path":str(dest),"physical_sha256":sha(dest)}
    if pending.exists():
        old=jread(pending); validate_record(old,ev)
        if pending.read_bytes()!=(json.dumps(old,sort_keys=True,indent=2,ensure_ascii=True)+"\n").encode("ascii"): raise Blocked("PENDING_RECORD_ENCODING_INVALID")
        base.atomic_move_no_replace_write_through(pending,dest)
        return {"status":"INTERRUPTED_DECISION_RECOVERED","path":str(dest),"physical_sha256":sha(dest)}
    print("One POLICY_ACCEPTANCE decision for two proven aliases and four experimental research policies.")
    print(f"Policy {POLICY_ID} v1.0.0 physical SHA-256 {ev[2]}.")
    print("Bound package566 evidence verified physically: " + ", ".join(f"{Path(p).name}={h}" for p,h in ev[1].items()))
    ident=input_fn("Enter adopted System Owner identity exactly: ").strip()
    choice=input_fn("Type exactly APPROVE POLICY_ACCEPTANCE or REJECT POLICY_ACCEPTANCE: ").strip()
    rationale=input_fn("Enter the rationale for this policy decision: ").strip()
    if ident!=owner or choice not in ("APPROVE POLICY_ACCEPTANCE","REJECT POLICY_ACCEPTANCE") or not rationale:
        raise Blocked("OWNER_IDENTITY_CHOICE_OR_RATIONALE_INVALID")
    rec=make_record(choice.split()[0],ident,rationale,ev)
    dest.parent.mkdir(parents=True,exist_ok=True)
    payload=(json.dumps(rec,sort_keys=True,indent=2,ensure_ascii=True)+"\n").encode("ascii")
    base.write_exclusive_durable(pending,payload)
    base.atomic_move_no_replace_write_through(pending,dest)
    if sha(dest)!=hashlib.sha256(payload).hexdigest(): raise Blocked("PUBLISHED_RECORD_HASH_INVALID")
    return {"decision_id":rec["decision_id"],"record_sha256":rec["record_sha256"],"path":str(dest)}

def verify(root=ROOT):
    ev=evidence(root); p=root/"artifacts/current_run/567_prepare_sixteen_family_lifecycle_research_acceptance_v100/owner_decisions_v100/policy_acceptance_v100.json"
    r=jread(p); validate_record(r,ev)
    return {"decision":r["decision"],"decision_id":r["decision_id"],"record_sha256":r["record_sha256"],"physical_sha256":sha(p)}

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("action",choices=["record","verify","preflight"]); a=ap.parse_args()
    try:
        if a.action=="record" and not sys.stdin.isatty(): raise Blocked("OWNER_INTERACTIVE_CONSOLE_REQUIRED")
        ev=evidence() if a.action=="preflight" else None
        result=record() if a.action=="record" else (verify() if a.action=="verify" else {"status":"EVIDENCE_READY_OWNER_DECISION_NOT_RECORDED","policy_id":POLICY_ID,"version":"1.0.0","policy_sha256":ev[2],"package566_evidence":ev[1]})
        print(json.dumps(result,sort_keys=True,indent=2)); return 0
    except Exception as e: print("LIFECYCLE_POLICY_ACCEPTANCE_BLOCKED:"+str(e),file=sys.stderr); return 2
if __name__=="__main__": raise SystemExit(main())
