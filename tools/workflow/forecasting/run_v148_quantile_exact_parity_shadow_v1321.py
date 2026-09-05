
from __future__ import annotations

import argparse
import ast
import copy
import importlib
import json
import math
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any

VERSION = "1.0.321"

V1320_REL = Path(
    "artifacts/current_run/"
    "04_v148_quantile_hot_path_binding_v1320/"
    "v148_quantile_hot_path_binding_v1320.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v148_quantile_exact_parity_shadow_v1321"
)

RANDOM_SEED = 148321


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


def import_name_from_src(repo: Path, source: Path) -> str:
    src = (repo / "src").resolve()
    rel = source.resolve().relative_to(src)
    return ".".join(rel.with_suffix("").parts)


def bind_quantile_structure(
    source: Path,
) -> tuple[
    ast.Module,
    ast.FunctionDef,
    ast.Assign | ast.AnnAssign,
    str,
]:
    text = read_text(source)
    tree = ast.parse(text, filename=str(source))

    qfn = None
    for node in tree.body:
        if (
            isinstance(node, ast.FunctionDef)
            and node.name == "_quantile"
        ):
            qfn = node
            break

    if qfn is None:
        raise RuntimeError("_quantile function missing")

    prepared_assignment = None
    prepared_name = None

    for stmt in qfn.body:
        value = None
        target_name = None

        if isinstance(stmt, ast.Assign):
            if (
                len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)
            ):
                value = stmt.value
                target_name = stmt.targets[0].id

        elif isinstance(stmt, ast.AnnAssign):
            if (
                isinstance(stmt.target, ast.Name)
                and stmt.value is not None
            ):
                value = stmt.value
                target_name = stmt.target.id

        if value is None:
            continue

        has_sort = any(
            isinstance(child, ast.Call)
            and (
                (
                    isinstance(child.func, ast.Name)
                    and child.func.id == "sorted"
                )
                or (
                    isinstance(child.func, ast.Attribute)
                    and child.func.attr == "sort"
                )
            )
            for child in ast.walk(value)
        )

        if has_sort:
            prepared_assignment = stmt
            prepared_name = target_name
            break

    if prepared_assignment is None or prepared_name is None:
        raise RuntimeError(
            "could not bind _quantile sorted-vector preparation assignment"
        )

    return tree, qfn, prepared_assignment, prepared_name


class ReplaceName(ast.NodeTransformer):
    def __init__(self, old: str, new: str):
        self.old = old
        self.new = new

    def visit_Name(self, node: ast.Name):
        if (
            isinstance(node.ctx, ast.Load)
            and node.id == self.old
        ):
            return ast.copy_location(
                ast.Name(
                    id=self.new,
                    ctx=ast.Load(),
                ),
                node,
            )
        return node


