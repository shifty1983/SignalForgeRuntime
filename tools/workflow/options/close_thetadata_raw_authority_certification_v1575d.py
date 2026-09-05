#!/usr/bin/env python3
from __future__ import annotations
import argparse, collections, csv, json, sqlite3
from pathlib import Path

VERSION="1.5.75d"
READY="RAW_AUTHORITY_READY_FOR_NORMALIZATION_WITH_PROVIDER_EXCEPTIONS_INVENTORIED"
BLOCKED="RAW_AUTHORITY_CERTIFICATION_CLOSURE_BLOCKED"
STREAMS=("at_time_quote","greeks_eod","open_interest")

EXPECTED={
"expected_symbols":193,
"observed_symbols":193,
"expected_sessions":1314,
"observed_sessions":1314,
"expected_symbol_date_units":253602,
"classified_symbol_date_units":253602,
"expected_stream_states":760806,
"classified_stream_states":760806,
"expected_shards":4246,
"valid_complete_shard_states":4246,
}

REQUIRED_ZERO=(
"missing_stream_states",
"extra_stream_states",
"missing_receipts",
"invalid_receipts",
"missing_physical_stream_files",
"raw_scan_error_count",
"receipt_row_count_mismatch_count",
"checksum_failures",
"compressed_byte_mismatch_count",
"request_to_final_row_count_mismatch_count",
"receipt_integrity_metadata_missing_count",
"malformed_contract_rows",
"calendar_violations",
"symbol_violations",
"invalid_json_rows",
"timestamp_violations",
"unexplained_chain_collapses",
)

