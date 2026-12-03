"""Owner-operated acceptance of D1 EOD as-of policy v1.1 and replay v101."""
from __future__ import annotations
import argparse, datetime as dt, hashlib, json, re, sys, uuid
from pathlib import Path
from typing import Callable
from tools.workflow.owner_authorization import owner_authorize_v100 as base

ROOT=Path(__file__).resolve().parents[3]
PACKAGE=Path("artifacts/current_run/558_prepare_d1_eod_asof_owner_acceptance_v101")
MANIFEST_REL=PACKAGE/"d1_eod_asof_owner_session_evidence_manifest_v101.json"
MANIFEST_SHA256="642df641c1913e9ccecbc7ada93d70bbf54d4f897849f695123832dc67828e2a"
CHARTER_SHA256="c9c061e368e6fbe6141db0cfbfeacff272a57a6cd1ebab4568e1fcb426c9042f"
RECORD_DIR="owner_decisions_v101"
POLICY_FILE="d1_eod_policy_acceptance_v101.json"
SOURCE_FILE="d1_eod_source_qualification_v101.json"
POLICY_ID="D1_EOD_QUOTE_SIDE_MARK_V1"
POLICY_VERSION="1.1.0"
SOURCE_ID="D1_EOD_REPLAY_ASOF_ELIGIBILITY_V101"
FAMILIES=["bear_call_credit_spread","bear_put_debit_spread","bull_call_debit_spread","bull_put_credit_spread","call_calendar","call_diagonal","iron_butterfly","iron_condor","long_call","long_call_butterfly","long_put","long_put_butterfly","long_straddle","long_strangle","put_calendar","put_diagonal"]
LIMITS=["Research-only decision; no production trading or execution authority.","No full-universe materialization, expectancy training, ranking, portfolio selection, orders, or trading.","Stage 02-13, the 119832184-structure universe, 788-date campaign closure, and accepted historical evidence remain unchanged.","As-of quote observations are not synchronized package fills, actual executions, realized trading returns, or complete trade expectancy."]

class AcceptanceBlocked(RuntimeError): pass

def sha(path:Path)->str:
    if path.is_symlink() or not path.is_file(): raise AcceptanceBlocked("EVIDENCE_MISSING_OR_LINK:"+str(path))
    return hashlib.sha256(path.read_bytes()).hexdigest()
def read_json(path:Path)->dict:
    try: value=json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as exc: raise AcceptanceBlocked("EVIDENCE_JSON_INVALID:"+str(path)) from exc
    if not isinstance(value,dict): raise AcceptanceBlocked("EVIDENCE_JSON_INVALID:"+str(path))
    return value
def canonical_digest(value:dict)->str:
    return base.digest({**value,"record_sha256":None})