def build_shadow_helpers(
    module,
    qfn: ast.FunctionDef,
    prepared_assignment: ast.Assign | ast.AnnAssign,
    prepared_name: str,
):
    if len(qfn.args.args) < 2:
        raise RuntimeError(
            "_quantile must expose values and q positional parameters"
        )

    values_param = qfn.args.args[0].arg
    q_param = qfn.args.args[1].arg

    prep_value = copy.deepcopy(
        prepared_assignment.value
    )

    prepare_fn = ast.FunctionDef(
        name="_sf_prepare_quantile_v1321",
        args=ast.arguments(
            posonlyargs=[],
            args=[
                ast.arg(arg=values_param)
            ],
            vararg=None,
            kwonlyargs=[],
            kw_defaults=[],
            kwarg=None,
            defaults=[],
        ),
        body=[
            ast.Return(
                value=prep_value
            )
        ],
        decorator_list=[],
        returns=None,
        type_comment=None,
    )

    # Clone the original body AFTER the preparation assignment.
    prep_idx = qfn.body.index(prepared_assignment)
    remaining = copy.deepcopy(
        qfn.body[prep_idx + 1:]
    )

    prepared_param = "_sf_prepared_values"

    transformer = ReplaceName(
        prepared_name,
        prepared_param,
    )
    remaining = [
        transformer.visit(stmt)
        for stmt in remaining
    ]

    prepared_fn = ast.FunctionDef(
        name="_sf_quantile_prepared_v1321",
        args=ast.arguments(
            posonlyargs=[],
            args=[
                ast.arg(arg=prepared_param),
                ast.arg(arg=q_param),
            ],
            vararg=None,
            kwonlyargs=[],
            kw_defaults=[],
            kwarg=None,
            defaults=[],
        ),
        body=remaining,
        decorator_list=[],
        returns=None,
        type_comment=None,
    )

    ast.fix_missing_locations(prepare_fn)
    ast.fix_missing_locations(prepared_fn)

    shadow_mod = ast.Module(
        body=[
            prepare_fn,
            prepared_fn,
        ],
        type_ignores=[],
    )
    ast.fix_missing_locations(shadow_mod)

    code = compile(
        shadow_mod,
        "<signalforge_v1321_quantile_shadow>",
        "exec",
    )

    ns = dict(module.__dict__)
    exec(code, ns, ns)

    return (
        ns["_sf_prepare_quantile_v1321"],
        ns["_sf_quantile_prepared_v1321"],
        {
            "values_param": values_param,
            "q_param": q_param,
            "prepared_local_name": prepared_name,
            "prepare_source": ast.unparse(prepare_fn),
            "prepared_quantile_source": ast.unparse(prepared_fn),
        },
    )


def exact_equal(a: Any, b: Any) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        if math.isnan(a) and math.isnan(b):
            return True
        return (
            a == b
            and math.copysign(1.0, a)
            == math.copysign(1.0, b)
        )
    return a == b


def resolve_q_values(
    evidence: dict[str, Any],
    module,
) -> list[float]:
    groups = evidence.get(
        "repeated_input_groups",
        [],
    )

    if not groups:
        return [0.1, 0.9]

    q_exprs = groups[0].get(
        "q_arguments",
        [],
    )

    values = []

    for expr in q_exprs:
        if expr is None:
            continue
        try:
            value = eval(
                expr,
                module.__dict__,
                {},
            )
            value = float(value)
        except Exception:
            continue

        if math.isfinite(value):
            values.append(value)

    if len(values) >= 2:
        return values[:2]

    return [0.1, 0.9]


def build_test_vectors() -> list[list[float]]:
    vectors: list[list[float]] = [
        [],
        [0.0],
        [1.0],
        [-1.0, 1.0],
        [0.0, 1.0, 2.0],
        [2.0, 1.0, 0.0],
        [1.0, 1.0, 1.0, 1.0],
        [-5.0, -2.5, 0.0, 2.5, 5.0],
        [float("nan"), 1.0, 2.0],
        [float("inf"), 1.0, 2.0],
        [float("-inf"), 1.0, 2.0],
        [float("nan"), float("inf"), float("-inf")],
        [-0.0, 0.0, 0.0, -0.0],
    ]

    rng = random.Random(RANDOM_SEED)

    for n in (
        2, 3, 4, 5, 7, 10, 20, 60,
        126, 252, 504, 1000,
    ):
        for _ in range(20):
            row = [
                rng.gauss(0.0, 0.05)
                for _ in range(n)
            ]

            if n >= 10:
                if rng.random() < 0.25:
                    row[rng.randrange(n)] = float("nan")
                if rng.random() < 0.10:
                    row[rng.randrange(n)] = float("inf")
                if rng.random() < 0.10:
                    row[rng.randrange(n)] = float("-inf")

            vectors.append(row)

    return vectors


