
from __future__ import annotations

import argparse
import ast
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.294"

V1291_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_Greek_only_quarter_native_full_surface_targets_v1291"
)
TARGETS_REL = (
    V1291_ROOT_REL
    / "historical_physical_surface_forward_targets_v1291.jsonl"
)
V1220_REL = Path(
    "tools/workflow/forecasting/"
    "run_full_physical_surface_targets_v1220.py"
)
V220_TARGETS_REL = Path(
    "artifacts/current_run/04_full_physical_surface_targets_v1220/"
    "historical_physical_surface_forward_targets_v1220.jsonl"
)
OUT_DIR_REL = Path(
    "artifacts/current_run/"
    "04_forward_target_exact_key_binding_v1294"
)


def finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except Exception:
        return False


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            row = json.loads(s)
            if isinstance(row, dict):
                rows.append(row)
    return rows


def extract_build_forward_targets_ast(path: Path) -> dict[str, Any]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(text, filename=str(path))

    fn = None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "build_forward_targets":
            fn = node
            break

    if fn is None:
        raise RuntimeError("v1220 build_forward_targets not found")

    assigned_dict_keys = []
    subscript_write_keys = []
    string_literals = []
    formatted_templates = []

    for node in ast.walk(fn):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            string_literals.append(node.value)

        if isinstance(node, ast.Dict):
            for key in node.keys:
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    assigned_dict_keys.append(key.value)

        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Subscript):
                    sl = target.slice
                    if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                        subscript_write_keys.append(sl.value)

                    elif isinstance(sl, ast.JoinedStr):
                        pieces = []
                        for part in sl.values:
                            if isinstance(part, ast.Constant):
                                pieces.append(str(part.value))
                            elif isinstance(part, ast.FormattedValue):
                                try:
                                    pieces.append("{" + ast.unparse(part.value) + "}")
                                except Exception:
                                    pieces.append("{expr}")
                        formatted_templates.append("".join(pieces))

        if isinstance(node, ast.AnnAssign):
            target = node.target
            if isinstance(target, ast.Subscript):
                sl = target.slice
                if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                    subscript_write_keys.append(sl.value)

    return {
        "function_source": ast.get_source_segment(text, fn) or "",
        "dict_keys": sorted(set(assigned_dict_keys)),
        "subscript_write_keys": sorted(set(subscript_write_keys)),
        "formatted_key_templates": sorted(set(formatted_templates)),
        "string_literals": sorted(set(string_literals)),
    }


def key_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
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
            if value not in (None, "") and len(rec["examples"]) < 5:
                rec["examples"].append(value)

    return dict(stats)


