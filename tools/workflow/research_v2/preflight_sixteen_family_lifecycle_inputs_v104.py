import collections,hashlib,json,math,sys
from datetime import date,datetime,time
from pathlib import Path
from zoneinfo import ZoneInfo
ROOT=Path.cwd();sys.path.insert(0,str(ROOT))
from tools.workflow.research_v2 import replay_sixteen_family_lifecycle_rules_v104 as a
from tools.workflow.research_v2 import run_date_stratified_d1_package_limit_research_v100 as cal
from signalforge.runtime.historical_replay.package_limit_modeled_fill_research_v100 import package_quote,scenario_limit,classify,SCENARIOS
from tools.workflow.owner_authorization import sixteen_family_lifecycle_policy_acceptance_v100 as pol
from tools.workflow.owner_authorization import sixteen_family_lifecycle_source_qualification_v103 as accepted_source
ROOT=Path.cwd();sys.path.insert(0,str(ROOT))
NY=ZoneInfo("America/New_York"); F={"long_call_butterfly","long_put_butterfly","long_straddle","long_strangle"}
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def rows(p):return [json.loads(x) for x in Path(p).read_text(encoding="utf-8-sig").splitlines() if x.strip()]
def unique(xs,key,label,err):
 d={}
 for x in xs:
  k=key(x)
  if k in d:err[label+"_DUPLICATE"].append(str(k))
  d[k]=x
 return d
def market(q):
 try:b,x,m=map(float,(q["bid"],q["ask"],q["midpoint"]));return all(map(math.isfinite,(b,x,m))) and b>=0 and x>=b and abs(m-(x+b)/2)<1e-8
 except:return False
def chronology(q,s):
 try:t=datetime.fromisoformat(q["quote_timestamp"]);return t.tzinfo is not None and t.astimezone(NY).date().isoformat()==s and t.astimezone(NY)<=datetime.combine(date.fromisoformat(s),time(15,45),NY)
 except:return False
def source_quote_matches(q,cid,session,expiration):
 src=q.get("source_chain_record") or {}
 try:
  return (src.get("contract_id")==cid and src.get("expiration")==expiration and
   src.get("quote_timestamp")==q.get("quote_timestamp") and
   all(src.get(k)==session for k in ("decision_date","observation_date","quote_date")) and
   float(src.get("bid"))==float(q.get("bid")) and float(src.get("ask"))==float(q.get("ask")) and
   float(src.get("mid_price"))==float(q.get("midpoint")))
 except Exception:return False
def quote_age_matches(q,session):
 try:
  cutoff=datetime.combine(date.fromisoformat(session),time(15,45),NY)
  ts=datetime.fromisoformat(q["quote_timestamp"])
  age=(cutoff.astimezone(__import__('datetime').timezone.utc)-ts.astimezone(__import__('datetime').timezone.utc)).total_seconds()
  return age>=0 and abs(age-float(q["quote_age_seconds"]))<=0.01
 except Exception:return False