def parity_check(
    original,
    prepare,
    prepared_quantile,
    q_values: list[float],
) -> dict[str, Any]:
    vectors = build_test_vectors()

    failures = []
    comparisons = 0

    # Include boundary and interpolation probabilities too.
    q_grid = list(dict.fromkeys(
        [0.0, 0.01, 0.1, 0.25, 0.5, 0.75, 0.9, 0.99, 1.0]
        + q_values
    ))

    for idx, values in enumerate(vectors):
        prepared = prepare(values)

        for q in q_grid:
            left_exc = None
            right_exc = None

            try:
                left = original(values, q)
            except Exception as exc:
                left_exc = (
                    type(exc).__name__,
                    str(exc),
                )
                left = None

            try:
                right = prepared_quantile(
                    prepared,
                    q,
                )
            except Exception as exc:
                right_exc = (
                    type(exc).__name__,
                    str(exc),
                )
                right = None

            comparisons += 1

            same = False

            if left_exc or right_exc:
                same = (
                    left_exc == right_exc
                )
            else:
                same = exact_equal(
                    left,
                    right,
                )

            if (
                not same
                and len(failures) < 50
            ):
                failures.append({
                    "vector_index": idx,
                    "vector_length": len(values),
                    "q": q,
                    "original": left,
                    "prepared": right,
                    "original_exception": left_exc,
                    "prepared_exception": right_exc,
                })

    return {
        "comparison_count": comparisons,
        "failure_count": len(failures),
        "failure_samples": failures,
        "is_ready": len(failures) == 0,
    }


