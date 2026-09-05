
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.241"

V1240_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_cumulative_history_summary_shadow_v1240/"
    "v148_cumulative_history_summary_shadow_evidence_v1240.json"
)
V1240_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_cumulative_history_summary_shadow_v1240/"
    "v148_cumulative_history_summary_shadow_summary_v1240.json"
)
CORE_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_multi_target.py"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_summary_residual_mismatch_classifier_v1241"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

NUMERIC_RE = re.compile(
    r"^(?P<path>[^:]+):(?P<lhs>[-+0-9.eEinfnaINFNAN]+)!=(?P<rhs>[-+0-9.eEinfnaINFNAN]+)$"
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def parse_number(text: str) -> float | None:
    try:
        return float(text)
    except Exception:
        return None


def classify_problem(problem: str) -> dict[str, Any]:
    text = str(problem)

    if "summary_field_set_mismatch" in text:
        return {
            "type": "field_set",
            "problem": text,
        }

    if "target_key_set_mismatch" in text:
        return {
            "type": "target_key_set",
            "problem": text,
        }

    m = NUMERIC_RE.match(text)
    if m:
        lhs = parse_number(m.group("lhs"))
        rhs = parse_number(m.group("rhs"))

        rec = {
            "type": "numeric_value",
            "path": m.group("path"),
            "lhs": lhs,
            "rhs": rhs,
            "problem": text,
            "abs_diff": None,
            "rel_diff": None,
            "both_nan": False,
            "same_infinity": False,
        }

        if lhs is not None and rhs is not None:
            rec["both_nan"] = math.isnan(lhs) and math.isnan(rhs)
            rec["same_infinity"] = (
                math.isinf(lhs)
                and math.isinf(rhs)
                and lhs == rhs
            )

            if math.isfinite(lhs) and math.isfinite(rhs):
                diff = abs(lhs - rhs)
                rec["abs_diff"] = diff
                denom = max(abs(lhs), abs(rhs), 1e-300)
                rec["rel_diff"] = diff / denom

        return rec

    return {
        "type": "other",
        "problem": text,
    }


def extract_summarize_source(core_path: Path) -> dict[str, Any]:
    lines = core_path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    ).splitlines()

    hits = []
    for i, line in enumerate(lines, 1):
        if "def _summarize" in line:
            start = max(1, i - 4)
            end = min(len(lines), i + 32)
            hits.append({
                "anchor_line": i,
                "lines": [
                    {
                        "line": j,
                        "text": lines[j - 1],
                    }
                    for j in range(start, end + 1)
                ],
            })

    return {
        "hit_count": len(hits),
        "hits": hits,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1240_evidence": repo / V1240_EVIDENCE_REL,
        "v1240_summary": repo / V1240_SUMMARY_REL,
        "core": repo / CORE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing required {label}: {path}")

    wf = read_json(required["workflow"])
    if wf.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    s1240 = read_json(required["v1240_summary"])
    ev1240 = read_json(required["v1240_evidence"])

    if (
        s1240.get("decision")
        != "CUMULATIVE_HISTORY_SUMMARY_SHADOW_PARITY_BLOCKED"
    ):
        raise RuntimeError("v1.0.240 is not in expected blocked state")

    if s1240.get("summary_parity_mismatch_count") != 5:
        raise RuntimeError(
            "expected exactly five v1.0.240 residual mismatches"
        )

    print("--- v1.4.8 residual summary-mismatch classifier v1.0.241 ---")
    print("Forecast replay:              NO")
    print("history read:                 NO")
    print("model load:                   NO")
    print("source mutation:              NO")
    print(f"v1240 parity queries:         {s1240.get('summary_parity_query_count')}")
    print(f"v1240 parity passes:          {s1240.get('summary_parity_pass_count')}")
    print(f"v1240 residual mismatches:    {s1240.get('summary_parity_mismatch_count')}")
    print()

    mismatch_records = ev1240.get("mismatch_records") or []

    classified = []
    type_counts: dict[str, int] = {}
    max_abs_diff = 0.0
    max_rel_diff = 0.0
    finite_numeric_count = 0
    nonfinite_numeric_count = 0

    print("--- exact residual mismatch records ---")

    for idx, rec in enumerate(mismatch_records, 1):
        problems = rec.get("problems") or []
        problem_classifications = [
            classify_problem(problem)
            for problem in problems
        ]

        for p in problem_classifications:
            t = p["type"]
            type_counts[t] = type_counts.get(t, 0) + 1

            if t == "numeric_value":
                if p.get("abs_diff") is not None:
                    finite_numeric_count += 1
                    max_abs_diff = max(
                        max_abs_diff,
                        float(p["abs_diff"]),
                    )
                    if p.get("rel_diff") is not None:
                        max_rel_diff = max(
                            max_rel_diff,
                            float(p["rel_diff"]),
                        )
                else:
                    nonfinite_numeric_count += 1

        out_rec = {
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
            "problems": problem_classifications,
        }
        classified.append(out_rec)

        print(
            f"[{idx}] phase={out_rec['phase']} "
            f"kind={out_rec['kind']} "
            f"key={out_rec['key_repr']} "
            f"as_of={out_rec['as_of']} "
            f"completed={out_rec['completed_row_count']}"
        )
        for problem in problem_classifications:
            print(
                "  "
                + json.dumps(
                    problem,
                    sort_keys=True,
                    default=str,
                )
            )
    print()

    summarize_source = extract_summarize_source(
        required["core"]
    )

    print("--- accepted _summarize source ---")
    for hit in summarize_source["hits"]:
        for line in hit["lines"]:
            print(
                f"{line['line']:5d}: {line['text']}"
            )
    print()

    numeric_only = (
        bool(classified)
        and all(
            p["type"] == "numeric_value"
            for rec in classified
            for p in rec["problems"]
        )
    )

    all_finite_tiny = (
        numeric_only
        and nonfinite_numeric_count == 0
        and max_abs_diff <= 1e-12
    )

    any_structural = any(
        p["type"] in {
            "field_set",
            "target_key_set",
            "other",
        }
        for rec in classified
        for p in rec["problems"]
    )

    any_nonfinite = nonfinite_numeric_count > 0

    if any_structural:
        residual_class = "structural_or_contract_mismatch"
        decision = "V148_SUMMARY_RESIDUAL_MISMATCH_STRUCTURAL"
        next_gate = "RECONCILE_ONLY_EXACT_STRUCTURAL_MISMATCH"
    elif any_nonfinite:
        residual_class = "nonfinite_value_semantics"
        decision = "V148_SUMMARY_RESIDUAL_NONFINITE_SEMANTICS_BOUND"
        next_gate = "RECONCILE_ONLY_NONFINITE_SUMMARY_SEMANTICS"
    elif all_finite_tiny:
        residual_class = "finite_floating_point_accumulation_difference"
        decision = "V148_SUMMARY_RESIDUAL_FLOAT_ACCUMULATION_BOUND"
        next_gate = "PROVE_FORECAST_OUTPUT_PARITY_WITH_NUMERICALLY_EQUIVALENT_SHADOW"
    elif numeric_only:
        residual_class = "material_numeric_value_mismatch"
        decision = "V148_SUMMARY_RESIDUAL_MATERIAL_NUMERIC_MISMATCH"
        next_gate = "RECONCILE_ONLY_EXACT_NUMERIC_ACCUMULATION_ORDER"
    else:
        residual_class = "unclassified"
        decision = "V148_SUMMARY_RESIDUAL_MISMATCH_UNCLASSIFIED"
        next_gate = "INSPECT_ONLY_CLASSIFIED_RESIDUAL_RECORDS"

    ready = residual_class != "unclassified"

    blockers = []
    warnings = []

    if not classified:
        blockers.append("no_residual_mismatch_records_in_v1240_evidence")
        ready = False

    if len(classified) != 5:
        warnings.append(
            f"v1240 summary said 5 mismatch records but evidence contains {len(classified)}"
        )

    if any_structural:
        blockers.append(
            "residual_structural_mismatch_present"
        )

    if residual_class == "material_numeric_value_mismatch":
        blockers.append(
            "residual_numeric_difference_exceeds_tiny_float_classification"
        )

    if any_nonfinite:
        blockers.append(
            "residual_nonfinite_summary_value_semantics_not_reconciled"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": (
            "signalforge_v148_summary_residual_mismatch_classifier_evidence"
        ),
        "runtime_version": VERSION,
        "v1240_summary": {
            "parity_query_count": s1240.get(
                "summary_parity_query_count"
            ),
            "parity_pass_count": s1240.get(
                "summary_parity_pass_count"
            ),
            "parity_mismatch_count": s1240.get(
                "summary_parity_mismatch_count"
            ),
            "aggregate_speedup_ratio": s1240.get(
                "aggregate_bounded_speedup_ratio"
            ),
        },
        "classified_mismatch_records": classified,
        "problem_type_counts": type_counts,
        "finite_numeric_problem_count": finite_numeric_count,
        "nonfinite_numeric_problem_count": nonfinite_numeric_count,
        "max_abs_diff": max_abs_diff,
        "max_rel_diff": max_rel_diff,
        "numeric_only": numeric_only,
        "all_finite_tiny": all_finite_tiny,
        "any_structural": any_structural,
        "any_nonfinite": any_nonfinite,
        "residual_class": residual_class,
        "accepted_summarize_source": summarize_source,
        "forecast_replay_used": False,
        "history_data_read_used": False,
        "model_load_used": False,
        "source_mutation_used": False,
    }

    evidence_path = (
        out_dir
        / "v148_summary_residual_mismatch_classifier_evidence_v1241.json"
    )
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": (
            "signalforge_v148_summary_residual_mismatch_classifier_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "residual_class": residual_class,
        "residual_mismatch_record_count": len(classified),
        "problem_type_counts": type_counts,
        "finite_numeric_problem_count": finite_numeric_count,
        "nonfinite_numeric_problem_count": nonfinite_numeric_count,
        "max_abs_diff": max_abs_diff,
        "max_rel_diff": max_rel_diff,
        "aggregate_speedup_ratio_from_v1240": s1240.get(
            "aggregate_bounded_speedup_ratio"
        ),
        "full_history_materialization_authorized": False,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }

    summary_path = (
        out_dir
        / "v148_summary_residual_mismatch_classifier_summary_v1241.json"
    )
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"residual_class:               {residual_class}")
    print(f"residual_records:             {len(classified)}")
    print(f"problem_type_counts:          {type_counts}")
    print(f"finite_numeric_problems:      {finite_numeric_count}")
    print(f"nonfinite_numeric_problems:   {nonfinite_numeric_count}")
    print(f"max_abs_diff:                 {max_abs_diff}")
    print(f"max_rel_diff:                 {max_rel_diff}")
    print(
        f"v1240_speedup_ratio:          "
        f"{s1240.get('aggregate_bounded_speedup_ratio')}"
    )
    print("Forecast replay used:         False")
    print("history read used:            False")
    print("full_history_authorized:      False")
    print(f"warning_count:                {len(warnings)}")
    for warning in warnings:
        print(f"  WARNING: {warning}")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
