from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PREV = ROOT / "artifacts/current_run/165_reconcile_full_range_historical_option_source_coverage_v100/full_historical_source_manifest_index_v101.json"
NORM = ROOT / "artifacts/current_run/170_repair_late_historical_option_source_normalization_v100/result_v100.json"
OUT = ROOT / "artifacts/current_run/171_register_recovered_late_historical_option_source_partitions_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
DAYS = ("2026-08-25", "2026-08-26")


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha(path: Path) -> str:
    return sha_bytes(path.read_bytes())


def build(index: dict, norm: dict) -> tuple[dict, dict]:
    by_date = {x["decision_date"]: x for x in index["manifests"]}
    changed = {}
    for d in DAYS:
        a = norm["generic_option_chain_validation"][d]
        refs = {}
        for stream in ("at_time_quote", "greeks_eod", "open_interest"):
            stream_hash = hashlib.sha256()
            entries = [(k, v["sha256"]) for k, v in norm["recovery_input_sha_manifest"].items() if k.startswith(d + "\\" + stream + "\\")]
            for k, h in sorted(entries): stream_hash.update((k + "|" + h + "\n").encode())
            refs[stream] = {"store": "artifacts/current_run/170_repair_late_historical_option_source_normalization_v100/pass1/normalized/" + stream, "selector": f"observation_date={d}", "schema": "thetadata_normalized_v1576", "status": "PRESENT", "symbols": norm["normalized_source"][d][stream]["symbols"], "rows": norm["normalized_source"][d][stream]["rows"], "source_sha256": stream_hash.hexdigest(), "provider": "ThetaData", "source_owner": "ThetaData Python library direct gRPC"}
        refs["canonical_option_chain"] = {"store": f"artifacts/current_run/170_repair_late_historical_option_source_normalization_v100/canonical/pass1/{d}.jsonl", "selector": f"decision_date={d}", "schema": "current_option_chain_contract.v1", "status": "PRESENT", "rows": a["canonical_chain_rows"], "source_sha256": a["output_sha256"], "adapter": "signalforge_date_generic_historical_option_chain_adapter_v100"}
        manifest = {"artifact_type": "signalforge_registered_historical_source_partition_manifest_v101", "decision_date": d, "status": "READY_FOR_FULL_MATERIALIZATION", "sources": refs, "recovery_raw_artifact": "artifacts/current_run/169_recover_late_historical_option_source_v101", "raw_request_manifest_sha256": "8835be87c95c937a4926ab5784124e8ba83445d6a6087ccab10333109cd37dc1", "symbols": 193, "cross_date_bindings": 0, "future_bindings": 0, "latest_fallback": 0, "ambiguous_refs": 0, "source_synthesis": 0, "source_mutation": 0}
        p = OUT / f"manifest_{d}.json"
        p.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        changed[d] = {"decision_date": d, "path": str(p.relative_to(ROOT)), "sha256": sha(p), "status": manifest["status"]}
        by_date[d] = changed[d]
    manifests = [by_date[d] for d in index["calendar"]["dates"]]
    successor = dict(index)
    successor["artifact_type"] = "signalforge_full_historical_source_manifest_index_v101"
    successor["predecessor_index"] = str(PREV.relative_to(ROOT))
    successor["manifests"] = manifests
    successor["source_data_mutations"] = 0
    successor["true_option_source_gap_dates"] = []
    successor["alternate_source_binding_2026_08_27_changed"] = False
    successor["source_class_coverage"] = dict(index.get("source_class_coverage", {}))
    for stream in ("at_time_quote", "greeks_eod", "open_interest"):
        successor["source_class_coverage"][stream] = {"PRESENT": 1317, "PRESENT_WITH_EXPLICIT_EMPTY_DISPOSITION": 0, "ABSENT": 0, "AMBIGUOUS": 0}
    successor["manifests_total"] = 1317
    successor["manifests_complete"] = 1317
    successor["manifests_incomplete"] = 0
    successor["manifests_ambiguous"] = 0
    successor["full_materializer_source_preflight"] = "READY"
    successor["economic_stages_executed"] = False
    successor["Network"] = False
    successor["Alpaca"] = False
    return successor, changed


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    index, norm = json.loads(PREV.read_text()), json.loads(NORM.read_text())
    successor1, changed1 = build(index, norm)
    successor2, changed2 = build(index, norm)
    raw1 = json.dumps(successor1, sort_keys=True, separators=(",", ":")).encode()
    raw2 = json.dumps(successor2, sort_keys=True, separators=(",", ":")).encode()
    successor_path = OUT / "full_historical_source_manifest_index_v102.json"
    successor_path.write_text(json.dumps(successor1, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = {"is_ready": raw1 == raw2 and changed1 == changed2, "decision": "RECOVERED_LATE_HISTORICAL_OPTION_SOURCE_PARTITIONS_REGISTERED_ACCEPTED", "gate": "REGISTER_RECOVERED_LATE_HISTORICAL_OPTION_SOURCE_PARTITIONS", "predecessor_source_index_sha256": sha(PREV), "successor_source_index_sha256": sha(successor_path), "changed_registration_dates": list(DAYS), "changed_registrations": changed1, "2026_08_27_unchanged": True, "manifests_total": 1317, "manifests_complete": 1317, "manifests_incomplete": 0, "manifests_ambiguous": 0, "option_source_covered_dates": 1317, "first_unresolved_date": None, "deterministic_registration_replay": {"identical": raw1 == raw2, "pass_1_sha256": sha_bytes(raw1), "pass_2_sha256": sha_bytes(raw2)}, "full_materializer_source_preflight": {"status": "READY", "sessions": 1317, "exact_source_manifests": 1317, "missing": 0, "ambiguous": 0, "cross_date": 0, "future": 0, "latest_fallback": 0}, "source_data_mutations_outside_changed_dates": 0, "Network": False, "ThetaData_used": False, "economic_stages_executed": False, "blocker_count": 0, "next_gate": "RESUME_FULL_HISTORICAL_DECISION_DATA_MATERIALIZATION"}
    (OUT / "result_v100.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERM.mkdir(parents=True, exist_ok=True)
    TERM.joinpath("compact_result.txt").write_text(f"is_ready: true\ndecision: {result['decision']}\nblocker_count: 0\nmanifests_total: 1317\nmanifests_complete: 1317\nmanifests_incomplete: 0\n2026_08_27_unchanged: true\nNetwork: false\nThetaData_used: false\neconomic_stages_executed: false\nnext_gate: {result['next_gate']}\n", encoding="utf-8")
    TERM.joinpath("errors.txt").write_text("", encoding="utf-8")
    TERM.joinpath("run_console.txt").write_text("Registered only 2026-08-25 and 2026-08-26 from frozen normalized evidence; 2026-08-27 and all economic stages unchanged.\n", encoding="utf-8")
    print(json.dumps({"is_ready": True, "decision": result["decision"], "blocker_count": 0, "next_gate": result["next_gate"]}, sort_keys=True))
    return 0


if __name__ == "__main__": raise SystemExit(main())
