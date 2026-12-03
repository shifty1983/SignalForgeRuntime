from __future__ import annotations
import hashlib,json,re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]; CURRENT=ROOT/"workflow/current"; PACKAGE=ROOT/"artifacts/current_run/499_diagnose_corrected_stage15_d_plus_1_compatibility_v101"; RESULT="artifacts/current_run/499_diagnose_corrected_stage15_d_plus_1_compatibility_v101/result_v100.json"; NEXT="REPAIR_CORRECTED_D_PLUS_1_STAGE15_EXECUTION_DATE_BINDING_V101"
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
 r=read(PACKAGE/"result_v100.json"); rsha=sha(PACKAGE/"result_v100.json")
 for name in ("workflow_contract.json","signalforge_current_workflow.json","signalforge_current_stage_status.json","signalforge_current_provenance_manifest.json"):
  p=CURRENT/name; d=read(p); state={**d["d_plus_1_stage15_missing_execution_evidence_v100"],"corrected_stage15_compatibility_result_artifact":RESULT,"corrected_stage15_compatibility_result_sha256":rsha,"corrected_stage15_replay_ready":False,"corrected_stage15_replay_authorized":False,"recommended_next_gate":NEXT}; c={"d_plus_1_stage15_missing_execution_evidence_v100":state,"current_result":{"artifact":RESULT,"decision":r["decision"],"sha256":rsha,"status":"BLOCKED_DOCUMENTED"},"next_gate":NEXT}
  if name=="workflow_contract.json": c["last_acceptance_decision"]=r["decision"]
  else: c.update(active_next_action=NEXT,active_next_stage_id="historical_d_plus_1_stage15_corrected_replay_v101",active_next_substage_id="repair_execution_date_binding")
  repl(p,c)
 lp=CURRENT/"CURRENT_WORKFLOW.lock.json"; lock=read(lp)
 for name in lock["files"]:
  p=CURRENT/name; lock["files"][name]={"sha256":sha(p),"size_bytes":p.stat().st_size}
 lp.write_bytes((json.dumps(lock,indent=2,ensure_ascii=True)+"\n").encode()); print(json.dumps({"workflow_pointer_updated":True,"next_gate":NEXT,"result_sha256":rsha}))
if __name__=="__main__": main()
