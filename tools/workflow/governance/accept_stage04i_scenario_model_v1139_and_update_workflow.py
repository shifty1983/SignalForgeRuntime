from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.139"
SUMMARY_REL = Path(
    "artifacts/current_run/04_forecast_conditioned_scenario_model_v1139/"
    "forecast_conditioned_scenario_model_summary_v1139.json"
)
WORKFLOW_DIR_REL = Path("workflow/current")


def read_json(path: Path) -> dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"expected object: {path}")
    return obj


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def info(repo: Path, rel: str) -> dict[str, Any]:
    p = repo / rel
    return {
        "relative_path": rel.replace("\\", "/"),
        "exists": p.is_file(),
        "size_bytes": p.stat().st_size if p.is_file() else None,
        "sha256": sha256(p) if p.is_file() else None,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    summary_path = repo / SUMMARY_REL
    if not summary_path.is_file():
        raise RuntimeError(f"missing v1.0.139 summary: {summary_path}")

    summary = read_json(summary_path)
    if summary.get("decision") != "FORECAST_CONDITIONED_MULTI_TIME_SCENARIO_MODEL_PROVEN":
        raise RuntimeError("v1.0.139 scenario model canary is not accepted")

    wd = repo / WORKFLOW_DIR_REL
    workflow_path = wd / "signalforge_current_workflow.json"
    status_path = wd / "signalforge_current_stage_status.json"
    prov_path = wd / "signalforge_current_provenance_manifest.json"
    readme_path = wd / "README.md"
    decisions_path = wd / "DECISIONS.md"
    lock_path = wd / "CURRENT_WORKFLOW.lock.json"

    for p in (workflow_path, status_path, prov_path, readme_path, decisions_path):
        if not p.is_file():
            raise RuntimeError(f"missing workflow current file: {p}")

    workflow = read_json(workflow_path)
    status = read_json(status_path)
    prov = read_json(prov_path)

    if status.get("active_next_stage_id") != "04i_forecast_scenario_model":
        raise RuntimeError("workflow/current active next stage is not 04i")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = wd / "_history" / stamp
    backup.mkdir(parents=True, exist_ok=True)
    for p in (workflow_path, status_path, prov_path, readme_path, decisions_path, lock_path):
        if p.is_file():
            shutil.copy2(p, backup / p.name)

    for rec in status.get("stages") or []:
        if rec.get("stage_id") == "04i_forecast_scenario_model":
            rec["status"] = "COMPLETE_ACCEPTED_CANARY"
            rec["accepted_evidence_present"] = True
            rec["notes"] = [
                "Forecast-conditioned multi-time scenario model v1.0.139 accepted.",
                "Six-node discrete maximum-entropy distribution.",
                "Hard constraints: sum(prob)=1, P(up)=probability_up, E[return]=expected_return.",
                "expected_absolute_move is support geometry only, not E[abs(return)].",
                "Multi-time paths include option expirations before the forecast horizon.",
                "Contract-level skew/term IV surface binding remains part of structure valuation.",
            ]
            break
    else:
        raise RuntimeError("04i stage missing")

    status["active_next_stage_id"] = "04j_structure_valuation"
    status["active_next_action"] = (
        "Build forecast-conditioned multi-time structure valuation canary using "
        "the accepted scenario model and market-anchored repricer."
    )

    for rec in prov.get("stages") or []:
        if rec.get("stage_id") == "04i_forecast_scenario_model":
            rec["status"] = "COMPLETE_ACCEPTED_CANARY"
            rec["explicit_artifacts"] = [
                info(
                    repo,
                    "artifacts/current_run/04_forecast_conditioned_scenario_model_v1139/"
                    "forecast_conditioned_scenario_contract_v1139.json",
                ),
                info(
                    repo,
                    "artifacts/current_run/04_forecast_conditioned_scenario_model_v1139/"
                    "forecast_conditioned_scenario_model_summary_v1139.json",
                ),
                info(
                    repo,
                    "artifacts/current_run/04_forecast_conditioned_scenario_model_v1139/"
                    "forecast_conditioned_scenario_distributions_v1139.jsonl",
                ),
                info(
                    repo,
                    "artifacts/current_run/04_forecast_conditioned_scenario_model_v1139/"
                    "construction_canary_multi_time_scenario_paths_v1139.jsonl",
                ),
            ]
            rec["creator_scripts_found"] = [
                info(
                    repo,
                    "src/signalforge/engines/valuation/"
                    "forecast_conditioned_scenarios_v100.py",
                ),
                info(
                    repo,
                    "tools/workflow/construction/"
                    "run_forecast_conditioned_scenario_model_canary_v1139.py",
                ),
                info(
                    repo,
                    "tools/workflow/construction/"
                    "run_forecast_conditioned_scenario_model_canary_v1139.ps1",
                ),
            ]
            rec["notes"] = [
                "Accepted v1.0.139 forecast-conditioned multi-time scenario model canary.",
                "No Gaussian assumption and no historical expectancy live ranking.",
            ]
            break
    else:
        raise RuntimeError("04i provenance stage missing")

    seq = workflow.get("implementation_sequence") or []
    rewritten = []
    for item in seq:
        if item == "ACTIVE NEXT: build explicit forecast-conditioned scenario model with multi-time support":
            rewritten.append(
                "COMPLETED: forecast-conditioned multi-time scenario model canary v1.0.139"
            )
            rewritten.append(
                "ACTIVE NEXT: build forecast-conditioned multi-time structure valuation canary"
            )
        elif item == "THEN: build multi-time structure valuation and metrics":
            continue
        else:
            rewritten.append(item)
    workflow["implementation_sequence"] = rewritten

    write_json(workflow_path, workflow)
    write_json(status_path, status)
    write_json(prov_path, prov)

    readme = readme_path.read_text(encoding="utf-8")
    readme = readme.replace(
        "**Active next implementation:** build the explicit forecast-conditioned\n"
        "scenario model canary with multi-time support.",
        "**Completed:** forecast-conditioned multi-time scenario model canary v1.0.139.\n\n"
        "**Active next implementation:** build the forecast-conditioned multi-time\n"
        "structure valuation canary.",
    )
    readme_path.write_text(readme, encoding="utf-8")

    lock_files = {}
    for name in (
        "README.md",
        "DECISIONS.md",
        "signalforge_current_workflow.json",
        "signalforge_current_stage_status.json",
        "signalforge_current_provenance_manifest.json",
    ):
        p = wd / name
        lock_files[name] = {
            "sha256": sha256(p),
            "size_bytes": p.stat().st_size,
        }

    write_json(
        lock_path,
        {
            "artifact_type": "signalforge_current_workflow_lock",
            "runtime_version": VERSION,
            "generated_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "files": lock_files,
        },
    )

    result_path = wd / "workflow_current_stage04i_acceptance_v1139.json"
    write_json(
        result_path,
        {
            "artifact_type": "signalforge_current_workflow_stage_acceptance",
            "runtime_version": VERSION,
            "accepted_stage_id": "04i_forecast_scenario_model",
            "accepted_decision": summary["decision"],
            "next_stage_id": "04j_structure_valuation",
            "workflow_backup": str(backup),
            "is_ready": True,
            "decision": "CURRENT_WORKFLOW_UPDATED_FOR_STAGE_04I_V1139",
        },
    )

    print("--- workflow/current stage 04i acceptance v1.0.139 ---")
    print("accepted stage:               04i_forecast_scenario_model")
    print("status:                       COMPLETE_ACCEPTED_CANARY")
    print("accepted canary:              v1.0.139")
    print("next stage:                   04j_structure_valuation")
    print("Execution/Fill:               STILL REQUIRED / NOT ABANDONED")
    print("historical expectancy:        calibration/evidence sidecar")
    print("Strategy Family Eligibility:  NOT USED")
    print(f"workflow backup:              {backup}")
    print()
    print("--- compact result ---")
    print("is_ready:                     True")
    print("decision:                     CURRENT_WORKFLOW_UPDATED_FOR_STAGE_04I_V1139")
    print(f"result:                        {result_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
