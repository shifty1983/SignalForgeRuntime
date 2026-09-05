
from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

VERSION = "1.0.322"

V1320_REL = Path(
    "artifacts/current_run/"
    "04_v148_quantile_hot_path_binding_v1320/"
    "v148_quantile_hot_path_binding_v1320.json"
)

V1321_REL = Path(
    "artifacts/current_run/"
    "04_v148_quantile_exact_parity_shadow_v1321/"
    "v148_quantile_exact_parity_shadow_v1321.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v148_one_date_quantile_optimized_shadow_v1322"
)

BASELINE_SHADOW_REL = Path(
    "artifacts/current_run/"
    "04_v148_native_horizon_ramp_baseline_shadow_v1322"
)

OPTIMIZED_SHADOW_REL = Path(
    "artifacts/current_run/"
    "04_v148_native_horizon_ramp_optimized_shadow_v1322"
)

CANONICAL_ARTIFACT_TOKEN = (
    "04_v148_native_horizon_ramp_full_materialization_v1268"
)

BASELINE_ARTIFACT_TOKEN = (
    "04_v148_native_horizon_ramp_baseline_shadow_v1322"
)

OPTIMIZED_ARTIFACT_TOKEN = (
    "04_v148_native_horizon_ramp_optimized_shadow_v1322"
)

HARD_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0

