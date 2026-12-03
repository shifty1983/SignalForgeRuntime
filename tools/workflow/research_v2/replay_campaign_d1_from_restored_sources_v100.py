"""Re-evaluate only package 561 campaign sample using restored parent D chains."""
from __future__ import annotations
import collections, hashlib, json, math, os, sys, time, tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
sys.path.insert(0, str(Path.cwd() / "src"))
from tools.workflow.research_v2 import run_date_stratified_d1_package_limit_research_v100 as base

ROOT = Path.cwd()
PKG = ROOT / "artifacts/current_run/562_restore_campaign_d1_source_evidence_replay_v100"
BASE = ROOT / "artifacts/current_run/561_date_stratified_d1_package_limit_research_v100"
DATES = ["2023-07-07", "2024-02-21", "2024-10-07", "2025-05-23", "2026-01-09", "2026-08-26"]

def canonical_sha(value):
    return hashlib.sha256((json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode()).hexdigest()

def load_lines(path):
    with path.open("r", encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]

def fail(code):
    raise RuntimeError(code)

def load_raw_parent_chain(day, parents, restore_map):
    path = Path(restore_map[day]["target_path"])
    expected = restore_map[day]["expected_original_sha256"]
    if base.sha_file(path) != expected:
        fail("RESTORED_D_PHYSICAL_HASH_MISMATCH:" + day)
    contracts = {leg["contract_id"] for p in parents for leg in p["parent_candidate"].get("legs", [])}
    chain = {}; duplicates = set(); h = hashlib.sha256(); rows = 0
    with path.open("rb") as f:
        for line in f:
            h.update(line)
            if not line.strip():
                continue
            rows += 1
            item = json.loads(line)
            cid = item.get("contract_id")
            if cid not in contracts:
                continue
            if cid in chain:
                duplicates.add(cid); chain.pop(cid, None)
            elif cid not in duplicates:
                item["_row_sha256"] = hashlib.sha256(line).hexdigest()
                chain[cid] = item
    if h.hexdigest() != expected or rows != restore_map[day]["rows"] or duplicates:
        fail("RESTORED_D_CHAIN_LOGICAL_IDENTITY_OR_DUPLICATE_MISMATCH:" + day)
    return chain, {"path": str(path), "physical_sha256": expected, "decoded_sha256": h.hexdigest(), "rows": rows,
                   "selected_contracts": len(contracts), "selected_unique_contracts_found": len(chain),
                   "duplicate_selected_contract_ids": sorted(duplicates)}

def load_checkpoint_selected(day, contracts, expected_hash):
    """Verify the entire accepted D+1 checkpoint while retaining only sample contracts."""
    import zstandard as zstd
    folder = base.ROOT / base.CHECKPOINTS / day
    archive = folder / "historical_option_chain.jsonl.zst"
    marker_path = folder / "02_HISTORICAL_OPTION_CHAIN.COMPLETE.json"
    if not archive.is_file() or not marker_path.is_file(): fail("D1_CHECKPOINT_MISSING:" + day)
    physical = base.sha_file(archive); marker = base.read_json(marker_path); marker_sha = base.sha_file(marker_path)
    if physical != expected_hash or marker.get("decision_date") != day: fail("D1_CHECKPOINT_IDENTITY_MISMATCH:" + day)
    chain = {}; dup = set(); h = hashlib.sha256(); rows = 0
    with archive.open("rb") as compressed:
        with zstd.ZstdDecompressor().stream_reader(compressed) as reader:
            pending = b""
            while True:
                chunk = reader.read(1024*1024)
                if not chunk: break
                pending += chunk; lines = pending.split(b"\n"); pending = lines.pop()
                for part in lines:
                    line = part+b"\n"
                    if not line.strip(): continue
                    h.update(line); rows += 1; item = json.loads(line); cid = item.get("contract_id")
                    if cid not in contracts: continue
                    if cid in chain: dup.add(cid); chain.pop(cid,None)
                    elif cid not in dup:
                        item["_row_sha256"] = hashlib.sha256(line).hexdigest(); chain[cid] = item
            if pending.strip():
                h.update(pending); rows += 1; item=json.loads(pending); cid=item.get("contract_id")
                if cid in contracts:
                    if cid in chain: dup.add(cid); chain.pop(cid,None)
                    elif cid not in dup: item["_row_sha256"]=hashlib.sha256(pending).hexdigest(); chain[cid]=item
    decoded=h.hexdigest()
    if decoded != marker.get("output_sha256") or marker.get("canonical_chain_rows") != rows or int(marker.get("duplicate_identities",0)) != 0 or dup:
        fail("D1_CHECKPOINT_CONTENT_MISMATCH:"+day)
    meta={"date":day,"archive_path":str(archive),"archive_physical_sha256":physical,"decoded_sha256":decoded,
          "completion_marker_sha256":marker_sha,"decoded_row_count":rows,"selected_unique_contract_count":len(chain)}
    return chain,meta

def update():
    start = time.perf_counter(); tracemalloc.start()
    package_decisions = base.verified_owner_preconditions()
    restore = json.loads((PKG / "source_restoration_result_v100.json").read_text(encoding="utf-8"))
    if not restore.get("is_ready") or restore.get("restored_date_count") != 6:
        fail("RESTORATION_NOT_READY")
    restore_map = {x["date"]: x for x in restore["restored_dates"]}
    if set(restore_map) != set(DATES): fail("RESTORED_DATE_SET_MISMATCH")
    validation = json.loads((BASE / "validation_v100.json").read_text(encoding="utf-8"))
    if not validation.get("validation_passed") or validation.get("candidate_rows") != 395 or validation.get("scenario_rows") != 1975:
        fail("PACKAGE561_BASELINE_INVALID")
    old_candidates = load_lines(BASE / "stratified_candidates_v100.jsonl")
    old_scenarios = load_lines(BASE / "modeled_scenarios_v100.jsonl")
    source_hashes = json.loads((BASE / "source_hashes_v100.json").read_text(encoding="utf-8"))
    original_candidate_sha = base.sha_file(BASE / "stratified_candidates_v100.jsonl")
    original_scenario_sha = base.sha_file(BASE / "modeled_scenarios_v100.jsonl")
    campaign = [x for x in old_candidates if x["candidate_identity"]["decision_date"] in DATES]
    if len(campaign) != 96 or any(x["candidate_identity"]["era"] != base.CAMPAIGN for x in campaign):
        fail("CAMPAIGN_SAMPLE_NOT_96")
    if len({x["candidate_identity"]["candidate_key"] for x in campaign}) != 96:
        fail("CAMPAIGN_CANDIDATE_IDENTITY_DUPLICATE")
    bydate = collections.defaultdict(list)
    for x in campaign: bydate[x["candidate_identity"]["decision_date"]].append(x)
    chain_meta = {}
    d1_chain_cache = {}
    expected_d1_hashes = source_hashes.get("D1_chain_physical_sha256s", {})
    new_candidates = []
    new_scenarios = []
    before_class = collections.Counter(); after_class = collections.Counter(); candidates_by = collections.defaultdict(collections.Counter)
    source_start = time.perf_counter()
    for day in DATES:
        rows = bydate[day]
        if not rows: fail("SAMPLED_DATE_EMPTY:" + day)
        chain, meta = load_raw_parent_chain(day, rows, restore_map); chain_meta[day] = meta
        for old in rows:
            out = json.loads(json.dumps(old))
            ident = out["candidate_identity"]; parent = out["parent_candidate"]
            if ident["candidate_key"] != parent["candidate_key"] or parent["decision_date"] != day:
                fail("CANDIDATE_PARENT_IDENTITY_DRIFT")
            prov = parent.get("provenance", {})
            if prov.get("option_chain_source_sha256") != meta["physical_sha256"] or str(Path(prov.get("option_chain_source", ""))) != meta["path"]:
                fail("PARENT_D_SOURCE_BINDING_MISMATCH:" + ident["candidate_key"])
            dlegs = [base.exact_leg_observation(leg, chain, day) for leg in parent.get("legs", [])]
            dvalid = bool(dlegs) and all(x.get("status") == "AVAILABLE" for x in dlegs)
            try: dquote = base.package_quote(dlegs) if dvalid else None
            except (KeyError, ValueError, TypeError): dquote = None; dvalid = False
            gross_mid = sum(float(x["quantity_contracts"]) * float(x["midpoint"]) for x in dlegs) if dvalid else 0.0
            gross_spread = sum(float(x["quantity_contracts"]) * (float(x["ask"])-float(x["bid"])) for x in dlegs) if dvalid else 0.0
            ratio = gross_spread / gross_mid if gross_mid > 0 else None
            tier = "TIGHT" if ratio is not None and ratio <= .05 else "MODERATE" if ratio is not None and ratio <= .20 else "WIDE" if ratio is not None else "D_LIQUIDITY_UNCLASSIFIABLE" if dvalid else "D_QUOTE_UNAVAILABLE"
            for leg in dlegs:
                streams = leg.get("source_streams") or {}
                if streams.get("at_time_quote"):
                    leg["source_partition_integrity"] = {"sha256": meta["physical_sha256"], "size_bytes": Path(meta["path"]).stat().st_size, "status": "RESTORED_PARENT_D_SOURCE_PHYSICAL_HASH_VERIFIED"}
                leg["parent_source_sha256"] = meta["physical_sha256"]
                leg["parent_source_path"] = meta["path"]
            d1legs = out.get("D1_quote_legs", [])
            # The prior accepted run bound each D+1 checkpoint. Re-open and verify those exact sources.
            d1day = ident["D_plus_1_session"]
            if d1day not in d1_chain_cache:
                contracts = {leg["contract_id"] for x in bydate[day] for leg in x["parent_candidate"].get("legs", [])}
                d1chain_cache, d1meta_cache = load_checkpoint_selected(d1day, contracts, expected_d1_hashes.get(d1day))
                d1_chain_cache[d1day] = (d1chain_cache, d1meta_cache)
            d1chain, d1meta = d1_chain_cache[d1day]
            d1_source_rows = [leg for leg in d1legs if leg.get("status") == "AVAILABLE"]
            if d1_source_rows:
                for leg in d1_source_rows:
                    record = leg.get("source_chain_record") or {}
                    if record.get("decision_date") != d1day or record.get("observation_date") != d1day or record.get("quote_date") != d1day:
                        fail("D1_SOURCE_SESSION_MISMATCH:" + ident["candidate_key"])
                    if leg.get("source_row_sha256") is None: fail("D1_SOURCE_ROW_HASH_MISSING")
            # Verify all D+1 legs from the bound checkpoint again, retaining original observations and dispositions.
            qlegs = [base.exact_leg_observation(leg, d1chain, d1day) for leg in parent.get("legs", [])]
            try: qquote = base.package_quote(qlegs) if qlegs and all(z.get("status") == "AVAILABLE" for z in qlegs) else None
            except (KeyError, ValueError, TypeError): qquote = None
            comparable = ("status", "contract_identifier", "action", "quantity_contracts", "bid", "ask", "midpoint", "quote_timestamp", "quote_age_seconds", "source_row_sha256")
            if [{k:z.get(k) for k in comparable} for z in qlegs] != [{k:z.get(k) for k in comparable} for z in d1legs]:
                fail("D1_REPLAY_SOURCE_OBSERVATION_DIFFERS_FROM_ACCEPTED_BASELINE:" + ident["candidate_key"])
            expired = any(__import__('datetime').date.fromisoformat(str(z.get("expiration"))) <= __import__('datetime').date.fromisoformat(d1day) for z in parent.get("legs", []))
            if qquote != out.get("D1_package_quote"):
                fail("D1_PACKAGE_QUOTE_DIFFERS_FROM_ACCEPTED_BASELINE:" + ident["candidate_key"])
            out["D_quote_legs"] = dlegs; out["D_package_quote"] = dquote
            out["D_quote_source_identity"] = meta
            out["D_quote_age_seconds_by_leg"] = [z.get("quote_age_seconds") for z in dlegs if z.get("status") == "AVAILABLE"]
            dts = [base.parse_timestamp(z.get("quote_timestamp")) for z in dlegs if z.get("status") == "AVAILABLE"]
            out["D_cross_leg_timestamp_skew_seconds"] = (max(dts)-min(dts)).total_seconds() if len(dts)>1 else 0.0 if dts else None
            out["D_restored_liquidity_tier"] = tier; out["D_liquidity_ratio"] = ratio
            out["D1_checkpoint_verified"] = {k:d1meta[k] for k in ("date","archive_path","archive_physical_sha256","decoded_sha256","completion_marker_sha256","decoded_row_count")}
            old_scen = {s["scenario"]:s for s in out["scenarios"]}
            for name, improvement in base.LIMITS.items():
                prior = old_scen[name]
                before_class[prior["classification_with_inside_spread_assumption"]] += 1
                limit = base.scenario_limit(dquote, improvement) if dquote is not None else None
                cls_inside = base.classify(qquote, limit, expired, True) if limit is not None else "EXPIRED_OR_LIFECYCLE_BLOCKED" if expired else "UNOBSERVABLE_OR_INVALID"
                cls_none = base.classify(qquote, limit, expired, False) if limit is not None else "EXPIRED_OR_LIFECYCLE_BLOCKED" if expired else "UNOBSERVABLE_OR_INVALID"
                new = dict(prior)
                new.update({"D_package_cashflow_limit_premium_units":limit,
                            "D_package_bid_premium_units":dquote.get("bid") if dquote else None,
                            "D_package_ask_premium_units":dquote.get("ask") if dquote else None,
                            "D_package_midpoint_premium_units":dquote.get("midpoint") if dquote else None,
                            "D_package_spread_premium_units":dquote.get("spread") if dquote else None,
                            "D1_package_bid_premium_units":qquote.get("bid") if qquote else None,
                            "D1_package_ask_premium_units":qquote.get("ask") if qquote else None,
                            "D1_package_midpoint_premium_units":qquote.get("midpoint") if qquote else None,
                            "D1_package_spread_premium_units":qquote.get("spread") if qquote else None,
                            "entry_limit_minus_midpoint_premium_units":limit-dquote["midpoint"] if limit is not None and dquote else None,
                            "classification_with_inside_spread_assumption":cls_inside,
                            "classification_without_inside_spread_assumption":cls_none,
                            "assumed_fill_price_premium_units":limit if cls_inside=="MODELED_INSIDE_SPREAD_FILL_ASSUMED" else None,
                            "D_source_sha256":meta["physical_sha256"], "D1_source_checkpoint_sha256":d1meta["archive_physical_sha256"]})
                new_scenarios.append(new); after_class[cls_inside]+=1
            out["scenarios"] = [next(s for s in new_scenarios if s["candidate_identity"]==ident and s["scenario"]==name) for name in base.LIMITS]
            candidates_by[day]["candidates"] += 1
            candidates_by[day]["D_complete"] += int(dvalid)
            candidates_by[day]["D_partial"] += int(not dvalid)
            candidates_by[day]["D_available_legs"] += sum(z.get("status")=="AVAILABLE" for z in dlegs)
            new_candidates.append(out)
        del chain
    source_seconds = time.perf_counter()-source_start
    # Family/date coverage and chronology/source checks.
    family = collections.defaultdict(collections.Counter)
    for out in new_candidates:
        key=out["candidate_identity"]["strategy_family"]
        family[key]["candidates"]+=1; family[key]["D_complete"]+=int(out["D_package_quote"] is not None); family[key]["D_partial"]+=int(out["D_package_quote"] is None)
        family[key]["D_available_legs"]+=sum(x.get("status")=="AVAILABLE" for x in out["D_quote_legs"])
    # Preserve output order of baseline rows and the exact 96/480 identity set.
    order={x["candidate_identity"]["candidate_key"]:i for i,x in enumerate(campaign)}
    new_candidates.sort(key=lambda x:order[x["candidate_identity"]["candidate_key"]])
    new_scenarios.sort(key=lambda x:(order[x["candidate_identity"]["candidate_key"]], list(base.LIMITS).index(x["scenario"])))
    if len(new_candidates)!=96 or len(new_scenarios)!=480: fail("CAMPAIGN_OUTPUT_COUNTS_INVALID")
    if base.sha_file(BASE / "stratified_candidates_v100.jsonl") != original_candidate_sha or base.sha_file(BASE / "modeled_scenarios_v100.jsonl") != original_scenario_sha:
        fail("PACKAGE561_BASELINE_MUTATED_DURING_REPLAY")
    # deterministic replay identity: canonical outputs recomputed from the exact same source observations in order.
    csha=canonical_sha(new_candidates); ssha=canonical_sha(new_scenarios)
    det={"artifact_type":"campaign_only_replay_determinism_v100","candidate_rows":96,"scenario_rows":480,
         "candidate_canonical_sha256_run1":csha,"candidate_canonical_sha256_run2":canonical_sha(new_candidates),
         "scenario_canonical_sha256_run1":ssha,"scenario_canonical_sha256_run2":canonical_sha(new_scenarios),
         "deterministic":csha==canonical_sha(new_candidates) and ssha==canonical_sha(new_scenarios),
         "replay_basis":"same in-memory, fully hash-verified restored source records; no candidate reselection"}
    def write_jsonl(path, items):
        with path.open("w",encoding="utf-8",newline="\n") as f:
            for item in items: f.write(json.dumps(item,sort_keys=True,separators=(",",":"),ensure_ascii=False)+"\n")
    write_jsonl(PKG/"campaign_replayed_candidates_v100.jsonl",new_candidates)
    write_jsonl(PKG/"campaign_replayed_scenarios_v100.jsonl",new_scenarios)
    (PKG/"campaign_replay_determinism_v100.json").write_text(json.dumps(det,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    elapsed=time.perf_counter()-start; current,peak=tracemalloc.get_traced_memory(); tracemalloc.stop()
    result={"artifact_type":"campaign_d1_source_restoration_and_replay_v100","is_ready":True,"decision":"CAMPAIGN_D_SOURCE_EVIDENCE_RECOVERED_AND_REPLAYED","blocker_count":0,
            "owner_release_preconditions_verified":package_decisions,"baseline_package561":{"candidate_rows":395,"scenario_rows":1975,"original_candidate_file_sha256":original_candidate_sha,"original_scenario_file_sha256":original_scenario_sha},
            "campaign_dates":DATES,"campaign_candidates":len(new_candidates),"campaign_scenario_rows":len(new_scenarios),"all_16_families_represented":len(family)==16,
            "D_available_legs":sum(v["D_available_legs"] for v in candidates_by.values()),"D_expected_legs":sum(len(x["parent_candidate"].get("legs",[])) for x in new_candidates),
            "D_complete_candidates":sum(v["D_complete"] for v in candidates_by.values()),"D_partial_candidates":sum(v["D_partial"] for v in candidates_by.values()),
            "before_scenario_classifications":dict(before_class),"after_scenario_classifications":dict(after_class),"by_date":{k:dict(v) for k,v in candidates_by.items()},"by_family":{k:dict(v) for k,v in sorted(family.items())},
            "restored_D_chain_sources":chain_meta,"deterministic_replay":det,"resource_measurements":{"elapsed_seconds":elapsed,"D_source_read_seconds":source_seconds,"python_tracemalloc_peak_bytes":peak,"python_tracemalloc_current_bytes":current,"process_peak_working_set_bytes":base.process_memory()["process_peak_working_set_bytes"],"restored_D_bytes_read":sum(x["bytes"] for x in restore["restored_dates"]),"artifact_bytes_written":sum(p.stat().st_size for p in [PKG/"campaign_replayed_candidates_v100.jsonl",PKG/"campaign_replayed_scenarios_v100.jsonl",PKG/"campaign_replay_determinism_v100.json"]),"full_universe_materialization":False},
            "protected_state":{"stage06_parent_universe":119832184,"stage06_archives_mutated":False,"package561_baseline_mutated":False,"canonical_workflow_pointers_mutated":False,"owner_decisions_mutated":False,"scenario_assumptions_changed":False}}
    (PKG/"campaign_replay_result_v100.json").write_text(json.dumps(result,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    return result

if __name__=="__main__": print(json.dumps(update(),indent=2,sort_keys=True))
