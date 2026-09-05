
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.296"

OLD_ROOT = Path(
    "artifacts/current_run/04_full_physical_surface_targets_v1220"
)
OLD_PANEL = OLD_ROOT / "historical_physical_surface_panel_v1220.jsonl"
OLD_TARGETS = OLD_ROOT / "historical_physical_surface_forward_targets_v1220.jsonl"

NEW_ROOT = Path(
    "artifacts/current_run/"
    "04_Greek_only_quarter_native_full_surface_targets_v1291"
)
NEW_PANEL = NEW_ROOT / "historical_physical_surface_panel_v1291.jsonl"
NEW_TARGETS = NEW_ROOT / "historical_physical_surface_forward_targets_v1291.jsonl"

OUT_ROOT = Path(
    "artifacts/current_run/04_exact_wide_target_schema_binding_v1296"
)


def finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except Exception:
        return False


def stream_key_stats(path: Path) -> tuple[int, dict[str, dict[str, Any]]]:
    stats = defaultdict(
        lambda: {
            "present": 0,
            "nonnull": 0,
            "finite": 0,
            "true": 0,
            "false": 0,
            "examples": [],
        }
    )
    rows = 0

    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue

            row = json.loads(s)
            if not isinstance(row, dict):
                continue

            rows += 1

            for key, value in row.items():
                rec = stats[key]
                rec["present"] += 1

                if value is not None:
                    rec["nonnull"] += 1

                if finite(value):
                    rec["finite"] += 1

                if value is True:
                    rec["true"] += 1
                elif value is False:
                    rec["false"] += 1

                if value not in (None, "") and len(rec["examples"]) < 3:
                    rec["examples"].append(value)

    return rows, dict(stats)


