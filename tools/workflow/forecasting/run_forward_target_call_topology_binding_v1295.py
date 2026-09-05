
from __future__ import annotations

import argparse
import ast
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.295"

V1291_TARGETS_REL = Path(
    "artifacts/current_run/"
    "04_Greek_only_quarter_native_full_surface_targets_v1291/"
    "historical_physical_surface_forward_targets_v1291.jsonl"
)
V220_TARGETS_REL = Path(
    "artifacts/current_run/"
    "04_full_physical_surface_targets_v1220/"
    "historical_physical_surface_forward_targets_v1220.jsonl"
)
V1220_REL = Path(
    "tools/workflow/forecasting/"
    "run_full_physical_surface_targets_v1220.py"
)
OUT_DIR_REL = Path(
    "artifacts/current_run/"
    "04_forward_target_call_topology_binding_v1295"
)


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


def combo_inventory(rows: list[dict[str, Any]]) -> dict[str, Any]:
    combos = Counter()
    change_fields = Counter()
    horizons = Counter()
    found_by_combo = Counter()
    missing_combo_rows = 0

    for row in rows:
        field = row.get("change_field")
        horizon = row.get("requested_horizon_days")

        if field in (None, "") or horizon is None:
            missing_combo_rows += 1
            continue

        field = str(field)

        try:
            horizon_norm = int(float(horizon))
        except Exception:
            horizon_norm = str(horizon)

        key = (field, horizon_norm)
        combos[key] += 1
        change_fields[field] += 1
        horizons[horizon_norm] += 1

        if row.get("target_found") is True:
            found_by_combo[key] += 1

    return {
        "row_count": len(rows),
        "missing_combo_rows": missing_combo_rows,
        "change_fields": dict(change_fields),
        "horizons": {str(k): v for k, v in horizons.items()},
        "combos": [
            {
                "change_field": field,
                "requested_horizon_days": horizon,
                "row_count": count,
                "target_found_true": found_by_combo[(field, horizon)],
            }
            for (field, horizon), count in sorted(
                combos.items(),
                key=lambda kv: (str(kv[0][0]), str(kv[0][1])),
            )
        ],
        "combo_count": len(combos),
    }