def validate():
 e=collections.defaultdict(list); f=collections.defaultdict(collections.Counter); ct=collections.Counter()
 for p in (a.P563,a.P564,a.P565):
  m=json.loads((p/"evidence_manifest_v100.json").read_text(encoding="utf-8-sig"))
  for r,v in m["files"].items():
   q=p/r
   if not q.is_file() or q.stat().st_size!=v["bytes"] or sha(q)!=v["sha256"]:e["PREDECESSOR_HASH"].append(str(q))
 cs=[];ss=[]
 for d in sorted((a.P563/"date_partitions_v100").iterdir()):
  if d.is_dir():cs+=rows(d/"candidate_evidence.jsonl");ss+=rows(d/"scenario_results.jsonl")
 life=rows(a.P565/"lifecycle_outcomes_v100.jsonl"); frozen=rows(a.FROZEN)
 ci=unique(cs,lambda x:x["candidate_identity"]["candidate_key"],"CAND",e);si=unique(ss,lambda x:(x["candidate_key"],x["scenario"]),"SCEN",e)
 cohort={(x["candidate_key"],x["scenario"]) for x in life if x.get("strategy_family") in F and x.get("terminal_disposition")=="UNSUPPORTED_MANAGEMENT_POLICY"};fk={(x["candidate_key"],x["scenario"]) for x in frozen};keys={k for k,s in cohort}
 if fk!=cohort:e["FROZEN_BINDING"].append(f"{len(fk)} != {len(cohort)}")
 if len(keys)!=99 or len(cohort)!=495:e["COHORT_CARDINALITY"].append(f"{len(keys)}/{len(cohort)}")
 windows=rows(a.P564/"candidate_window_cohort_v100.jsonl");wi=unique(windows,lambda x:x["candidate_key"],"WINDOW",e)
 zero_window=0;selected_zero_window=0
 for wk,w in wi.items():
  ss=w.get("precommitted_observation_sessions")
  if not isinstance(ss,list) or ss!=sorted(ss) or len(ss)!=len(set(ss)) or w.get("source_session_count")!=len(ss) or w.get("window_sessions_observed")!=len(ss):e["WINDOW_SCHEMA"].append(wk)
  if not ss:
   zero_window+=1
   if wk in keys:selected_zero_window+=1
   if w.get("window_status")!="RIGHT_CENSORED_BEFORE_D_PLUS_2_NO_LATER_SUPPORTED_CHECKPOINT":e["WINDOW_CENSOR_DISPOSITION"].append(wk)
 ct["zero_session_right_censored_candidates"]=zero_window
 ct["selected_zero_session_right_censored_candidates"]=selected_zero_window
 sr=rows(a.P565/"candidate_session_observations_v100.jsonl");sx=unique(sr,lambda x:(x["candidate_key"],x["observation_session"]),"SESSION",e)
 dr=rows(a.P565/"daily_scenario_observations_v100.jsonl");dx=unique(dr,lambda x:(x["candidate_key"],x["scenario"],x["observation_session"]),"DAILY",e)
 exs={(k,d) for k,w in wi.items() for d in w["precommitted_observation_sessions"]}; exd={(k,s,d) for k,s in si for d in wi[k]["precommitted_observation_sessions"]}
 if set(sx)!=exs:e["SESSION_REFERENCE"].append(f"missing {len(exs-set(sx))}; extra {len(set(sx)-exs)}")
 if set(dx)!=exd:e["DAILY_REFERENCE"].append(f"missing {len(exd-set(dx))}; extra {len(set(dx)-exd)}")
 ct.update(candidates=len(keys),scenarios=len(cohort),candidate_sessions=sum(k in keys for k,d in sx),scenario_sessions=sum((k,s) in cohort for k,s,d in dx))
 supported=cal.supported_sessions()
 parent_leg_count=0; normalized_leg_count=0
 for k in sorted(keys):
  c=ci[k]; ident=c["candidate_identity"]; parent=c["parent_candidate"]; fam=ident["strategy_family"]; legs=parent["legs"];f[fam]["candidate_count"]+=1
  parent_leg_count+=len(legs)
  if ident.get("candidate_key")!=k or parent.get("candidate_key")!=k or ident.get("symbol")!=parent.get("symbol") or ident.get("decision_date")!=parent.get("decision_date"):e["CANDIDATE_IDENTITY"].append(k)
  window=wi.get(k,{})
  if window.get("decision_date")!=ident.get("decision_date") or window.get("D_plus_1_session")!=ident.get("D_plus_1_session") or window.get("strategy_family")!=fam:e["WINDOW_CANDIDATE_BINDING"].append(k)
  normalized=[]
  for i,l in enumerate(legs):
   try:q=float(l["quantity"]); good=math.isfinite(q) and q>0
   except:good=False;q=0
   if not good:e["QUANTITY"].append(f"{k}:{i}")
   if l.get("side") not in ("long","short"):e["SIDE"].append(f"{k}:{i}")
   if l.get("right") not in ("call","put") or float(l.get("strike",0))<=0:e["CONTRACT_TERMS"].append(f"{k}:{i}")
   if l.get("symbol")!=parent.get("symbol"):e["LEG_SYMBOL"].append(f"{k}:{i}")
   try:date.fromisoformat(l.get("expiration"))
   except Exception:e["EXPIRATION_DATE"].append(f"{k}:{i}")
   try:expected=f"{parent['symbol']}|{l['expiration']}|{l['right']}|{float(l['strike']):.8f}"
   except:expected=None
   if l.get("contract_id")!=expected:e["CONTRACT_ID"].append(f"{k}:{i}")
   try:n=a.leg_input(l);normalized.append(n)
   except Exception as ex:e["ADAPTER_NORMALIZATION"].append(f"{k}:{i}:{ex}")
   if any(l.get(x) is None for x in ("contract_id","expiration","right","strike","side","quantity")):e["LEG_REQUIRED_FIELD"].append(f"{k}:{i}")
  normalized_leg_count+=len(normalized)
  qs=[x.get("quantity") for x in legs];sides=[x.get("side") for x in legs]
  expected_right="call" if fam=="long_call_butterfly" else "put"
  if fam.endswith("butterfly") and (qs!=[1,2,1] or sides!=["long","short","long"] or {x.get("right") for x in legs}!={expected_right}):e["BUTTERFLY_GEOMETRY"].append(k)
  rights={x.get("right"):x for x in legs}
  if fam in ("long_straddle","long_strangle") and (qs!=[1,1] or sides!=["long","long"] or set(rights)!={"call","put"}):e["LONGVOL_GEOMETRY"].append(k)
  if fam=="long_straddle" and set(rights)=={"call","put"} and float(rights["call"]["strike"])!=float(rights["put"]["strike"]):e["STRADDLE_STRIKE_GEOMETRY"].append(k)
  if fam=="long_strangle" and set(rights)=={"call","put"} and not float(rights["put"]["strike"])<float(rights["call"]["strike"]):e["STRANGLE_STRIKE_GEOMETRY"].append(k)
  if fam in ("long_straddle","long_strangle") and len({x.get("expiration") for x in legs})!=1:e["LONGVOL_EXPIRATION_GEOMETRY"].append(k)
  if fam.endswith("butterfly") and (len({x.get("expiration") for x in legs})!=1 or len({x.get("symbol") for x in legs})!=1):e["BUTTERFLY_EXPIRATION_GEOMETRY"].append(k)
  if fam.endswith("butterfly"):
   strikes=[float(x["strike"]) for x in legs]
   if len(strikes)!=3 or abs((strikes[1]-strikes[0])-(strikes[2]-strikes[1]))>1e-9:e["BUTTERFLY_STRIKE_GEOMETRY"].append(k)
  if len(normalized)==len(legs) and any(any(normalized[i].get(n)!=legs[i].get(n) for n in ("contract_id","quantity","side","right","strike","expiration")) for i in range(len(legs))):e["NORMALIZED_MISMATCH"].append(k)
  d1=ident.get("D_plus_1_session")
  if d1!=cal.next_session(ident["decision_date"],supported):e["D1_MAPPING"].append(k)
  for phase,quotes,session in (("D",c.get("D_quote_legs",[]),ident["decision_date"]),("D1",c.get("D1_quote_legs",[]),d1)):
   qmap={q.get("contract_identifier"):q for q in quotes}; expectedids={l["contract_id"] for l in legs}
   if len(qmap)!=len(quotes) or set(qmap)!=expectedids:e[phase+"_CONTRACT_SET"].append(k)
   for cid,q in qmap.items():
    src=q.get("source_chain_record") or {}; integ=q.get("source_partition_integrity") or {}
    parent_leg=next((x for x in legs if x["contract_id"]==cid),None)
    if q.get("status")=="MISSING_EXACT_CONTRACT":
     if any(q.get(n) is not None for n in ("quote_timestamp","source_row_sha256","source_chain_record","bid","ask","midpoint")):e[phase+"_MISSING_CONTRADICTION"].append(k+":"+str(cid))
     if phase=="D1":
      disp="D1_expired_legs" if date.fromisoformat(parent_leg["expiration"])<date.fromisoformat(d1) else "D1_live_missing_legs"
      f[fam][disp]+=1
     continue
    if src.get("contract_id")!=cid or any(src.get(x)!=session for x in ("decision_date","observation_date","quote_date")):e[phase+"_SOURCE_ID"].append(k+":"+str(cid))
    if not chronology(q,session):e[phase+"_CHRONOLOGY"].append(k+":"+str(cid))
    if parent_leg is None or not source_quote_matches(q,cid,session,parent_leg["expiration"]):e[phase+"_SOURCE_VALUE_BINDING"].append(k+":"+str(cid))
    if q.get("status")=="AVAILABLE":
     if not quote_age_matches(q,session):e[phase+"_QUOTE_AGE"].append(k+":"+str(cid))
     expected_action="BUY" if parent_leg and parent_leg.get("side")=="long" else "SELL"
     if parent_leg and (q.get("action")!=expected_action or float(q.get("quantity_contracts",0))!=float(parent_leg["quantity"])):e[phase+"_SIGNED_LEG_BINDING"].append(k+":"+str(cid))
    elif q.get("status")!="INVALID_BID_ASK_OR_MIDPOINT":e[phase+"_STATUS"].append(k+":"+str(cid))
    if not q.get("source_row_sha256") or integ.get("status") not in ("PHYSICAL_PARTITION_HASH_VERIFIED","RESTORED_PARENT_D_SOURCE_PHYSICAL_HASH_VERIFIED") or not integ.get("sha256"):e[phase+"_PROVENANCE"].append(k+":"+str(cid))
    if src.get("symbol")!=parent.get("symbol") or src.get("right")!=parent_leg.get("right") or float(src.get("strike",-1))!=float(parent_leg.get("strike",-2)):e[phase+"_CONTRACT_TERMS"].append(k+":"+str(cid))
    f[fam][phase+"_valid" if market(q) else phase+"_invalid"]+=1
    if q.get("status")=="INVALID_BID_ASK_OR_MIDPOINT" and market(q):e[phase+"_INVALID_STATUS_CONTRADICTION"].append(k+":"+str(cid))
    if q.get("status")=="AVAILABLE" and not market(q):e[phase+"_AVAILABLE_PRICE_INVALID"].append(k+":"+str(cid))
    if phase=="D1" and q.get("status")=="AVAILABLE":f[fam]["D1_available_legs"]+=1
  for sc in (s for kk,s in cohort if kk==k):
   s=si[(k,sc)];f[fam]["scenarios"]+=1
   ch=hashlib.sha256((json.dumps(c,sort_keys=True,separators=(",",":"),ensure_ascii=False)+"\n").encode()).hexdigest()
   if s.get("candidate_evidence_sha256")!=ch:e["CANDIDATE_EVIDENCE_HASH"].append(k+":"+sc)
   if s.get("actual_fill_or_realized_pnl_claim") is not False or s.get("valuation_unit")!="PREMIUM_POINTS_X_CONTRACTS":e["SCENARIO_SEMANTICS"].append(k+":"+sc)
   f[fam]["scenario_class_"+str(s.get("classification_with_inside_spread_assumption"))]+=1
   if a.supported_entry_reference(s):f[fam]["positive_opening_debit_entry_reference"]+=1
   else:f[fam]["no_supported_entry_reference"]+=1
   f[fam]["entry_disposition_"+a.entry_reference_disposition(s)]+=1
   dqs=c["D_quote_legs"];d1qs=c["D1_quote_legs"]; dvalid=all(market(q) for q in dqs)
   if dvalid:
    dq=package_quote([{"action":q["action"],"quantity_contracts":q["quantity_contracts"],"bid":q["bid"],"ask":q["ask"]} for q in dqs]); limit=scenario_limit(dq,SCENARIOS[sc])
    stored_d=c.get("D_package_quote") or {}
    if any(stored_d.get(n) is None or abs(float(stored_d[n])-float(dq[n]))>1e-8 for n in ("bid","ask","midpoint","spread")):e["D_PACKAGE_QUOTE_MATH"].append(k)
    f[fam]["D_direction_"+dq["direction"]]+=1
    if limit<=0:f[fam]["nonpositive_entry_reference_scenarios"]+=1
    if s.get("classification_with_inside_spread_assumption") in a.ENTRY_CLASSES and limit<=0:f[fam]["classified_fill_nonpositive_debit"]+=1
    if s.get("D_package_cashflow_limit_premium_units") is None or abs(float(s["D_package_cashflow_limit_premium_units"])-limit)>1e-8:e["ENTRY_LIMIT_MATH"].append(k+":"+sc)
    qvalid=all(q.get("status")=="AVAILABLE" and market(q) and chronology(q,d1) for q in d1qs)
    expired=any(date.fromisoformat(l["expiration"])<date.fromisoformat(d1) for l in legs)
    expcls=classify(package_quote([{"action":q["action"],"quantity_contracts":q["quantity_contracts"],"bid":q["bid"],"ask":q["ask"]} for q in d1qs]) if qvalid else None,limit,expired,True)
    if s.get("classification_with_inside_spread_assumption")!=expcls:e["ENTRY_CLASSIFICATION"].append(k+":"+sc)
   elif s.get("D_package_cashflow_limit_premium_units") is not None:e["INVALID_D_ENTRY"].append(k+":"+sc)
 seen_candidate_marks=set()
 for (k,sc,d),r in dx.items():
  if (k,sc) not in cohort:continue
  obs=sx.get((k,d)); c=ci[k];fam=c["candidate_identity"]["strategy_family"]
  if obs is None:continue
  if obs.get("decision_date")!=c["candidate_identity"].get("decision_date") or obs.get("strategy_family")!=fam or obs.get("era")!=c["candidate_identity"].get("era"):e["CANDIDATE_SESSION_BINDING"].append(k+":"+d)
  if r.get("candidate_session_observation_key")!=k+"|"+d or r.get("observation_session")!=d:e["DAILY_IDENTITY"].append(k+":"+sc+":"+d)
  if not c["candidate_identity"]["decision_date"]<c["candidate_identity"]["D_plus_1_session"]<d:e["OBSERVATION_CHRONOLOGY"].append(k+":"+d)
  st=obs.get("candidate_mark_status");f[fam]["mark_"+str(st)]+=1
  if (k,d) not in seen_candidate_marks:
   seen_candidate_marks.add((k,d));f[fam]["candidate_session_mark_"+str(st)]+=1
  if r.get("mark_status")!=st:e["DAILY_STATUS_MISMATCH"].append(k+":"+sc+":"+d)
  if r.get("candidate_key")!=k or r.get("scenario")!=sc or r.get("candidate_session_observation_key")!=k+"|"+d:e["SCENARIO_DAILY_BINDING"].append(k+":"+sc+":"+d)
  if r.get("entry_reference_is_actual_fill") is not False:e["ACTUAL_FILL_CLAIM"].append(k+":"+sc+":"+d)
  if st=="COMPLETE_PACKAGE_MARK":
   qs=obs.get("leg_observations",[]); qm={q.get("contract_identifier"):q for q in qs};ls=c["parent_candidate"]["legs"]
   if len(qm)!=len(ls) or set(qm)!={l["contract_id"] for l in ls}:e["MARK_LEG_SET"].append(k+":"+d)
   if not all(market(q) and q.get("observation_session")==d and chronology(q,d) for q in qs):e["MARK_QUOTE"].append(k+":"+d)
   checkpoints=set(obs.get("source_checkpoint_physical_sha256s",[]))
   for l in ls:
    q=qm.get(l["contract_id"])
    if q is None:continue
    action="BUY" if l["side"]=="long" else "SELL"
    if q.get("action")!=action or float(q.get("quantity_contracts",0))!=float(l["quantity"]):e["MARK_SIGNED_LEG_BINDING"].append(k+":"+d+":"+l["contract_id"])
    if q.get("expiration")!=l.get("expiration") or q.get("source_row_sha256") is None or q.get("source_checkpoint_physical_sha256") not in checkpoints:e["MARK_SOURCE_BINDING"].append(k+":"+d+":"+l["contract_id"])
    if not source_quote_matches(q,l["contract_id"],d,l["expiration"]):e["MARK_SOURCE_VALUE_BINDING"].append(k+":"+d+":"+l["contract_id"])
    if not quote_age_matches(q,d):e["MARK_QUOTE_AGE"].append(k+":"+d+":"+l["contract_id"])
   if len(qs)>1:
    stamps=[datetime.fromisoformat(q["quote_timestamp"]).timestamp() for q in qs]
    skew=max(stamps)-min(stamps)
    if obs.get("cross_leg_timestamp_skew_seconds") is None or abs(float(obs["cross_leg_timestamp_skew_seconds"])-skew)>0.01:e["MARK_SKEW_FEATURE"].append(k+":"+d)
   qmark=mmark=0.0
   for l in ls:
    q=qm.get(l["contract_id"])
    if q is None:continue
    sign=1 if l["side"]=="long" else -1;qty=float(l["quantity"]);qmark+=sign*qty*(float(q["bid"]) if sign>0 else float(q["ask"]));mmark+=sign*qty*float(q["midpoint"])
   if obs.get("signed_quote_side_mark_premium_units") is None or abs(float(obs["signed_quote_side_mark_premium_units"])-qmark)>1e-8:e["SIGNED_QUOTE_MARK"].append(k+":"+d)
   if obs.get("signed_midpoint_mark_premium_units") is None or abs(float(obs["signed_midpoint_mark_premium_units"])-mmark)>1e-8:e["SIGNED_MID_MARK"].append(k+":"+d)
  elif st not in ("ALL_LEGS_EXPIRED_NO_SETTLEMENT","NO_VALID_LEG_QUOTES","INCOMPLETE_EXPIRED_LEG_NO_SETTLEMENT"):e["MARK_DISPOSITION"].append(k+":"+d+":"+str(st))
  if st=="ALL_LEGS_EXPIRED_NO_SETTLEMENT" and not all(date.fromisoformat(l["expiration"])<date.fromisoformat(d) for l in c["parent_candidate"]["legs"]):e["EXPIRATION_DISPOSITION"].append(k+":"+d)
  if st=="INCOMPLETE_EXPIRED_LEG_NO_SETTLEMENT" and (all(date.fromisoformat(l["expiration"])<date.fromisoformat(d) for l in c["parent_candidate"]["legs"]) or not any(date.fromisoformat(l["expiration"])<date.fromisoformat(d) for l in c["parent_candidate"]["legs"])):e["PARTIAL_EXPIRATION_DISPOSITION"].append(k+":"+d)
  if st=="NO_VALID_LEG_QUOTES" and any(q.get("status")=="AVAILABLE" and market(q) for q in obs.get("leg_observations",[])):e["NO_VALID_QUOTE_DISPOSITION"].append(k+":"+d)
 pd=pol.verify()
 if pd.get("decision")!="APPROVE":e["POLICY_APPROVAL"].append(str(pd))
 prior=accepted_source.verify()
 if prior.get("decision")!="APPROVE":e["PREDECESSOR_SOURCE_APPROVAL"].append(str(prior))
 spec=json.loads((a.P567/"sixteen_family_lifecycle_rule_coverage_policy_v100.json").read_text(encoding="utf-8-sig"))
 exp_rules={"long_call_butterfly":"LONG_BUTTERFLY_MAX_PROFIT_TARGET","long_put_butterfly":"LONG_BUTTERFLY_MAX_PROFIT_TARGET","long_straddle":"LONG_VOLATILITY_DEBIT_TARGET","long_strangle":"LONG_VOLATILITY_DEBIT_TARGET"}
 rules=spec.get("experimental_rules",{})
 for family,rule in exp_rules.items():
  item=rules.get(family,{})
  expected_rule=("LONG_BUTTERFLY_MAX_PROFIT_TARGET" if family.endswith("butterfly") else "LONG_VOLATILITY_DEBIT_TARGET")
  if not item.get("experimental") or expected_rule!=rule or not item.get("target") or not item.get("stop") or item.get("dte_signal_calendar_days")!=7:e["POLICY_FAMILY_BINDING"].append(family)
  if family.endswith("butterfly"):
   target="date-T combined liquidation-side value less opening debit >= 0.50 * max(wing_width - opening_debit, 0)"; stop="date-T combined liquidation-side value less opening debit <= -0.50 * opening_debit"
  else:
   target="date-T combined liquidation-side value less combined opening debit >= 0.50 * combined opening debit"; stop="date-T combined liquidation-side value less combined opening debit <= -0.50 * combined opening debit"
  if item.get("target")!=target or item.get("stop")!=stop:e["POLICY_THRESHOLD_BINDING"].append(family)
  from signalforge.runtime.historical_replay.six_family_lifecycle_research_policy_v100 import resolve_family_policy
  mapped=resolve_family_policy(family)
  if mapped.get("rule")!=rule or mapped.get("research_only") is not True:e["POLICY_IMPLEMENTATION_BINDING"].append(family)
 if spec.get("policy_id")!="D1_SIXTEEN_FAMILY_LIFECYCLE_RULE_COVERAGE_V1" or spec.get("version")!="1.0.0":e["POLICY_IDENTITY"].append("policy")
 if spec.get("additional_sensitivity",{}).get("id")!="LONG_BUTTERFLY_TARGET_50_PERCENT_OPENING_DEBIT_GAIN_V1":e["POLICY_SENSITIVITY_BINDING"].append("butterfly")
 ct["candidate_sessions_unique"]=len(sx);ct["scenario_sessions_unique"]=len(dx)
 ct["parent_legs"]=parent_leg_count;ct["adapter_normalized_legs"]=normalized_leg_count
 bindings={str((p/"evidence_manifest_v100.json").relative_to(Path.cwd())):sha(p/"evidence_manifest_v100.json") for p in (a.P563,a.P564,a.P565)}
 bindings[str((a.P568/"frozen_candidate_scenarios_v100.jsonl").relative_to(Path.cwd()))]=sha(a.P568/"frozen_candidate_scenarios_v100.jsonl")
 bindings[str((a.P567/"sixteen_family_lifecycle_rule_coverage_policy_v100.json").relative_to(Path.cwd()))]=sha(a.P567/"sixteen_family_lifecycle_rule_coverage_policy_v100.json")
 return {"decision":"INPUT_PREFLIGHT_PASS" if not e else "INPUT_PREFLIGHT_MISMATCHES","counts":dict(ct),"families":{k:dict(v) for k,v in sorted(f.items())},"mismatch_counts":{k:len(v) for k,v in sorted(e.items()) if v},"mismatches":{k:v for k,v in sorted(e.items()) if v},"policy_decision_id":pd.get("decision_id"),"policy_record_sha256":pd.get("record_sha256"),"policy_spec_sha256":bindings[str((a.P567/"sixteen_family_lifecycle_rule_coverage_policy_v100.json").relative_to(Path.cwd()))],"predecessor_source_decision_id":prior.get("decision_id"),"predecessor_source_record_sha256":prior.get("record_sha256"),"predecessor_source_physical_sha256":prior.get("physical_sha256"),"evidence_manifest_sha256s":bindings}
if __name__=="__main__":print(json.dumps(validate(),indent=2,sort_keys=True))








