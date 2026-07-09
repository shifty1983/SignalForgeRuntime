from __future__ import annotations

import json
from pathlib import Path


OUT = Path("artifacts/stage40d4c_canonical_core_ownership_closure")

D4 = Path("artifacts/stage40d4_canonical_core_ownership_audit/signalforge_stage40d4_canonical_core_ownership_audit_summary.json")
D4A = Path("artifacts/stage40d4a_legacy_rulebook_reference_classification/signalforge_stage40d4a_legacy_rulebook_reference_classification_summary.json")
D4B = Path("artifacts/stage40d4b_migrated_workflow_manifest_legacy_cleanup/signalforge_stage40d4b_migrated_workflow_manifest_legacy_cleanup_summary.json")


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)

    d4 = load(D4)
    d4a = load(D4A)
    d4b = load(D4B)

    production_ready = (
        d4.get("production_blocker_count") == 0
        and d4.get("deferred_blocker_count") == 0
        and d4.get("production_ready_stage_count") == d4.get("production_stage_count")
        and d4.get("deferred_ready_stage_count") == d4.get("deferred_stage_count")
    )

    legacy_clean = (
        d4a.get("blocking_reference_count") == 0
        and d4b.get("is_ready") is True
    )

    is_ready = production_ready and legacy_clean

    summary = {
        "adapter_type": "stage40d4c_canonical_core_ownership_closure_builder",
        "artifact_type": "signalforge_stage40d4c_canonical_core_ownership_closure",
        "contract": "stage40d4c_canonical_core_ownership_closure",
        "is_ready": is_ready,
        "closure_state": "canonical_core_ownership_closed" if is_ready else "canonical_core_ownership_closure_blocked",
        "canonical_root": d4.get("canonical_root"),
        "production_stage_count": d4.get("production_stage_count"),
        "production_ready_stage_count": d4.get("production_ready_stage_count"),
        "deferred_stage_count": d4.get("deferred_stage_count"),
        "deferred_ready_stage_count": d4.get("deferred_ready_stage_count"),
        "production_blocker_count": d4.get("production_blocker_count"),
        "deferred_blocker_count": d4.get("deferred_blocker_count"),
        "legacy_blocking_reference_count": d4a.get("blocking_reference_count"),
        "legacy_benign_reference_count": d4a.get("benign_reference_count"),
        "manifest_cleanup_ready": d4b.get("is_ready"),
        "manifest_cleanup_target": d4b.get("target_path"),
        "decision": (
            "canonical artifacts are complete; promoted core ownership verified; deferred historical/accounting stages accepted; legacy v3_2_2 is excluded and not referenced by production workflow"
            if is_ready
            else "closure blocked; inspect component summaries"
        ),
        "component_summaries": {
            "stage40d4": str(D4),
            "stage40d4a": str(D4A),
            "stage40d4b": str(D4B),
        },
        "paths": {
            "summary_path": "artifacts/stage40d4c_canonical_core_ownership_closure/signalforge_stage40d4c_canonical_core_ownership_closure_summary.json"
        },
    }

    (OUT / "signalforge_stage40d4c_canonical_core_ownership_closure_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2, sort_keys=True))

    return 0 if is_ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