def verify_evidence(repo:Path=ROOT, expected_manifest_sha256:str|None=None)->dict:
    adoption=base.verify_adoption(repo)
    if adoption.get("owner",{}).get("full_identity") != adoption.get("owner",{}).get("stable_owner_identifier"):
        raise AcceptanceBlocked("ADOPTED_OWNER_IDENTITY_INVALID")
    charter_text=(repo/"docs/recovery/signalforge_single_owner_governance_charter_v100.md").read_text(encoding="utf-8")
    if 'SOURCE_QUALIFICATION | POLICY_ACCEPTANCE' not in charter_text:
        raise AcceptanceBlocked("CHARTER_DECISION_TYPES_NOT_AUTHORIZED")
    manifest_path=repo/MANIFEST_REL
    actual_manifest_sha=sha(manifest_path)
    pin=expected_manifest_sha256 or MANIFEST_SHA256
    if actual_manifest_sha != pin: raise AcceptanceBlocked("OWNER_EVIDENCE_MANIFEST_HASH_MISMATCH")
    manifest=read_json(manifest_path)
    if manifest.get("artifact_type")!="signalforge_d1_eod_asof_owner_session_evidence_manifest_v101" or manifest.get("charter_sha256")!=CHARTER_SHA256:
        raise AcceptanceBlocked("OWNER_EVIDENCE_MANIFEST_IDENTITY_INVALID")
    if manifest.get("policy",{}).get("policy_id")!=POLICY_ID or manifest["policy"].get("version")!=POLICY_VERSION:
        raise AcceptanceBlocked("POLICY_RELEASE_IDENTITY_INVALID")
    if manifest.get("source_release",{}).get("source_id")!=SOURCE_ID: raise AcceptanceBlocked("SOURCE_RELEASE_IDENTITY_INVALID")
    evidence=[]
    for row in manifest.get("files",[]):
        rel=Path(row["path"]); actual=sha(repo/rel)
        if actual!=row.get("sha256"): raise AcceptanceBlocked("PHYSICAL_EVIDENCE_HASH_MISMATCH:"+str(rel))
        evidence.append({"path":rel.as_posix(),"sha256":actual})
    if not evidence: raise AcceptanceBlocked("OWNER_EVIDENCE_LIST_EMPTY")
    prior_policy=read_json(repo/"artifacts/current_run/554_prepare_d1_eod_owner_acceptance_session_v100/d1_eod_policy_acceptance_v100.json")
    prior_release=prior_policy.get("scope",{}).get("release_identity",{})
    if (prior_policy.get("decision")!="APPROVE" or prior_policy.get("decision_type")!="POLICY_ACCEPTANCE" or
        prior_release.get("id")!=POLICY_ID or prior_release.get("version")!="1.0.0" or
        prior_release.get("family_count")!=16 or prior_release.get("population")!=119832184):
        raise AcceptanceBlocked("PRIOR_V100_POLICY_DECISION_NOT_PRESERVED")
    if "RIGHT_CENSORED" not in " ".join(prior_policy.get("scope",{}).get("policy_rules",[])):
        raise AcceptanceBlocked("PRIOR_CENSORED_DISPOSITION_NOT_BOUND")
    policy=read_json(repo/PACKAGE/"d1_eod_asof_replay_source_qualification_validation_v101.json")
    if (policy.get("decision")!="D1_EOD_ASOF_QUOTE_SEMANTICS_RECONCILED" or
        policy.get("accepted_inputs",{}).get("candidate_count")!=96 or
        policy.get("accepted_inputs",{}).get("leg_observations")!=216 or
        policy.get("accepted_inputs",{}).get("same_parent_candidate_keys") is not True or
        policy.get("accepted_inputs",{}).get("same_candidate_snapshots") is not True or
        policy.get("accepted_inputs",{}).get("same_leg_quote_observations") is not True or
        len(policy.get("family_before_after",{}))!=16):
        raise AcceptanceBlocked("BOUNDED_REPLAY_BINDING_INVALID")
    if any(policy.get("after_mark_coverage",{}).get(era,{})!={"candidate_count":48,"complete":48,"mark_statuses":{"COMPLETE":48},"partial":0} for era in ("2021","2026")):
        raise AcceptanceBlocked("V101_COMPLETE_MARK_COVERAGE_INVALID")
    checks=policy.get("exact_source_quote_validation",{})
    matches=checks.get("source_match_counts",{})
    if (matches.get("RAW_EXACT_CONTRACT_SESSION_MATCH")!=216 or matches.get("NORMALIZED_EXACT_CONTRACT_SESSION_MATCH")!=216 or matches.get("QUOTE_VALUES_MATCH_NORMALIZED")!=216 or matches.get("QUOTE_SOURCE_HASH_MATCHES_BOUND_CHAIN")!=216):
        raise AcceptanceBlocked("EXACT_216_LEG_SOURCE_MATCHES_REQUIRED")
    if checks.get("contract_specification_unresolved_candidates")!=96 or checks.get("verified_dollar_structure_values")!=0:
        raise AcceptanceBlocked("PREMIUM_DOLLAR_SEPARATION_INVALID")
    return {"adoption":adoption,"manifest":manifest,"manifest_sha256":actual_manifest_sha,"evidence":evidence,"prior_policy":prior_policy}

