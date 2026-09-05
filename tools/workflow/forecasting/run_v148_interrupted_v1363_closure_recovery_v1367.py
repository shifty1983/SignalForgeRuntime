from __future__ import annotations
import argparse, json, re
from pathlib import Path

VERSION='1.0.367'
EXPECTED_COUNT=1313
EXPECTED_LAST='2026-08-21'
EXPECTED_RIGHT=['2026-08-24','2026-08-25','2026-08-26','2026-08-27']
DATE_RE=re.compile(r'20\\d{2}-\\d{2}-\\d{2}')


def read_json(p: Path):
    return json.loads(p.read_text(encoding='utf-8-sig'))

def write_json(p: Path, x):
    p.write_text(json.dumps(x, indent=2, sort_keys=True)+"\\n", encoding='utf-8')

def rec_values(obj, key):
    out=[]
    if isinstance(obj, dict):
        for k,v in obj.items():
            if k==key: out.append(v)
            out += rec_values(v,key)
    elif isinstance(obj,list):
        for v in obj: out += rec_values(v,key)
    return out

def first_scalar(obj, keys):
    for k in keys:
        for v in rec_values(obj,k):
            if not isinstance(v,(dict,list)):
                return v
    return None

def first_str_list(obj, keys):
    for k in keys:
        for v in rec_values(obj,k):
            if isinstance(v,list) and all(isinstance(x,str) for x in v):
                return v
    return []

def find_json(root: Path, tokens):
    if not root.exists(): return None
    toks=[t.lower() for t in tokens]
    for p in sorted(root.rglob('*.json')):
        n=p.name.lower()
        if all(t in n for t in toks): return p
    return None