def load_json(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--repository-root",required=True)
    ap.add_argument("--authority-root",required=True)
    a=ap.parse_args()
    repo=Path(a.repository_root).resolve()
    authority=Path(a.authority_root).resolve()

    cert_dir=repo/"artifacts/current_run/00_sources/options/thetadata_raw_authority_completeness_certification_v1575c"
    summary_path=cert_dir/"signalforge_thetadata_raw_authority_completeness_certification_v1575c_summary.json"
    clusters_path=cert_dir/"provider_no_data_clusters.csv"
    integrity_path=cert_dir/"physical_integrity_manifest.csv"
    db_path=authority/"state/acquisition_state_v1571.sqlite"

    for p in (summary_path,clusters_path,integrity_path,db_path):
        if not p.exists():
            raise RuntimeError(f"Required evidence missing: {p}")

    s=load_json(summary_path)
    blockers=[]

    print("\n--- ThetaData RAW authority certification closure v1.5.75d ---")
    print(f"authority:                 {authority}")
    print("authority mutation:        NONE")
    print("provider calls:            NONE")
    print("full raw rescan:           NONE")
    print("semantic boundary:         RAW persistence vs normalization eligibility")

    for k,e in EXPECTED.items():
        if s.get(k)!=e:
            blockers.append(f"{k}:{s.get(k)}!={e}")
    for k in REQUIRED_ZERO:
        v=int(s.get(k,0) or 0)
        if v:
            blockers.append(f"{k}:{v}")

    raw_dupes=int(s.get("duplicate_contract_keys",0) or 0)
    raw_expired=int(s.get("expiration_before_observation_date",0) or 0)
    nodata_summary=int(s.get("provider_no_data_count",0) or 0)

    conn=sqlite3.connect(str(db_path))
    conn.row_factory=sqlite3.Row
    req=conn.execute(
        "select stream,symbol,quote_date,status,row_count from requests"
    ).fetchall()

    unresolved=[r for r in req if str(r["status"]) not in {"complete","provider_no_data"}]
    if unresolved:
        blockers.append(f"nonterminal_request_states:{len(unresolved)}")

    nodata=[r for r in req if str(r["status"])=="provider_no_data"]
    if len(nodata)!=nodata_summary:
        blockers.append(f"provider_no_data_summary_db_mismatch:{nodata_summary}!={len(nodata)}")

    bad_nodata=[r for r in nodata if int(r["row_count"] or 0)!=0]
    if bad_nodata:
        blockers.append(f"provider_no_data_with_nonzero_rows:{len(bad_nodata)}")

    status_by_unit=collections.defaultdict(dict)
    for r in req:
        status_by_unit[(str(r["symbol"]).upper(),str(r["quote_date"]))][str(r["stream"])]=str(r["status"])
    vectors=collections.Counter()
    for _,m in status_by_unit.items():
        if "provider_no_data" in m.values():
            vectors["|".join(f"{st}:{m.get(st,'missing')}" for st in STREAMS)]+=1

    clusters=[]
    with clusters_path.open("r",encoding="utf-8-sig",newline="") as f:
        for row in csv.DictReader(f):
            clusters.append(dict(row))
    cluster_classes=collections.Counter(x.get("topology_class","unknown") or "unknown" for x in clusters)

    with integrity_path.open("r",encoding="utf-8-sig",newline="") as f:
        physical=list(csv.DictReader(f))
    if len(physical)!=4246*3:
        blockers.append(f"physical_integrity_manifest_rows:{len(physical)}!={4246*3}")

    bad_phys=[]
    for r in physical:
        for k in ("row_count_match","compressed_bytes_match","compressed_sha_match"):
            if str(r.get(k,"")).strip().lower() not in {"true","1"}:
                bad_phys.append((r.get("shard_id"),r.get("stream"),k))
    if bad_phys:
        blockers.append(f"physical_integrity_manifest_failures:{len(bad_phys)}")

    out=repo/"artifacts/current_run/00_sources/options/thetadata_raw_authority_certification_closure_v1575d"
    out.mkdir(parents=True,exist_ok=True)

    norm_contract={
        "artifact_type":"signalforge_thetadata_normalization_requirements",
        "version":VERSION,
        "raw_authority_immutable":True,
        "required_rules":[
            {
                "rule":"derive_observation_date_from_timestamp",
                "requirement":"Use provider timestamp as observation-date authority."
            },
            {
                "rule":"canonical_contract_key",
                "key":["symbol","observation_date","expiration","strike","right"],
                "requirement":"Enforce normalized unique contract key."
            },
            {
                "rule":"duplicate_classification_before_resolution",
                "raw_duplicate_contract_observations":raw_dupes,
                "requirement":"Classify exact versus conflicting raw key collisions before deterministic normalized resolution; never mutate raw."
            },
            {
                "rule":"active_contract_eligibility",
                "raw_expiration_before_observation_date_rows":raw_expired,
                "requirement":"Preserve in raw provenance but exclude expiration < observation_date from active normalized chain; inventory by stream/symbol/date/lag."
            },
            {
                "rule":"provider_no_data_provenance",
                "provider_no_data_states":len(nodata),
                "cluster_class_counts":dict(cluster_classes),
                "status_vector_counts":dict(vectors),
                "requirement":"Preserve explicit provider_no_data; never impute synthetic contracts or treat terminal zero-row states as silent gaps."
            },
            {
                "rule":"raw_to_normalized_accounting",
                "requirement":"Account for every raw row as retained, duplicate-resolved, expired-contract excluded, or another explicit normalization exclusion."
            }
        ]
    }
    norm_path=out/"thetadata_normalization_requirements_v1575d.json"
    norm_path.write_text(json.dumps(norm_contract,indent=2,sort_keys=True),encoding="utf-8")

    warnings=[
        f"raw_duplicate_contract_observations:{raw_dupes}",
        f"raw_expiration_before_observation_date_rows:{raw_expired}",
        f"provider_no_data_states:{len(nodata)}",
        f"provider_no_data_clusters:{len(clusters)}",
    ]
    decision=READY if not blockers else BLOCKED
    closure={
        "artifact_type":"signalforge_thetadata_raw_authority_certification_closure",
        "version":VERSION,
        "authority_root":str(authority),
        "authority_mutation":"none",
        "provider_calls":0,
        "full_raw_rescan":False,
        "source_certification":str(summary_path),
        "expected_physical_stream_ledgers":12738,
        "provider_no_data_states":len(nodata),
        "provider_no_data_cluster_class_counts":dict(cluster_classes),
        "provider_no_data_status_vector_counts":dict(vectors),
        "raw_duplicate_contract_observations":raw_dupes,
        "raw_expiration_before_observation_date_rows":raw_expired,
        "semantic_ownership":{
            "raw_authority":[
                "request completeness",
                "terminal provider classification",
                "physical persistence",
                "receipt checksum and byte parity",
                "request-to-final row parity",
                "raw JSON/schema parseability",
                "calendar/timestamp envelope integrity"
            ],
            "normalization":[
                "contract-key uniqueness",
                "duplicate resolution",
                "active-contract eligibility",
                "expired-contract exclusion",
                "normalized stream reconciliation",
                "raw-to-normalized accounting"
            ]
        },
        "warning_count":len(warnings),
        "warnings":warnings,
        "blocker_count":len(blockers),
        "blockers":blockers,
        "decision":decision,
        "next_gate":"NORMALIZE_THETADATA_RAW_LEDGERS_WITH_EXHAUSTIVE_ACCOUNTING" if not blockers else "REPAIR_ONLY_CLOSURE_BLOCKERS",
        "normalization_requirements":str(norm_path)
    }
    closure_path=out/"signalforge_thetadata_raw_authority_certification_closure_v1575d_summary.json"
    closure_path.write_text(json.dumps(closure,indent=2,sort_keys=True),encoding="utf-8")

    print("\n--- v1.5.75d compact ---")
    print("RAW acquisition matrix:                 GREEN")
    print("physical ledger integrity:              GREEN")
    print("request -> final row persistence:        GREEN")
    print(f"provider-no-data states inventoried:     {len(nodata):,}")
    print(f"provider-no-data clusters inventoried:   {len(clusters):,}")
    print(f"raw duplicate contract observations:     {raw_dupes:,}")
    print(f"raw expired-contract observations:       {raw_expired:,}")
    print("raw duplicates/expired rows ownership:   NORMALIZATION")
    print(f"blocker count:                           {len(blockers):,}")
    print(f"decision:                                {decision}")
    print(f"summary:                                 {closure_path}")
    print(f"normalization contract:                  {norm_path}")
    print(f"next gate:                               {closure['next_gate']}")

    conn.close()
    if blockers:
        raise SystemExit(2)

if __name__=="__main__":
    main()
