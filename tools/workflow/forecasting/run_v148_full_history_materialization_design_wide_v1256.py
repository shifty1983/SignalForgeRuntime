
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

VERSION = "1.0.256"

V1255_SUMMARY_REL = Path(
    "artifacts/current_run/04_v220_forward_target_schema_binding_v1255/"
    "v220_wide_forward_target_schema_binding_summary_v1255.json"
)
V1253_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_three_date_final_proxy_chronological_parity_v1253/"
    "v148_three_date_final_proxy_chronological_forecast_parity_summary_v1253.json"
)
V220_TARGET_REL = Path(
    "artifacts/current_run/04_full_physical_surface_targets_v1220/"
    "historical_physical_surface_forward_targets_v1220.jsonl"
)
CORE_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_multi_target.py"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_full_history_materialization_design_wide_v1256"
)

DATE_FIELD = "quote_date"
FORWARD_TARGETS_FIELD = "forward_targets"

COORDINATES = {
    "atm": "atm_iv_30d",
    "skew": "skew_25delta",
    "term": "atm_term_slope",
}
HORIZONS = (5, 10, 20, 40, 60)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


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


def parse_date(value: Any) -> str | None:
    if value in (None, ""):
        return None

    m = DATE_RE.match(str(value).strip())
    if not m:
        return None

    return m.group(1)


def target_key(
    coordinate: str,
    horizon: int,
) -> str:
    return f"{coordinate}|{horizon}"


