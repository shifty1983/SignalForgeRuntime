from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tools.workflow.historical_replay import canonical_full_range_historical_decision_data_orchestrator_v100 as orchestrator

ROOT = orchestrator.ROOT
OUT = ROOT / os.environ.get("SIGNALFORGE_BENCHMARK_OUT", "artifacts/current_run/221_benchmark_full_range_stage18_v100")
REGISTRY_BASE = ROOT / "artifacts/current_run/140_restore_historical_pdf_multiplier_authority_binding_v100/historical_pdf_authority_successor_registry_v100.jsonl"
REGISTRY_OLDER = ROOT / "artifacts/current_run/157_expanded_canary_valuation_inputs_v100/historical_pdf_authority_extended_registry_v101.jsonl"
REGISTRY_EXTENSION = ROOT / "artifacts/current_run/205_import_iwn_kbe_standard_root_multiplier_authority_v100/iwn_kbe_registry_extension.jsonl"
REGISTRY_2021 = ROOT / "artifacts/current_run/221_benchmark_full_range_stage18_v100/merged_multiplier_registry.jsonl"
REGISTRY = OUT / "merged_multiplier_registry.jsonl"
DATES = os.environ.get("SIGNALFORGE_BENCHMARK_DATES", "2021-08-03,2022-06-15,2023-06-15,2024-06-24,2025-01-21,2026-07-10,2026-08-21").split(",")
MODE = os.environ.get("SIGNALFORGE_STAGE13_18_MODE", "FILE_MEDIATED")


def run_one(day: str) -> dict:
    index = json.loads(orchestrator.SOURCE_INDEX.read_text(encoding="utf-8"))
    manifest = next(item for item in index["manifests"] if item["decision_date"] == day)
    root = OUT / day
    started = time.perf_counter()
    result = orchestrator.run_historical_decision_date(
        day, ROOT / manifest["path"], root, REGISTRY, execute=True, max_stage=18, stage13_18_execution_mode=MODE
    )
    result["elapsed_seconds"] = round(time.perf_counter() - started, 3)
    result["stage13_18_execution_mode"] = MODE
    (OUT / f"{day}.json").write_text(json.dumps(result, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    return result


def prepare_registry() -> None:
    rows = {}
    for path in (REGISTRY_BASE, REGISTRY_OLDER, REGISTRY_2021, REGISTRY_EXTENSION):
        for line in path.open("r", encoding="utf-8-sig"):
            if line.strip():
                row = json.loads(line)
                key = row.get("contract_key") or row.get("contract_identifier")
                rows[str(key)] = row
    REGISTRY.write_text("".join(json.dumps(rows[k], sort_keys=True) + "\n" for k in sorted(rows)), encoding="utf-8")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    prepare_registry()
    summary = []
    for day in DATES:
        target = OUT / day / "18_FINAL_HISTORICAL_DECISION_ARTIFACT.COMPLETE.json"
        if target.exists():
            result = json.loads((OUT / f"{day}.json").read_text(encoding="utf-8"))
        else:
            result = run_one(day)
        summary.append({"date": day, "status": result.get("status"), "elapsed_seconds": result.get("elapsed_seconds"), "final": result.get("final")})
    (OUT / "benchmark_summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    print(json.dumps(summary, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