ACCEPTED_RE = re.compile(
    r"\[(\d+)/(\d+)\]\s+(\d{4}-\d{2}-\d{2})\s+"
    r"ACCEPTED\b.*?elapsed=([0-9.]+)s",
    re.IGNORECASE,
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


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def free_gib(path: Path) -> float:
    return shutil.disk_usage(path).free / (1024 ** 3)


def tree_size(path: Path) -> tuple[int, int]:
    total = 0
    count = 0
    for p in path.rglob("*"):
        if not p.is_file():
            continue
        try:
            total += p.stat().st_size
            count += 1
        except FileNotFoundError:
            continue
    return total, count


def clean_copytree(source: Path, target: Path) -> None:
    if target.exists():
        shutil.rmtree(target)

    def ignore(directory, names):
        ignored = []
        for name in names:
            if name.startswith(".tmp_decision_date="):
                ignored.append(name)
        return ignored

    shutil.copytree(
        source,
        target,
        ignore=ignore,
    )


def find_v1269_runner(repo: Path) -> Path:
    exact = (
        repo
        / "tools/workflow/forecasting/"
        "run_v148_native_horizon_ramp_full_materialization_v1269.py"
    )
    if exact.is_file():
        return exact.resolve()

    candidates = sorted(
        (
            repo / "tools/workflow/forecasting"
        ).glob(
            "run_v148_native_horizon_ramp_full_materialization_v*.py"
        ),
        reverse=True,
    )
    if not candidates:
        raise RuntimeError(
            "native-horizon-ramp materialization runner missing"
        )
    return candidates[0].resolve()


def patch_runner_output(
    source: Path,
    target: Path,
    replacement_token: str,
) -> dict[str, Any]:
    text = read_text(source)
    count = text.count(CANONICAL_ARTIFACT_TOKEN)

    if count <= 0:
        raise RuntimeError(
            "v1269 runner does not reference expected canonical "
            f"artifact token {CANONICAL_ARTIFACT_TOKEN}"
        )

    patched = text.replace(
        CANONICAL_ARTIFACT_TOKEN,
        replacement_token,
    )

    target.write_text(
        patched,
        encoding="utf-8",
    )

    compile(
        patched,
        str(target),
        "exec",
    )

    return {
        "source": str(source),
        "target": str(target),
        "replacement_count": count,
        "source_sha256": sha256_file(source),
        "target_sha256": sha256_file(target),
    }


def find_function(
    tree: ast.Module,
    name: str,
) -> ast.FunctionDef:
    for node in tree.body:
        if (
            isinstance(node, ast.FunctionDef)
            and node.name == name
        ):
            return node
    raise RuntimeError(
        f"function {name} not found"
    )


def find_prepared_assignment(
    qfn: ast.FunctionDef,
) -> tuple[ast.Assign | ast.AnnAssign, str]:
    for stmt in qfn.body:
        value = None
        target = None

        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
        ):
            value = stmt.value
            target = stmt.targets[0].id

        elif (
            isinstance(stmt, ast.AnnAssign)
            and isinstance(stmt.target, ast.Name)
            and stmt.value is not None
        ):
            value = stmt.value
            target = stmt.target.id

        if value is None:
            continue

        has_sorted = any(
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

        if has_sorted:
            return stmt, target

    raise RuntimeError(
        "could not bind sorted-vector assignment in _quantile"
    )


class ReplacePreparedLocal(ast.NodeTransformer):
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


class ReplaceQuantileCalls(ast.NodeTransformer):
    def __init__(
        self,
        target_lines: set[int],
        prepared_var: str,
    ):
        self.target_lines = target_lines
        self.prepared_var = prepared_var
        self.replaced = 0

    def visit_Call(self, node: ast.Call):
        node = self.generic_visit(node)

        is_q = False
        if isinstance(node.func, ast.Name):
            is_q = node.func.id == "_quantile"
        elif isinstance(node.func, ast.Attribute):
            is_q = node.func.attr == "_quantile"

        if (
            is_q
            and node.lineno in self.target_lines
            and len(node.args) >= 2
        ):
            self.replaced += 1
            return ast.copy_location(
                ast.Call(
                    func=ast.Name(
                        id="_sf_quantile_prepared_v1322",
                        ctx=ast.Load(),
                    ),
                    args=[
                        ast.Name(
                            id=self.prepared_var,
                            ctx=ast.Load(),
                        ),
                        copy.deepcopy(node.args[1]),
                    ],
                    keywords=[],
                ),
                node,
            )

        return node


def statement_index_for_line(
    fn: ast.FunctionDef,
    line: int,
) -> int:
    for idx, stmt in enumerate(fn.body):
        start = getattr(stmt, "lineno", -1)
        end = getattr(
            stmt,
            "end_lineno",
            start,
        )
        if start <= line <= end:
            return idx

    raise RuntimeError(
        f"could not bind containing statement for line {line}"
    )


def build_optimized_module(
    original_source: Path,
    target_source: Path,
    evidence1320: dict[str, Any],
) -> dict[str, Any]:
    text = read_text(original_source)
    tree = ast.parse(
        text,
        filename=str(original_source),
    )

    groups = evidence1320.get(
        "repeated_input_groups",
        [],
    )

    if len(groups) != 1:
        raise RuntimeError(
            f"expected exactly one repeated quantile input group, got {len(groups)}"
        )

    group = groups[0]
    owner_name = group.get("owner_function")
    lines = [
        int(x)
        for x in group.get("lines", [])
    ]

    if not owner_name or len(lines) != 2:
        raise RuntimeError(
            "expected one owner function with exactly two quantile call lines"
        )

    qfn = find_function(
        tree,
        "_quantile",
    )
    owner = find_function(
        tree,
        owner_name,
    )

    prepared_assignment, prepared_local = (
        find_prepared_assignment(qfn)
    )

    if len(qfn.args.args) < 2:
        raise RuntimeError(
            "_quantile signature is not compatible"
        )

    values_param = qfn.args.args[0].arg
    q_param = qfn.args.args[1].arg

    prepare_fn = ast.FunctionDef(
        name="_sf_prepare_quantile_v1322",
        args=ast.arguments(
            posonlyargs=[],
            args=[ast.arg(arg=values_param)],
            vararg=None,
            kwonlyargs=[],
            kw_defaults=[],
            kwarg=None,
            defaults=[],
        ),
        body=[
            ast.Return(
                value=copy.deepcopy(
                    prepared_assignment.value
                )
            )
        ],
        decorator_list=[],
        returns=None,
        type_comment=None,
    )

    prepared_param = "_sf_prepared_values_v1322"
    remaining = copy.deepcopy(
        qfn.body[
            qfn.body.index(prepared_assignment)
            + 1:
        ]
    )

    transformer = ReplacePreparedLocal(
        prepared_local,
        prepared_param,
    )
    remaining = [
        transformer.visit(stmt)
        for stmt in remaining
    ]

    prepared_fn = ast.FunctionDef(
        name="_sf_quantile_prepared_v1322",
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

    first_line = min(lines)
    first_call = None

    for node in ast.walk(owner):
        if not isinstance(node, ast.Call):
            continue

        is_q = (
            isinstance(node.func, ast.Name)
            and node.func.id == "_quantile"
        ) or (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "_quantile"
        )

        if (
            is_q
            and node.lineno == first_line
            and len(node.args) >= 1
        ):
            first_call = node
            break

    if first_call is None:
        raise RuntimeError(
            "could not bind first repeated _quantile call"
        )

    prepared_var = "_sf_prepared_quantile_values_v1322"

    insertion_index = statement_index_for_line(
        owner,
        first_line,
    )

    prep_stmt = ast.Assign(
        targets=[
            ast.Name(
                id=prepared_var,
                ctx=ast.Store(),
            )
        ],
        value=ast.Call(
            func=ast.Name(
                id="_sf_prepare_quantile_v1322",
                ctx=ast.Load(),
            ),
            args=[
                copy.deepcopy(
                    first_call.args[0]
                )
            ],
            keywords=[],
        ),
    )

    ast.copy_location(
        prep_stmt,
        owner.body[insertion_index],
    )

    replacer = ReplaceQuantileCalls(
        set(lines),
        prepared_var,
    )
    owner = replacer.visit(owner)

    if replacer.replaced != 2:
        raise RuntimeError(
            f"expected 2 quantile replacements, got {replacer.replaced}"
        )

    owner.body.insert(
        insertion_index,
        prep_stmt,
    )

    # Insert helpers immediately after frozen _quantile.
    q_index = next(
        idx
        for idx, node in enumerate(tree.body)
        if (
            isinstance(node, ast.FunctionDef)
            and node.name == "_quantile"
        )
    )

    tree.body[
        q_index + 1:q_index + 1
    ] = [
        prepare_fn,
        prepared_fn,
    ]

    ast.fix_missing_locations(tree)

    optimized_text = ast.unparse(tree) + "\n"

    compile(
        optimized_text,
        str(target_source),
        "exec",
    )

    target_source.write_text(
        optimized_text,
        encoding="utf-8",
    )

    return {
        "original_source": str(original_source),
        "optimized_source": str(target_source),
        "owner_function": owner_name,
        "quantile_call_lines": lines,
        "quantile_replacements": replacer.replaced,
        "prepared_local_name": prepared_local,
        "prepared_runtime_var": prepared_var,
        "original_sha256": sha256_file(original_source),
        "optimized_sha256": sha256_file(target_source),
        "optimized_bytes": target_source.stat().st_size,
    }


def run_tee(
    cmd: list[str],
    cwd: Path,
    env: dict[str, str],
    stdout_path: Path,
) -> tuple[int, float, str]:
    started = time.perf_counter()
    lines = []

    with stdout_path.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as fh:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )

        assert proc.stdout is not None

        for line in proc.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            fh.write(line)
            fh.flush()
            lines.append(line)

        code = proc.wait()

    elapsed = time.perf_counter() - started

    return code, elapsed, "".join(lines)


def accepted_record(text: str) -> dict[str, Any] | None:
    matches = list(
        ACCEPTED_RE.finditer(text)
    )
    if not matches:
        return None

    m = matches[-1]

    return {
        "index": int(m.group(1)),
        "total": int(m.group(2)),
        "date": m.group(3),
        "elapsed_seconds": float(
            m.group(4)
        ),
    }


def find_replay_file(
    root: Path,
    decision_date: str,
) -> Path:
    candidates = list(
        root.rglob(
            "signalforge_calibrated_forecast_replay_v148.jsonl"
        )
    )

    scored = []

    for path in candidates:
        score = 0

        if decision_date in str(path):
            score += 100

        try:
            with path.open(
                "r",
                encoding="utf-8-sig",
                errors="strict",
            ) as fh:
                first = None
                count = 0
                for line in fh:
                    s = line.strip()
                    if not s:
                        continue
                    if first is None:
                        first = json.loads(s)
                    count += 1
        except Exception:
            continue

        if count == 965:
            score += 50

        if isinstance(first, dict):
            date = str(
                first.get("decision_date")
                or first.get("date")
                or ""
            )[:10]
            if date == decision_date:
                score += 100

        scored.append(
            (score, path.resolve(), count)
        )

    if not scored:
        raise RuntimeError(
            f"no replay JSONL found for {decision_date} under {root}"
        )

    scored.sort(
        key=lambda r: (
            -r[0],
            str(r[1]).lower(),
        )
    )

    if scored[0][0] < 100:
        raise RuntimeError(
            f"no confidently bound replay JSONL for {decision_date}"
        )

    return scored[0][1]


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="strict",
    ) as fh:
        for line in fh:
            s = line.strip()
            if s:
                rows.append(json.loads(s))
    return rows