def new_id(kind:str)->str: return f"D1_EOD_{kind}_{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%SZ}_{uuid.uuid4().hex}"
def build_record(scope:str,choice:str,identity:str,rationale:str,verified:dict,*,fixture:bool=False)->dict:
    if scope not in ("policy","source") or choice not in ("APPROVE","REJECT") or not identity.strip() or not rationale.strip(): raise AcceptanceBlocked("INCOMPLETE_OWNER_DECISION")
    kind="POLICY_ACCEPTANCE" if scope=="policy" else "SOURCE_QUALIFICATION"
    manifest=verified["manifest"]
    if scope=="policy":
        release={"policy_id":POLICY_ID,"version":POLICY_VERSION,"physical_sha256":manifest["policy"]["physical_sha256"],"family_count":16,"families":FAMILIES,"parent_universe":119832184}
        operation="ACCEPT_D1_EOD_ASOF_QUOTE_SIDE_MARK_V1_1_0"
        evidence=[x for x in verified["evidence"] if x["path"] in manifest["decision_bindings"]["policy_evidence_paths"]]
        sources={}
        review=manifest["policy"]["physical_sha256"]
    else:
        release={"source_id":SOURCE_ID,"version":"1.0.0","source_count":3,"sources":manifest["source_release"]["sources"]}
        operation="QUALIFY_D1_EOD_ASOF_REPLAY_ELIGIBILITY_V101"
        evidence=[x for x in verified["evidence"] if x["path"] in manifest["decision_bindings"]["source_evidence_paths"]]
        sources={row["path"]:row["sha256"] for row in manifest["source_release"]["sources"]}
        review=manifest["source_release"]["technical_review_sha256"]
    owner={"full_identity":identity,"authority":"ISOLATED_TEST_ONLY_NO_GOVERNANCE_AUTHORITY" if fixture else ("SYSTEM_OWNER / PRODUCTION_QUALIFICATION_OWNER" if scope=="source" else "SYSTEM_OWNER")+f" under adopted charter SHA-256 {CHARTER_SHA256}"}
    record={"record_type":"SIGNALFORGE_OWNER_GOVERNANCE_DECISION","record_version":"v100","decision_id":new_id(kind),"decision_type":kind,"decision":choice,"owner":owner,"decided_at_utc":dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00","Z"),"scope":{"operation":operation,"release_identity":release,"artifact_paths":[x["path"] for x in evidence],"source_sha256":sources,"evidence":evidence,"policy_rules":manifest["policy"]["rules"] if scope=="policy" else [],"limits_and_exclusions":LIMITS},"validation":{"commands":manifest["source_release"].get("validation_commands",[]) if scope=="source" else [],"interpreter":f"{sys.executable} ({sys.version.split()[0]})","automated_result_sha256":manifest["source_release"]["validation_result_sha256"] if scope=="source" else manifest["policy"]["reconciliation_report_sha256"],"separate_technical_review_sha256":review},"rationale":rationale.strip(),"supersedes_decision_id":None,"record_sha256":None,"fixture_only":fixture}
    record["record_sha256"]=canonical_digest(record); return record

def validate_record(record:dict,scope:str,verified:dict,*,fixture:bool=False)->None:
    kind="POLICY_ACCEPTANCE" if scope=="policy" else "SOURCE_QUALIFICATION"; prefix=f"D1_EOD_{kind}_"
    if (record.get("record_type")!="SIGNALFORGE_OWNER_GOVERNANCE_DECISION" or record.get("record_version")!="v100" or record.get("decision_type")!=kind or record.get("decision") not in ("APPROVE","REJECT") or not re.fullmatch(re.escape(prefix)+r"[0-9]{8}T[0-9]{6}Z_[0-9a-f]{32}",str(record.get("decision_id","")))): raise AcceptanceBlocked("DECISION_TYPE_OR_ID_INVALID")
    if not record.get("rationale","").strip() or record.get("record_sha256")!=canonical_digest(record): raise AcceptanceBlocked("DECISION_INCOMPLETE_OR_DIGEST_INVALID")
    expected=build_record(scope,record["decision"],record.get("owner",{}).get("full_identity",""),record["rationale"],verified,fixture=fixture)
    for field in ("scope","validation"):
        if record.get(field)!=expected.get(field): raise AcceptanceBlocked("DECISION_EVIDENCE_BINDING_INVALID")
    try: stamp=dt.datetime.fromisoformat(str(record.get("decided_at_utc","")).replace("Z","+00:00"))
    except ValueError as exc: raise AcceptanceBlocked("DECISION_TIME_INVALID") from exc
    if stamp.tzinfo!=dt.timezone.utc: raise AcceptanceBlocked("DECISION_TIME_INVALID")
    if record.get("fixture_only") is not fixture: raise AcceptanceBlocked("FIXTURE_AUTHORITY_MISMATCH")
    expected_identity="ISOLATED TEST OWNER" if fixture else verified["adoption"]["owner"]["full_identity"]
    if record.get("owner",{}).get("full_identity")!=expected_identity: raise AcceptanceBlocked("OWNER_IDENTITY_MISMATCH")
    expected_authority="ISOLATED_TEST_ONLY_NO_GOVERNANCE_AUTHORITY" if fixture else ("SYSTEM_OWNER / PRODUCTION_QUALIFICATION_OWNER" if scope=="source" else "SYSTEM_OWNER")+f" under adopted charter SHA-256 {CHARTER_SHA256}"
    if record.get("owner",{}).get("authority")!=expected_authority: raise AcceptanceBlocked("OWNER_AUTHORITY_MISMATCH")

def _publish(path:Path,record:dict,scope:str,verified:dict,fixture:bool)->dict:
    path.parent.mkdir(parents=True,exist_ok=True); pending=path.with_name(path.name+".pending")
    if path.exists():
        old=read_json(path); validate_record(old,scope,verified,fixture=fixture)
        if path.read_bytes()!=(json.dumps(old,sort_keys=True,indent=2,ensure_ascii=True)+"\n").encode("ascii"): raise AcceptanceBlocked("EXISTING_RECORD_ENCODING_INVALID")
        return {"status":"EXISTING_IMMUTABLE_DECISION_PRESERVED","path":str(path),"sha256":sha(path)}
    if pending.exists():
        old=read_json(pending); validate_record(old,scope,verified,fixture=fixture); payload=(json.dumps(old,sort_keys=True,indent=2,ensure_ascii=True)+"\n").encode("ascii")
        if pending.read_bytes()!=payload: raise AcceptanceBlocked("PENDING_RECORD_ENCODING_INVALID")
        base.atomic_move_no_replace_write_through(pending,path)
        if sha(path)!=hashlib.sha256(payload).hexdigest(): raise AcceptanceBlocked("RECOVERED_RECORD_HASH_INVALID")
        return {"status":"INTERRUPTED_DECISION_RECOVERED","path":str(path),"sha256":sha(path)}
    payload=(json.dumps(record,sort_keys=True,indent=2,ensure_ascii=True)+"\n").encode("ascii")
    base.write_exclusive_durable(pending,payload); base.atomic_move_no_replace_write_through(pending,path)
    if sha(path)!=hashlib.sha256(payload).hexdigest(): raise AcceptanceBlocked("PUBLISHED_RECORD_HASH_INVALID")
    return {"status":"OWNER_DECISION_RECORDED_FIXTURE_ONLY" if fixture else "OWNER_DECISION_RECORDED","path":str(path),"sha256":sha(path),"record_sha256":record["record_sha256"]}

def _prompt(scope:str,expected_identity:str,input_fn:Callable[[str],str])->tuple[str,str,str]:
    identity=input_fn(f"Enter adopted System Owner identity exactly ({expected_identity}): ").strip()
    if not identity or identity!=expected_identity: raise AcceptanceBlocked("OWNER_IDENTITY_ATTESTATION_MISMATCH")
    kind="POLICY_ACCEPTANCE" if scope=="policy" else "SOURCE_QUALIFICATION"
    answer=input_fn(f"Type exactly APPROVE {kind} or REJECT {kind}: ").strip()
    if answer not in (f"APPROVE {kind}",f"REJECT {kind}"): raise AcceptanceBlocked("EXPLICIT_DECISION_REQUIRED")
    rationale=input_fn("Enter this decision's rationale: ").strip()
    if not rationale: raise AcceptanceBlocked("OWNER_RATIONALE_REQUIRED")
    return identity,answer.split()[0],rationale

def _decision_root(repo:Path,fixture_root:Path|None)->tuple[Path,bool]:
    if fixture_root is None: return repo/PACKAGE/RECORD_DIR,False
    root=Path(fixture_root).resolve(); allowed=(repo/PACKAGE/"fixtures").resolve()
    if allowed not in root.parents: raise AcceptanceBlocked("FIXTURE_ROOT_OUTSIDE_PACKAGE")
    marker=read_json(root/"d1_eod_owner_fixture_marker_v101.json")
    if marker.get("fixture_only") is not True or marker.get("path")!=root.name: raise AcceptanceBlocked("FIXTURE_MARKER_INVALID")
    return root,True

def run_session(*,fixture_root:Path|None=None,input_fn:Callable[[str],str]=input)->dict:
    verified=verify_evidence(ROOT); root,fixture=_decision_root(ROOT,fixture_root)
    print("D1 EOD as-of amendment v1.1.0 owner acceptance session")
    print("Policy decision: D1_EOD_QUOTE_SIDE_MARK_V1 v1.1.0; exact 15:45 ET per-leg as-of eligibility; 16 families.")
    print("Source decision: D1_EOD_REPLAY_ASOF_ELIGIBILITY_V101; exact three-file replay release.")
    print("Charter verified: separate POLICY_ACCEPTANCE and SOURCE_QUALIFICATION are recorded independently.")
    print("96/96 bounded marks and 216/216 exact raw/normalized leg-source matches are bound.")
    print("Policy specification SHA-256="+verified["manifest"]["policy"]["physical_sha256"])
    print("As-of reconciliation SHA-256="+verified["manifest"]["policy"]["reconciliation_report_sha256"])
    for source in verified["manifest"]["source_release"]["sources"]:
        print("Source SHA-256="+source["sha256"]+" "+source["path"])
    print("Source technical review SHA-256="+verified["manifest"]["source_release"]["technical_review_sha256"])
    print("Bound prequalification validation SHA-256="+verified["manifest"]["source_release"]["validation_result_sha256"])
    print("No production execution, full-universe materialization, expectancy, portfolio selection, or trading authority.")
    decisions=[]
    expected_identity="ISOLATED TEST OWNER" if fixture else verified["adoption"]["owner"]["full_identity"]
    for scope,filename in (("policy",POLICY_FILE),("source",SOURCE_FILE)):
        dst=root/filename
        if dst.exists():
            old=read_json(dst); validate_record(old,scope,verified,fixture=fixture); decisions.append({"status":"EXISTING_IMMUTABLE_DECISION_PRESERVED","path":str(dst),"sha256":sha(dst)}); continue
        pending=dst.with_name(dst.name+".pending")
        if pending.exists():
            old=read_json(pending); validate_record(old,scope,verified,fixture=fixture)
            payload=(json.dumps(old,sort_keys=True,indent=2,ensure_ascii=True)+"\n").encode("ascii")
            if pending.read_bytes()!=payload: raise AcceptanceBlocked("PENDING_RECORD_ENCODING_INVALID")
            base.atomic_move_no_replace_write_through(pending,dst)
            if sha(dst)!=hashlib.sha256(payload).hexdigest(): raise AcceptanceBlocked("RECOVERED_RECORD_HASH_INVALID")
            decisions.append({"status":"INTERRUPTED_DECISION_RECOVERED","path":str(dst),"sha256":sha(dst)}); continue
        ident,choice,rationale=_prompt(scope,expected_identity,input_fn)
        record=build_record(scope,choice,ident,rationale,verified,fixture=fixture)
        verify_evidence(ROOT)
        decisions.append(_publish(dst,record,scope,verified,fixture))
    return {"decisions":decisions,"fixture_only":fixture,"workflow_pointer_changed":False,"production_authority_granted":False,"full_universe_materialization_authorized":False}

def verify_decisions(repo:Path=ROOT,decision_root:Path|None=None,*,fixture:bool=False)->dict:
    verified=verify_evidence(repo); root=Path(decision_root) if decision_root else repo/PACKAGE/RECORD_DIR; result={}
    for scope,filename in (("policy",POLICY_FILE),("source",SOURCE_FILE)):
        path=root/filename; record=read_json(path); validate_record(record,scope,verified,fixture=fixture)
        if path.read_bytes()!=(json.dumps(record,sort_keys=True,indent=2,ensure_ascii=True)+"\n").encode("ascii"): raise AcceptanceBlocked("DECISION_PHYSICAL_ENCODING_INVALID")
        result[scope]={"decision":record["decision"],"decision_id":record["decision_id"],"record_sha256":record["record_sha256"],"physical_sha256":sha(path)}
    return result

def main(argv:list[str]|None=None)->int:
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument("action",choices=("record","verify")); parser.add_argument("--fixture-root",type=Path); args=parser.parse_args(argv)
    try:
        if args.action=="record": result=run_session(fixture_root=args.fixture_root)
        else:
            root=args.fixture_root
            if root is not None: _decision_root(ROOT,root)
            result=verify_decisions(decision_root=root,fixture=root is not None)
        print(json.dumps(result,indent=2,sort_keys=True)); return 0
    except (AcceptanceBlocked,OSError,ValueError) as exc:
        print("D1_EOD_OWNER_ACCEPTANCE_BLOCKED:"+str(exc),file=sys.stderr); return 2
if __name__=="__main__": raise SystemExit(main())
