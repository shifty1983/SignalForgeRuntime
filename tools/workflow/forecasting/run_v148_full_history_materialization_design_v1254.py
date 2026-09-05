
from __future__ import annotations

import argparse
import ast
import collections
import json
import math
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.254"

V1253_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_three_date_final_proxy_chronological_parity_v1253/"
    "v148_three_date_final_proxy_chronological_forecast_parity_summary_v1253.json"
)
V1253_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_three_date_final_proxy_chronological_parity_v1253/"
    "v148_three_date_final_proxy_chronological_forecast_parity_evidence_v1253.json"
)
V220_TARGET_REL = Path(
    "artifacts/current_run/04_full_physical_surface_targets_v1220/"
    "historical_physical_surface_forward_targets_v1220.jsonl"
)
V220_SUMMARY_REL = Path(
    "artifacts/current_run/04_full_physical_surface_targets_v1220/"
    "full_physical_surface_targets_summary_v1220.json"
)
V220_CONTRACT_REL = Path(
    "artifacts/current_run/04_full_physical_surface_targets_v1220/"
    "full_physical_surface_targets_contract_v1220.json"
)
CORE_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_multi_target.py"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_full_history_materialization_design_v1254"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

DATE_CANDIDATES = (
    "decision_date",
    "observation_date",
    "surface_date",
    "date",
    "as_of_date",
    "feature_date",
    "current_date",
)

HORIZON_CANDIDATES = (
    "horizon_days",
    "horizon",
)

