from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.141"
SUMMARY_REL = Path(
    "artifacts/current_run/04_structure_valuation_v1141/"
    "structure_valuation_summary_v1141.json"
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
        raise RuntimeError(f"missing v1.0.141 summary: {summary_path}")

    summary = read_json(summary_path)
    if summary.get("decision") != "MULTI_TIME_STRUCTURE_VALUATION_PLUMBING_PROVEN":
        raise RuntimeError("v1.0.141 valuation repair not accepted")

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

    if status.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active next stage is not 04j")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = wd / "_history" / stamp
    backup.mkdir(parents=True, exist_ok=True)
    for p in (workflow_path, status_path, prov_path, readme_path, decisions_path, lock_path):
        if p.is_file():
            shutil.copy2(p, backup / p.name)

    for rec in status.get("stages") or []:
        if rec.get("stage_id") == "04j_structure_valuation":
            rec["status"] = "ACTIVE_REFINEMENT_AFTER_ACCEPTED_CANARY"
            rec["accepted_evidence_present"] = True
            rec["notes"] = [
                "v1.0.141 proved multi-time structure valuation plumbing on all 20 Construction canary structures.",
                "v1.0.140 request.spot requirement was an adapter defect; current option-chain leg underlying price is the spot authority.",
                "Early-expiry legs settle on scenario path expiration spots.",
                "Surviving legs use accepted market-anchored horizon repricing.",
                "IV-level change is applied additively to current contract IV.",
                "Skew and term-structure coordinates remain carried but not yet bound to contract-specific IV.",
                "Stage remains active until surface binding refinement is proven.",
            ]
            break
    else:
        raise RuntimeError("04j stage missing")

    status["active_next_stage_id"] = "04j_structure_valuation"
    status["active_next_substage_id"] = "04j_surface_binding"
    status["active_next_action"] = (
        "Bind skew and term-structure Forecast coordinates to contract-specific scenario IV "
        "without changing accepted multi-time valuation mechanics."
    )

    for rec in prov.get("stages") or []:
        if rec.get("stage_id") == "04j_structure_valuation":
            rec["status"] = "ACTIVE_REFINEMENT_AFTER_ACCEPTED_CANARY"
            rec["explicit_artifacts"] = [
                info(repo, "artifacts/current_run/04_structure_valuation_v1141/structure_valuation_contract_v1141.json"),
                info(repo, "artifacts/current_run/04_structure_valuation_v1141/structure_valuation_summary_v1141.json"),
                info(repo, "artifacts/current_run/04_structure_valuation_v1141/structure_spot_authority_inventory_v1141.jsonl"),
                info(repo, "artifacts/current_run/04_structure_valuation_v1141/structure_scenario_valuations_v1141.jsonl"),
                info(repo, "artifacts/current_run/04_structure_valuation_v1141/structure_valuation_metrics_v1141.jsonl"),
            ]
            rec["creator_scripts_found"] = [
                info(repo, "src/signalforge/engines/valuation/forecast_conditioned_structure_valuation_v100.py"),
                info(repo, "tools/workflow/construction/run_structure_valuation_spot_authority_repair_v1141.py"),
                info(repo, "tools/workflow/construction/run_structure_valuation_spot_authority_repair_v1141.ps1"),
            ]
            rec["notes"] = [
                "Accepted v1.0.141 valuation plumbing repair.",
                "Current option-chain leg underlying price is locked as primary structure spot authority.",
                "04j remains active for skew/term IV surface binding.",
            ]
            break
    else:
        raise RuntimeError("04j provenance stage missing")

    seq = workflow.get("implementation_sequence") or []
    rewritten = []
    replaced = False
    for item in seq:
        if item == "ACTIVE NEXT: build forecast-conditioned multi-time structure valuation canary":
            rewritten.append("COMPLETED CANARY: multi-time structure valuation plumbing v1.0.141")
            rewritten.append(
                "ACTIVE 04j REFINEMENT: bind skew and term-structure coordinates to contract-specific scenario IV"
            )
            replaced = True
        else:
            rewritten.append(item)

    if not replaced and not any("ACTIVE 04j REFINEMENT" in x for x in rewritten):
        rewritten.append("COMPLETED CANARY: multi-time structure valuation plumbing v1.0.141")
        rewritten.append(
            "ACTIVE 04j REFINEMENT: bind skew and term-structure coordinates to contract-specific scenario IV"
        )

    workflow["implementation_sequence"] = rewritten

    write_json(workflow_path, workflow)
    write_json(status_path, status)
    write_json(prov_path, prov)

    readme = readme_path.read_text(encoding="utf-8")
    readme = readme.replace(
        "**Active next implementation:** build the forecast-conditioned multi-time\nstructure valuation canary.",
        "**04j canary accepted:** multi-time structure valuation plumbing v1.0.141.\n\n"
        "**Active 04j refinement:** bind skew and term-structure Forecast coordinates\n"
        "to contract-specific scenario IV before candidate retention.",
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

    result_path = wd / "workflow_current_stage04j_canary_acceptance_v1141.json"
    write_json(
        result_path,
        {
            "artifact_type": "signalforge_current_workflow_stage_acceptance",
            "runtime_version": VERSION,
            "accepted_stage_id": "04j_structure_valuation",
            "accepted_substage": "multi_time_valuation_plumbing",
            "stage_completion": False,
            "next_substage_id": "04j_surface_binding",
            "workflow_backup": str(backup),
            "is_ready": True,
            "decision": "CURRENT_WORKFLOW_UPDATED_FOR_STAGE_04J_CANARY_V1141",
        },
    )

    print("--- workflow/current stage 04j canary acceptance v1.0.141 ---")
    print("stage:                        04j_structure_valuation")
    print("status:                       ACTIVE_REFINEMENT_AFTER_ACCEPTED_CANARY")
    print("accepted canary:              multi-time valuation plumbing v1.0.141")
    print("next substage:                04j_surface_binding")
    print("04j fully complete:           False")
    print("Execution/Fill:               STILL REQUIRED / NOT ABANDONED")
    print("historical expectancy:        calibration/evidence sidecar")
    print("Strategy Family Eligibility:  NOT USED")
    print(f"workflow backup:              {backup}")
    print()
    print("--- compact result ---")
    print("is_ready:                     True")
    print("decision:                     CURRENT_WORKFLOW_UPDATED_FOR_STAGE_04J_CANARY_V1141")
    print(f"result:                        {result_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