def source_topology(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8-sig", errors="ignore")
    tree = ast.parse(text, filename=str(path))

    funcs = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }

    build = funcs.get("build_forward_targets")
    main = funcs.get("main")

    if build is None:
        raise RuntimeError("build_forward_targets not found")
    if main is None:
        raise RuntimeError("main not found")

    calls = []

    for node in ast.walk(main):
        if not isinstance(node, ast.Call):
            continue

        func_text = ast.unparse(node.func)

        if func_text.endswith("build_forward_targets"):
            calls.append(
                {
                    "lineno": node.lineno,
                    "function": func_text,
                    "args": [ast.unparse(a) for a in node.args],
                    "keywords": {
                        kw.arg if kw.arg is not None else "**":
                            ast.unparse(kw.value)
                        for kw in node.keywords
                    },
                    "source": ast.get_source_segment(text, node),
                }
            )

    # Capture assignments/loops in main that mention target field/horizon
    relevant_lines = []
    lines = text.splitlines()

    for node in ast.walk(main):
        snippet = ast.get_source_segment(text, node)

        if not snippet:
            continue

        low = snippet.lower()

        if any(
            token in low
            for token in (
                "change_field",
                "horizon",
                "forward_target",
                "build_forward_targets",
            )
        ):
            if isinstance(
                node,
                (
                    ast.Assign,
                    ast.AnnAssign,
                    ast.For,
                    ast.Call,
                    ast.List,
                    ast.Tuple,
                    ast.Dict,
                ),
            ):
                relevant_lines.append(
                    {
                        "type": type(node).__name__,
                        "lineno": getattr(node, "lineno", None),
                        "source": snippet,
                    }
                )

    # Deduplicate by line/source, keep bounded.
    seen = set()
    dedup = []

    for rec in sorted(
        relevant_lines,
        key=lambda r: (r["lineno"] or 0, r["type"]),
    ):
        key = (rec["lineno"], rec["source"])
        if key in seen:
            continue
        seen.add(key)
        dedup.append(rec)

    return {
        "build_forward_targets_signature_source": (
            ast.get_source_segment(text, build) or ""
        ),
        "main_build_forward_target_calls": calls,
        "main_relevant_nodes": dedup[:200],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1291_path = repo / V1291_TARGETS_REL
    v220_path = repo / V220_TARGETS_REL
    v1220_path = repo / V1220_REL

    for label, path in (
        ("v1291 targets", v1291_path),
        ("v1220 source", v1220_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    print("--- forward-target call topology binding v1.0.295 ---")
    print(f"repository root:              {repo}")
    print("surface rerun:                NO")
    print("target regeneration:          NO")
    print("Forecast work:                NO")
    print()

    v1291_rows = read_jsonl(v1291_path)
    v220_rows = read_jsonl(v220_path) if v220_path.is_file() else []

    new_inv = combo_inventory(v1291_rows)
    old_inv = combo_inventory(v220_rows) if v220_rows else None
    topology = source_topology(v1220_path)

    print("--- v1291 long-format target inventory ---")
    print(f"rows:                         {new_inv['row_count']}")
    print(f"combo_count:                  {new_inv['combo_count']}")
    print(f"change_fields:                {new_inv['change_fields']}")
    print(f"horizons:                     {new_inv['horizons']}")
    print(f"missing_combo_rows:           {new_inv['missing_combo_rows']}")
    for rec in new_inv["combos"]:
        print(
            f"  {rec['change_field']} h{rec['requested_horizon_days']}: "
            f"rows={rec['row_count']} "
            f"target_found_true={rec['target_found_true']}"
        )
    print()

    if old_inv is not None:
        print("--- old v220 long-format target contract reference ---")
        print(f"rows:                         {old_inv['row_count']}")
        print(f"combo_count:                  {old_inv['combo_count']}")
        print(f"change_fields:                {old_inv['change_fields']}")
        print(f"horizons:                     {old_inv['horizons']}")
        print(f"missing_combo_rows:           {old_inv['missing_combo_rows']}")
        for rec in old_inv["combos"]:
            print(
                f"  {rec['change_field']} h{rec['requested_horizon_days']}: "
                f"rows={rec['row_count']} "
                f"target_found_true={rec['target_found_true']}"
            )
        print()

    print("--- accepted v1220 main call topology ---")
    print(
        f"build_forward_targets calls:  "
        f"{len(topology['main_build_forward_target_calls'])}"
    )
    for rec in topology["main_build_forward_target_calls"]:
        print(
            f"  line {rec['lineno']}: "
            f"args={rec['args']} keywords={rec['keywords']}"
        )
        print(f"    {rec['source']}")
    print()

    old_combo_set = set()
    new_combo_set = set()

    if old_inv is not None:
        old_combo_set = {
            (
                rec["change_field"],
                rec["requested_horizon_days"],
            )
            for rec in old_inv["combos"]
        }

    new_combo_set = {
        (
            rec["change_field"],
            rec["requested_horizon_days"],
        )
        for rec in new_inv["combos"]
    }

    missing_from_v1291 = sorted(
        old_combo_set - new_combo_set,
        key=lambda x: (str(x[0]), str(x[1])),
    )
    extra_in_v1291 = sorted(
        new_combo_set - old_combo_set,
        key=lambda x: (str(x[0]), str(x[1])),
    )

    blockers = []

    if old_inv is None:
        blockers.append("old_v220_target_contract_reference_missing")
    else:
        if missing_from_v1291:
            blockers.append(
                "v1291_missing_v220_long_format_combos:"
                + ",".join(
                    f"{f}@{h}"
                    for f, h in missing_from_v1291
                )
            )

    if new_inv["missing_combo_rows"]:
        blockers.append(
            f"v1291_rows_missing_change_field_or_horizon:"
            f"{new_inv['missing_combo_rows']}"
        )

    complete_match = (
        old_inv is not None
        and new_combo_set == old_combo_set
        and new_inv["missing_combo_rows"] == 0
    )

    if complete_match:
        ready = True
        decision = (
            "V1291_LONG_FORMAT_TARGET_TOPOLOGY_MATCHES_ACCEPTED_V220_CONTRACT"
        )
        next_gate = (
            "DERIVE_FORECAST_TARGET_ELIGIBILITY_FROM_V1291_LONG_FORMAT_TARGETS"
        )
        conclusion = (
            "The v1291 target file contains the same long-format "
            "(change_field, requested_horizon_days) topology as the accepted "
            "v220 target contract. The prior 15-wide-column assumption was wrong. "
            "Eligibility should be derived directly from long-format rows."
        )
    else:
        ready = False
        decision = (
            "V1291_LONG_FORMAT_TARGET_TOPOLOGY_INCOMPLETE"
        )
        next_gate = (
            "REBUILD_ONLY_MISSING_LONG_FORMAT_FORWARD_TARGET_COMBINATIONS"
        )
        conclusion = (
            "The v1291 physical surface remains accepted, but its target file does "
            "not contain the full accepted long-format target call topology. "
            "Only missing combinations should be regenerated from the accepted panel."
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    summary = {
        "artifact_type": (
            "signalforge_forward_target_call_topology_binding_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "surface_rerun_required": False,
        "target_regeneration_required": not ready,
        "v1291_inventory": new_inv,
        "v220_reference_present": old_inv is not None,
        "v220_inventory": old_inv,
        "missing_v220_combos_in_v1291": [
            {
                "change_field": f,
                "requested_horizon_days": h,
            }
            for f, h in missing_from_v1291
        ],
        "extra_v1291_combos_vs_v220": [
            {
                "change_field": f,
                "requested_horizon_days": h,
            }
            for f, h in extra_in_v1291
        ],
        "main_build_forward_targets_call_count": len(
            topology["main_build_forward_target_calls"]
        ),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "conclusion": conclusion,
        "next_gate": next_gate,
    }

    evidence = {
        **summary,
        "v1220_call_topology": topology,
    }

    summary_path = (
        out_dir
        / "forward_target_call_topology_binding_summary_v1295.json"
    )
    evidence_path = (
        out_dir
        / "forward_target_call_topology_binding_evidence_v1295.json"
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
    print(f"v1291_target_rows:            {new_inv['row_count']}")
    print(f"v1291_combo_count:            {new_inv['combo_count']}")
    print(
        f"v1291_change_fields:          "
        f"{sorted(new_inv['change_fields'])}"
    )
    print(
        f"v1291_horizons:               "
        f"{sorted(new_inv['horizons'])}"
    )
    if old_inv is not None:
        print(f"v220_target_rows:             {old_inv['row_count']}")
        print(f"v220_combo_count:             {old_inv['combo_count']}")
        print(
            f"v220_change_fields:           "
            f"{sorted(old_inv['change_fields'])}"
        )
        print(
            f"v220_horizons:                "
            f"{sorted(old_inv['horizons'])}"
        )
    print(
        f"missing_v220_combos:          "
        f"{missing_from_v1291}"
    )
    print(
        f"extra_v1291_combos:           "
        f"{extra_in_v1291}"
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