TARGET_EXACT_CANDIDATES = {
    "atm": (
        "atm_iv_change",
        "atm_iv_level_change",
        "atm_iv_forward_change",
        "physical_atm_iv_change",
        "atm_iv_change_target",
    ),
    "skew": (
        "skew_25delta_iv_change",
        "skew_25d_iv_change",
        "physical_skew_25delta_iv_change",
    ),
    "term": (
        "atm_term_slope_change",
        "physical_atm_term_slope_change",
        "term_slope_change",
    ),
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except Exception:
        return False


def flatten(
    obj: Any,
    prefix: str = "",
    out: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if out is None:
        out = {}

    if isinstance(obj, dict):
        for key, value in obj.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            if isinstance(value, dict):
                flatten(value, path, out)
            else:
                out[path] = value

    return out


def choose_path(
    paths: set[str],
    candidates: tuple[str, ...],
) -> str | None:
    for candidate in candidates:
        exact = [
            p
            for p in paths
            if p == candidate
            or p.endswith("." + candidate)
        ]
        if exact:
            exact.sort(
                key=lambda p: (
                    p.count("."),
                    len(p),
                    p,
                )
            )
            return exact[0]

    return None


def choose_target_paths(
    paths: set[str],
) -> dict[str, str | None]:
    chosen: dict[str, str | None] = {}

    for coord, candidates in TARGET_EXACT_CANDIDATES.items():
        bound = choose_path(
            paths,
            candidates,
        )

        if bound is None:
            fallback = []

            for path in paths:
                low = path.lower()

                if coord == "atm":
                    if (
                        "atm" in low
                        and "iv" in low
                        and "change" in low
                        and "term" not in low
                    ):
                        fallback.append(path)

                elif coord == "skew":
                    if (
                        "skew" in low
                        and "change" in low
                    ):
                        fallback.append(path)

                elif coord == "term":
                    if (
                        "term" in low
                        and "slope" in low
                        and "change" in low
                    ):
                        fallback.append(path)

            if fallback:
                fallback.sort(
                    key=lambda p: (
                        p.count("."),
                        len(p),
                        p,
                    )
                )
                bound = fallback[0]

        chosen[coord] = bound

    return chosen


def parse_date_text(value: Any) -> str | None:
    if value in (None, ""):
        return None

    text = str(value)
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", text)

    if not m:
        return None

    return m.group(1)


def scan_v220_targets(
    path: Path,
) -> dict[str, Any]:
    sample_flat = []
    all_paths = set()

    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue

            obj = json.loads(s)
            if not isinstance(obj, dict):
                continue

            flat = flatten(obj)
            sample_flat.append(flat)
            all_paths.update(flat)

            if len(sample_flat) >= 250:
                break

    date_path = choose_path(
        all_paths,
        DATE_CANDIDATES,
    )
    horizon_path = choose_path(
        all_paths,
        HORIZON_CANDIDATES,
    )
    target_paths = choose_target_paths(
        all_paths,
    )

    if date_path is None:
        raise RuntimeError(
            f"unable to bind v220 decision-date field from paths: "
            f"{sorted(all_paths)[:200]}"
        )

    if horizon_path is None:
        raise RuntimeError(
            "unable to bind v220 horizon field"
        )

    if any(
        path is None
        for path in target_paths.values()
    ):
        raise RuntimeError(
            f"unable to bind all three physical target coordinates: "
            f"{target_paths}"
        )

    row_count = 0
    dates_all = set()
    dates_any_target = set()
    rows_any_target = 0

    by_date = collections.defaultdict(
        lambda: {
            "rows": 0,
            "rows_any_target": 0,
            "horizons": set(),
            "atm_rows": 0,
            "skew_rows": 0,
            "term_rows": 0,
        }
    )

    by_horizon = collections.defaultdict(
        lambda: {
            "rows": 0,
            "rows_any_target": 0,
            "dates_any_target": set(),
            "atm_rows": 0,
            "skew_rows": 0,
            "term_rows": 0,
        }
    )

    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue

            obj = json.loads(s)
            if not isinstance(obj, dict):
                continue

            flat = flatten(obj)
            row_count += 1

            day = parse_date_text(
                flat.get(date_path)
            )

            try:
                horizon = int(
                    flat.get(horizon_path)
                )
            except Exception:
                horizon = None

            if day is None or horizon is None:
                continue

            dates_all.add(day)

            coord_present = {
                coord: finite(
                    flat.get(target_path)
                )
                for coord, target_path
                in target_paths.items()
            }

            any_target = any(
                coord_present.values()
            )

            drec = by_date[day]
            drec["rows"] += 1
            drec["horizons"].add(horizon)

            hrec = by_horizon[horizon]
            hrec["rows"] += 1

            if any_target:
                rows_any_target += 1
                dates_any_target.add(day)
                drec["rows_any_target"] += 1
                hrec["rows_any_target"] += 1
                hrec["dates_any_target"].add(day)

            for coord in ("atm", "skew", "term"):
                if coord_present[coord]:
                    drec[f"{coord}_rows"] += 1
                    hrec[f"{coord}_rows"] += 1

    dates_required = sorted(
        dates_any_target
    )

    date_records = []

    for day in sorted(by_date):
        rec = by_date[day]
        date_records.append({
            "decision_date": day,
            "rows": rec["rows"],
            "rows_any_target": rec["rows_any_target"],
            "horizons": sorted(rec["horizons"]),
            "atm_rows": rec["atm_rows"],
            "skew_rows": rec["skew_rows"],
            "term_rows": rec["term_rows"],
            "required_for_forecast_replay": (
                rec["rows_any_target"] > 0
            ),
        })

    horizon_records = {}

    for horizon in sorted(by_horizon):
        rec = by_horizon[horizon]
        horizon_records[str(horizon)] = {
            "rows": rec["rows"],
            "rows_any_target": rec["rows_any_target"],
            "date_count_any_target": len(
                rec["dates_any_target"]
            ),
            "atm_rows": rec["atm_rows"],
            "skew_rows": rec["skew_rows"],
            "term_rows": rec["term_rows"],
        }

    return {
        "row_count": row_count,
        "rows_any_physical_target": rows_any_target,
        "date_path": date_path,
        "horizon_path": horizon_path,
        "target_paths": target_paths,
        "all_date_count": len(dates_all),
        "all_dates": sorted(dates_all),
        "required_date_count": len(dates_required),
        "required_dates": dates_required,
        "excluded_zero_target_dates": sorted(
            dates_all - dates_any_target
        ),
        "first_required_date": (
            dates_required[0]
            if dates_required
            else None
        ),
        "last_required_date": (
            dates_required[-1]
            if dates_required
            else None
        ),
        "date_records": date_records,
        "horizon_records": horizon_records,
        "sample_paths": sorted(all_paths),
    }


def seg(source: str, node: ast.AST | None) -> str:
    if node is None:
        return ""
    try:
        return ast.get_source_segment(source, node) or ast.unparse(node)
    except Exception:
        return ""


def parent_map(root: ast.AST) -> dict[ast.AST, ast.AST]:
    out = {}
    for node in ast.walk(root):
        for child in ast.iter_child_nodes(node):
            out[child] = node
    return out


def containing_function(
    tree: ast.AST,
    node: ast.AST,
) -> ast.FunctionDef | None:
    line = getattr(node, "lineno", None)

    if line is None:
        return None

    matches = []

    for candidate in ast.walk(tree):
        if not isinstance(candidate, ast.FunctionDef):
            continue

        end = getattr(
            candidate,
            "end_lineno",
            candidate.lineno,
        )

        if candidate.lineno <= line <= end:
            matches.append(candidate)

    if not matches:
        return None

    matches.sort(
        key=lambda n: (
            getattr(n, "end_lineno", n.lineno) - n.lineno,
            n.lineno,
        )
    )
    return matches[0]


def listcomp_assignment(
    comp: ast.AST,
    parents: dict[ast.AST, ast.AST],
) -> tuple[str | None, ast.AST | None]:
    current = comp

    for _ in range(8):
        p = parents.get(current)

        if p is None:
            return None, None

        if isinstance(p, ast.Assign):
            names = [
                target.id
                for target in p.targets
                if isinstance(target, ast.Name)
            ]
            return (
                names[0]
                if len(names) == 1
                else None,
                p,
            )

        if isinstance(p, ast.AnnAssign):
            if isinstance(p.target, ast.Name):
                return p.target.id, p

        current = p

    return None, None


def classify_variable_uses(
    fn: ast.FunctionDef,
    name: str,
    after_line: int,
    source: str,
    parents: dict[ast.AST, ast.AST],
) -> list[dict[str, Any]]:
    uses = []

    for node in ast.walk(fn):
        if not (
            isinstance(node, ast.Name)
            and isinstance(node.ctx, ast.Load)
            and node.id == name
            and node.lineno > after_line
        ):
            continue

        p = parents.get(node)
        use_type = "other"
        operation = None

        if isinstance(p, ast.Call) and node in p.args:
            operation = seg(source, p.func)
            use_type = "call_argument"

        elif isinstance(p, ast.Subscript) and p.value is node:
            operation = f"subscript:{seg(source, p.slice)}"
            use_type = "subscript"

        elif isinstance(p, ast.Compare):
            operation = seg(source, p)
            use_type = "comparison"

        elif isinstance(p, ast.BinOp):
            operation = type(p.op).__name__
            use_type = "binary_op"

        elif isinstance(p, ast.UnaryOp):
            operation = type(p.op).__name__
            use_type = "unary_op"

        elif isinstance(p, ast.IfExp):
            operation = "ifexp"
            use_type = "conditional"

        elif isinstance(p, ast.Return):
            operation = "return"
            use_type = "return"

        uses.append({
            "line": node.lineno,
            "use_type": use_type,
            "operation": operation,
            "parent_source": seg(source, p),
        })

    uses.sort(
        key=lambda r: (
            r["line"],
            r["use_type"],
        )
    )
    return uses


def classify_hotpath_strategy(
    variable_uses: list[dict[str, Any]],
) -> dict[str, Any]:
    operations = [
        str(rec.get("operation") or "")
        for rec in variable_uses
    ]

    lower_ops = [
        op.lower()
        for op in operations
    ]

    if not operations:
        return {
            "class": "variable_not_consumed_after_comprehension",
            "rolling_exact_candidate": False,
            "recommended_next": (
                "INSPECT_ONLY_EXPECTED_RETURN_COMPREHENSION_ASSIGNMENT"
            ),
        }

    if all(
        any(
            token in op
            for token in (
                "len",
                "sum",
                "mean",
                "fmean",
                "min",
                "max",
            )
        )
        for op in lower_ops
    ):
        return {
            "class": "additive_or_monotone_statistic",
            "rolling_exact_candidate": True,
            "recommended_next": (
                "BUILD_EXPECTED_RETURN_ROLLING_SUFFICIENT_STATISTIC_PARITY_CANARY"
            ),
        }

    if any(
        token in " ".join(lower_ops)
        for token in (
            "median",
            "quantile",
            "percentile",
            "sorted",
        )
    ):
        return {
            "class": "order_statistic",
            "rolling_exact_candidate": False,
            "recommended_next": (
                "BUILD_EXPECTED_RETURN_PREFIX_VALUE_CACHE_PARITY_CANARY"
            ),
        }

    if any(
        token in " ".join(lower_ops)
        for token in (
            "stdev",
            "pstdev",
            "std",
            "variance",
            "pvariance",
        )
    ):
        return {
            "class": "dispersion_statistic",
            "rolling_exact_candidate": "needs_exact_algorithm_binding",
            "recommended_next": (
                "BIND_EXPECTED_RETURN_DISPERSION_ALGORITHM_BEFORE_OPTIMIZATION"
            ),
        }

    return {
        "class": "general_list_consumer",
        "rolling_exact_candidate": False,
        "recommended_next": (
            "BUILD_EXPECTED_RETURN_PREFIX_VALUE_CACHE_PARITY_CANARY"
        ),
    }


def inspect_expected_return_hotpath(
    path: Path,
) -> dict[str, Any]:
    source = path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(source)
    parents = parent_map(tree)

    matches = []

    for node in ast.walk(tree):
        if not isinstance(
            node,
            (
                ast.ListComp,
                ast.GeneratorExp,
                ast.SetComp,
            ),
        ):
            continue

        text = seg(source, node)

        if (
            "global_rows" not in text
            or "expected_return" not in text
        ):
            continue

        fn = containing_function(
            tree,
            node,
        )

        assigned_name, assignment_node = (
            listcomp_assignment(
                node,
                parents,
            )
        )

        uses = []

        if (
            fn is not None
            and assigned_name is not None
            and assignment_node is not None
        ):
            uses = classify_variable_uses(
                fn,
                assigned_name,
                getattr(
                    assignment_node,
                    "lineno",
                    node.lineno,
                ),
                source,
                parents,
            )

        match = {
            "comprehension_type": type(node).__name__,
            "line": node.lineno,
            "source": text,
            "function": fn.name if fn else None,
            "function_source": seg(source, fn) if fn else None,
            "assigned_name": assigned_name,
            "assignment_source": seg(
                source,
                assignment_node,
            ),
            "variable_uses": uses,
            "strategy": classify_hotpath_strategy(
                uses
            ),
        }
        matches.append(match)

    matches.sort(
        key=lambda r: r["line"]
    )

    strategy_classes = sorted({
        match["strategy"]["class"]
        for match in matches
    })

    recommended = sorted({
        str(
            match["strategy"][
                "recommended_next"
            ]
        )
        for match in matches
    })

    return {
        "match_count": len(matches),
        "matches": matches,
        "strategy_classes": strategy_classes,
        "recommended_next_actions": recommended,
    }


def materialization_design(
    target_scan: dict[str, Any],
    hotpath: dict[str, Any],
    s1253: dict[str, Any],
) -> dict[str, Any]:
    required_dates = target_scan[
        "required_dates"
    ]

    return {
        "required_decision_date_rule": (
            "replay only v220 physical-forward-target dates having at least "
            "one finite ATM, skew, or term target; coordinate availability is "
            "independent and no all-three requirement is imposed"
        ),
        "required_date_count": len(
            required_dates
        ),
        "first_required_date": (
            required_dates[0]
            if required_dates
            else None
        ),
        "last_required_date": (
            required_dates[-1]
            if required_dates
            else None
        ),
        "execution_order": (
            "strict ascending decision_date"
        ),
        "process_model": (
            "single Python process per materialization session"
        ),
        "history_model": (
            "one physical ChronologySafeForecastHistoryStore load per session"
        ),
        "adapter_model": (
            "one final-proxy chronological rolling adapter instance per session"
        ),
        "date_partition_contract": (
            "one atomic output directory per decision date containing exact "
            "calibrated_replay persistence"
        ),
        "resume_contract": {
            "completed_partition_detection": (
                "partition is reusable only if exact expected replay file exists "
                "and local shape/finite-field validation passes"
            ),
            "restart_state_reconstruction": (
                "do not replay completed dates merely to rebuild rolling state; "
                "prime adapter directly to the latest accepted completed date "
                "from underlying history rows, then continue with the next date"
            ),
            "restart_state_parity_proof_required": True,
            "state_checkpoint_serialization_required": False,
            "reason": (
                "direct monotone priming avoids opaque/pickle state and should "
                "be exactly reproducible from canonical history"
            ),
        },
        "full_run_authorization_preconditions": [
            "prove direct adapter priming/restart parity",
            "resolve or explicitly accept expected_return iteration hotspot",
            "bind exact required date manifest",
            "preserve 70 GiB hard floor + 5 GiB reserve",
        ],
        "known_three_date_performance": (
            s1253.get(
                "date_results_compact"
            )
        ),
        "known_three_date_aggregate_speedup_ratio": (
            s1253.get(
                "aggregate_replay_speedup_ratio"
            )
        ),
        "known_iteration_hotspot_total_yields": (
            s1253.get(
                "final_iter_row_yields"
            )
        ),
        "hotpath_strategy": hotpath,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--repo",
        required=True,
    )
    args = ap.parse_args()

    repo = Path(
        args.repo
    ).resolve()

    required = {
        "v1253_summary": repo / V1253_SUMMARY_REL,
        "v1253_evidence": repo / V1253_EVIDENCE_REL,
        "v220_targets": repo / V220_TARGET_REL,
        "v220_summary": repo / V220_SUMMARY_REL,
        "v220_contract": repo / V220_CONTRACT_REL,
        "core": repo / CORE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing required {label}: {path}"
            )

    workflow = read_json(
        required["workflow"]
    )

    if (
        workflow.get("active_next_stage_id")
        != "04j_structure_valuation"
    ):
        raise RuntimeError(
            "workflow/current active stage is not 04j"
        )

    free_gib = (
        shutil.disk_usage(repo).free
        / (1024 ** 3)
    )

    if (
        free_gib - DISK_RESERVE_GIB
        < DISK_FLOOR_GIB
    ):
        raise RuntimeError(
            "disk safety floor failed"
        )

    s1253 = read_json(
        required["v1253_summary"]
    )

    if (
        s1253.get("decision")
        != "THREE_DATE_FINAL_PROXY_CHRONOLOGICAL_FORECAST_EXACT_PARITY_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.253 three-date chronological Forecast parity is not proven"
        )

    if (
        not s1253.get(
            "all_dates_semantic_parity"
        )
        or not s1253.get(
            "all_dates_exact_byte_parity"
        )
        or s1253.get(
            "final_original_fallback_count"
        ) != 0
        or s1253.get(
            "final_decreasing_asof_count"
        ) != 0
    ):
        raise RuntimeError(
            "v1.0.253 exact carry-forward contract is incomplete"
        )

    print(
        "--- v1.4.8 full-history materialization design v1.0.254 ---"
    )
    print(
        "Forecast replay:              NO"
    )
    print(
        "history load:                 NO"
    )
    print(
        "model load:                   NO"
    )
    print(
        "source mutation:              NO"
    )
    print()

    print(
        "--- bind required decision-date set from v220 physical targets ---",
        flush=True,
    )

    target_scan = scan_v220_targets(
        required["v220_targets"]
    )

    print(
        f"v220 forward-target rows:     "
        f"{target_scan['row_count']}"
    )
    print(
        f"v220 all dates:               "
        f"{target_scan['all_date_count']}"
    )
    print(
        f"required dates any target:    "
        f"{target_scan['required_date_count']}"
    )
    print(
        f"excluded zero-target dates:   "
        f"{len(target_scan['excluded_zero_target_dates'])}"
    )
    print(
        f"required range:               "
        f"{target_scan['first_required_date']} -> "
        f"{target_scan['last_required_date']}"
    )
    print(
        f"date field:                   "
        f"{target_scan['date_path']}"
    )
    print(
        f"horizon field:                "
        f"{target_scan['horizon_path']}"
    )
    print(
        f"target fields:                "
        f"{target_scan['target_paths']}"
    )
    print()

    print(
        "--- bind exact expected_return iteration hot path ---"
    )

    hotpath = inspect_expected_return_hotpath(
        required["core"]
    )

    print(
        f"matching comprehensions:      "
        f"{hotpath['match_count']}"
    )

    for i, match in enumerate(
        hotpath["matches"],
        1,
    ):
        print(
            f"[{i}] line={match['line']} "
            f"function={match['function']} "
            f"assigned={match['assigned_name']}"
        )
        print(
            f"  comprehension: {match['source']}"
        )
        print(
            f"  assignment:    {match['assignment_source']}"
        )
        print(
            f"  uses:          "
            f"{json.dumps(match['variable_uses'], default=str)}"
        )
        print(
            f"  strategy:      "
            f"{match['strategy']}"
        )
    print()

    design = materialization_design(
        target_scan,
        hotpath,
        s1253,
    )

    blockers = []
    warnings = []

    if (
        target_scan[
            "required_date_count"
        ] == 0
    ):
        blockers.append(
            "zero_required_decision_dates"
        )

    if (
        target_scan[
            "required_date_count"
        ]
        > target_scan[
            "all_date_count"
        ]
    ):
        blockers.append(
            "required_date_count_exceeds_all_date_count"
        )

    if (
        hotpath[
            "match_count"
        ] == 0
    ):
        blockers.append(
            "expected_return_global_rows_comprehension_not_found"
        )

    if (
        hotpath[
            "match_count"
        ] > 1
    ):
        warnings.append(
            "multiple expected_return global_rows comprehensions found; "
            "next hotpath proof must cover all matches"
        )

    ready = not blockers

    if ready:
        decision = (
            "REQUIRED_DATE_SET_AND_FULL_MATERIALIZATION_DESIGN_PROVEN"
        )

        recommended = (
            hotpath[
                "recommended_next_actions"
            ]
        )

        if len(recommended) == 1:
            next_gate = recommended[0]
        else:
            next_gate = (
                "BUILD_EXPECTED_RETURN_HOTPATH_PARITY_CANARY_FROM_BOUND_CONSUMERS"
            )
    else:
        decision = (
            "REQUIRED_DATE_SET_OR_MATERIALIZATION_DESIGN_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_V220_DATE_SCHEMA_OR_EXPECTED_RETURN_HOTPATH_BINDING"
        )

    out_dir = (
        repo
        / OUT_DIR_REL
    )
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    required_dates_json = (
        out_dir
        / "required_forecast_decision_dates_v1254.json"
    )
    required_dates_txt = (
        out_dir
        / "required_forecast_decision_dates_v1254.txt"
    )

    write_json(
        required_dates_json,
        {
            "artifact_type": (
                "signalforge_v148_required_forecast_decision_dates"
            ),
            "runtime_version": VERSION,
            "date_rule": design[
                "required_decision_date_rule"
            ],
            "date_count": target_scan[
                "required_date_count"
            ],
            "dates": target_scan[
                "required_dates"
            ],
            "excluded_zero_target_dates": (
                target_scan[
                    "excluded_zero_target_dates"
                ]
            ),
        },
    )

    required_dates_txt.write_text(
        "\n".join(
            target_scan[
                "required_dates"
            ]
        )
        + (
            "\n"
            if target_scan[
                "required_dates"
            ]
            else ""
        ),
        encoding="utf-8",
    )

    design_path = (
        out_dir
        / "full_historical_forecast_materialization_design_v1254.json"
    )
    write_json(
        design_path,
        design,
    )

    evidence = {
        "artifact_type": (
            "signalforge_v148_full_history_materialization_design_evidence"
        ),
        "runtime_version": VERSION,
        "v220_target_scan": target_scan,
        "expected_return_hotpath": hotpath,
        "materialization_design": design,
        "required_dates_json": str(
            required_dates_json
        ),
        "required_dates_txt": str(
            required_dates_txt
        ),
        "forecast_replay_used": False,
        "history_data_read_used": False,
        "model_load_used": False,
        "source_mutation_used": False,
    }

    evidence_path = (
        out_dir
        / "v148_full_history_materialization_design_evidence_v1254.json"
    )
    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_v148_full_history_materialization_design_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "v220_all_date_count": (
            target_scan[
                "all_date_count"
            ]
        ),
        "required_decision_date_count": (
            target_scan[
                "required_date_count"
            ]
        ),
        "excluded_zero_target_date_count": len(
            target_scan[
                "excluded_zero_target_dates"
            ]
        ),
        "first_required_date": (
            target_scan[
                "first_required_date"
            ]
        ),
        "last_required_date": (
            target_scan[
                "last_required_date"
            ]
        ),
        "v220_date_field": (
            target_scan[
                "date_path"
            ]
        ),
        "v220_horizon_field": (
            target_scan[
                "horizon_path"
            ]
        ),
        "v220_target_fields": (
            target_scan[
                "target_paths"
            ]
        ),
        "expected_return_hotpath_match_count": (
            hotpath[
                "match_count"
            ]
        ),
        "expected_return_hotpath_strategy_classes": (
            hotpath[
                "strategy_classes"
            ]
        ),
        "known_three_date_iter_row_yields": (
            s1253.get(
                "final_iter_row_yields"
            )
        ),
        "required_dates_json": str(
            required_dates_json
        ),
        "required_dates_txt": str(
            required_dates_txt
        ),
        "materialization_design": str(
            design_path
        ),
        "restart_state_parity_required": True,
        "full_history_materialization_authorized": False,
        "warning_count": len(
            warnings
        ),
        "warnings": warnings,
        "blocker_count": len(
            blockers
        ),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(
            evidence_path
        ),
    }

    summary_path = (
        out_dir
        / "v148_full_history_materialization_design_summary_v1254.json"
    )
    write_json(
        summary_path,
        summary,
    )

    print(
        "--- compact result ---"
    )
    print(
        f"is_ready:                     "
        f"{ready}"
    )
    print(
        f"decision:                     "
        f"{decision}"
    )
    print(
        f"v220_all_dates:               "
        f"{target_scan['all_date_count']}"
    )
    print(
        f"required_decision_dates:      "
        f"{target_scan['required_date_count']}"
    )
    print(
        f"excluded_zero_target_dates:   "
        f"{len(target_scan['excluded_zero_target_dates'])}"
    )
    print(
        f"first_required_date:          "
        f"{target_scan['first_required_date']}"
    )
    print(
        f"last_required_date:           "
        f"{target_scan['last_required_date']}"
    )
    print(
        f"expected_return_hotpaths:     "
        f"{hotpath['match_count']}"
    )
    print(
        f"hotpath_strategy_classes:     "
        f"{hotpath['strategy_classes']}"
    )
    print(
        f"known_three_date_iter_yields: "
        f"{s1253.get('final_iter_row_yields')}"
    )
    print(
        "restart_state_parity_required: True"
    )
    print(
        "Forecast replay used:         False"
    )
    print(
        "history read used:            False"
    )
    print(
        "full_history_authorized:      False"
    )
    print(
        f"warning_count:                "
        f"{len(warnings)}"
    )
    for warning in warnings:
        print(
            f"  WARNING: {warning}"
        )
    print(
        f"blocker_count:                "
        f"{len(blockers)}"
    )
    for blocker in blockers:
        print(
            f"  BLOCKER: {blocker}"
        )
    print(
        f"next_gate:                    "
        f"{next_gate}"
    )
    print(
        f"required_dates_json:          "
        f"{required_dates_json}"
    )
    print(
        f"required_dates_txt:           "
        f"{required_dates_txt}"
    )
    print(
        f"materialization_design:       "
        f"{design_path}"
    )
    print(
        f"evidence:                     "
        f"{evidence_path}"
    )
    print(
        f"summary:                      "
        f"{summary_path}"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
