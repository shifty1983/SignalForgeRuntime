
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.242"

V1241_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_summary_residual_mismatch_classifier_v1241/"
    "v148_summary_residual_mismatch_classifier_evidence_v1241.json"
)
V1241_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_summary_residual_mismatch_classifier_v1241/"
    "v148_summary_residual_mismatch_classifier_summary_v1241.json"
)
V1240_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_cumulative_history_summary_shadow_v1240/"
    "v148_cumulative_history_summary_shadow_evidence_v1240.json"
)
CORE_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_multi_target.py"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_target_key_set_residual_trace_v1242"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

TARGET_SET_RE = re.compile(
    r"target_key_set_mismatch:"
    r"original=(?P<original>\[.*?\])\s+"
    r"shadow=(?P<shadow>\[.*\])$"
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def safe_literal_list(text: str) -> list[Any] | None:
    try:
        value = ast.literal_eval(text)
    except Exception:
        return None
    return value if isinstance(value, list) else None


def parse_target_set_problem(problem: str) -> dict[str, Any]:
    text = str(problem)
    m = TARGET_SET_RE.search(text)

    if not m:
        return {
            "parsed": False,
            "problem": text,
        }

    original_list = safe_literal_list(m.group("original"))
    shadow_list = safe_literal_list(m.group("shadow"))

    if original_list is None or shadow_list is None:
        return {
            "parsed": False,
            "problem": text,
            "original_text": m.group("original"),
            "shadow_text": m.group("shadow"),
        }

    original = {str(x) for x in original_list}
    shadow = {str(x) for x in shadow_list}

    return {
        "parsed": True,
        "problem": text,
        "original": sorted(original),
        "shadow": sorted(shadow),
        "missing_from_shadow": sorted(original - shadow),
        "extra_in_shadow": sorted(shadow - original),
        "original_count": len(original),
        "shadow_count": len(shadow),
    }


def source_method_block(
    path: Path,
    class_name: str,
    method_names: tuple[str, ...],
) -> dict[str, Any]:
    source = path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(source)

    cls = None
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            cls = node
            break

    if cls is None:
        return {
            "class_found": False,
            "methods": {},
        }

    methods = {}

    for node in cls.body:
        if (
            isinstance(node, ast.FunctionDef)
            and node.name in method_names
        ):
            methods[node.name] = {
                "line": node.lineno,
                "end_line": getattr(node, "end_lineno", node.lineno),
                "source": ast.get_source_segment(source, node),
            }

    return {
        "class_found": True,
        "methods": methods,
    }


def classify_pattern(records: list[dict[str, Any]]) -> dict[str, Any]:
    missing_counter: dict[str, int] = {}
    extra_counter: dict[str, int] = {}
    kinds: dict[str, int] = {}
    phases: dict[str, int] = {}
    scopes = []

    all_missing_only = True
    all_extra_only = True
    all_one_sided = True

    for rec in records:
        kinds[str(rec.get("kind"))] = kinds.get(str(rec.get("kind")), 0) + 1
        phases[str(rec.get("phase"))] = phases.get(str(rec.get("phase")), 0) + 1

        parsed = rec.get("parsed_problem") or {}
        missing = parsed.get("missing_from_shadow") or []
        extra = parsed.get("extra_in_shadow") or []

        for target in missing:
            missing_counter[target] = missing_counter.get(target, 0) + 1

        for target in extra:
            extra_counter[target] = extra_counter.get(target, 0) + 1

        if extra:
            all_missing_only = False
        if missing:
            all_extra_only = False
        if missing and extra:
            all_one_sided = False

        scopes.append({
            "phase": rec.get("phase"),
            "kind": rec.get("kind"),
            "key_repr": rec.get("key_repr"),
            "as_of": rec.get("as_of"),
            "completed_row_count": rec.get("completed_row_count"),
            "missing_from_shadow": missing,
            "extra_in_shadow": extra,
        })

    return {
        "missing_target_counts": dict(
            sorted(
                missing_counter.items(),
                key=lambda kv: (-kv[1], kv[0]),
            )
        ),
        "extra_target_counts": dict(
            sorted(
                extra_counter.items(),
                key=lambda kv: (-kv[1], kv[0]),
            )
        ),
        "kind_counts": kinds,
        "phase_counts": phases,
        "all_mismatches_missing_only": all_missing_only,
        "all_mismatches_extra_only": all_extra_only,
        "all_mismatches_one_sided": all_one_sided,
        "scopes": scopes,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1241_evidence": repo / V1241_EVIDENCE_REL,
        "v1241_summary": repo / V1241_SUMMARY_REL,
        "v1240_evidence": repo / V1240_EVIDENCE_REL,
        "core": repo / CORE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing required {label}: {path}")

    wf = read_json(required["workflow"])
    if wf.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    s1241 = read_json(required["v1241_summary"])
    ev1241 = read_json(required["v1241_evidence"])
    ev1240 = read_json(required["v1240_evidence"])

    if (
        s1241.get("decision")
        != "V148_SUMMARY_RESIDUAL_MISMATCH_STRUCTURAL"
    ):
        raise RuntimeError("v1.0.241 is not in expected structural state")

    if s1241.get("problem_type_counts") != {"target_key_set": 5}:
        raise RuntimeError(
            "v1.0.241 residuals are not exactly five target-key-set mismatches"
        )

    print("--- v1.4.8 target-key residual trace v1.0.242 ---")
    print("Forecast replay:              NO")
    print("history read:                 NO")
    print("model load:                   NO")
    print("source mutation:              NO")
    print("residual mismatch count:      5")
    print()

    raw_mismatches = ev1240.get("mismatch_records") or []

    traced_records = []

    print("--- exact target-set residuals ---")

    for idx, rec in enumerate(raw_mismatches, 1):
        problems = rec.get("problems") or []
        target_set_problems = [
            p
            for p in problems
            if "target_key_set_mismatch" in str(p)
        ]

        if not target_set_problems:
            continue

        # v1.0.241 proved one structural type only. Keep each record's exact
        # target-set problem as the authority.
        parsed = parse_target_set_problem(
            str(target_set_problems[0])
        )

        traced = {
            "index": idx,
            "phase": rec.get("phase", "bounded"),
            "kind": rec.get("kind"),
            "key_repr": rec.get("key_repr"),
            "as_of": rec.get("as_of"),
            "completed_row_count": rec.get("completed_row_count"),
            "original_summary_target_count": rec.get(
                "original_summary_target_count"
            ),
            "shadow_summary_target_count": rec.get(
                "shadow_summary_target_count"
            ),
            "parsed_problem": parsed,
        }

        traced_records.append(traced)

        print(
            f"[{idx}] phase={traced['phase']} "
            f"kind={traced['kind']} "
            f"key={traced['key_repr']} "
            f"as_of={traced['as_of']} "
            f"completed={traced['completed_row_count']}"
        )
        print(
            f"  missing_from_shadow="
            f"{parsed.get('missing_from_shadow')}"
        )
        print(
            f"  extra_in_shadow="
            f"{parsed.get('extra_in_shadow')}"
        )
    print()

    pattern = classify_pattern(traced_records)

    print("--- residual pattern ---")
    print(json.dumps(pattern, indent=2, default=str))
    print()

    source_contract = source_method_block(
        required["core"],
        "ChronologySafeForecastHistoryStore",
        ("_completed", "_summarize"),
    )

    print("--- accepted history methods ---")
    for method_name, rec in source_contract["methods"].items():
        print(
            f"--- {method_name} lines {rec['line']}-{rec['end_line']} ---"
        )
        print(rec["source"])
        print()

    blockers = []
    warnings = []

    if len(traced_records) != 5:
        blockers.append(
            f"expected_five_target_set_records_found:{len(traced_records)}"
        )

    if any(
        not (rec.get("parsed_problem") or {}).get("parsed")
        for rec in traced_records
    ):
        blockers.append(
            "one_or_more_target_set_problem_strings_not_parsed"
        )

    missing_counts = pattern["missing_target_counts"]
    extra_counts = pattern["extra_target_counts"]

    if pattern["all_mismatches_missing_only"]:
        residual_direction = "shadow_missing_targets_present_in_original"
    elif pattern["all_mismatches_extra_only"]:
        residual_direction = "shadow_carries_extra_targets_absent_from_original"
    elif pattern["all_mismatches_one_sided"]:
        residual_direction = "mixed_one_sided_target_membership"
    else:
        residual_direction = "two_sided_target_membership_mismatch"

    # Likely root-cause direction:
    # If shadow has extra targets, monotone cumulative state is retaining a
    # target that original _summarize omits at that query. That cannot happen
    # if the eligible row set only grows and the target had a non-None value
    # previously, so it points toward a key/query-state collision or a query
    # sequence not monotone for that exact (kind,key).
    #
    # If shadow is missing targets, it points toward eligibility/cursor advance
    # failing to process a row that original includes.
    if residual_direction == "shadow_carries_extra_targets_absent_from_original":
        recommended_next = (
            "TRACE_ONLY_STATE_KEY_COLLISION_OR_NONMONOTONE_QUERY_FOR_FIVE_SCOPES"
        )
    elif residual_direction == "shadow_missing_targets_present_in_original":
        recommended_next = (
            "TRACE_ONLY_CURSOR_STOP_AND_ELIGIBLE_ROW_BOUNDARY_FOR_FIVE_SCOPES"
        )
    else:
        recommended_next = (
            "TRACE_ONLY_EXACT_ROW_MEMBERSHIP_FOR_FIVE_SCOPES"
        )

    ready = not blockers

    decision = (
        "V148_TARGET_KEY_SET_RESIDUAL_EXACTLY_TRACED"
        if ready
        else
        "V148_TARGET_KEY_SET_RESIDUAL_TRACE_BLOCKED"
    )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": (
            "signalforge_v148_target_key_set_residual_trace_evidence"
        ),
        "runtime_version": VERSION,
        "traced_records": traced_records,
        "pattern": pattern,
        "residual_direction": residual_direction,
        "accepted_history_methods": source_contract,
        "v1240_shadow_state_key_count": ev1240.get(
            "shadow_state_key_count"
        ),
        "v1240_shadow_update_row_count": ev1240.get(
            "shadow_update_row_count"
        ),
        "v1240_shadow_query_count": ev1240.get(
            "shadow_query_count"
        ),
        "forecast_replay_used": False,
        "history_data_read_used": False,
        "model_load_used": False,
        "source_mutation_used": False,
    }

    evidence_path = (
        out_dir
        / "v148_target_key_set_residual_trace_evidence_v1242.json"
    )
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": (
            "signalforge_v148_target_key_set_residual_trace_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "residual_record_count": len(traced_records),
        "residual_direction": residual_direction,
        "missing_target_counts": missing_counts,
        "extra_target_counts": extra_counts,
        "kind_counts": pattern["kind_counts"],
        "phase_counts": pattern["phase_counts"],
        "full_history_materialization_authorized": False,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": recommended_next,
        "evidence": str(evidence_path),
    }

    summary_path = (
        out_dir
        / "v148_target_key_set_residual_trace_summary_v1242.json"
    )
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"residual_records:             {len(traced_records)}")
    print(f"residual_direction:           {residual_direction}")
    print(f"missing_target_counts:        {missing_counts}")
    print(f"extra_target_counts:          {extra_counts}")
    print(f"kind_counts:                  {pattern['kind_counts']}")
    print(f"phase_counts:                 {pattern['phase_counts']}")
    print("Forecast replay used:         False")
    print("history read used:            False")
    print("full_history_authorized:      False")
    print(f"warning_count:                {len(warnings)}")
    for warning in warnings:
        print(f"  WARNING: {warning}")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {recommended_next}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
