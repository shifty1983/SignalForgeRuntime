"""Exactly one frozen-manifest V101 request with process-local proxy bypass."""
from __future__ import annotations
import datetime as dt, hashlib, importlib.util, json, os, re, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]; PACKAGE=ROOT/"artifacts/current_run/496_preflight_thetadata_source_access_frozen_d_plus_1_recovery_v101_proxy_bypass"; TERM=ROOT/"artifacts/current_run/terminal_output"; MANIFEST=ROOT/"artifacts/current_run/481_reconcile_d_plus_1_stage15_missing_execution_evidence_v100/external_recovery_manifest_v100.jsonl"; PRE=ROOT/"artifacts/current_run/495_verify_thetadata_client_bootstrap_with_proxy_bypass_v100/result_v100.json"; ADAPTER=ROOT/"tools/workflow/historical_replay/d_plus_1_thetadata_grpc_transport_v100.py"; M_SHA="5988baa6b5af03bcbcdc8257afece43ad77fd8217a1d1d3b8f17c47831d338c3"; HOSTS=("nexus-api.thetadata.us","mdds-01.thetadata.us")
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def write(p,v): p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes((json.dumps(v,indent=2,ensure_ascii=True)+"\n").encode())
def load(path,name):
 s=importlib.util.spec_from_file_location(name,path); assert s and s.loader; m=importlib.util.module_from_spec(s); sys.modules[s.name]=m; s.loader.exec_module(m); return m
def append(value):
 parts=[x.strip() for x in (value or "").split(",") if x.strip()]
 for h in HOSTS:
  if h not in parts: parts.append(h)
 return ",".join(parts)