def normalized_rows_sha(
    rows: list[dict[str, Any]],
) -> str:
    h = hashlib.sha256()

    for row in rows:
        payload = json.dumps(
            row,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
        h.update(payload)
        h.update(b"\n")

    return h.hexdigest()


def compare_rows(
    baseline_path: Path,
    optimized_path: Path,
) -> dict[str, Any]:
    baseline_rows = load_jsonl(
        baseline_path
    )
    optimized_rows = load_jsonl(
        optimized_path
    )

    mismatches = []

    if len(baseline_rows) == len(optimized_rows):
        for idx, (a, b) in enumerate(
            zip(
                baseline_rows,
                optimized_rows,
            )
        ):
            if a != b:
                if len(mismatches) < 20:
                    mismatches.append({
                        "row_index": idx,
                        "baseline": a,
                        "optimized": b,
                    })

    return {
        "baseline_row_count": len(
            baseline_rows
        ),
        "optimized_row_count": len(
            optimized_rows
        ),
        "baseline_file_sha256":
            sha256_file(baseline_path),
        "optimized_file_sha256":
            sha256_file(optimized_path),
        "baseline_normalized_sha256":
            normalized_rows_sha(
                baseline_rows
            ),
        "optimized_normalized_sha256":
            normalized_rows_sha(
                optimized_rows
            ),
        "exact_file_bytes_equal": (
            baseline_path.read_bytes()
            == optimized_path.read_bytes()
        ),
        "exact_row_objects_equal": (
            baseline_rows
            == optimized_rows
        ),
        "mismatch_sample_count": len(
            mismatches
        ),
        "mismatch_samples": mismatches,
    }


def summary_contract(
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    symbols = {
        str(row.get("symbol") or "")
        for row in rows
        if row.get("symbol") is not None
    }

    horizons = {
        row.get("horizon")
        for row in rows
        if row.get("horizon") is not None
    }

    required = (
        "expected_return",
        "probability_up",
        "expected_absolute_move",
        "realized_volatility",
        "implied_volatility_change",
        "iv_realized_spread",
        "skew_forecast",
        "term_structure_forecast",
        "downside_tail",
        "upside_tail",
        "drawdown_before_upside",
    )

    missing = {
        field: sum(
            1
            for row in rows
            if row.get(field) is None
        )
        for field in required
    }

    return {
        "row_count": len(rows),
        "symbol_count": len(
            {s for s in symbols if s}
        ),
        "horizon_count": len(
            {h for h in horizons if h is not None}
        ),
        "horizons": sorted(
            h
            for h in horizons
            if h is not None
        ),
        "missing_field_counts": missing,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--repo",
        required=True,
    )
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    e1320_path = repo / V1320_REL
    e1321_path = repo / V1321_REL

    for label, path in (
        ("v1320", e1320_path),
        ("v1321", e1321_path),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"missing {label} evidence: {path}"
            )

    e1320 = read_json(
        e1320_path
    )
    e1321 = read_json(
        e1321_path
    )

    if (
        e1320.get("decision")
        != "V148_QUANTILE_HOT_PATH_AND_REUSE_SHAPE_BOUND"
    ):
        raise RuntimeError(
            "v1320 hot-path binding not accepted"
        )

    if (
        e1321.get("decision")
        != "V148_PREPARE_ONCE_TWO_QUANTILE_SHADOW_EXACT_PARITY_PROVEN"
    ):
        raise RuntimeError(
            "v1321 exact-parity shadow not accepted"
        )

    if (
        e1321.get("parity", {}).get(
            "failure_count"
        )
        != 0
    ):
        raise RuntimeError(
            "v1321 exact parity has failures"
        )

    canonical_root = (
        repo
        / "artifacts/current_run"
        / CANONICAL_ARTIFACT_TOKEN
    ).resolve()

    if not canonical_root.is_dir():
        raise RuntimeError(
            f"canonical materialization root missing: {canonical_root}"
        )

    canonical_bytes, canonical_files = (
        tree_size(
            canonical_root
        )
    )

    free = free_gib(repo)
    required_copy_gib = (
        (canonical_bytes * 2)
        / (1024 ** 3)
    )

    if (
        free
        - required_copy_gib
        - RESERVE_GIB
        < HARD_FLOOR_GIB
    ):
        raise RuntimeError(
            "disk floor prevents two isolated shadow copies: "
            f"free={free:.3f} GiB "
            f"two_copy_estimate={required_copy_gib:.3f} GiB"
        )

    out_dir = repo / OUT_REL

    if out_dir.exists():
        shutil.rmtree(out_dir)

    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    baseline_root = (
        repo / BASELINE_SHADOW_REL
    ).resolve()

    optimized_root = (
        repo / OPTIMIZED_SHADOW_REL
    ).resolve()

    print(
        "--- v1.4.8 one-date quantile optimized shadow v1.0.322 ---"
    )
    print(
        f"repository root:              {repo}"
    )
    print(
        f"canonical resumable root:     {canonical_root}"
    )
    print(
        f"canonical root files:         {canonical_files}"
    )
    print(
        f"canonical root GiB:           "
        f"{canonical_bytes / (1024 ** 3):.3f}"
    )
    print(
        f"baseline shadow root:         {baseline_root}"
    )
    print(
        f"optimized shadow root:        {optimized_root}"
    )
    print(
        "canonical progress mutation:  NO"
    )
    print(
        "frozen source mutation:       NO"
    )
    print()

    print(
        "--- clone isolated resumable states ---"
    )
    clean_copytree(
        canonical_root,
        baseline_root,
    )
    print("baseline shadow:              READY")

    clean_copytree(
        canonical_root,
        optimized_root,
    )
    print("optimized shadow:             READY")
    print()

    runner = find_v1269_runner(
        repo
    )

    baseline_runner = (
        out_dir
        / "run_v1269_baseline_shadow_v1322.py"
    )
    optimized_runner = (
        out_dir
        / "run_v1269_optimized_shadow_v1322.py"
    )

    baseline_runner_binding = (
        patch_runner_output(
            runner,
            baseline_runner,
            BASELINE_ARTIFACT_TOKEN,
        )
    )

    optimized_runner_binding = (
        patch_runner_output(
            runner,
            optimized_runner,
            OPTIMIZED_ARTIFACT_TOKEN,
        )
    )

    original_module = Path(
        e1320["source_module"]
    ).resolve()

    src_root = (
        repo / "src"
    ).resolve()

    try:
        module_rel = (
            original_module
            .resolve()
            .relative_to(src_root)
        )
    except ValueError:
        raise RuntimeError(
            "bound calibrated_multi_target.py is not under repo/src"
        )

    optimized_src_root = (
        out_dir
        / "optimized_src_shadow"
    )

    shutil.copytree(
        src_root,
        optimized_src_root,
    )

    optimized_module = (
        optimized_src_root
        / module_rel
    )

    optimization_binding = (
        build_optimized_module(
            original_module,
            optimized_module,
            e1320,
        )
    )

    print(
        "--- optimized source shadow ---"
    )
    print(
        f"module:                       {module_rel}"
    )
    print(
        f"owner function:               "
        f"{optimization_binding['owner_function']}"
    )
    print(
        f"quantile replacements:        "
        f"{optimization_binding['quantile_replacements']}"
    )
    print(
        f"original sha256:              "
        f"{optimization_binding['original_sha256']}"
    )
    print(
        f"optimized sha256:             "
        f"{optimization_binding['optimized_sha256']}"
    )
    print()

    baseline_stdout = (
        out_dir
        / "baseline_one_date_stdout_v1322.txt"
    )
    optimized_stdout = (
        out_dir
        / "optimized_one_date_stdout_v1322.txt"
    )

    base_env = os.environ.copy()
    canonical_src = str(src_root)

    base_env["PYTHONPATH"] = (
        canonical_src
        if not base_env.get("PYTHONPATH")
        else (
            canonical_src
            + os.pathsep
            + base_env["PYTHONPATH"]
        )
    )

    print(
        "--- baseline shadow: one date ---"
    )
    baseline_cmd = [
        sys.executable,
        "-u",
        str(baseline_runner),
        "--repo",
        str(repo),
        "--max-dates",
        "1",
    ]

    (
        baseline_code,
        baseline_wall,
        baseline_text,
    ) = run_tee(
        baseline_cmd,
        repo,
        base_env,
        baseline_stdout,
    )

    if baseline_code != 0:
        raise RuntimeError(
            f"baseline shadow run failed with exit code {baseline_code}"
        )

    baseline_accept = accepted_record(
        baseline_text
    )

    if baseline_accept is None:
        raise RuntimeError(
            "baseline shadow produced no ACCEPTED date record"
        )

    print()
    print(
        "--- optimized shadow: same one date ---"
    )

    optimized_env = os.environ.copy()

    optimized_env["PYTHONPATH"] = (
        str(optimized_src_root)
        + os.pathsep
        + canonical_src
        + (
            os.pathsep
            + optimized_env["PYTHONPATH"]
            if optimized_env.get("PYTHONPATH")
            else ""
        )
    )

    optimized_cmd = [
        sys.executable,
        "-u",
        str(optimized_runner),
        "--repo",
        str(repo),
        "--max-dates",
        "1",
    ]

    (
        optimized_code,
        optimized_wall,
        optimized_text,
    ) = run_tee(
        optimized_cmd,
        repo,
        optimized_env,
        optimized_stdout,
    )

    if optimized_code != 0:
        raise RuntimeError(
            f"optimized shadow run failed with exit code {optimized_code}"
        )

    optimized_accept = accepted_record(
        optimized_text
    )

    if optimized_accept is None:
        raise RuntimeError(
            "optimized shadow produced no ACCEPTED date record"
        )

    blockers = []

    if (
        baseline_accept["date"]
        != optimized_accept["date"]
    ):
        blockers.append(
            "baseline_optimized_dates_differ:"
            f"{baseline_accept['date']}!="
            f"{optimized_accept['date']}"
        )

    decision_date = (
        baseline_accept["date"]
    )

    baseline_replay = find_replay_file(
        baseline_root,
        decision_date,
    )
    optimized_replay = find_replay_file(
        optimized_root,
        decision_date,
    )

    parity = compare_rows(
        baseline_replay,
        optimized_replay,
    )

    baseline_rows = load_jsonl(
        baseline_replay
    )
    optimized_rows = load_jsonl(
        optimized_replay
    )

    baseline_contract = summary_contract(
        baseline_rows
    )
    optimized_contract = summary_contract(
        optimized_rows
    )

    if (
        not parity[
            "exact_row_objects_equal"
        ]
    ):
        blockers.append(
            "forecast_row_objects_not_exactly_equal"
        )

    if (
        baseline_contract
        != optimized_contract
    ):
        blockers.append(
            "baseline_optimized_contract_summaries_differ"
        )

    if (
        baseline_contract["row_count"]
        != 965
    ):
        blockers.append(
            f"baseline_row_count:{baseline_contract['row_count']}!=965"
        )

    if (
        baseline_contract["symbol_count"]
        != 193
    ):
        blockers.append(
            f"baseline_symbol_count:{baseline_contract['symbol_count']}!=193"
        )

    if (
        baseline_contract["horizon_count"]
        != 5
    ):
        blockers.append(
            f"baseline_horizon_count:{baseline_contract['horizon_count']}!=5"
        )

    missing_total = sum(
        baseline_contract[
            "missing_field_counts"
        ].values()
    )

    if missing_total != 0:
        blockers.append(
            f"baseline_required_field_missing_count:{missing_total}"
        )

    baseline_compute = (
        baseline_accept[
            "elapsed_seconds"
        ]
    )
    optimized_compute = (
        optimized_accept[
            "elapsed_seconds"
        ]
    )

    compute_speedup = (
        baseline_compute
        / optimized_compute
        if optimized_compute > 0
        else float("inf")
    )

    wall_speedup = (
        baseline_wall
        / optimized_wall
        if optimized_wall > 0
        else float("inf")
    )

    if compute_speedup <= 1.10:
        blockers.append(
            f"one_date_compute_speedup_not_material:{compute_speedup:.3f}"
        )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_v148_one_date_quantile_optimized_shadow",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "V148_ONE_DATE_QUANTILE_BATCH_SHADOW_EXACT_PARITY_AND_SPEEDUP_PROVEN"
            if ready
            else
            "V148_ONE_DATE_QUANTILE_BATCH_SHADOW_BLOCKED"
        ),
        "canonical_state": {
            "root": str(canonical_root),
            "bytes": canonical_bytes,
            "file_count": canonical_files,
            "mutated": False,
        },
        "baseline": {
            "shadow_root": str(baseline_root),
            "runner": str(baseline_runner),
            "runner_binding": baseline_runner_binding,
            "accepted": baseline_accept,
            "wall_seconds": baseline_wall,
            "replay": str(baseline_replay),
            "contract": baseline_contract,
            "stdout": str(baseline_stdout),
        },
        "optimized": {
            "shadow_root": str(optimized_root),
            "runner": str(optimized_runner),
            "runner_binding": optimized_runner_binding,
            "optimized_src_root": str(
                optimized_src_root
            ),
            "optimization_binding":
                optimization_binding,
            "accepted": optimized_accept,
            "wall_seconds": optimized_wall,
            "replay": str(optimized_replay),
            "contract": optimized_contract,
            "stdout": str(optimized_stdout),
        },
        "decision_date":
            decision_date,
        "parity":
            parity,
        "performance": {
            "baseline_date_compute_seconds":
                baseline_compute,
            "optimized_date_compute_seconds":
                optimized_compute,
            "date_compute_speedup":
                compute_speedup,
            "baseline_wall_seconds":
                baseline_wall,
            "optimized_wall_seconds":
                optimized_wall,
            "wall_speedup":
                wall_speedup,
        },
        "forecast_source_mutation":
            False,
        "canonical_progress_mutation":
            False,
        "accepted_partition_mutation":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "INTEGRATE_PROVEN_QUANTILE_BATCHING_IN_RESUMABLE_SHADOW_ADAPTER_AND_VALIDATE_TWO_DATE_PARITY"
            if ready
            else
            "RECONCILE_ONLY_REPORTED_ONE_DATE_OPTIMIZED_SHADOW_BLOCKER"
        ),
    }

    result_path = (
        out_dir
        / "v148_one_date_quantile_optimized_shadow_v1322.json"
    )

    write_json(
        result_path,
        result,
    )

    print()
    print(
        "--- exact Forecast row parity ---"
    )
    print(
        f"decision date:                "
        f"{decision_date}"
    )
    print(
        f"baseline rows:                "
        f"{parity['baseline_row_count']}"
    )
    print(
        f"optimized rows:               "
        f"{parity['optimized_row_count']}"
    )
    print(
        f"exact file bytes equal:       "
        f"{parity['exact_file_bytes_equal']}"
    )
    print(
        f"exact row objects equal:      "
        f"{parity['exact_row_objects_equal']}"
    )
    print(
        f"baseline normalized sha256:   "
        f"{parity['baseline_normalized_sha256']}"
    )
    print(
        f"optimized normalized sha256:  "
        f"{parity['optimized_normalized_sha256']}"
    )
    print()

    print(
        "--- one-date performance ---"
    )
    print(
        f"baseline date compute:        "
        f"{baseline_compute:.3f}s"
    )
    print(
        f"optimized date compute:       "
        f"{optimized_compute:.3f}s"
    )
    print(
        f"date compute speedup:         "
        f"{compute_speedup:.3f}x"
    )
    print(
        f"baseline wall:                "
        f"{baseline_wall:.3f}s"
    )
    print(
        f"optimized wall:               "
        f"{optimized_wall:.3f}s"
    )
    print(
        f"wall speedup:                 "
        f"{wall_speedup:.3f}x"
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
        f"decision_date:                "
        f"{decision_date}"
    )
    print(
        f"exact_row_parity:             "
        f"{parity['exact_row_objects_equal']}"
    )
    print(
        f"baseline_date_compute_seconds:"
        f" {baseline_compute:.3f}"
    )
    print(
        f"optimized_date_compute_seconds:"
        f" {optimized_compute:.3f}"
    )
    print(
        f"date_compute_speedup:         "
        f"{compute_speedup:.3f}"
    )
    print(
        f"canonical_progress_mutation:  "
        f"False"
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
