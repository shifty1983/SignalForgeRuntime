
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.385"

PRODUCER_REL = Path(
    "tools/workflow/forecasting/"
    "run_physical_forecast_calibration_panel_binding_v1332.py"
)
EXPECTED_PRODUCER_SHA = (
    "db07cfb3518ec5ab766c66c50eba9dd0ad92833f213a6fecc909fc7625a7dd3d"
)

SIDECAR_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_streaming_sidecar_v1383/"
    "physical_forecast_calibration_panel_additive_31_dates_v1383.jsonl"
)
PRODUCER_EVIDENCE_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_streaming_sidecar_v1383/"
    "physical_forecast_calibration_panel_binding_v1383_producer.json"
)
V1384_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1332_sidecar_conditional_chronology_reconciliation_v1384/"
    "forecast_v1332_sidecar_conditional_chronology_reconciliation_v1384.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1332_target_presence_realization_semantic_binding_v1385"
)

SEMANTIC_NAMES = {
    "target_values_for_row",
    "observed_date",
    "lag_days",
    "targets",
    "target_row_present",
    "target_realization_date",
    "target_realization_lag_days",
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def node_source(source: str, node: ast.AST) -> str:
    return ast.get_source_segment(source, node) or ""


def assigned_names(node: ast.AST) -> set[str]:
    out = set()

    if isinstance(node, ast.Assign):
        targets = node.targets
    elif isinstance(node, ast.AnnAssign):
        targets = [node.target]
    else:
        return out

    for target in targets:
        for sub in ast.walk(target):
            if isinstance(sub, ast.Name):
                out.add(sub.id)
    return out


def loaded_names(node: ast.AST) -> set[str]:
    return {
        n.id
        for n in ast.walk(node)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
    }


def source_context(
    source: str,
    start: int,
    end: int,
    radius: int = 4,
) -> list[dict[str, Any]]:
    lines = source.splitlines()
    lo = max(1, start - radius)
    hi = min(len(lines), end + radius)

    return [
        {"line": i, "text": lines[i - 1]}
        for i in range(lo, hi + 1)
    ]


def semantic_source_inventory(
    source: str,
    tree: ast.Module,
) -> dict[str, Any]:
    assignments = []
    conditions = []
    dict_builds = []

    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            names = assigned_names(node)
            seg = node_source(source, node)
            refs = loaded_names(node)

            if names & SEMANTIC_NAMES or refs & SEMANTIC_NAMES:
                assignments.append(
                    {
                        "line": node.lineno,
                        "end_line": getattr(node, "end_lineno", node.lineno),
                        "assigned_names": sorted(names),
                        "loaded_semantic_names": sorted(refs & SEMANTIC_NAMES),
                        "source": seg,
                        "context": source_context(
                            source,
                            node.lineno,
                            getattr(node, "end_lineno", node.lineno),
                            radius=3,
                        ),
                    }
                )

        elif isinstance(node, (ast.If, ast.IfExp)):
            seg = node_source(source, node)
            refs = loaded_names(node)

            if refs & SEMANTIC_NAMES:
                conditions.append(
                    {
                        "line": node.lineno,
                        "end_line": getattr(node, "end_lineno", node.lineno),
                        "loaded_semantic_names": sorted(refs & SEMANTIC_NAMES),
                        "source": seg,
                        "context": source_context(
                            source,
                            node.lineno,
                            getattr(node, "end_lineno", node.lineno),
                            radius=3,
                        ),
                    }
                )

        elif isinstance(node, ast.Dict):
            keys = []
            for key in node.keys:
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    keys.append(key.value)

            if any(k in SEMANTIC_NAMES for k in keys):
                dict_builds.append(
                    {
                        "line": node.lineno,
                        "end_line": getattr(node, "end_lineno", node.lineno),
                        "keys": keys,
                        "source": node_source(source, node),
                        "context": source_context(
                            source,
                            node.lineno,
                            getattr(node, "end_lineno", node.lineno),
                            radius=3,
                        ),
                    }
                )

    assignments.sort(key=lambda x: x["line"])
    conditions.sort(key=lambda x: x["line"])
    dict_builds.sort(key=lambda x: x["line"])

    return {
        "assignments": assignments,
        "conditions": conditions,
        "dict_builds": dict_builds,
    }


def classify_rows(path: Path) -> dict[str, Any]:
    category_counts = Counter()
    by_horizon = defaultdict(Counter)
    by_date = defaultdict(Counter)

    target_key_nonnull_counts = Counter()
    target_key_present_counts = Counter()

    category_target_nonnull_value_counts = defaultdict(Counter)
    category_lag_types = defaultdict(Counter)

    sample_rows = defaultdict(list)

    total = 0
    target_row_present_true = 0
    target_row_present_false = 0
    target_row_present_other = 0

    for line in path.open("r", encoding="utf-8"):
        line = line.strip()
        if not line:
            continue

        row = json.loads(line)
        if not isinstance(row, dict):
            continue

        total += 1

        present = row.get("target_row_present")
        realization = row.get("target_realization_date")
        lag = row.get("target_realization_lag_days")
        targets = row.get("targets")
        horizon = row.get("horizon")
        decision_date = row.get("decision_date")

        if present is True:
            target_row_present_true += 1
        elif present is False:
            target_row_present_false += 1
        else:
            target_row_present_other += 1

        if present is True and isinstance(realization, str):
            category = "present_with_realization"
        elif present is True and realization is None:
            category = "present_without_realization"
        elif present is False and realization is None:
            category = "absent_without_realization"
        elif present is False and isinstance(realization, str):
            category = "absent_with_realization"
        else:
            category = "other_presence_realization_state"

        category_counts[category] += 1
        by_horizon[str(horizon)][category] += 1
        by_date[str(decision_date)][category] += 1
        category_lag_types[category][type(lag).__name__] += 1

        nonnull_count = 0

        if isinstance(targets, dict):
            for key, value in targets.items():
                target_key_present_counts[key] += 1
                if value is not None:
                    nonnull_count += 1
                    target_key_nonnull_counts[key] += 1

        category_target_nonnull_value_counts[category][str(nonnull_count)] += 1

        if len(sample_rows[category]) < 3:
            sample_rows[category].append(
                {
                    "decision_date": decision_date,
                    "symbol": row.get("symbol"),
                    "horizon": horizon,
                    "target_row_present": present,
                    "target_realization_date": realization,
                    "target_realization_lag_days": lag,
                    "targets": targets,
                }
            )

    return {
        "row_count": total,
        "target_row_present_true_count": target_row_present_true,
        "target_row_present_false_count": target_row_present_false,
        "target_row_present_other_count": target_row_present_other,
        "category_counts": dict(category_counts),
        "category_counts_by_horizon": {
            k: dict(v) for k, v in sorted(by_horizon.items())
        },
        "category_counts_by_decision_date": {
            k: dict(v) for k, v in sorted(by_date.items())
        },
        "target_key_present_counts": dict(sorted(target_key_present_counts.items())),
        "target_key_nonnull_counts": dict(sorted(target_key_nonnull_counts.items())),
        "nonnull_target_value_count_distribution_by_category": {
            k: dict(sorted(v.items(), key=lambda kv: int(kv[0])))
            for k, v in sorted(category_target_nonnull_value_counts.items())
        },
        "target_realization_lag_type_by_category": {
            k: dict(v) for k, v in sorted(category_lag_types.items())
        },
        "sample_rows_by_category": dict(sample_rows),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    producer = repo / PRODUCER_REL
    sidecar = repo / SIDECAR_REL
    producer_evidence_path = repo / PRODUCER_EVIDENCE_REL
    v1384_path = repo / V1384_REL

    for label, path in (
        ("frozen producer", producer),
        ("v1383 sidecar", sidecar),
        ("v1383 producer evidence", producer_evidence_path),
        ("v1384 evidence", v1384_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    producer_sha = sha256_file(producer)

    if producer_sha != EXPECTED_PRODUCER_SHA:
        raise RuntimeError(
            f"frozen producer SHA mismatch: {producer_sha}"
        )

    producer_evidence = read_json(producer_evidence_path)
    v1384 = read_json(v1384_path)

    if producer_evidence.get("is_ready") is not True:
        raise RuntimeError("v1383 producer evidence not ready")
    if producer_evidence.get("blocker_count") != 0:
        raise RuntimeError("v1383 producer evidence has blockers")

    if v1384.get("decision") != (
        "V1332_SIDECAR_CONDITIONAL_CHRONOLOGY_RECONCILIATION_BLOCKED"
    ):
        raise RuntimeError(
            f"unexpected v1384 decision: {v1384.get('decision')!r}"
        )

    if v1384.get("blockers") != [
        "target_present_rows_missing_realization_date"
    ]:
        raise RuntimeError(
            f"unexpected v1384 blockers: {v1384.get('blockers')!r}"
        )

    source = producer.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )
    tree = ast.parse(source)

    source_inventory = semantic_source_inventory(
        source,
        tree,
    )
    row_classification = classify_rows(sidecar)

    blockers = []

    # Exact source concepts must all be present before interpreting the row data.
    source_text = source

    for name in (
        "target_values_for_row",
        "observed_date",
        "lag_days",
        '"target_row_present"',
        '"target_realization_date"',
        '"target_realization_lag_days"',
        '"targets"',
    ):
        if name not in source_text:
            blockers.append(f"producer_semantic_name_missing_{name}")

    # Reconcile the observed v1384 counts exactly.
    categories = row_classification["category_counts"]

    if categories.get("present_without_realization", 0) != 13317:
        blockers.append(
            "present_without_realization_count_changed_from_v1384"
        )

    if categories.get("absent_without_realization", 0) != 20:
        blockers.append(
            "absent_without_realization_count_changed_from_v1384"
        )

    if (
        categories.get("present_with_realization", 0)
        + categories.get("present_without_realization", 0)
        != 29895
    ):
        blockers.append(
            "target_present_partition_does_not_match_producer_count"
        )

    if producer_evidence.get("target_join_present_count") != 29895:
        blockers.append(
            "producer_target_join_present_count_changed"
        )

    if producer_evidence.get("target_join_missing_count") != 20:
        blockers.append(
            "producer_target_join_missing_count_changed"
        )

    if producer_evidence.get("chronology_violation_count") != 0:
        blockers.append(
            "producer_chronology_violation_count_nonzero"
        )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_forecast_v1332_target_presence_realization_semantic_binding",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V1332_TARGET_PRESENCE_REALIZATION_SEMANTICS_BOUND"
            if ready
            else "V1332_TARGET_PRESENCE_REALIZATION_SEMANTIC_BINDING_BLOCKED"
        ),
        "frozen_producer": str(producer),
        "frozen_producer_sha256": producer_sha,
        "v1383_sidecar": str(sidecar),
        "v1383_sidecar_sha256": sha256_file(sidecar),
        "v1383_producer_evidence": str(producer_evidence_path),
        "v1384_evidence": str(v1384_path),
        "producer_semantic_source_inventory": source_inventory,
        "sidecar_presence_realization_classification": row_classification,
        "producer_counts": {
            "target_join_present_count":
                producer_evidence.get("target_join_present_count"),
            "target_join_missing_count":
                producer_evidence.get("target_join_missing_count"),
            "chronology_violation_count":
                producer_evidence.get("chronology_violation_count"),
            "target_realization_earliest":
                producer_evidence.get("target_realization_earliest"),
            "target_realization_latest":
                producer_evidence.get("target_realization_latest"),
        },
        "interpretation_authorized": False,
        "sidecar_execution": False,
        "sidecar_mutation": False,
        "producer_rerun": False,
        "producer_mutation": False,
        "workflow_mutation": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "INTERPRET_ONLY_BOUND_TARGET_PRESENCE_REALIZATION_SEMANTICS"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1385_BLOCKERS"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    out_path = (
        out_dir
        / "forecast_v1332_target_presence_realization_semantic_binding_v1385.json"
    )
    write_json(out_path, result)

    print(
        "--- Forecast v1332 target presence / realization "
        "semantic binding v1.0.385 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(
        f"source_assignment_count:          "
        f"{len(source_inventory['assignments'])}"
    )
    print(
        f"source_condition_count:           "
        f"{len(source_inventory['conditions'])}"
    )
    print(
        f"source_dict_build_count:          "
        f"{len(source_inventory['dict_builds'])}"
    )

    print(
        f"sidecar_row_count:                "
        f"{row_classification['row_count']}"
    )
    print(
        f"target_row_present_true:          "
        f"{row_classification['target_row_present_true_count']}"
    )
    print(
        f"target_row_present_false:         "
        f"{row_classification['target_row_present_false_count']}"
    )

    for category, count in sorted(
        row_classification["category_counts"].items()
    ):
        print(
            f"{category}:"
            f"{' ' * max(1, 34 - len(category))}"
            f"{count}"
        )

    print()
    print("--- non-null target value count distribution ---")
    for category, dist in sorted(
        row_classification[
            "nonnull_target_value_count_distribution_by_category"
        ].items()
    ):
        print(f"{category}: {dist}")

    print()
    print("--- category counts by horizon ---")
    for horizon, counts in sorted(
        row_classification["category_counts_by_horizon"].items(),
        key=lambda kv: int(kv[0]),
    ):
        print(f"horizon {horizon}: {counts}")

    print()
    print("--- exact producer semantic assignments ---")
    for rec in source_inventory["assignments"]:
        print(
            f"[{rec['line']}-{rec['end_line']}] "
            f"assign={rec['assigned_names']} "
            f"loads={rec['loaded_semantic_names']} "
            f"source={rec['source'][:800]}"
        )

    print()
    print("--- exact producer semantic conditions ---")
    for rec in source_inventory["conditions"]:
        print(
            f"[{rec['line']}-{rec['end_line']}] "
            f"loads={rec['loaded_semantic_names']} "
            f"source={rec['source'][:1000]}"
        )

    print()
    print("--- sample rows by category ---")
    for category, samples in sorted(
        row_classification["sample_rows_by_category"].items()
    ):
        print(f"{category}:")
        for sample in samples:
            print(json.dumps(sample, sort_keys=True))

    print()
    print("interpretation_authorized:        False")
    print("sidecar_execution:                False")
    print("sidecar_mutation:                 False")
    print("producer_rerun:                   False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {out_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