def scan_required_dates(path: Path) -> dict[str, Any]:
    all_dates = set()
    required_dates = set()

    row_count = 0
    malformed_row_count = 0
    missing_date_count = 0
    missing_forward_targets_count = 0

    per_date = collections.defaultdict(
        lambda: {
            "rows": 0,
            "usable_target_records": 0,
            "coordinate_usable_counts": collections.Counter(),
            "horizon_usable_counts": collections.Counter(),
            "coordinate_horizon_usable_counts": collections.Counter(),
            "symbols": set(),
        }
    )

    aggregate_coord = collections.Counter()
    aggregate_horizon = collections.Counter()
    aggregate_coord_horizon = collections.Counter()

    expected_keys = {
        target_key(coord, horizon)
        for coord in COORDINATES.values()
        for horizon in HORIZONS
    }

    observed_target_keys = set()
    unexpected_target_keys = set()
    missing_expected_key_rows = 0

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="ignore",
    ) as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue

            row_count += 1

            try:
                obj = json.loads(s)
            except Exception:
                malformed_row_count += 1
                continue

            if not isinstance(obj, dict):
                malformed_row_count += 1
                continue

            day = parse_date(
                obj.get(DATE_FIELD)
            )

            if day is None:
                missing_date_count += 1
                continue

            all_dates.add(day)

            fwd = obj.get(
                FORWARD_TARGETS_FIELD
            )

            if not isinstance(fwd, dict):
                missing_forward_targets_count += 1
                continue

            observed_target_keys.update(
                str(k)
                for k in fwd.keys()
            )

            unexpected_target_keys.update(
                set(
                    str(k)
                    for k in fwd.keys()
                )
                - expected_keys
            )

            if not expected_keys.issubset(
                set(
                    str(k)
                    for k in fwd.keys()
                )
            ):
                missing_expected_key_rows += 1

            drec = per_date[day]
            drec["rows"] += 1

            symbol = str(
                obj.get("symbol", "")
            ).strip().upper()

            if symbol:
                drec["symbols"].add(symbol)

            row_has_usable_target = False

            for coord_label, coord_name in COORDINATES.items():
                for horizon in HORIZONS:
                    key = target_key(
                        coord_name,
                        horizon,
                    )

                    rec = fwd.get(
                        key
                    )

                    if not isinstance(rec, dict):
                        continue

                    target_found = bool(
                        rec.get(
                            "target_found"
                        )
                    )
                    change = rec.get(
                        "change"
                    )

                    usable = (
                        target_found
                        and finite(change)
                    )

                    if not usable:
                        continue

                    row_has_usable_target = True
                    drec[
                        "usable_target_records"
                    ] += 1
                    drec[
                        "coordinate_usable_counts"
                    ][coord_label] += 1
                    drec[
                        "horizon_usable_counts"
                    ][str(horizon)] += 1
                    drec[
                        "coordinate_horizon_usable_counts"
                    ][
                        f"{coord_label}|{horizon}"
                    ] += 1

                    aggregate_coord[
                        coord_label
                    ] += 1
                    aggregate_horizon[
                        str(horizon)
                    ] += 1
                    aggregate_coord_horizon[
                        f"{coord_label}|{horizon}"
                    ] += 1

            if row_has_usable_target:
                required_dates.add(day)

    date_records = []

    for day in sorted(all_dates):
        rec = per_date.get(day)

        if rec is None:
            date_records.append({
                "decision_date": day,
                "row_count": 0,
                "symbol_count": 0,
                "usable_target_records": 0,
                "coordinate_usable_counts": {},
                "horizon_usable_counts": {},
                "coordinate_horizon_usable_counts": {},
                "required_for_forecast_replay": False,
            })
            continue

        date_records.append({
            "decision_date": day,
            "row_count": rec["rows"],
            "symbol_count": len(
                rec["symbols"]
            ),
            "usable_target_records": rec[
                "usable_target_records"
            ],
            "coordinate_usable_counts": dict(
                rec[
                    "coordinate_usable_counts"
                ]
            ),
            "horizon_usable_counts": dict(
                rec[
                    "horizon_usable_counts"
                ]
            ),
            "coordinate_horizon_usable_counts": dict(
                rec[
                    "coordinate_horizon_usable_counts"
                ]
            ),
            "required_for_forecast_replay": (
                day in required_dates
            ),
        })

    required_sorted = sorted(
        required_dates
    )
    all_sorted = sorted(
        all_dates
    )

    return {
        "row_count": row_count,
        "malformed_row_count": malformed_row_count,
        "missing_date_count": missing_date_count,
        "missing_forward_targets_count": missing_forward_targets_count,
        "date_field": DATE_FIELD,
        "forward_targets_field": FORWARD_TARGETS_FIELD,
        "coordinate_binding": COORDINATES,
        "horizons": list(HORIZONS),
        "expected_target_keys": sorted(
            expected_keys
        ),
        "observed_target_keys": sorted(
            observed_target_keys
        ),
        "unexpected_target_keys": sorted(
            unexpected_target_keys
        ),
        "rows_missing_one_or_more_expected_target_keys": (
            missing_expected_key_rows
        ),
        "all_date_count": len(
            all_sorted
        ),
        "all_dates": all_sorted,
        "required_date_count": len(
            required_sorted
        ),
        "required_dates": required_sorted,
        "excluded_zero_usable_target_dates": sorted(
            all_dates - required_dates
        ),
        "first_required_date": (
            required_sorted[0]
            if required_sorted
            else None
        ),
        "last_required_date": (
            required_sorted[-1]
            if required_sorted
            else None
        ),
        "aggregate_coordinate_usable_counts": dict(
            aggregate_coord
        ),
        "aggregate_horizon_usable_counts": dict(
            aggregate_horizon
        ),
        "aggregate_coordinate_horizon_usable_counts": dict(
            aggregate_coord_horizon
        ),
        "date_records": date_records,
    }


def seg(source: str, node: ast.AST | None) -> str:
    if node is None:
        return ""

    try:
        return ast.get_source_segment(
            source,
            node,
        ) or ast.unparse(node)
    except Exception:
        return ""


def parent_map(root: ast.AST) -> dict[ast.AST, ast.AST]:
    out = {}

    for node in ast.walk(root):
        for child in ast.iter_child_nodes(
            node
        ):
            out[child] = node

    return out


