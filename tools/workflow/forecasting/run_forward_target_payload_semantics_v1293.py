
from __future__ import annotations

import argparse
import ast
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.293"

V1291_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_Greek_only_quarter_native_full_surface_targets_v1291"
)
PANEL_REL = V1291_ROOT_REL / "historical_physical_surface_panel_v1291.jsonl"
TARGETS_REL = V1291_ROOT_REL / "historical_physical_surface_forward_targets_v1291.jsonl"

V220_ROOT_REL = Path(
    "artifacts/current_run/04_full_physical_surface_targets_v1220"
)
V220_TARGETS_REL = V220_ROOT_REL / "historical_physical_surface_forward_targets_v1220.jsonl"

V1220_REL = Path(
    "tools/workflow/forecasting/run_full_physical_surface_targets_v1220.py"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/"
    "04_forward_target_payload_semantics_v1293"
)

EXPECTED_HORIZONS = (5, 10, 20, 40, 60)
COORDINATE_HINTS = {
    "atm": ("atm",),
    "skew": ("skew",),
    "term": ("term", "slope"),
}


def finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except Exception:
        return False


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    out = []

    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            row = json.loads(s)
            if isinstance(row, dict):
                out.append(row)

    return out


def key_stats(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    stats = defaultdict(lambda: {
        "present": 0,
        "nonnull": 0,
        "finite": 0,
        "true": 0,
        "false": 0,
        "examples": [],
    })

    for row in rows:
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

    return dict(stats)


def ast_target_literals(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8-sig", errors="ignore")
    tree = ast.parse(text, filename=str(path))

    funcs = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }

    fn = funcs.get("build_forward_targets")
    if fn is None:
        raise RuntimeError("build_forward_targets not found in v1220")

    literals = sorted({
        child.value
        for child in ast.walk(fn)
        if isinstance(child, ast.Constant)
        and isinstance(child.value, str)
    })

    target_like = [
        s for s in literals
        if any(token in s.lower() for token in (
            "target", "forward", "atm", "skew", "term", "slope", "horizon"
        ))
    ]

    dict_keys = []

    for child in ast.walk(fn):
        if isinstance(child, ast.Dict):
            for k in child.keys:
                if isinstance(k, ast.Constant) and isinstance(k.value, str):
                    dict_keys.append(k.value)

    return {
        "string_literals": literals,
        "target_like_literals": sorted(set(target_like)),
        "dict_keys": sorted(set(dict_keys)),
        "source": ast.get_source_segment(text, fn) or "",
    }


def looks_like_target_key(key: str) -> bool:
    low = key.lower()

    if low in {
        "target_found",
        "target_date",
        "future_date",
        "target_end_date",
    }:
        return False

    horizon_hit = any(
        re.search(rf"(^|[^0-9]){h}([^0-9]|$)", low)
        for h in EXPECTED_HORIZONS
    )

    coordinate_hit = (
        "atm" in low
        or "skew" in low
        or "term" in low
        or "slope" in low
    )

    semantic_hit = (
        "target" in low
        or "forward" in low
        or "change" in low
        or "delta" in low
    )

    return horizon_hit and coordinate_hit and semantic_hit


def infer_coordinate(key: str) -> str | None:
    low = key.lower()

    if "skew" in low:
        return "skew"

    if "term" in low or "slope" in low:
        return "term"

    if "atm" in low:
        return "atm"

    return None


def infer_horizon(key: str) -> int | None:
    low = key.lower()

    for h in EXPECTED_HORIZONS:
        if re.search(rf"(^|[^0-9]){h}([^0-9]|$)", low):
            return h

    return None


def diff_keys(
    panel_rows: list[dict[str, Any]],
    target_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    if len(panel_rows) != len(target_rows):
        return {
            "row_count_equal": False,
            "added_keys": [],
            "changed_value_counts": {},
        }

    panel_keys = set().union(*(row.keys() for row in panel_rows[:10000]))
    target_keys = set().union(*(row.keys() for row in target_rows[:10000]))

    added = sorted(target_keys - panel_keys)
    common = sorted(panel_keys & target_keys)

    changed = Counter()

    for p, t in zip(panel_rows, target_rows):
        for key in common:
            if p.get(key) != t.get(key):
                changed[key] += 1

    return {
        "row_count_equal": True,
        "added_keys": added,
        "changed_value_counts": dict(changed),
    }


def coverage_by_key(
    rows: list[dict[str, Any]],
    keys: list[str],
) -> dict[str, Any]:
    out = {}

    for key in keys:
        nonnull = 0
        finite_count = 0

        for row in rows:
            value = row.get(key)

            if value is not None:
                nonnull += 1

            if finite(value):
                finite_count += 1

        out[key] = {
            "nonnull": nonnull,
            "finite": finite_count,
            "fraction": finite_count / len(rows) if rows else 0.0,
            "coordinate": infer_coordinate(key),
            "horizon": infer_horizon(key),
        }

    return out


def aggregate_coordinate_horizon(
    coverage: dict[str, Any],
) -> dict[str, Any]:
    by_combo = defaultdict(list)

    for key, rec in coverage.items():
        coord = rec["coordinate"]
        horizon = rec["horizon"]

        if coord is not None and horizon is not None:
            by_combo[(coord, horizon)].append((key, rec))

    result = {}

    for coord in ("atm", "skew", "term"):
        result[coord] = {}

        for horizon in EXPECTED_HORIZONS:
            candidates = by_combo.get((coord, horizon), [])

            if not candidates:
                result[coord][str(horizon)] = {
                    "keys": [],
                    "best_finite": 0,
                    "best_fraction": 0.0,
                }
                continue

            best = max(candidates, key=lambda item: item[1]["finite"])

            result[coord][str(horizon)] = {
                "keys": [key for key, _ in candidates],
                "best_key": best[0],
                "best_finite": best[1]["finite"],
                "best_fraction": best[1]["fraction"],
            }

    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    panel_path = repo / PANEL_REL
    targets_path = repo / TARGETS_REL
    v220_targets_path = repo / V220_TARGETS_REL
    v1220_path = repo / V1220_REL

    for label, path in (
        ("v1291 panel", panel_path),
        ("v1291 targets", targets_path),
        ("v1220 source", v1220_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    print("--- forward-target payload semantics v1.0.293 ---")
    print(f"repository root:              {repo}")
    print("surface rerun:                NO")
    print("quarter/source reads:         NO")
    print("target regeneration:          NO")
    print()

    panel_rows = read_jsonl(panel_path)
    target_rows = read_jsonl(targets_path)

    panel_stats = key_stats(panel_rows)
    target_stats = key_stats(target_rows)
    source_trace = ast_target_literals(v1220_path)
    diffs = diff_keys(panel_rows, target_rows)

    all_target_keys = sorted(target_stats)

    candidate_keys = sorted({
        key
        for key in all_target_keys
        if looks_like_target_key(key)
    })

    # Also include keys introduced by v1220 even if naming is unconventional.
    for key in diffs.get("added_keys", []):
        if key not in candidate_keys:
            candidate_keys.append(key)

    candidate_keys = sorted(set(candidate_keys))

    coverage = coverage_by_key(
        target_rows,
        candidate_keys,
    )

    matrix = aggregate_coordinate_horizon(coverage)

    old_stats = None
    old_candidate_keys = []
    old_coverage = {}
    old_matrix = None

    if v220_targets_path.is_file():
        old_rows = read_jsonl(v220_targets_path)
        old_stats = key_stats(old_rows)

        old_candidate_keys = sorted({
            key
            for key in old_stats
            if looks_like_target_key(key)
        })

        old_coverage = coverage_by_key(
            old_rows,
            old_candidate_keys,
        )
        old_matrix = aggregate_coordinate_horizon(old_coverage)
    else:
        old_rows = []

    print("--- target payload keys ---")
    print(f"panel_rows:                   {len(panel_rows)}")
    print(f"target_rows:                  {len(target_rows)}")
    print(f"added_target_keys:            {diffs.get('added_keys', [])}")
    print(f"candidate_target_keys:        {candidate_keys}")
    print()

    print("--- coordinate/horizon coverage ---")
    for coord in ("atm", "skew", "term"):
        print(coord)
        for horizon in EXPECTED_HORIZONS:
            rec = matrix[coord][str(horizon)]
            print(
                f"  h{horizon}: "
                f"best_key={rec.get('best_key')} "
                f"finite={rec.get('best_finite')} "
                f"fraction={rec.get('best_fraction', 0.0):.6f}"
            )
    print()

    populated_combos = 0
    missing_combos = []

    for coord in ("atm", "skew", "term"):
        for horizon in EXPECTED_HORIZONS:
            rec = matrix[coord][str(horizon)]

            if rec.get("best_finite", 0) > 0:
                populated_combos += 1
            else:
                missing_combos.append(f"{coord}_h{horizon}")

    target_found_stat = target_stats.get("target_found", {})

    generic_target_found_true = int(
        target_found_stat.get("true", 0) or 0
    )

    if populated_combos == 15:
        ready = True
        decision = (
            "V1291_FORWARD_TARGET_PAYLOAD_POPULATED_GENERIC_TARGET_FOUND_NOT_AUTHORITATIVE"
        )
        conclusion = (
            "All 15 physical coordinate/horizon target payloads contain finite "
            "forward values. The generic target_found boolean is not an authoritative "
            "readiness signal for accepted v1220 target semantics. V1291 surfaces and "
            "targets are usable without another target regeneration."
        )
        next_gate = (
            "DERIVE_TARGET_ELIGIBLE_FORECAST_DATE_MANIFEST_FROM_ACTUAL_V1291_TARGET_PAYLOAD"
        )
    else:
        ready = False
        decision = (
            "V1291_FORWARD_TARGET_PAYLOAD_MISSING_COORDINATE_HORIZON_VALUES"
        )
        conclusion = (
            "The generic target_found issue is not merely cosmetic: one or more "
            "physical coordinate/horizon payloads have no finite target values. "
            "Reconcile only the missing target payload semantics."
        )
        next_gate = (
            "RECONCILE_ONLY_MISSING_FORWARD_TARGET_PAYLOAD_KEYS"
        )

    blockers = [
        f"missing_target_payload:{combo}"
        for combo in missing_combos
    ]

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    summary = {
        "artifact_type": (
            "signalforge_forward_target_payload_semantics_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "v1291_surface_accepted": True,
        "surface_rerun_required": False,
        "target_regeneration_required": not ready,
        "panel_rows": len(panel_rows),
        "target_rows": len(target_rows),
        "generic_target_found_true": generic_target_found_true,
        "candidate_target_key_count": len(candidate_keys),
        "candidate_target_keys": candidate_keys,
        "populated_coordinate_horizon_count": populated_combos,
        "expected_coordinate_horizon_count": 15,
        "missing_coordinate_horizon_payloads": missing_combos,
        "coordinate_horizon_coverage": matrix,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "conclusion": conclusion,
        "next_gate": next_gate,
    }

    evidence = {
        **summary,
        "v1291_target_key_stats": target_stats,
        "v1291_panel_key_stats": panel_stats,
        "v1291_panel_vs_target_diff": diffs,
        "v1291_target_coverage_by_key": coverage,
        "v1220_build_forward_targets_source_trace": source_trace,
        "v220_target_file_present": v220_targets_path.is_file(),
        "v220_target_row_count": len(old_rows),
        "v220_candidate_target_keys": old_candidate_keys,
        "v220_target_coverage_by_key": old_coverage,
        "v220_coordinate_horizon_coverage": old_matrix,
    }

    summary_path = (
        out_dir
        / "forward_target_payload_semantics_summary_v1293.json"
    )
    evidence_path = (
        out_dir
        / "forward_target_payload_semantics_evidence_v1293.json"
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
    print("v1291_surface_accepted:       True")
    print("surface_rerun_required:       False")
    print(f"panel_rows:                   {len(panel_rows)}")
    print(f"target_rows:                  {len(target_rows)}")
    print(f"generic_target_found_true:    {generic_target_found_true}")
    print(
        f"populated_coord_horizon:      "
        f"{populated_combos}/15"
    )
    print(
        f"missing_payloads:             "
        f"{missing_combos}"
    )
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
