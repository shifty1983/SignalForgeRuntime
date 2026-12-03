from __future__ import annotations
import hashlib,json,re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]; CURRENT=ROOT/"workflow/current"; PACKAGE=ROOT/"artifacts/current_run/496_preflight_thetadata_source_access_frozen_d_plus_1_recovery_v101_proxy_bypass"; RESULT="artifacts/current_run/496_preflight_thetadata_source_access_frozen_d_plus_1_recovery_v101_proxy_bypass/result_v100.json"; NEXT="EXECUTE_BOUNDED_D_PLUS_1_EXECUTION_EVIDENCE_RECOVERY_V101"
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def repl(path,changes):
 raw=path.read_bytes(); text=raw.decode("utf-8-sig"); spans=[]
 for f,v in changes.items():
  ms=list(re.finditer(r"^  \""+re.escape(f)+r"\":\s*",text,re.M)); assert len(ms)==1
  s=ms[0].end(); _,n=json.JSONDecoder().raw_decode(text[s:]); spans.append((s,s+n,json.dumps(v,ensure_ascii=True,separators=(",",":"))))
 for s,e,v in sorted(spans,reverse=True): text=text[:s]+v+text[e:]
 json.loads(text); path.write_bytes((b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b"")+text.encode())
def main():
 result=read(PACKAGE/"result_v100.json"); rsha=sha(PACKAGE/"result_v100.json"); assert result["source_access_preflight_passed"]
 for name in ("workflow_contract.json","signalforge_current_workflow.json","signalforge_current_stage_status.json","signalforge_current_provenance_manifest.json"):
  p=CURRENT/name; d=read(p); state={**d["d_plus_1_stage15_missing_execution_evidence_v100"],"v101_preflight_result_artifact":RESULT,"v101_preflight_result_sha256":rsha,"v101_terminal_classification":"PROVIDER_CONFIRMED_NO_DATA","source_access_preflight_passed":True,"recovery_execution_authorized":True,"recommended_next_gate":NEXT}; c={"d_plus_1_stage15_missing_execution_evidence_v100":state,"current_result":{"artifact":RESULT,"decision":result["decision"],"sha256":rsha,"status":"CLOSED_DOCUMENTED_ACCEPTED"},"next_gate":NEXT}
  if name=="workflow_contract.json": c["last_acceptance_decision"]=result["decision"]
  else: c.update(active_next_action=NEXT,active_next_stage_id="historical_d_plus_1_execution_evidence_recovery_v101",active_next_substage_id="execute_same_frozen_manifest_recovery_v101")
  repl(p,c)
 lp=CURRENT/"CURRENT_WORKFLOW.lock.json"; lock=read(lp)
 for name in lock["files"]:
  p=CURRENT/name; lock["files"][name]={"sha256":sha(p),"size_bytes":p.stat().st_size}
 lp.write_bytes((json.dumps(lock,indent=2,ensure_ascii=True)+"\n").encode()); print(json.dumps({"workflow_pointer_updated":True,"result_sha256":rsha,"next_gate":NEXT}))
if __name__=="__main__": main()
