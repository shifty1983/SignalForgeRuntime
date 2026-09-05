
from __future__ import annotations

import argparse
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.297"

V220_TARGETS = Path(
    "artifacts/current_run/04_full_physical_surface_targets_v1220/"
    "historical_physical_surface_forward_targets_v1220.jsonl"
)
V1291_TARGETS = Path(
    "artifacts/current_run/"
    "04_Greek_only_quarter_native_full_surface_targets_v1291/"
    "historical_physical_surface_forward_targets_v1291.jsonl"
)
OUT_ROOT = Path(
    "artifacts/current_run/"
    "04_nested_forward_target_contract_binding_v1297"
)


def finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except Exception:
        return False


def walk_leaf_paths(obj: Any, prefix: tuple[str, ...] = ()):
    if isinstance(obj, dict):
        if not obj:
            yield prefix, obj
        else:
            for key, value in obj.items():
                yield from walk_leaf_paths(value, prefix + (str(key),))
    elif isinstance(obj, list):
        if not obj:
            yield prefix + ("[]",), obj
        else:
            for value in obj:
                yield from walk_leaf_paths(value, prefix + ("[]",))
    else:
        yield prefix, obj


def summarize(path: Path) -> dict[str, Any]:
    row_count = 0
    container_present = 0
    root_type_counts = Counter()
    root_key_counts = Counter()
    leaf = defaultdict(
        lambda: {
            "present": 0,
            "nonnull": 0,
            "finite": 0,
            "true": 0,
            "false": 0,
            "types": Counter(),
            "examples": [],
        }
    )

    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            row = json.loads(s)
            if not isinstance(row, dict):
                continue

            row_count += 1

            if "forward_targets" not in row:
                continue

            container_present += 1
            ft = row.get("forward_targets")
            root_type_counts[type(ft).__name__] += 1

            if isinstance(ft, dict):
                for key in ft:
                    root_key_counts[str(key)] += 1

            for p, value in walk_leaf_paths(ft):
                path_text = ".".join(p)
                rec = leaf[path_text]
                rec["present"] += 1

                if value is not None:
                    rec["nonnull"] += 1

                if finite(value):
                    rec["finite"] += 1

                if value is True:
                    rec["true"] += 1
                elif value is False:
                    rec["false"] += 1

                rec["types"][type(value).__name__] += 1

                if value not in (None, "") and len(rec["examples"]) < 3:
                    rec["examples"].append(value)

    leaf_json = {
        p: {
            "present": rec["present"],
            "nonnull": rec["nonnull"],
            "finite": rec["finite"],
            "true": rec["true"],
            "false": rec["false"],
            "types": dict(rec["types"]),
            "examples": rec["examples"],
        }
        for p, rec in leaf.items()
    }

    return {
        "row_count": row_count,
        "container_present": container_present,
        "root_type_counts": dict(root_type_counts),
        "root_key_counts": dict(root_key_counts),
        "leaf_paths": leaf_json,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    old_path = repo / V220_TARGETS
    new_path = repo / V1291_TARGETS

    for label, path in (
        ("v220 targets", old_path),
        ("v1291 targets", new_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    print("--- nested forward-target contract binding v1.0.297 ---")
    print(f"repository root:              {repo}")
    print("surface rerun:                NO")
    print("target regeneration:          NO")
    print("Forecast work:                NO")
    print()

    old = summarize(old_path)
    new = summarize(new_path)

    old_root_keys = set(old["root_key_counts"])
    new_root_keys = set(new["root_key_counts"])
    old_leaf_paths = set(old["leaf_paths"])
    new_leaf_paths = set(new["leaf_paths"])

    missing_root = sorted(old_root_keys - new_root_keys)
    extra_root = sorted(new_root_keys - old_root_keys)
    missing_leaf = sorted(old_leaf_paths - new_leaf_paths)
    extra_leaf = sorted(new_leaf_paths - old_leaf_paths)

    old_tf_paths = sorted(
        p for p in old_leaf_paths if "target_found" in p.lower()
    )
    new_tf_paths = sorted(
        p for p in new_leaf_paths if "target_found" in p.lower()
    )

    old_change_paths = sorted(
        p for p in old_leaf_paths if p.lower().endswith("change")
    )
    new_change_paths = sorted(
        p for p in new_leaf_paths if p.lower().endswith("change")
    )

    old_tf_true = sum(old["leaf_paths"][p]["true"] for p in old_tf_paths)
    new_tf_true = sum(new["leaf_paths"][p]["true"] for p in new_tf_paths)
    old_change_finite = sum(old["leaf_paths"][p]["finite"] for p in old_change_paths)
    new_change_finite = sum(new["leaf_paths"][p]["finite"] for p in new_change_paths)

    print("--- v220 forward_targets root ---")
    print(f"rows:                         {old['row_count']}")
    print(f"container_present:            {old['container_present']}")
    print(f"root_types:                   {old['root_type_counts']}")
    print(f"root_key_count:               {len(old_root_keys)}")
    print(f"root_keys:                    {sorted(old_root_keys)}")
    print()

    print("--- v1291 forward_targets root ---")
    print(f"rows:                         {new['row_count']}")
    print(f"container_present:            {new['container_present']}")
    print(f"root_types:                   {new['root_type_counts']}")
    print(f"root_key_count:               {len(new_root_keys)}")
    print(f"root_keys:                    {sorted(new_root_keys)}")
    print()

    print("--- nested contract parity ---")
    print(f"missing_v220_root_keys:       {missing_root}")
    print(f"extra_v1291_root_keys:        {extra_root}")
    print(f"missing_v220_leaf_paths:      {missing_leaf}")
    print(f"extra_v1291_leaf_paths:       {extra_leaf}")
    print()

    print("--- nested target_found/change coverage ---")
    print(f"v220_target_found_paths:      {old_tf_paths}")
    print(f"v1291_target_found_paths:     {new_tf_paths}")
    print(f"v220_nested_target_found_true:{old_tf_true}")
    print(f"v1291_nested_target_found_true:{new_tf_true}")
    print(f"v220_change_paths:            {old_change_paths}")
    print(f"v1291_change_paths:           {new_change_paths}")
    print(f"v220_nested_change_finite:    {old_change_finite}")
    print(f"v1291_nested_change_finite:   {new_change_finite}")
    print()

    blockers = []

    if missing_root:
        blockers.append(
            "v1291_missing_v220_forward_target_root_keys:" + ",".join(missing_root)
        )

    if missing_leaf:
        blockers.append(
            "v1291_missing_v220_forward_target_leaf_paths:" + ",".join(missing_leaf)
        )

    if old_tf_true > 0 and new_tf_true == 0:
        blockers.append("nested_target_found_true_missing_in_v1291")

    if old_change_finite > 0 and new_change_finite == 0:
        blockers.append("nested_change_values_missing_in_v1291")

    ready = not blockers

    decision = (
        "V1291_NESTED_FORWARD_TARGET_CONTRACT_AND_PAYLOAD_PROVEN"
        if ready
        else "V1291_NESTED_FORWARD_TARGET_CONTRACT_HAS_REPORTED_BLOCKERS"
    )

    conclusion = (
        "The forward-target payload is nested under forward_targets. V1291 preserves "
        "the accepted v220 nested contract and populated nested target payloads. "
        "Earlier top-level target_found/long-format/wide-column blockers were "
        "schema-interpretation errors."
        if ready
        else
        "The exact nested forward-target contract is now bound. Reconcile only the "
        "reported nested payload blocker; the accepted v1291 physical surface is unchanged."
    )

    next_gate = (
        "DERIVE_FORECAST_TARGET_ELIGIBILITY_FROM_NESTED_V1291_FORWARD_TARGETS"
        if ready
        else "RECONCILE_ONLY_REPORTED_NESTED_FORWARD_TARGET_BLOCKER"
    )

    out_dir = repo / OUT_ROOT
    out_dir.mkdir(parents=True, exist_ok=True)

    summary = {
        "artifact_type": "signalforge_nested_forward_target_contract_binding_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "surface_rerun_required": False,
        "target_regeneration_required": not ready,
        "v220_row_count": old["row_count"],
        "v1291_row_count": new["row_count"],
        "v220_root_keys": sorted(old_root_keys),
        "v1291_root_keys": sorted(new_root_keys),
        "missing_v220_root_keys": missing_root,
        "extra_v1291_root_keys": extra_root,
        "missing_v220_leaf_paths": missing_leaf,
        "extra_v1291_leaf_paths": extra_leaf,
        "v220_target_found_paths": old_tf_paths,
        "v1291_target_found_paths": new_tf_paths,
        "v220_nested_target_found_true": old_tf_true,
        "v1291_nested_target_found_true": new_tf_true,
        "v220_nested_change_finite": old_change_finite,
        "v1291_nested_change_finite": new_change_finite,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "conclusion": conclusion,
        "next_gate": next_gate,
    }

    evidence = {
        **summary,
        "v220_nested_summary": old,
        "v1291_nested_summary": new,
    }

    summary_path = out_dir / "nested_forward_target_contract_binding_summary_v1297.json"
    evidence_path = out_dir / "nested_forward_target_contract_binding_evidence_v1297.json"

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
    print(f"v220_root_key_count:          {len(old_root_keys)}")
    print(f"v1291_root_key_count:         {len(new_root_keys)}")
    print(f"missing_v220_root_keys:       {missing_root}")
    print(f"missing_v220_leaf_paths:      {missing_leaf}")
    print(f"v220_nested_target_found_true:{old_tf_true}")
    print(f"v1291_nested_target_found_true:{new_tf_true}")
    print(f"v220_nested_change_finite:    {old_change_finite}")
    print(f"v1291_nested_change_finite:   {new_change_finite}")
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
