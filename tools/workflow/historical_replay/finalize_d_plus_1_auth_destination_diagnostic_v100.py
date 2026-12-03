"""Record the accepted bounded authentication-destination diagnostic."""
from __future__ import annotations
import hashlib, json, re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
CURRENT=ROOT/"workflow/current"
PACKAGE=ROOT/"artifacts/current_run/493_diagnose_d_plus_1_thetadata_auth_destination_v100"
RESULT="artifacts/current_run/493_diagnose_d_plus_1_thetadata_auth_destination_v100/result_v100.json"
NEXT="PREFLIGHT_THETADATA_SOURCE_ACCESS_FOR_FROZEN_D_PLUS_1_RECOVERY_V101"
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def replace_top(path, changes):
    raw=path.read_bytes(); text=raw.decode("utf-8-sig"); spans=[]
    for field,value in changes.items():
        ms=list(re.finditer(r"^  \""+re.escape(field)+r"\":\s*",text,re.MULTILINE))
        if len(ms)!=1: raise ValueError(f"top-level {field}: {len(ms)}")
        start=ms[0].end(); _,used=json.JSONDecoder().raw_decode(text[start:])
        spans.append((start,start+used,json.dumps(value,ensure_ascii=True,separators=(",",":"))))
    for start,end,value in sorted(spans,reverse=True): text=text[:start]+value+text[end:]
    json.loads(text); prefix=b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""; path.write_bytes(prefix+text.encode("utf-8"))
def main():
    result=read(PACKAGE/"result_v100.json"); result_sha=sha(PACKAGE/"result_v100.json")
    assert result["root_cause_classification"]=="LOCAL_PROXY_OR_FIREWALL"
    for name in ("workflow_contract.json","signalforge_current_workflow.json","signalforge_current_stage_status.json","signalforge_current_provenance_manifest.json"):
        path=CURRENT/name; doc=read(path)
        state={**doc["d_plus_1_stage15_missing_execution_evidence_v100"],"auth_destination_diagnostic_result_artifact":RESULT,"auth_destination_diagnostic_result_sha256":result_sha,"auth_destination_root_cause":"LOCAL_PROXY_OR_FIREWALL","source_access_preflight_passed":False,"recommended_next_gate":NEXT}
        changes={"d_plus_1_stage15_missing_execution_evidence_v100":state,"current_result":{"artifact":RESULT,"decision":result["decision"],"sha256":result_sha,"status":"CLOSED_DOCUMENTED_ACCEPTED"},"next_gate":NEXT}
        if name=="workflow_contract.json": changes["last_acceptance_decision"]=result["decision"]
        else: changes.update(active_next_action=NEXT,active_next_stage_id="historical_d_plus_1_execution_evidence_recovery_v100",active_next_substage_id="execute_repaired_v101_source_access_preflight")
        replace_top(path,changes)
    lock_path=CURRENT/"CURRENT_WORKFLOW.lock.json"; lock=read(lock_path)
    for name in lock["files"]:
        p=CURRENT/name; lock["files"][name]={"sha256":sha(p),"size_bytes":p.stat().st_size}
    lock_path.write_bytes((json.dumps(lock,indent=2,ensure_ascii=True)+"\n").encode("utf-8"))
    print(json.dumps({"workflow_pointer_updated":True,"result_sha256":result_sha,"next_gate":NEXT}))
if __name__=="__main__": main()