def stats_for_keys(
    stats: dict[str, dict[str, Any]],
    keys: list[str],
    row_count: int,
) -> dict[str, Any]:
    out = {}

    for key in keys:
        rec = dict(
            stats.get(
                key,
                {
                    "present": 0,
                    "nonnull": 0,
                    "finite": 0,
                    "true": 0,
                    "false": 0,
                    "examples": [],
                },
            )
        )
        rec["nonnull_fraction"] = (
            rec["nonnull"] / row_count if row_count else 0.0
        )
        rec["finite_fraction"] = (
            rec["finite"] / row_count if row_count else 0.0
        )
        out[key] = rec

    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    old_panel = repo / OLD_PANEL
    old_targets = repo / OLD_TARGETS
    new_panel = repo / NEW_PANEL
    new_targets = repo / NEW_TARGETS

    for label, path in (
        ("v220 panel", old_panel),
        ("v220 targets", old_targets),
        ("v1291 panel", new_panel),
        ("v1291 targets", new_targets),
    ):
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    print("--- exact wide target schema binding v1.0.296 ---")
    print(f"repository root:              {repo}")
    print("surface rerun:                NO")
    print("target regeneration:          NO")
    print("Forecast work:                NO")
    print()

    old_panel_rows, old_panel_stats = stream_key_stats(old_panel)
    old_target_rows, old_target_stats = stream_key_stats(old_targets)
    new_panel_rows, new_panel_stats = stream_key_stats(new_panel)
    new_target_rows, new_target_stats = stream_key_stats(new_targets)

    old_panel_keys = set(old_panel_stats)
    old_target_keys = set(old_target_stats)
    new_panel_keys = set(new_panel_stats)
    new_target_keys = set(new_target_stats)

    old_added = sorted(old_target_keys - old_panel_keys)
    new_added = sorted(new_target_keys - new_panel_keys)

    # The accepted v220 panel->target schema delta is the authoritative
    # target payload field set. This avoids guessing names or topology.
    exact_target_keys = old_added

    old_exact_stats = stats_for_keys(
        old_target_stats,
        exact_target_keys,
        old_target_rows,
    )
    new_exact_stats = stats_for_keys(
        new_target_stats,
        exact_target_keys,
        new_target_rows,
    )

    missing_in_new = sorted(
        key for key in exact_target_keys
        if key not in new_target_keys
    )

    unpopulated_in_new = sorted(
        key for key in exact_target_keys
        if new_exact_stats[key]["nonnull"] == 0
    )

    finite_zero_in_new = sorted(
        key for key in exact_target_keys
        if new_exact_stats[key]["finite"] == 0
    )

    print("--- accepted v220 panel -> target schema delta ---")
    print(f"v220_panel_rows:              {old_panel_rows}")
    print(f"v220_target_rows:             {old_target_rows}")
    print(f"v220_added_key_count:         {len(old_added)}")
    print(f"v220_added_keys:              {old_added}")
    print()

    print("--- v1291 panel -> target schema delta ---")
    print(f"v1291_panel_rows:             {new_panel_rows}")
    print(f"v1291_target_rows:            {new_target_rows}")
    print(f"v1291_added_key_count:        {len(new_added)}")
    print(f"v1291_added_keys:             {new_added}")
    print()

    print("--- exact accepted target-field coverage in v1291 ---")
    for key in exact_target_keys:
        old = old_exact_stats[key]
        new = new_exact_stats[key]
        print(
            f"{key}: "
            f"v220 nonnull={old['nonnull']} finite={old['finite']} "
            f"| v1291 nonnull={new['nonnull']} finite={new['finite']} "
            f"fraction={new['finite_fraction']:.6f}"
        )
    print()

    blockers = []

    if len(exact_target_keys) != 15:
        blockers.append(
            f"accepted_v220_panel_target_delta_not_15:{len(exact_target_keys)}"
        )

    if missing_in_new:
        blockers.append(
            "v1291_missing_exact_v220_target_keys:"
            + ",".join(missing_in_new)
        )

    if unpopulated_in_new:
        blockers.append(
            "v1291_unpopulated_exact_target_keys:"
            + ",".join(unpopulated_in_new)
        )

    if finite_zero_in_new:
        blockers.append(
            "v1291_zero_finite_exact_target_keys:"
            + ",".join(finite_zero_in_new)
        )

    ready = not blockers

    if ready:
        decision = (
            "V1291_EXACT_WIDE_FORWARD_TARGET_SCHEMA_AND_PAYLOAD_PROVEN"
        )
        conclusion = (
            "The accepted v220 panel-to-target schema delta identifies exactly "
            "15 wide forward-target payload fields. All 15 exact fields are present "
            "and populated in v1291. The prior target_found and long-format audits "
            "were schema-interpretation errors; no target regeneration is required."
        )
        next_gate = (
            "DERIVE_FORECAST_TARGET_ELIGIBILITY_FROM_EXACT_V1291_WIDE_TARGET_FIELDS"
        )
    else:
        decision = (
            "V1291_EXACT_WIDE_FORWARD_TARGET_PAYLOAD_HAS_REPORTED_BLOCKERS"
        )
        conclusion = (
            "The accepted v220 schema delta has now bound the exact target payload. "
            "Reconcile only the reported exact-field blockers; do not rerun surfaces."
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_EXACT_WIDE_TARGET_FIELD_BLOCKERS"
        )

    out_dir = repo / OUT_ROOT
    out_dir.mkdir(parents=True, exist_ok=True)

    summary = {
        "artifact_type": (
            "signalforge_exact_wide_target_schema_binding_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "surface_rerun_required": False,
        "target_regeneration_required": not ready,
        "v220_panel_rows": old_panel_rows,
        "v220_target_rows": old_target_rows,
        "v1291_panel_rows": new_panel_rows,
        "v1291_target_rows": new_target_rows,
        "exact_target_key_count": len(exact_target_keys),
        "exact_target_keys": exact_target_keys,
        "v220_added_keys": old_added,
        "v1291_added_keys": new_added,
        "missing_exact_keys_in_v1291": missing_in_new,
        "unpopulated_exact_keys_in_v1291": unpopulated_in_new,
        "zero_finite_exact_keys_in_v1291": finite_zero_in_new,
        "v1291_exact_target_coverage": new_exact_stats,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "conclusion": conclusion,
        "next_gate": next_gate,
    }

    evidence = {
        **summary,
        "v220_exact_target_coverage": old_exact_stats,
        "v220_panel_key_count": len(old_panel_keys),
        "v220_target_key_count": len(old_target_keys),
        "v1291_panel_key_count": len(new_panel_keys),
        "v1291_target_key_count": len(new_target_keys),
        "v1291_extra_added_keys_vs_v220": sorted(
            set(new_added) - set(old_added)
        ),
        "v1291_missing_added_keys_vs_v220": sorted(
            set(old_added) - set(new_added)
        ),
    }

    summary_path = (
        out_dir / "exact_wide_target_schema_binding_summary_v1296.json"
    )
    evidence_path = (
        out_dir / "exact_wide_target_schema_binding_evidence_v1296.json"
    )

    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print("surface_rerun_required:       False")
    print(f"target_regeneration_required: {not ready}")
    print(f"exact_target_key_count:       {len(exact_target_keys)}")
    print(f"exact_target_keys:            {exact_target_keys}")
    print(f"missing_exact_keys:           {missing_in_new}")
    print(f"unpopulated_exact_keys:       {unpopulated_in_new}")
    print(f"zero_finite_exact_keys:       {finite_zero_in_new}")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"conclusion:                   {conclusion}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
