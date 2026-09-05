
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.320"

V1318_REL = Path(
    "artifacts/current_run/"
    "04_historical_v148_low_overhead_sampler_v1318/"
    "historical_v148_low_overhead_sampler_v1318.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v148_quantile_hot_path_binding_v1320"
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(
            obj,
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )


def read_text(path: Path) -> str:
    return path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )


def seg(text: str, node: ast.AST) -> str:
    return ast.get_source_segment(text, node) or ""


def locate_module(repo: Path) -> Path:
    candidates = []

    for root in (repo / "src", repo / "tools"):
        if not root.exists():
            continue

        for path in root.rglob("calibrated_multi_target.py"):
            try:
                text = read_text(path)
                tree = ast.parse(
                    text,
                    filename=str(path),
                )
            except Exception:
                continue

            has_quantile = any(
                isinstance(node, ast.FunctionDef)
                and node.name == "_quantile"
                for node in tree.body
            )

            if not has_quantile:
                continue

            score = 0
            low = str(path).lower()

            if "forecast" in low:
                score += 20
            if "calibrated" in low:
                score += 10
            if "multi_target" in low:
                score += 10

            candidates.append(
                (score, path.resolve())
            )

    if not candidates:
        raise RuntimeError(
            "could not locate calibrated_multi_target.py "
            "with _quantile"
        )

    candidates.sort(
        key=lambda r: (
            -r[0],
            str(r[1]).lower(),
        )
    )

    top_score = candidates[0][0]
    tied = [
        path
        for score, path in candidates
        if score == top_score
    ]

    if len(tied) > 1:
        raise RuntimeError(
            "ambiguous calibrated_multi_target.py "
            "candidates: "
            + ", ".join(str(p) for p in tied)
        )

    return candidates[0][1]


def function_map(
    tree: ast.Module,
) -> dict[str, ast.FunctionDef]:
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }


def callsites(
    text: str,
    tree: ast.Module,
) -> list[dict[str, Any]]:
    funcs = function_map(tree)
    out = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        is_quantile = False

        if isinstance(node.func, ast.Name):
            is_quantile = (
                node.func.id == "_quantile"
            )
        elif isinstance(node.func, ast.Attribute):
            is_quantile = (
                node.func.attr == "_quantile"
            )

        if not is_quantile:
            continue

        owner = None

        for fn in funcs.values():
            if (
                fn.lineno
                <= node.lineno
                <= fn.end_lineno
            ):
                owner = fn.name
                break

        arg0 = (
            ast.unparse(node.args[0])
            if len(node.args) >= 1
            else None
        )
        arg1 = (
            ast.unparse(node.args[1])
            if len(node.args) >= 2
            else None
        )

        out.append({
            "owner_function": owner,
            "lineno": node.lineno,
            "end_lineno": getattr(
                node,
                "end_lineno",
                node.lineno,
            ),
            "arg0": arg0,
            "arg1": arg1,
            "source": seg(text, node),
        })

    out.sort(
        key=lambda r: (
            r["lineno"],
            r["owner_function"] or "",
        )
    )

    return out