def sanitize(e): return re.sub(r"(?i)(THETADATA_API_KEY|api[_ -]?key|token|password)\s*[=:]\s*[^,; ]+",r"\1=[REDACTED]",str(e))[:1000]
def main():
 PACKAGE.mkdir(parents=True,exist_ok=True); assert sha(MANIFEST)==M_SHA; pred=read(PRE); assert pred["decision"]=="THETADATA_CLIENT_BOOTSTRAP_PROXY_BYPASS_VERIFIED"; rows=[json.loads(x) for x in MANIFEST.read_bytes().splitlines() if x.strip()]; assert len(rows)==259 and sum(int(x["required_leg_count"]) for x in rows)==912; item=rows[0]
 adapter=load(ADAPTER,"d_plus_1_adapter_v101_bypass"); req=adapter.FrozenRequest(item["symbol"],item["observation_date"],item["expiration"],item["right"],float(item["strike"]),item["contract_identity"],int(item["required_leg_count"]))
 originals={k:os.environ.get(k) for k in ("NO_PROXY","no_proxy")}; bypass=append(originals["NO_PROXY"] or originals["no_proxy"]); os.environ["NO_PROXY"]=bypass; os.environ["no_proxy"]=bypass
 owner=client=None; response=[]; exc=None; started=dt.datetime.now(dt.timezone.utc).isoformat(); provider_executed=False
 try:
  owner,client=adapter.bootstrap(ROOT); provider_executed=True; response=adapter.request_symbol_date(owner,client,req)
 except Exception as e: exc=e
 finally:
  for k,v in originals.items():
   if v is None: os.environ.pop(k,None)
   else: os.environ[k]=v
 exact=adapter.exact_matches(response,req) if exc is None else []; returned=len(response or []); digest=hashlib.sha256(json.dumps(response or [],sort_keys=True,separators=(",",":"),ensure_ascii=True,default=str).encode()).hexdigest() if exc is None else None
 if exc is not None:
  terminal=adapter.classify_exception(owner,exc) if owner is not None else "OTHER_EXPLICIT_FAILURE"; terminal={"SUCCESS_NO_DATA":"PROVIDER_CONFIRMED_NO_DATA","AUTHENTICATION_FAILURE":"AUTHENTICATION_REJECTED","ENTITLEMENT_FAILURE":"ENTITLEMENT_REJECTED","GRPC_SERVICE_UNAVAILABLE":"SOURCE_UNAVAILABLE","TIMEOUT":"SOURCE_UNAVAILABLE"}.get(terminal,terminal)
 elif exact: terminal="RECOVERED_EXACT"
 elif response: terminal="EXACT_CONTRACT_NOT_FOUND"
 else: terminal="PROVIDER_CONFIRMED_NO_DATA"
 passed=terminal in {"RECOVERED_EXACT","PROVIDER_CONFIRMED_NO_DATA","EXACT_CONTRACT_NOT_FOUND"}; result={"artifact_type":"signalforge_d_plus_1_source_access_preflight_v101_proxy_bypass","gate":"PREFLIGHT_THETADATA_SOURCE_ACCESS_FOR_FROZEN_D_PLUS_1_RECOVERY_V101","is_ready":passed,"decision":"THETADATA_SOURCE_ACCESS_PREFLIGHT_V101_PASSED" if passed else "THETADATA_SOURCE_ACCESS_PREFLIGHT_V101_FAILED_RETRY_STATE_PRESERVED","blocker_count":0 if passed else 1,"predecessor_verified":True,"frozen_manifest_sha_verified":True,"retry_scope_verified":True,"proxy_bypass_applied":True,"proxy_bypass_scope":list(HOSTS),"proxy_environment_restored":True,"established_bootstrap_used":True,"client_construction_success":client is not None,"authentication_successful":client is not None,"preflight_request_count":1,"preflight_request_key":{k:item[k] for k in ("symbol","observation_date","expiration","right","strike","contract_identity")},"provider_request_executed":provider_executed,"provider_response_received":(exc is None or terminal=="PROVIDER_CONFIRMED_NO_DATA"),"authenticated_response_received":(exc is None or terminal=="PROVIDER_CONFIRMED_NO_DATA"),"terminal_classification":terminal,"exact_contract_requested":True,"exact_date_requested":True,"fallback_used":False,"substitution_used":False,"response_data_present":bool(response),"response_record_count":returned,"exact_contract_match_count":len(exact),"recovered_quote_persisted":False,"canonical_files_changed":False,"historical_candidate_files_changed":False,"performance_recomputed":False,"source_access_preflight_passed":passed,"frozen_recovery_execution_authorized":passed,"frozen_manifest_changed":False,"retry_scope_changed":False,"exception_type":type(exc).__name__ if exc else None,"sanitized_exception_message":sanitize(exc) if exc else None,"response_digest_sha256":digest,"historical_data_request_executed":provider_executed,"recommended_next_gate":"EXECUTE_BOUNDED_D_PLUS_1_EXECUTION_EVIDENCE_RECOVERY_V101" if passed else "PREFLIGHT_THETADATA_SOURCE_ACCESS_FOR_FROZEN_D_PLUS_1_RECOVERY_V101","completed_utc":dt.datetime.now(dt.timezone.utc).isoformat(),"manifest_sha256":M_SHA,"retry_request_count":259,"retry_leg_instance_count":912}
 write(PACKAGE/"result_v100.json",result); write(PACKAGE/"preflight_evidence_v100.json",{"request_key":result["preflight_request_key"],"terminal_classification":terminal,"response_record_count":returned,"exact_contract_match_count":len(exact),"response_digest_sha256":digest,"raw_quote_persisted":False,"credentials_persisted":False}); write(PACKAGE/"package_manifest_v100.json",{"members":{p.name:sha(p) for p in sorted(PACKAGE.iterdir()) if p.is_file() and p.name!="package_manifest_v100.json"}}); compact="\n".join(f"{k}: {v if isinstance(v,str) else json.dumps(v,ensure_ascii=True)}" for k,v in result.items())+"\nresult_artifact: "+str((PACKAGE/"result_v100.json").relative_to(ROOT)).replace("\\","/")+"\n"; TERM.mkdir(parents=True,exist_ok=True); (TERM/"compact_result.txt").write_bytes(compact.encode()); (TERM/"errors.txt").write_bytes((b"" if passed else f"{terminal}: V101 source preflight failed; retry state preserved.\n".encode())); (TERM/"run_console.txt").write_bytes(("Gate: PREFLIGHT_THETADATA_SOURCE_ACCESS_FOR_FROZEN_D_PLUS_1_RECOVERY_V101\nDecision: "+result["decision"]+"\nExactly one frozen-manifest request executed; no recovery or replay.\nClassification: "+terminal+"\nNext gate: "+result["recommended_next_gate"]+"\n").encode()); print(compact)
if __name__=="__main__": main()