def benchmark(
    original,
    prepare,
    prepared_quantile,
    q_values: list[float],
) -> dict[str, Any]:
    q1, q2 = q_values[:2]
    rng = random.Random(RANDOM_SEED + 1)

    results = []

    for n in (60, 126, 252, 504, 1000, 2500):
        values = [
            rng.gauss(0.0, 0.05)
            for _ in range(n)
        ]

        # Target enough repetitions for stable but bounded timing.
        reps = max(
            20,
            min(
                2500,
                100000 // max(n, 1),
            ),
        )

        original_trials = []
        optimized_trials = []

        for _ in range(7):
            t0 = time.perf_counter()

            for _ in range(reps):
                original(values, q1)
                original(values, q2)

            original_trials.append(
                time.perf_counter() - t0
            )

            t0 = time.perf_counter()

            for _ in range(reps):
                prepared = prepare(values)
                prepared_quantile(
                    prepared,
                    q1,
                )
                prepared_quantile(
                    prepared,
                    q2,
                )

            optimized_trials.append(
                time.perf_counter() - t0
            )

        orig = statistics.median(
            original_trials
        )
        opt = statistics.median(
            optimized_trials
        )

        speedup = (
            orig / opt
            if opt > 0
            else float("inf")
        )

        results.append({
            "vector_length": n,
            "repetitions": reps,
            "original_two_quantiles_seconds":
                orig,
            "prepare_once_two_quantiles_seconds":
                opt,
            "speedup": speedup,
        })

    meaningful = [
        rec["speedup"]
        for rec in results
        if rec["vector_length"] >= 252
    ]

    return {
        "q_values": [q1, q2],
        "results": results,
        "median_speedup_ge_252": (
            statistics.median(meaningful)
            if meaningful
            else None
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--repo",
        required=True,
    )
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    evidence_path = repo / V1320_REL

    if not evidence_path.is_file():
        raise RuntimeError(
            f"missing v1320 evidence: {evidence_path}"
        )

    evidence = read_json(
        evidence_path
    )

    if (
        evidence.get("decision")
        != "V148_QUANTILE_HOT_PATH_AND_REUSE_SHAPE_BOUND"
    ):
        raise RuntimeError(
            "v1320 hot-path binding is not accepted"
        )

    if (
        evidence.get("repeated_input_group_count", 0)
        < 1
    ):
        raise RuntimeError(
            "v1320 did not bind repeated quantile inputs"
        )

    source = Path(
        evidence["source_module"]
    ).resolve()

    if not source.is_file():
        raise RuntimeError(
            f"bound quantile source missing: {source}"
        )

    import_name = import_name_from_src(
        repo,
        source,
    )

    src_root = str(
        (repo / "src").resolve()
    )
    if src_root not in sys.path:
        sys.path.insert(
            0,
            src_root,
        )

    module = importlib.import_module(
        import_name
    )

    original = getattr(
        module,
        "_quantile",
        None,
    )
    if not callable(original):
        raise RuntimeError(
            f"{import_name} lacks callable _quantile"
        )

    (
        tree,
        qfn,
        prepared_assignment,
        prepared_name,
    ) = bind_quantile_structure(
        source
    )

    (
        prepare,
        prepared_quantile,
        derived,
    ) = build_shadow_helpers(
        module,
        qfn,
        prepared_assignment,
        prepared_name,
    )

    q_values = resolve_q_values(
        evidence,
        module,
    )

    parity = parity_check(
        original,
        prepare,
        prepared_quantile,
        q_values,
    )

    bench = benchmark(
        original,
        prepare,
        prepared_quantile,
        q_values,
    )

    blockers = []

    if not parity["is_ready"]:
        blockers.append(
            "exact_parity_failure"
        )

    speedup = bench.get(
        "median_speedup_ge_252"
    )

    if (
        speedup is None
        or speedup <= 1.0
    ):
        blockers.append(
            f"no_measured_speedup_ge_252:{speedup}"
        )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_v148_quantile_exact_parity_shadow",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "V148_PREPARE_ONCE_TWO_QUANTILE_SHADOW_EXACT_PARITY_PROVEN"
            if ready
            else
            "V148_QUANTILE_EXACT_PARITY_SHADOW_BLOCKED"
        ),
        "source_module":
            str(source),
        "import_name":
            import_name,
        "v1320_evidence":
            str(evidence_path),
        "derived_shadow":
            derived,
        "q_values":
            q_values,
        "parity":
            parity,
        "benchmark":
            bench,
        "forecast_source_mutation":
            False,
        "historical_replay":
            False,
        "accepted_partition_mutation":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "RUN_ONE_DATE_IN_MEMORY_OPTIMIZED_SHADOW_AGAINST_ACCEPTED_BASELINE_CONTRACT"
            if ready
            else
            "RECONCILE_ONLY_REPORTED_QUANTILE_EXACT_PARITY_BLOCKER"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    result_path = (
        out_dir
        / "v148_quantile_exact_parity_shadow_v1321.json"
    )
    write_json(
        result_path,
        result,
    )

    helper_path = (
        out_dir
        / "derived_quantile_shadow_helpers_v1321.py.txt"
    )
    helper_path.write_text(
        derived["prepare_source"]
        + "\n\n"
        + derived["prepared_quantile_source"]
        + "\n",
        encoding="utf-8",
    )

    print(
        "--- v1.4.8 quantile exact-parity shadow v1.0.321 ---"
    )
    print(
        f"repository root:              {repo}"
    )
    print(
        f"source module:                {source}"
    )
    print(
        f"import name:                  {import_name}"
    )
    print(
        f"prepared local:               {prepared_name}"
    )
    print(
        f"q values:                     {q_values}"
    )
    print(
        "historical replay:            NO"
    )
    print(
        "Forecast source mutation:     NO"
    )
    print()

    print(
        "--- exact parity ---"
    )
    print(
        f"comparison_count:             "
        f"{parity['comparison_count']}"
    )
    print(
        f"failure_count:                "
        f"{parity['failure_count']}"
    )
    print()

    print(
        "--- prepare-once benchmark ---"
    )
    for rec in bench["results"]:
        print(
            f"n={rec['vector_length']:4d} "
            f"reps={rec['repetitions']:4d} "
            f"original={rec['original_two_quantiles_seconds']:.6f}s "
            f"optimized={rec['prepare_once_two_quantiles_seconds']:.6f}s "
            f"speedup={rec['speedup']:.3f}x"
        )

    print(
        f"median speedup n>=252:         "
        f"{bench['median_speedup_ge_252']:.3f}x"
    )
    print()

    print(
        "--- compact result ---"
    )
    print(
        f"is_ready:                     {ready}"
    )
    print(
        f"decision:                     "
        f"{result['decision']}"
    )
    print(
        f"exact_parity_comparisons:     "
        f"{parity['comparison_count']}"
    )
    print(
        f"exact_parity_failures:        "
        f"{parity['failure_count']}"
    )
    print(
        f"median_speedup_ge_252:        "
        f"{bench['median_speedup_ge_252']:.3f}"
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