def containing_function(
    tree: ast.AST,
    line: int,
) -> ast.FunctionDef | None:
    matches = []

    for node in ast.walk(tree):
        if not isinstance(
            node,
            ast.FunctionDef,
        ):
            continue

        end = getattr(
            node,
            "end_lineno",
            node.lineno,
        )

        if node.lineno <= line <= end:
            matches.append(node)

    if not matches:
        return None

    matches.sort(
        key=lambda node: (
            getattr(
                node,
                "end_lineno",
                node.lineno,
            ) - node.lineno,
            node.lineno,
        )
    )

    return matches[0]


def assigned_name(
    node: ast.AST,
    parents: dict[ast.AST, ast.AST],
) -> tuple[str | None, ast.AST | None]:
    current = node

    for _ in range(10):
        p = parents.get(
            current
        )

        if p is None:
            break

        if isinstance(
            p,
            ast.Assign,
        ):
            names = [
                target.id
                for target in p.targets
                if isinstance(
                    target,
                    ast.Name,
                )
            ]

            if len(names) == 1:
                return names[0], p

            return None, p

        if isinstance(
            p,
            ast.AnnAssign,
        ):
            if isinstance(
                p.target,
                ast.Name,
            ):
                return p.target.id, p

            return None, p

        current = p

    return None, None


def classify_list_variable_uses(
    source: str,
    fn: ast.FunctionDef,
    parents: dict[ast.AST, ast.AST],
    name: str,
    after_line: int,
) -> list[dict[str, Any]]:
    uses = []

    for node in ast.walk(fn):
        if not (
            isinstance(
                node,
                ast.Name,
            )
            and isinstance(
                node.ctx,
                ast.Load,
            )
            and node.id == name
            and node.lineno > after_line
        ):
            continue

        p = parents.get(node)
        classification = "other"
        operation = None

        if isinstance(
            p,
            ast.Call,
        ) and node in p.args:
            classification = "call_argument"
            operation = seg(
                source,
                p.func,
            )

        elif isinstance(
            p,
            ast.Subscript,
        ) and p.value is node:
            classification = "subscript"
            operation = seg(
                source,
                p.slice,
            )

        elif isinstance(
            p,
            ast.Compare,
        ):
            classification = "comparison"
            operation = seg(
                source,
                p,
            )

        elif isinstance(
            p,
            ast.BinOp,
        ):
            classification = "binary_op"
            operation = type(
                p.op
            ).__name__

        elif isinstance(
            p,
            ast.UnaryOp,
        ):
            classification = "unary_op"
            operation = type(
                p.op
            ).__name__

        elif isinstance(
            p,
            ast.IfExp,
        ):
            classification = "conditional"
            operation = "ifexp"

        elif isinstance(
            p,
            ast.Return,
        ):
            classification = "return"
            operation = "return"

        uses.append({
            "line": node.lineno,
            "classification": classification,
            "operation": operation,
            "parent_source": seg(
                source,
                p,
            ),
        })

    uses.sort(
        key=lambda rec: (
            rec["line"],
            rec["classification"],
        )
    )

    return uses