def scan_dates(root: Path):
    dates=set()
    for p in root.rglob('*'):
        if not p.is_file(): continue
        m=DATE_RE.search(str(p.relative_to(root)).replace('\\\\','/'))
        if m: dates.add(m.group(0))
    return dates

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--repo', required=True); a=ap.parse_args()
    repo=Path(a.repo).resolve()
    canon=repo/'artifacts/current_run/04_v148_native_horizon_ramp_full_materialization_v1268'
    summary_p=canon/'full_materialization_summary_v1268.json'
    v1358=repo/'artifacts/current_run/04_v1256_corrected_current_scope_date_authority_v1358'
    v1363=repo/'artifacts/current_run/04_v148_single_historical_gap_recovery_materialization_v1363'
    out=repo/'artifacts/current_run/04_v148_interrupted_v1363_closure_recovery_v1367'
    out.mkdir(parents=True, exist_ok=True)
    if not summary_p.is_file(): raise RuntimeError(f'missing canonical summary: {summary_p}')
    e1358_p=find_json(v1358,['v1358'])
    if not e1358_p: raise RuntimeError(f'could not find v1358 evidence under {v1358}')
    summary=read_json(summary_p); e1358=read_json(e1358_p)
    corr_txt=first_scalar(e1358,['corrected_v1256_authority','corrected_authority'])
    orig_txt=first_scalar(e1358,['original_v1256_authority','original_authority'])
    if not corr_txt or not orig_txt: raise RuntimeError('v1358 evidence did not expose corrected/original authority paths')
    corr_p=Path(str(corr_txt)); orig_p=Path(str(orig_txt))
    corr=read_json(corr_p); orig=read_json(orig_p)
    cdates=first_str_list(corr,['dates','required_dates','target_dates','required_forecast_decision_dates'])
    odates=first_str_list(orig,['dates','required_dates','target_dates','required_forecast_decision_dates'])
    if not cdates or not odates: raise RuntimeError('could not bind date lists from v1358/v1256 authorities')
    additions=sorted(set(cdates)-set(odates)); removals=sorted(set(odates)-set(cdates))
    historical=[d for d in additions if d <= '2026-07-10']
    tail=[d for d in additions if d > '2026-07-10']
    sready=first_scalar(summary,['is_ready'])
    scompleted=first_scalar(summary,['completed_target_dates','completed_date_count'])
    sremaining=first_scalar(summary,['remaining_target_dates','remaining_target_date_count'])
    disk_dates=scan_dates(canon); missing=sorted(set(cdates)-disk_dates)
    closing=v1363/'v148_single_historical_gap_recovery_materialization_v1363.json'
    preservation_hits=[]
    if v1363.exists():
        for p in v1363.rglob('*.json'):
            try: obj=read_json(p)
            except Exception: continue
            for key in ['preexisting_partitions_unchanged','old_partitions_unchanged','preexisting_files_unchanged']:
                for val in rec_values(obj,key):
                    if val is True: preservation_hits.append({'path':str(p),'key':key})
    blockers=[]
    if sready is not True: blockers.append('v1268_summary_not_ready')
    if scompleted != EXPECTED_COUNT: blockers.append('v1268_completed_target_dates_not_1313')
    if sremaining not in (None,0): blockers.append('v1268_remaining_nonzero')
    if len(cdates)!=EXPECTED_COUNT: blockers.append('corrected_authority_count_not_1313')
    if cdates[-1]!=EXPECTED_LAST: blockers.append('corrected_authority_terminal_not_2026_08_21')
    if removals: blockers.append('corrected_authority_removed_old_dates')
    if len(additions)!=31: blockers.append('corrected_authority_additions_not_31')
    if historical!=['2022-01-20']: blockers.append('historical_addition_not_exact_2022_01_20')
    if len(tail)!=30: blockers.append('post_july10_additions_not_30')
    if set(EXPECTED_RIGHT)&set(cdates): blockers.append('right_censored_date_in_required_authority')
    if missing: blockers.append('required_dates_missing_from_canonical_scan')
    preserved=bool(preservation_hits)
    if blockers:
        decision='V148_INTERRUPTED_V1363_CLOSURE_RECOVERY_BLOCKED'; next_gate='RECONCILE_ONLY_REPORTED_V1367_BLOCKERS'
    elif preserved:
        decision='V148_INTERRUPTED_V1363_CLOSURE_RECOVERED_1313_COMPLETE_PRESERVATION_PROVEN'; next_gate='RUN_RECONCILED_V1364_VALIDATION'
    else:
        decision='V148_INTERRUPTED_V1363_CLOSURE_RECOVERED_1313_COMPLETE_PRESERVATION_EVIDENCE_NOT_RECOVERED'; next_gate='PROVE_OLD_1282_WRITE_SET_PRESERVATION_WITHOUT_REPLAY'
    result={
      'artifact_type':'signalforge_v148_interrupted_v1363_closure_recovery','runtime_version':VERSION,
      'is_ready':not blockers,'decision':decision,'canonical_summary':str(summary_p),
      'canonical_summary_is_ready':sready,'canonical_summary_completed_target_dates':scompleted,
      'canonical_summary_remaining_target_dates':sremaining,'v1358_evidence':str(e1358_p),
      'corrected_authority':str(corr_p),'original_authority':str(orig_p),
      'corrected_required_date_count':len(cdates),'corrected_last_required_date':cdates[-1],
      'required_date_addition_count':len(additions),'required_date_additions':additions,
      'historical_additions':historical,'post_july10_addition_count':len(tail),'post_july10_additions':tail,
      'right_censored_dates':EXPECTED_RIGHT,'required_dates_missing_from_canonical_scan_count':len(missing),
      'required_dates_missing_from_canonical_scan':missing,'v1363_wrapper_closing_evidence_present':closing.is_file(),
      'preexisting_partitions_preservation_proven':preserved,'preexisting_partitions_preservation_hits':preservation_hits,
      'wrapper_interruption_reconciled_without_replay':True,'forecast_partition_replay':False,
      'canonical_mutation':False,'workflow_mutation':False,'blocker_count':len(blockers),'blockers':blockers,'next_gate':next_gate}
    rp=out/'v148_interrupted_v1363_closure_recovery_v1367.json'; write_json(rp,result)
    print('--- v1.4.8 interrupted v1363 closure recovery v1.0.367 ---')
    for k,v in [
      ('is_ready',result['is_ready']),('decision',decision),('v1268 summary ready',sready),
      ('v1268 completed_target_dates',scompleted),('corrected_required_date_count',len(cdates)),
      ('corrected_last_required_date',cdates[-1]),('required_date_addition_count',len(additions)),
      ('historical_additions',historical),('post_july10_addition_count',len(tail)),
      ('required_missing_from_canonical_scan',len(missing)),('v1363 wrapper closing evidence',closing.is_file()),
      ('preexisting partitions preservation','PROVEN' if preserved else 'NOT_RECOVERED_FROM_SURVIVING_EVIDENCE'),
      ('forecast_partition_replay',False),('workflow_mutation',False),('blocker_count',len(blockers)),('next_gate',next_gate),('evidence',str(rp))]:
        print(f'{k}: {v}')
    for b in blockers: print('  BLOCKER:',b)
    return 0 if not blockers else 1
if __name__=='__main__': raise SystemExit(main())
