from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.137"

SUMMARY_REL = Path(
    "artifacts/current_run/04_mark_to_market_repricing_kernel_v1137/"
    "market_anchored_repricing_canary_summary_v1137.json"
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
        raise RuntimeError(f"missing repricing canary summary: {summary_path}")

    summary = read_json(summary_path)
    if summary.get("decision") != "MARKET_ANCHORED_MARK_TO_MARKET_REPRICING_KERNEL_PROVEN":
        raise RuntimeError("repricing canary is not accepted")

    wd = repo / WORKFLOW_DIR_REL
    workflow_path = wd / "signalforge_current_workflow.json"
    status_path = wd / "signalforge_current_stage_status.json"
    prov_path = wd / "signalforge_current_provenance_manifest.json"
    readme_path = wd / "README.md"
    lock_path = wd / "CURRENT_WORKFLOW.lock.json"

    for p in (workflow_path, status_path, prov_path, readme_path):
        if not p.is_file():
            raise RuntimeError(f"missing workflow/current control file: {p}")

    workflow = read_json(workflow_path)
    status = read_json(status_path)
    prov = read_json(prov_path)

    # Backup control files before stage acceptance.
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = wd / "_history" / stamp
    backup.mkdir(parents=True, exist_ok=True)
    for p in (workflow_path, status_path, prov_path, readme_path, lock_path):
        if p.is_file():
            shutil.copy2(p, backup / p.name)

    found = False
    for rec in status.get("stages") or []:
        if rec.get("stage_id") == "04h_mark_to_market_pricer":
            rec["status"] = "COMPLETE_ACCEPTED_CANARY"
            rec["accepted_evidence_present"] = True
            rec["notes"] = [
                "Market-anchored mark-to-market repricing kernel v1.0.137 proven.",
                "Current physical mid is the baseline anchor.",
                "BSM is used as a deterministic change kernel, not asserted market truth.",
                "Post-expiration valuation returns settlement-required rather than fabricating a mark.",
                "Production rate/dividend/surface/scenario policies remain downstream work.",
            ]
            found = True
            break
    if not found:
        raise RuntimeError("04h_mark_to_market_pricer not found in stage status")

    status["active_next_stage_id"] = "04i_forecast_scenario_model"
    status["active_next_action"] = (
        "Build explicit forecast-conditioned scenario model canary with multi-time support."
    )

    stage_found = False
    for rec in prov.get("stages") or []:
        if rec.get("stage_id") == "04h_mark_to_market_pricer":
            rec["status"] = "COMPLETE_ACCEPTED_CANARY"
            rec["explicit_artifacts"] = [
                info(
                    repo,
                    "artifacts/current_run/04_mark_to_market_repricing_kernel_v1137/"
                    "market_anchored_repricing_contract_v1137.json",
                ),
                info(
                    repo,
                    "artifacts/current_run/04_mark_to_market_repricing_kernel_v1137/"
                    "market_anchored_repricing_canary_summary_v1137.json",
                ),
                info(
                    repo,
                    "artifacts/current_run/04_mark_to_market_repricing_kernel_v1137/"
                    "market_anchored_repricing_canary_leg_rows_v1137.jsonl",
                ),
                info(
                    repo,
                    "artifacts/current_run/04_mark_to_market_repricing_kernel_v1137/"
                    "market_anchored_repricing_canary_structure_rows_v1137.jsonl",
                ),
            ]
            rec["creator_scripts_found"] = [
                info(
                    repo,
                    "tools/workflow/construction/"
                    "run_market_anchored_repricing_canary_v1137.py",
                ),
                info(
                    repo,
                    "tools/workflow/construction/"
                    "run_market_anchored_repricing_canary_v1137.ps1",
                ),
                info(
                    repo,
                    "src/signalforge/engines/valuation/"
                    "market_anchored_option_repricing_v100.py",
                ),
            ]
            rec["notes"] = [
                "Accepted v1.0.137 mark-to-market repricing canary.",
                "The repricer remains an internal Construction/Search valuation capability.",
            ]
            stage_found = True
            break
    if not stage_found:
        raise RuntimeError("04h_mark_to_market_pricer not found in provenance manifest")

    # Machine workflow: update implementation sequence only; locked architecture unchanged.
    seq = workflow.get("implementation_sequence") or []
    new_seq = []
    for item in seq:
        if "ACTIVE NEXT: build forecast-horizon mark-to-market repricing kernel canary" in item:
            new_seq.append(
                "COMPLETED: market-anchored forecast-horizon mark-to-market repricing kernel canary"
            )
            new_seq.append(
                "ACTIVE NEXT: build explicit forecast-conditioned scenario model with multi-time support"
            )
        elif item == "THEN: build explicit forecast-conditioned scenario model":
            continue
        else:
            new_seq.append(item)
    workflow["implementation_sequence"] = new_seq

    write_json(workflow_path, workflow)
    write_json(status_path, status)
    write_json(prov_path, prov)

    readme = readme_path.read_text(encoding="utf-8")
    readme = readme.replace(
        "**Active next implementation:** build the forecast-horizon mark-to-market\n"
        "repricing kernel canary.",
        "**Completed:** market-anchored mark-to-market repricing kernel canary.\n\n"
        "**Active next implementation:** build the explicit forecast-conditioned\n"
        "scenario model canary with multi-time support.",
    )
    readme = readme.replace(
        "`04h_mark_to_market_pricer`\n\nBuild a forecast-horizon mark-to-market repricing kernel canary.",
        "`04i_forecast_scenario_model`\n\nBuild an explicit forecast-conditioned scenario model canary with multi-time support.",
    )
    readme_path.write_text(readme, encoding="utf-8")

    # Regenerate lock.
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

    result_path = wd / "workflow_current_stage04h_acceptance_v1137.json"
    write_json(
        result_path,
        {
            "artifact_type": "signalforge_current_workflow_stage_acceptance",
            "runtime_version": VERSION,
            "accepted_stage_id": "04h_mark_to_market_pricer",
            "accepted_decision": summary["decision"],
            "next_stage_id": "04i_forecast_scenario_model",
            "workflow_backup": str(backup),
            "is_ready": True,
            "decision": "CURRENT_WORKFLOW_UPDATED_FOR_STAGE_04H",
        },
    )

    print("--- workflow/current stage 04h acceptance v1.0.137 ---")
    print("accepted stage:               04h_mark_to_market_pricer")
    print("status:                       COMPLETE_ACCEPTED_CANARY")
    print("next stage:                   04i_forecast_scenario_model")
    print("Execution/Fill:               STILL REQUIRED / NOT ABANDONED")
    print("Strategy Family Eligibility:  NOT USED")
    print(f"workflow backup:              {backup}")
    print()
    print("--- compact result ---")
    print("is_ready:                     True")
    print("decision:                     CURRENT_WORKFLOW_UPDATED_FOR_STAGE_04H")
    print(f"result:                        {result_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