def classify_statistic(
    uses: list[dict[str, Any]],
    function_source: str,
) -> dict[str, Any]:
    op_text = " ".join(
        str(
            rec.get("operation")
            or ""
        ).lower()
        for rec in uses
    )
    full = (
        op_text
        + " "
        + function_source.lower()
    )

    if any(
        token in full
        for token in (
            "median",
            "quantile",
            "percentile",
            "sorted(",
        )
    ):
        return {
            "class": "order_statistic_or_sorted_consumer",
            "rolling_sufficient_statistic_candidate": False,
            "recommended_next_gate": (
                "BUILD_EXPECTED_RETURN_PREFIX_VALUE_CACHE_PARITY_CANARY"
            ),
        }

    if any(
        token in full
        for token in (
            "stdev",
            "pstdev",
            "variance",
            "pvariance",
            "std(",
        )
    ):
        return {
            "class": "dispersion_statistic",
            "rolling_sufficient_statistic_candidate": (
                "requires_exact_algorithm_binding"
            ),
            "recommended_next_gate": (
                "BIND_EXPECTED_RETURN_DISPERSION_ALGORITHM_EXACTLY"
            ),
        }

    additive_tokens = (
        "sum",
        "len",
        "mean",
        "fmean",
        "min",
        "max",
    )

    if uses and all(
        any(
            token in str(
                rec.get("operation")
                or ""
            ).lower()
            for token in additive_tokens
        )
        for rec in uses
    ):
        return {
            "class": "additive_or_monotone_statistic",
            "rolling_sufficient_statistic_candidate": True,
            "recommended_next_gate": (
                "BUILD_EXPECTED_RETURN_ROLLING_SUFFICIENT_STATISTIC_PARITY_CANARY"
            ),
        }

    return {
        "class": "general_list_consumer",
        "rolling_sufficient_statistic_candidate": False,
        "recommended_next_gate": (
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
    tree = ast.parse(
        source
    )
    parents = parent_map(
        tree
    )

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

        text = seg(
            source,
            node,
        )

        if (
            "global_rows" not in text
            or "expected_return" not in text
        ):
            continue

        fn = containing_function(
            tree,
            node.lineno,
        )

        name, assignment = assigned_name(
            node,
            parents,
        )

        uses = []

        if (
            fn is not None
            and name is not None
            and assignment is not None
        ):
            uses = classify_list_variable_uses(
                source,
                fn,
                parents,
                name,
                getattr(
                    assignment,
                    "lineno",
                    node.lineno,
                ),
            )

        fn_source = (
            seg(
                source,
                fn,
            )
            if fn is not None
            else ""
        )

        matches.append({
            "line": node.lineno,
            "function": (
                fn.name
                if fn is not None
                else None
            ),
            "comprehension_type": type(
                node
            ).__name__,
            "comprehension_source": text,
            "assigned_name": name,
            "assignment_source": seg(
                source,
                assignment,
            ),
            "variable_uses": uses,
            "function_source": fn_source,
            "statistic_classification": (
                classify_statistic(
                    uses,
                    fn_source,
                )
            ),
        })

    matches.sort(
        key=lambda rec: rec["line"]
    )

    classes = sorted({
        rec[
            "statistic_classification"
        ]["class"]
        for rec in matches
    })

    next_gates = sorted({
        rec[
            "statistic_classification"
        ]["recommended_next_gate"]
        for rec in matches
    })

    return {
        "match_count": len(
            matches
        ),
        "matches": matches,
        "strategy_classes": classes,
        "recommended_next_gates": next_gates,
    }


def build_materialization_design(
    date_scan: dict[str, Any],
    hotpath: dict[str, Any],
    s1253: dict[str, Any],
) -> dict[str, Any]:
    required_dates = date_scan[
        "required_dates"
    ]

    return {
        "date_membership_rule": (
            "include quote_date iff at least one of the 15 bound "
            "forward_targets[coordinate|horizon] records has "
            "target_found == true and finite(change)"
        ),
        "coordinate_policy": (
            "ATM, skew, and term remain independently usable; "
            "no all-three same-row requirement"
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
            "strict ascending quote_date"
        ),
        "runtime_architecture": {
            "python_processes_per_session": 1,
            "history_physical_loads_per_session": 1,
            "adapter_instances_per_session": 1,
            "date_multiprocessing": False,
            "reason": (
                "accepted rolling summary state is chronological "
                "and exact carry-forward was proven by v1.0.253"
            ),
        },
        "partition_contract": {
            "partition_unit": "one decision date",
            "persistence": (
                "exact calibrated_replay v1.4.8 output"
            ),
            "atomic_write": True,
            "validation": [
                "965 rows",
                "193 symbols",
                "horizons 5,10,20,40,60",
                "finite physical-extension Forecast fields",
            ],
        },
        "resume_contract": {
            "completed_partition_reuse": True,
            "restart_state_strategy": (
                "directly prime rolling history adapter from canonical "
                "history to latest accepted completed decision date"
            ),
            "opaque_pickle_or_joblib_state": False,
            "restart_priming_exact_parity_canary_required": True,
        },
        "pre_full_run_gates": [
            "exact required-date manifest bound",
            "expected_return iteration hotspot resolved or explicitly accepted",
            "restart-state direct priming exact parity proven",
            "70 GiB hard free-space floor + 5 GiB reserve preserved",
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
        "known_three_date_iter_row_yields": (
            s1253.get(
                "final_iter_row_yields"
            )
        ),
        "expected_return_hotpath": hotpath,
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
        "v1255_summary": repo / V1255_SUMMARY_REL,
        "v1253_summary": repo / V1253_SUMMARY_REL,
        "v220_targets": repo / V220_TARGET_REL,
        "core": repo / CORE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing required {label}: {path}"
            )

    wf = read_json(
        required["workflow"]
    )

    if (
        wf.get("active_next_stage_id")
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

    s1255 = read_json(
        required[
            "v1255_summary"
        ]
    )
    s1253 = read_json(
        required[
            "v1253_summary"
        ]
    )

    if (
        s1255.get("decision")
        != "V220_WIDE_FORWARD_TARGET_SCHEMA_BOUND"
    ):
        raise RuntimeError(
            "v1.0.255 v220 wide schema is not proven"
        )

    if (
        s1255.get(
            "bound_date_field"
        )
        != DATE_FIELD
    ):
        raise RuntimeError(
            "v1.0.255 date field is not exact quote_date"
        )

    if (
        s1255.get(
            "bound_coordinates"
        )
        != COORDINATES
    ):
        raise RuntimeError(
            "v1.0.255 coordinate binding differs from expected exact contract"
        )

    if (
        s1255.get(
            "horizons"
        )
        != list(HORIZONS)
    ):
        raise RuntimeError(
            "v1.0.255 horizons differ from exact 5/10/20/40/60"
        )

    if (
        s1253.get("decision")
        != "THREE_DATE_FINAL_PROXY_CHRONOLOGICAL_FORECAST_EXACT_PARITY_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.253 chronological Forecast parity is not proven"
        )

    print(
        "--- v1.4.8 full-history materialization design wide v1.0.256 ---"
    )
    print(
        "Forecast replay:              NO"
    )
    print(
        "Forecast history load:        NO"
    )
    print(
        "model load:                   NO"
    )
    print(
        "source mutation:              NO"
    )
    print()

    print(
        "--- stream v220 wide physical forward targets ---",
        flush=True,
    )

    date_scan = scan_required_dates(
        required["v220_targets"]
    )

    print(
        f"v220 rows:                    "
        f"{date_scan['row_count']}"
    )
    print(
        f"all quote dates:              "
        f"{date_scan['all_date_count']}"
    )
    print(
        f"required decision dates:      "
        f"{date_scan['required_date_count']}"
    )
    print(
        f"excluded zero-usable dates:   "
        f"{len(date_scan['excluded_zero_usable_target_dates'])}"
    )
    print(
        f"required range:               "
        f"{date_scan['first_required_date']} -> "
        f"{date_scan['last_required_date']}"
    )
    print(
        f"coordinate usable counts:     "
        f"{date_scan['aggregate_coordinate_usable_counts']}"
    )
    print(
        f"horizon usable counts:        "
        f"{date_scan['aggregate_horizon_usable_counts']}"
    )
    print()

    print(
        "--- bind expected_return iteration consumer ---"
    )

    hotpath = inspect_expected_return_hotpath(
        required["core"]
    )

    print(
        f"hotpath matches:              "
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
            f"  comprehension: "
            f"{match['comprehension_source']}"
        )
        print(
            f"  assignment:    "
            f"{match['assignment_source']}"
        )
        print(
            f"  uses:          "
            f"{json.dumps(match['variable_uses'], default=str)}"
        )
        print(
            f"  statistic:     "
            f"{match['statistic_classification']}"
        )
    print()

    design = build_materialization_design(
        date_scan,
        hotpath,
        s1253,
    )

    blockers = []
    warnings = []

    if (
        date_scan[
            "malformed_row_count"
        ] != 0
    ):
        blockers.append(
            "v220_malformed_json_rows:"
            f"{date_scan['malformed_row_count']}"
        )

    if (
        date_scan[
            "missing_date_count"
        ] != 0
    ):
        blockers.append(
            "v220_rows_missing_quote_date:"
            f"{date_scan['missing_date_count']}"
        )

    if (
        date_scan[
            "missing_forward_targets_count"
        ] != 0
    ):
        blockers.append(
            "v220_rows_missing_forward_targets:"
            f"{date_scan['missing_forward_targets_count']}"
        )

    if (
        date_scan[
            "unexpected_target_keys"
        ]
    ):
        blockers.append(
            "v220_unexpected_forward_target_keys:"
            + ",".join(
                date_scan[
                    "unexpected_target_keys"
                ]
            )
        )

    if (
        date_scan[
            "rows_missing_one_or_more_expected_target_keys"
        ] != 0
    ):
        blockers.append(
            "v220_rows_missing_expected_15_target_records:"
            f"{date_scan['rows_missing_one_or_more_expected_target_keys']}"
        )

    if (
        date_scan[
            "required_date_count"
        ] == 0
    ):
        blockers.append(
            "zero_required_decision_dates"
        )

    if (
        date_scan[
            "required_date_count"
        ] > date_scan[
            "all_date_count"
        ]
    ):
        blockers.append(
            "required_date_count_exceeds_all_quote_dates"
        )

    if (
        hotpath[
            "match_count"
        ] != 1
    ):
        blockers.append(
            "expected_exactly_one_expected_return_global_rows_hotpath:"
            f"{hotpath['match_count']}"
        )

    ready = not blockers

    if ready:
        decision = (
            "REQUIRED_DATE_SET_AND_WIDE_FULL_MATERIALIZATION_DESIGN_PROVEN"
        )

        if len(
            hotpath[
                "recommended_next_gates"
            ]
        ) == 1:
            next_gate = (
                hotpath[
                    "recommended_next_gates"
                ][0]
            )
        else:
            next_gate = (
                "BIND_EXPECTED_RETURN_HOTPATH_OPTIMIZATION_STRATEGY"
            )
    else:
        decision = (
            "REQUIRED_DATE_SET_OR_WIDE_MATERIALIZATION_DESIGN_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_WIDE_TARGET_ROW_CONTRACT_OR_EXPECTED_RETURN_HOTPATH"
        )

    out_dir = (
        repo / OUT_DIR_REL
    )
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    required_dates_json = (
        out_dir
        / "required_forecast_decision_dates_v1256.json"
    )
    required_dates_txt = (
        out_dir
        / "required_forecast_decision_dates_v1256.txt"
    )
    date_coverage_json = (
        out_dir
        / "required_forecast_date_target_coverage_v1256.json"
    )
    design_path = (
        out_dir
        / "full_historical_forecast_materialization_design_v1256.json"
    )

    write_json(
        required_dates_json,
        {
            "artifact_type": (
                "signalforge_v148_required_forecast_decision_dates"
            ),
            "runtime_version": VERSION,
            "membership_rule": (
                design[
                    "date_membership_rule"
                ]
            ),
            "date_count": (
                date_scan[
                    "required_date_count"
                ]
            ),
            "dates": (
                date_scan[
                    "required_dates"
                ]
            ),
            "excluded_zero_usable_target_dates": (
                date_scan[
                    "excluded_zero_usable_target_dates"
                ]
            ),
        },
    )

    required_dates_txt.write_text(
        "\n".join(
            date_scan[
                "required_dates"
            ]
        )
        + (
            "\n"
            if date_scan[
                "required_dates"
            ]
            else ""
        ),
        encoding="utf-8",
    )

    write_json(
        date_coverage_json,
        {
            "artifact_type": (
                "signalforge_v148_required_forecast_date_target_coverage"
            ),
            "runtime_version": VERSION,
            "date_records": (
                date_scan[
                    "date_records"
                ]
            ),
            "aggregate_coordinate_usable_counts": (
                date_scan[
                    "aggregate_coordinate_usable_counts"
                ]
            ),
            "aggregate_horizon_usable_counts": (
                date_scan[
                    "aggregate_horizon_usable_counts"
                ]
            ),
            "aggregate_coordinate_horizon_usable_counts": (
                date_scan[
                    "aggregate_coordinate_horizon_usable_counts"
                ]
            ),
        },
    )

    write_json(
        design_path,
        design,
    )

    evidence = {
        "artifact_type": (
            "signalforge_v148_full_history_materialization_design_wide_evidence"
        ),
        "runtime_version": VERSION,
        "v220_wide_date_scan": date_scan,
        "expected_return_hotpath": hotpath,
        "materialization_design": design,
        "required_dates_json": str(
            required_dates_json
        ),
        "required_dates_txt": str(
            required_dates_txt
        ),
        "date_coverage_json": str(
            date_coverage_json
        ),
        "forecast_replay_used": False,
        "forecast_history_read_used": False,
        "model_load_used": False,
        "source_mutation_used": False,
    }

    evidence_path = (
        out_dir
        / "v148_full_history_materialization_design_wide_evidence_v1256.json"
    )
    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_v148_full_history_materialization_design_wide_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "v220_row_count": (
            date_scan[
                "row_count"
            ]
        ),
        "v220_all_quote_date_count": (
            date_scan[
                "all_date_count"
            ]
        ),
        "required_decision_date_count": (
            date_scan[
                "required_date_count"
            ]
        ),
        "excluded_zero_usable_target_date_count": len(
            date_scan[
                "excluded_zero_usable_target_dates"
            ]
        ),
        "first_required_date": (
            date_scan[
                "first_required_date"
            ]
        ),
        "last_required_date": (
            date_scan[
                "last_required_date"
            ]
        ),
        "aggregate_coordinate_usable_counts": (
            date_scan[
                "aggregate_coordinate_usable_counts"
            ]
        ),
        "aggregate_horizon_usable_counts": (
            date_scan[
                "aggregate_horizon_usable_counts"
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
        "restart_state_priming_parity_required": True,
        "required_dates_json": str(
            required_dates_json
        ),
        "required_dates_txt": str(
            required_dates_txt
        ),
        "date_coverage_json": str(
            date_coverage_json
        ),
        "materialization_design": str(
            design_path
        ),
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
        / "v148_full_history_materialization_design_wide_summary_v1256.json"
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
        f"v220_rows:                    "
        f"{date_scan['row_count']}"
    )
    print(
        f"v220_all_quote_dates:         "
        f"{date_scan['all_date_count']}"
    )
    print(
        f"required_decision_dates:      "
        f"{date_scan['required_date_count']}"
    )
    print(
        f"excluded_zero_target_dates:   "
        f"{len(date_scan['excluded_zero_usable_target_dates'])}"
    )
    print(
        f"first_required_date:          "
        f"{date_scan['first_required_date']}"
    )
    print(
        f"last_required_date:           "
        f"{date_scan['last_required_date']}"
    )
    print(
        f"coordinate_usable_counts:     "
        f"{date_scan['aggregate_coordinate_usable_counts']}"
    )
    print(
        f"horizon_usable_counts:        "
        f"{date_scan['aggregate_horizon_usable_counts']}"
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
        "restart_state_priming_parity_required: True"
    )
    print(
        "Forecast replay used:         False"
    )
    print(
        "Forecast history read used:   False"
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
        f"date_coverage_json:           "
        f"{date_coverage_json}"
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
