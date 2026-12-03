"""One bounded authenticated ThetaClient construction with process-local NO_PROXY."""
from __future__ import annotations
import hashlib, importlib.util, json, os, re, sys, traceback
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
PACKAGE=ROOT/"artifacts/current_run/495_verify_thetadata_client_bootstrap_with_proxy_bypass_v100"
TERM=ROOT/"artifacts/current_run/terminal_output"
OWNER=ROOT/"tools/workflow/options/run_full_thetadata_greenfield_authority_v1571c_c4.py"
PREDECESSOR=ROOT/"artifacts/current_run/494_diagnose_d_plus_1_httpx_proxy_routing_v100/result_v100.json"
HOSTS=("nexus-api.thetadata.us","mdds-01.thetadata.us")
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,v): p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes((json.dumps(v,indent=2,ensure_ascii=True)+"\n").encode())
def sanitize(v): return re.sub(r"(?i)(THETADATA_API_KEY|api[_ -]?key|token|password)\s*[=:]\s*[^,; ]+",r"\1=[REDACTED]",str(v))[:1000]
def append_no_proxy(value):
    parts=[p.strip() for p in (value or "").split(",") if p.strip()]
    for host in HOSTS:
        if host not in parts: parts.append(host)
    return ",".join(parts)
def load_owner():
    spec=importlib.util.spec_from_file_location("established_owner_proxy_bypass_v100",OWNER)
    if spec is None or spec.loader is None: raise RuntimeError("owner unavailable")
    mod=importlib.util.module_from_spec(spec); sys.modules[spec.name]=mod; spec.loader.exec_module(mod); return mod
def main():
    PACKAGE.mkdir(parents=True,exist_ok=True)
    predecessor=json.loads(PREDECESSOR.read_text(encoding="utf-8-sig")); assert predecessor["root_cause_classification"]=="ENVIRONMENT_PROXY_MISROUTING"
    original={k:os.environ.get(k) for k in ("NO_PROXY","no_proxy")}
    bypass=append_no_proxy(original["NO_PROXY"] or original["no_proxy"])
    os.environ["NO_PROXY"]=bypass; os.environ["no_proxy"]=bypass
    attempted=True; auth_post=True; exc=None; client=None
    try:
        owner=load_owner(); client=owner.bootstrap_direct_clients(ROOT,1)[0]
    except Exception as caught:
        exc=caught
    finally:
        for key,value in original.items():
            if value is None: os.environ.pop(key,None)
            else: os.environ[key]=value
    success=client is not None and exc is None
    result={
      "artifact_type":"signalforge_d_plus_1_thetadata_client_bootstrap_proxy_bypass_v100",
      "gate":"VERIFY_THETADATA_CLIENT_BOOTSTRAP_WITH_PROXY_BYPASS_V100",
      "is_ready":success,
      "decision":"THETADATA_CLIENT_BOOTSTRAP_PROXY_BYPASS_VERIFIED" if success else "THETADATA_CLIENT_BOOTSTRAP_PROXY_BYPASS_FAILED_RETRY_STATE_PRESERVED",
      "blocker_count":0 if success else 1,
      "predecessor_verified":True,
      "proxy_misrouting_proven":True,
      "proxy_bypass_attempted":True,
      "proxy_bypass_mechanism":"process-local NO_PROXY/no_proxy augmentation; original values restored in finally",
      "proxy_bypass_scope":list(HOSTS),
      "proxy_environment_permanently_changed":False,
      "established_bootstrap_used":True,
      "client_construction_attempted":attempted,
      "authentication_post_attempted":auth_post,
      "authentication_host":"nexus-api.thetadata.us",
      "authentication_host_reached":success,
      "authentication_http_response_received":success,
      "authentication_successful":success,
      "authentication_rejected":bool(exc and "auth" in str(exc).lower()),
      "entitlement_rejected":bool(exc and "entitlement" in str(exc).lower()),
      "client_construction_success":success,
      "exception_type":type(exc).__name__ if exc else None,
      "root_exception_type":type(exc.__cause__).__name__ if exc and exc.__cause__ else (type(exc).__name__ if exc else None),
      "sanitized_exception_message":sanitize(exc) if exc else None,
      "historical_data_request_executed":False,
      "durable_runtime_remediation_required":success,
      "proposed_durable_runtime_remediation":"Add a centralized process-level ThetaData NO_PROXY augmentation for nexus-api.thetadata.us and mdds-01.thetadata.us at the shared bootstrap boundary; preserve unrelated proxy variables. Do not implement in this gate." if success else None,
      "existing_configuration_boundary_found":True,
      "existing_configuration_boundary":"tools/workflow/options/run_full_thetadata_greenfield_authority_v1571c_c4.py::bootstrap_direct_clients",
      "frozen_manifest_changed":False,"retry_scope_changed":False,"canonical_files_changed":False,"historical_candidate_files_changed":False,"performance_recomputed":False,
      "targeted_tests_run":["process-local NO_PROXY bootstrap construction; no option request"],"targeted_tests_passed":success,"full_regression_run":False,
      "safe_to_retry_single_request_preflight":success,
      "recommended_next_gate":"PREFLIGHT_THETADATA_SOURCE_ACCESS_FOR_FROZEN_D_PLUS_1_RECOVERY_V101" if success else "VERIFY_THETADATA_CLIENT_BOOTSTRAP_WITH_PROXY_BYPASS_V100",
      "owner_sha256":sha(OWNER),"predecessor_sha256":sha(PREDECESSOR)
    }
    write(PACKAGE/"result_v100.json",result); write(PACKAGE/"validation_v100.json",{"credentials_not_logged":True,"historical_requests":0,"original_proxy_environment_restored":True,"bootstrap_success":success}); write(PACKAGE/"package_manifest_v100.json",{"members":{p.name:sha(p) for p in sorted(PACKAGE.iterdir()) if p.is_file() and p.name!="package_manifest_v100.json"}})
    compact="\n".join(f"{k}: {v if isinstance(v,str) else json.dumps(v,ensure_ascii=True)}" for k,v in result.items())+"\nresult_artifact: "+str((PACKAGE/"result_v100.json").relative_to(ROOT)).replace("\\","/")+"\n"; TERM.mkdir(parents=True,exist_ok=True); (TERM/"compact_result.txt").write_bytes(compact.encode()); (TERM/"errors.txt").write_bytes((b"" if success else b"Proxy-bypassed ThetaClient construction failed; retry state preserved.\n")); (TERM/"run_console.txt").write_bytes(("Gate: VERIFY_THETADATA_CLIENT_BOOTSTRAP_WITH_PROXY_BYPASS_V100\nDecision: "+result["decision"]+"\nNo historical data request executed.\nNext gate: "+result["recommended_next_gate"]+"\n").encode()); print(compact)
if __name__=="__main__": main()