def changed_vs_old(
    new_rows: list[dict[str, Any]],
    old_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    if not old_rows:
        return {
            "old_present": False,
            "new_only_keys": [],
            "old_only_keys": [],
            "common_keys": [],
        }

    new_keys = set().union(*(row.keys() for row in new_rows[:5000]))
    old_keys = set().union(*(row.keys() for row in old_rows[:5000]))

    return {
        "old_present": True,
        "new_only_keys": sorted(new_keys - old_keys),
        "old_only_keys": sorted(old_keys - new_keys),
        "common_keys": sorted(new_keys & old_keys),
    }


def likely_target_payload_keys(
    stats: dict[str, Any],
    source_trace: dict[str, Any],
) -> list[str]:
    authored = set(source_trace["dict_keys"])
    authored.update(source_trace["subscript_write_keys"])

    candidates = []

    for key, rec in stats.items():
        low = key.lower()

        payloadish = any(
            token in low
            for token in (
                "future",
                "forward",
                "target",
                "change",
                "atm",
                "skew",
                "term",
                "slope",
            )
        )

        if payloadish or key in authored:
            candidates.append(key)

    return sorted(set(candidates))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    target_path = repo / TARGETS_REL
    v1220_path = repo / V1220_REL
    old_path = repo / V220_TARGETS_REL

    for label, path in (
        ("v1291 targets", target_path),
        ("v1220 source", v1220_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    print("--- exact forward-target key binding v1.0.294 ---")
    print(f"repository root:              {repo}")
    print("surface rerun:                NO")
    print("target regeneration:          NO")
    print("Forecast work:                NO")
    print()

    rows = read_jsonl(target_path)
    old_rows = read_jsonl(old_path) if old_path.is_file() else []

    stats = key_stats(rows)
    old_stats = key_stats(old_rows) if old_rows else {}
    trace = extract_build_forward_targets_ast(v1220_path)
    key_diff = changed_vs_old(rows, old_rows)

    candidates = likely_target_payload_keys(stats, trace)

    print("--- exact v1220 output-key source trace ---")
    print(f"dict_keys:                    {trace['dict_keys']}")
    print(f"subscript_write_keys:         {trace['subscript_write_keys']}")
    print(f"formatted_key_templates:      {trace['formatted_key_templates']}")
    print()

    print("--- existing v1291 target payload keys ---")
    for key in candidates:
        rec = stats[key]
        print(
            f"{key}: present={rec['present']} "
            f"nonnull={rec['nonnull']} "
            f"finite={rec['finite']} "
            f"true={rec['true']} false={rec['false']} "
            f"examples={rec['examples'][:3]}"
        )
    print()

    # Compare with old v220 payload shape when available.
    source_authored = sorted(
        set(trace["dict_keys"])
        | set(trace["subscript_write_keys"])
    )

    authored_presence = {}
    for key in source_authored:
        authored_presence[key] = {
            "v1291_present": key in stats,
            "v1291_finite": stats.get(key, {}).get("finite", 0),
            "v1291_nonnull": stats.get(key, {}).get("nonnull", 0),
            "v220_present": key in old_stats,
            "v220_finite": old_stats.get(key, {}).get("finite", 0),
            "v220_nonnull": old_stats.get(key, {}).get("nonnull", 0),
        }

    # Identify source-authored fields that v220 populated but v1291 did not.
    missing_authored = []
    suspicious_authored = []

    for key, rec in authored_presence.items():
        if rec["v220_present"] and not rec["v1291_present"]:
            missing_authored.append(key)
        elif (
            rec["v220_finite"] > 0
            and rec["v1291_finite"] == 0
        ):
            suspicious_authored.append(key)

    # Also discover any v1291 fields that carry large finite payloads but were
    # missed by our naming-based v1293 inference.
    high_coverage_fields = []

    for key, rec in stats.items():
        frac = rec["finite"] / len(rows) if rows else 0.0

        if rec["finite"] > 0 and (
            frac > 0.50
            or rec["finite"] > 100000
        ):
            high_coverage_fields.append(
                {
                    "key": key,
                    "finite": rec["finite"],
                    "fraction": frac,
                    "examples": rec["examples"][:3],
                }
            )

    high_coverage_fields.sort(
        key=lambda x: (x["finite"], x["key"]),
        reverse=True,
    )

    print("--- high-coverage finite fields ---")
    for rec in high_coverage_fields[:80]:
        print(
            f"{rec['key']}: finite={rec['finite']} "
            f"fraction={rec['fraction']:.6f} "
            f"examples={rec['examples']}"
        )
    print()

    blockers = []

    if missing_authored:
        blockers.append(
            "source_authored_keys_missing_from_v1291:"
            + ",".join(missing_authored)
        )

    if suspicious_authored:
        blockers.append(
            "source_authored_keys_unpopulated_in_v1291:"
            + ",".join(suspicious_authored)
        )

    if not source_authored:
        blockers.append(
            "no_literal_source_authored_keys_found;"
            "inspect_formatted_key_templates"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    summary = {
        "artifact_type": (
            "signalforge_forward_target_exact_key_binding_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": len(blockers) == 0,
        "decision": (
            "FORWARD_TARGET_EXACT_KEYS_BOUND"
            if not blockers
            else "FORWARD_TARGET_EXACT_KEY_BINDING_REVEALS_OUTPUT_MISMATCH"
        ),
        "surface_rerun_required": False,
        "target_regeneration_required": False,
        "target_rows": len(rows),
        "v1220_source_authored_literal_keys": source_authored,
        "v1220_formatted_key_templates": trace["formatted_key_templates"],
        "authored_key_presence": authored_presence,
        "missing_source_authored_keys": missing_authored,
        "source_authored_unpopulated_keys": suspicious_authored,
        "candidate_payload_keys": candidates,
        "high_coverage_finite_fields": high_coverage_fields,
        "v220_comparison": key_diff,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "BIND_FORMATTED_OR_CONTAINER_TARGET_PAYLOAD_SEMANTICS"
            if blockers
            else
            "DERIVE_FORECAST_TARGET_ELIGIBILITY_FROM_EXACT_BOUND_KEYS"
        ),
    }

    evidence = {
        **summary,
        "v1291_key_stats": stats,
        "v220_key_stats": old_stats,
        "v1220_source_trace": trace,
    }

    summary_path = (
        out_dir
        / "forward_target_exact_key_binding_summary_v1294.json"
    )
    evidence_path = (
        out_dir
        / "forward_target_exact_key_binding_evidence_v1294.json"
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
    print(f"is_ready:                     {summary['is_ready']}")
    print(f"decision:                     {summary['decision']}")
    print("surface_rerun_required:       False")
    print("target_regeneration_required: False")
    print(f"target_rows:                  {len(rows)}")
    print(
        f"source_authored_literal_keys: "
        f"{source_authored}"
    )
    print(
        f"formatted_key_templates:      "
        f"{trace['formatted_key_templates']}"
    )
    print(
        f"missing_source_keys:          "
        f"{missing_authored}"
    )
    print(
        f"unpopulated_source_keys:      "
        f"{suspicious_authored}"
    )
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {summary['next_gate']}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