def group_repeated_inputs(
    calls: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    groups = {}

    for rec in calls:
        key = (
            rec["owner_function"],
            rec["arg0"],
        )
        groups.setdefault(
            key,
            [],
        ).append(rec)

    repeated = []

    for (
        owner,
        arg0,
    ), rows in groups.items():
        if len(rows) < 2:
            continue

        repeated.append({
            "owner_function": owner,
            "arg0": arg0,
            "call_count": len(rows),
            "q_arguments": [
                row["arg1"]
                for row in rows
            ],
            "lines": [
                row["lineno"]
                for row in rows
            ],
            "calls": rows,
        })

    repeated.sort(
        key=lambda r: (
            -r["call_count"],
            r["owner_function"] or "",
            r["lines"][0],
        )
    )

    return repeated


def quantile_semantics(
    text: str,
    fn: ast.FunctionDef,
) -> dict[str, Any]:
    src = seg(text, fn)

    calls = []
    comprehensions = []
    sorts = []
    globals_read = set()

    params = {
        arg.arg
        for arg in (
            list(fn.args.posonlyargs)
            + list(fn.args.args)
            + list(fn.args.kwonlyargs)
        )
    }

    locals_written = set(params)

    for node in ast.walk(fn):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    locals_written.add(
                        target.id
                    )

        elif isinstance(
            node,
            ast.AnnAssign,
        ):
            if isinstance(
                node.target,
                ast.Name,
            ):
                locals_written.add(
                    node.target.id
                )

        elif isinstance(node, ast.Call):
            try:
                func = ast.unparse(
                    node.func
                )
            except Exception:
                func = ""

            calls.append({
                "lineno": node.lineno,
                "func": func,
                "source": seg(
                    text,
                    node,
                ),
            })

            if (
                func == "sorted"
                or func.endswith(".sort")
                or "sort" in func.lower()
            ):
                sorts.append({
                    "lineno": node.lineno,
                    "func": func,
                    "source": seg(
                        text,
                        node,
                    ),
                })

        elif isinstance(
            node,
            (
                ast.GeneratorExp,
                ast.ListComp,
                ast.SetComp,
                ast.DictComp,
            ),
        ):
            comprehensions.append({
                "lineno": node.lineno,
                "type": type(node).__name__,
                "source": seg(
                    text,
                    node,
                ),
            })

        elif isinstance(node, ast.Name):
            if (
                isinstance(
                    node.ctx,
                    ast.Load,
                )
                and node.id
                not in locals_written
            ):
                globals_read.add(
                    node.id
                )

    return {
        "lineno": fn.lineno,
        "end_lineno": fn.end_lineno,
        "parameters": [
            arg.arg
            for arg in fn.args.args
        ],
        "source": src,
        "calls": calls,
        "sort_operations": sorts,
        "comprehensions": comprehensions,
        "global_names_read":
            sorted(globals_read),
        "sort_operation_count":
            len(sorts),
        "comprehension_count":
            len(comprehensions),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--repo",
        required=True,
    )
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    epath = repo / V1318_REL

    if not epath.is_file():
        raise RuntimeError(
            f"missing v1318 sampler evidence: "
            f"{epath}"
        )

    evidence = read_json(epath)

    if (
        evidence.get("decision")
        !=
        "HISTORICAL_V148_ONE_DATE_LOW_OVERHEAD_BOTTLENECK_BOUND"
    ):
        raise RuntimeError(
            "v1318 bottleneck evidence "
            "is not accepted"
        )

    module_path = locate_module(
        repo
    )

    text = read_text(
        module_path
    )
    tree = ast.parse(
        text,
        filename=str(module_path),
    )
    funcs = function_map(
        tree
    )

    quantile_fn = funcs.get(
        "_quantile"
    )

    if quantile_fn is None:
        raise RuntimeError(
            f"_quantile not found in "
            f"bound module: {module_path}"
        )

    semantics = quantile_semantics(
        text,
        quantile_fn,
    )

    calls = callsites(
        text,
        tree,
    )

    repeated = group_repeated_inputs(
        calls
    )

    sampler = evidence.get(
        "sample_summary",
        {},
    )

    top_frames = sampler.get(
        "top_frame_functions",
        [],
    )

    quantile_sample_count = sum(
        rec.get(
            "sample_count",
            0,
        )
        for rec in top_frames
        if (
            "_quantile"
            in rec.get("key", "")
            or "<genexpr>"
            in rec.get("key", "")
        )
    )

    date_sample_count = sampler.get(
        "date_compute_main_thread_sample_count",
        0,
    )

    quantile_sample_fraction = (
        quantile_sample_count
        / date_sample_count
        if date_sample_count
        else 0.0
    )

    blockers = []

    if (
        semantics[
            "sort_operation_count"
        ]
        <= 0
    ):
        blockers.append(
            "quantile_function_has_no_bound_sort_operation"
        )

    if not calls:
        blockers.append(
            "no_quantile_callsites_found"
        )

    ready = not blockers

    if repeated:
        optimization_shape = (
            "BATCH_PREPARE_IDENTICAL_QUANTILE_INPUTS_"
            "AND_REUSE_SORTED_VECTOR"
        )
    else:
        optimization_shape = (
            "OPTIMIZE_QUANTILE_PREPARATION_"
            "WITHOUT_CALLSITE_BATCHING"
        )

    result = {
        "artifact_type":
            "signalforge_v148_quantile_hot_path_binding",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "V148_QUANTILE_HOT_PATH_AND_REUSE_SHAPE_BOUND"
            if ready
            else
            "V148_QUANTILE_HOT_PATH_BINDING_BLOCKED"
        ),
        "source_module":
            str(module_path),
        "quantile_function":
            semantics,
        "quantile_callsite_count":
            len(calls),
        "quantile_callsites":
            calls,
        "repeated_input_group_count":
            len(repeated),
        "repeated_input_groups":
            repeated,
        "sampled_date":
            evidence.get(
                "active_date"
            ),
        "sampled_date_compute_seconds":
            evidence.get(
                "date_compute_seconds"
            ),
        "date_compute_sample_count":
            date_sample_count,
        "quantile_related_sample_count":
            quantile_sample_count,
        "quantile_related_sample_fraction":
            quantile_sample_fraction,
        "optimization_shape":
            optimization_shape,
        "forecast_source_mutation":
            False,
        "historical_replay":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "BUILD_EXACT_PARITY_QUANTILE_BATCH_OR_PREPARED_VECTOR_SHADOW"
            if ready
            else
            "RECONCILE_ONLY_REPORTED_QUANTILE_HOT_PATH_BINDING_BLOCKER"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    result_path = (
        out_dir
        / "v148_quantile_hot_path_binding_v1320.json"
    )

    write_json(
        result_path,
        result,
    )

    source_path = (
        out_dir
        / "bound_quantile_source_v1320.txt"
    )
    source_path.write_text(
        semantics["source"] + "\n",
        encoding="utf-8",
    )

    print(
        "--- v1.4.8 quantile hot-path "
        "binding v1.0.320 ---"
    )
    print(
        f"repository root:              "
        f"{repo}"
    )
    print(
        f"source module:                "
        f"{module_path}"
    )
    print(
        f"_quantile lines:              "
        f"{semantics['lineno']}-"
        f"{semantics['end_lineno']}"
    )
    print(
        f"sort operations:              "
        f"{semantics['sort_operation_count']}"
    )
    print(
        f"comprehensions:               "
        f"{semantics['comprehension_count']}"
    )
    print(
        f"quantile callsites:           "
        f"{len(calls)}"
    )
    print(
        f"repeated input groups:        "
        f"{len(repeated)}"
    )
    print(
        f"sampled date:                 "
        f"{evidence.get('active_date')}"
    )
    print(
        f"sampled date compute seconds: "
        f"{evidence.get('date_compute_seconds')}"
    )
    print(
        f"quantile-related samples:     "
        f"{quantile_sample_count}/"
        f"{date_sample_count} "
        f"({quantile_sample_fraction:.3f})"
    )
    print()

    print(
        "--- bound _quantile source ---"
    )
    print(
        semantics["source"]
    )
    print()

    print(
        "--- repeated quantile input groups ---"
    )

    if not repeated:
        print("none")

    for rec in repeated:
        print(
            f"owner={rec['owner_function']} "
            f"calls={rec['call_count']} "
            f"lines={rec['lines']}"
        )
        print(
            f"  input={rec['arg0']}"
        )
        print(
            f"  q={rec['q_arguments']}"
        )

    print()
    print(
        "--- compact result ---"
    )
    print(
        f"is_ready:                     "
        f"{ready}"
    )
    print(
        f"decision:                     "
        f"{result['decision']}"
    )
    print(
        f"quantile_callsite_count:      "
        f"{len(calls)}"
    )
    print(
        f"repeated_input_group_count:   "
        f"{len(repeated)}"
    )
    print(
        f"quantile_sample_fraction:     "
        f"{quantile_sample_fraction:.3f}"
    )
    print(
        f"optimization_shape:           "
        f"{optimization_shape}"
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
        f"{result['next_gate']}"
    )
    print(
        f"evidence:                     "
        f"{result_path}"
    )

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
