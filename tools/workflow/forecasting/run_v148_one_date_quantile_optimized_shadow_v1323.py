
from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

VERSION = "1.0.323"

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
    "04_v148_one_date_quantile_optimized_shadow_v1323"
)

CANONICAL_TOKEN = "04_v148_native_horizon_ramp_full_materialization_v1268"
BASELINE_TOKEN = "04_v148_native_horizon_ramp_baseline_shadow_v1323"
OPTIMIZED_TOKEN = "04_v148_native_horizon_ramp_optimized_shadow_v1323"

BASELINE_REL = Path("artifacts/current_run") / BASELINE_TOKEN
OPTIMIZED_REL = Path("artifacts/current_run") / OPTIMIZED_TOKEN

HARD_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0

ACCEPTED_RE = re.compile(
    r"\[(\d+)/(\d+)\]\s+(\d{4}-\d{2}-\d{2})\s+ACCEPTED\b.*?elapsed=([0-9.]+)s",
    re.IGNORECASE,
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="ignore")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def free_gib(path: Path) -> float:
    return shutil.disk_usage(path).free / (1024 ** 3)


def tree_size(path: Path) -> tuple[int, int]:
    size = 0
    count = 0
    for p in path.rglob("*"):
        if p.is_file():
            try:
                size += p.stat().st_size
                count += 1
            except FileNotFoundError:
                pass
    return size, count


def clean_copytree(source: Path, target: Path) -> None:
    if target.exists():
        shutil.rmtree(target)

    def ignore(_dir, names):
        return [
            name
            for name in names
            if name.startswith(".tmp_decision_date=")
        ]

    shutil.copytree(source, target, ignore=ignore)


def find_runner(repo: Path) -> Path:
    exact = (
        repo
        / "tools/workflow/forecasting/"
        "run_v148_native_horizon_ramp_full_materialization_v1269.py"
    )
    if not exact.is_file():
        raise RuntimeError(f"missing accepted v1269 runner: {exact}")
    return exact.resolve()


def patch_runner_output(source: Path, target: Path, replacement: str) -> dict[str, Any]:
    text = read_text(source)
    count = text.count(CANONICAL_TOKEN)
    if count <= 0:
        raise RuntimeError(
            f"runner does not reference canonical artifact token {CANONICAL_TOKEN}"
        )
    patched = text.replace(CANONICAL_TOKEN, replacement)
    compile(patched, str(target), "exec")
    target.write_text(patched, encoding="utf-8")
    return {
        "replacement_count": count,
        "source_sha256": sha256_file(source),
        "target_sha256": sha256_file(target),
    }


def is_quantile_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    if isinstance(node.func, ast.Name):
        return node.func.id == "_quantile"
    if isinstance(node.func, ast.Attribute):
        return node.func.attr == "_quantile"
    return False


def parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    out: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            out[child] = parent
    return out


def nearest_function(
    node: ast.AST,
    parents: dict[ast.AST, ast.AST],
) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    cur = node
    while cur in parents:
        cur = parents[cur]
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return cur
    return None


def top_statement_within_function(
    node: ast.AST,
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
    parents: dict[ast.AST, ast.AST],
) -> ast.stmt:
    cur = node
    prev = node
    while cur in parents:
        par = parents[cur]
        if par is fn:
            if not isinstance(cur, ast.stmt):
                raise RuntimeError(
                    f"quantile call at line {getattr(node, 'lineno', '?')} "
                    "is not contained by a top-level function statement"
                )
            return cur
        prev = cur
        cur = par
    raise RuntimeError("failed to bind top-level containing statement")


def find_function(tree: ast.Module, name: str) -> ast.FunctionDef:
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise RuntimeError(f"missing function {name}")


def find_prepared_assignment(
    qfn: ast.FunctionDef,
) -> tuple[ast.Assign | ast.AnnAssign, str]:
    for stmt in qfn.body:
        value = None
        target_name = None

        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
        ):
            value = stmt.value
            target_name = stmt.targets[0].id

        elif (
            isinstance(stmt, ast.AnnAssign)
            and isinstance(stmt.target, ast.Name)
            and stmt.value is not None
        ):
            value = stmt.value
            target_name = stmt.target.id

        if value is None:
            continue

        if any(
            isinstance(child, ast.Call)
            and (
                (isinstance(child.func, ast.Name) and child.func.id == "sorted")
                or
                (isinstance(child.func, ast.Attribute) and child.func.attr == "sort")
            )
            for child in ast.walk(value)
        ):
            return stmt, target_name

    raise RuntimeError("could not bind _quantile sorted-vector assignment")


class ReplacePreparedLocal(ast.NodeTransformer):
    def __init__(self, old: str, new: str):
        self.old = old
        self.new = new

    def visit_Name(self, node: ast.Name):
        if isinstance(node.ctx, ast.Load) and node.id == self.old:
            return ast.copy_location(ast.Name(id=self.new, ctx=ast.Load()), node)
        return node


class ReplaceSpecificCalls(ast.NodeTransformer):
    def __init__(self, target_signatures: set[tuple[int, int, str, str]], prepared_var: str):
        self.target_signatures = target_signatures
        self.prepared_var = prepared_var
        self.replaced = 0

    def visit_Call(self, node: ast.Call):
        node = self.generic_visit(node)
        if not is_quantile_call(node) or len(node.args) < 2:
            return node

        sig = (
            int(getattr(node, "lineno", -1)),
            int(getattr(node, "col_offset", -1)),
            ast.unparse(node.args[0]),
            ast.unparse(node.args[1]),
        )

        if sig not in self.target_signatures:
            return node

        self.replaced += 1
        return ast.copy_location(
            ast.Call(
                func=ast.Name(id="_sf_quantile_prepared_v1323", ctx=ast.Load()),
                args=[
                    ast.Name(id=self.prepared_var, ctx=ast.Load()),
                    copy.deepcopy(node.args[1]),
                ],
                keywords=[],
            ),
            node,
        )


def resolve_repeated_calls(
    tree: ast.Module,
    evidence: dict[str, Any],
) -> dict[str, Any]:
    groups = evidence.get("repeated_input_groups", [])
    if len(groups) != 1:
        raise RuntimeError(
            f"expected exactly one repeated-input group from v1320, got {len(groups)}"
        )

    group = groups[0]
    expected_arg0 = group.get("arg0")
    expected_calls = int(group.get("call_count", 0))

    if expected_calls != 2:
        raise RuntimeError(
            f"v1320 repeated-input group call_count is {expected_calls}, expected 2"
        )

    candidates = []
    parents = parent_map(tree)

    for node in ast.walk(tree):
        if not is_quantile_call(node) or len(node.args) < 2:
            continue

        arg0 = ast.unparse(node.args[0])
        if arg0 != expected_arg0:
            continue

        fn = nearest_function(node, parents)
        candidates.append({
            "node": node,
            "function": fn,
            "function_name": fn.name if fn else None,
            "line": int(node.lineno),
            "col": int(node.col_offset),
            "arg0": arg0,
            "arg1": ast.unparse(node.args[1]),
        })

    if len(candidates) != 2:
        raise RuntimeError(
            "exact repeated-input AST rebinding did not yield two calls: "
            + json.dumps(
                [
                    {
                        k: v
                        for k, v in rec.items()
                        if k != "node" and k != "function"
                    }
                    for rec in candidates
                ],
                default=str,
            )
        )

    fns = {id(rec["function"]): rec["function"] for rec in candidates}
    if len(fns) != 1 or next(iter(fns.values())) is None:
        raise RuntimeError(
            "the two rebound quantile calls are not inside the same lexical function"
        )

    fn = next(iter(fns.values()))
    top_stmts = [
        top_statement_within_function(rec["node"], fn, parents)
        for rec in candidates
    ]
    first_index = min(fn.body.index(stmt) for stmt in top_stmts)

    return {
        "group": group,
        "calls": candidates,
        "owner_function": fn,
        "owner_function_name": fn.name,
        "insertion_index": first_index,
    }


def build_optimized_module(
    original_source: Path,
    target_source: Path,
    evidence: dict[str, Any],
) -> dict[str, Any]:
    text = read_text(original_source)
    tree = ast.parse(text, filename=str(original_source))

    qfn = find_function(tree, "_quantile")
    prepared_assignment, prepared_local = find_prepared_assignment(qfn)

    if len(qfn.args.args) < 2:
        raise RuntimeError("_quantile signature lacks values,q arguments")

    values_param = qfn.args.args[0].arg
    q_param = qfn.args.args[1].arg

    binding = resolve_repeated_calls(tree, evidence)
    owner = binding["owner_function"]

    prepare_fn = ast.FunctionDef(
        name="_sf_prepare_quantile_v1323",
        args=ast.arguments(
            posonlyargs=[],
            args=[ast.arg(arg=values_param)],
            vararg=None,
            kwonlyargs=[],
            kw_defaults=[],
            kwarg=None,
            defaults=[],
        ),
        body=[ast.Return(value=copy.deepcopy(prepared_assignment.value))],
        decorator_list=[],
    )

    prepared_param = "_sf_prepared_values_v1323"
    remaining = copy.deepcopy(
        qfn.body[qfn.body.index(prepared_assignment) + 1:]
    )
    repl_local = ReplacePreparedLocal(prepared_local, prepared_param)
    remaining = [repl_local.visit(stmt) for stmt in remaining]

    prepared_fn = ast.FunctionDef(
        name="_sf_quantile_prepared_v1323",
        args=ast.arguments(
            posonlyargs=[],
            args=[ast.arg(arg=prepared_param), ast.arg(arg=q_param)],
            vararg=None,
            kwonlyargs=[],
            kw_defaults=[],
            kwarg=None,
            defaults=[],
        ),
        body=remaining,
        decorator_list=[],
    )

    target_calls = binding["calls"]
    signatures = {
        (
            rec["line"],
            rec["col"],
            rec["arg0"],
            rec["arg1"],
        )
        for rec in target_calls
    }

    prepared_runtime_var = "_sf_prepared_quantile_values_v1323"
    first_call_node = target_calls[0]["node"]

    prep_stmt = ast.Assign(
        targets=[ast.Name(id=prepared_runtime_var, ctx=ast.Store())],
        value=ast.Call(
            func=ast.Name(id="_sf_prepare_quantile_v1323", ctx=ast.Load()),
            args=[copy.deepcopy(first_call_node.args[0])],
            keywords=[],
        ),
    )

    # Preserve source location near first relevant statement.
    first_stmt = owner.body[binding["insertion_index"]]
    ast.copy_location(prep_stmt, first_stmt)

    replacer = ReplaceSpecificCalls(signatures, prepared_runtime_var)
    replacer.visit(owner)

    if replacer.replaced != 2:
        raise RuntimeError(
            f"expected exact replacement of 2 calls, got {replacer.replaced}"
        )

    owner.body.insert(binding["insertion_index"], prep_stmt)

    q_index = next(
        i
        for i, node in enumerate(tree.body)
        if isinstance(node, ast.FunctionDef) and node.name == "_quantile"
    )
    tree.body[q_index + 1:q_index + 1] = [prepare_fn, prepared_fn]

    ast.fix_missing_locations(tree)
    optimized_text = ast.unparse(tree) + "\n"
    compile(optimized_text, str(target_source), "exec")
    target_source.write_text(optimized_text, encoding="utf-8")

    return {
        "owner_function": binding["owner_function_name"],
        "v1320_owner_metadata": binding["group"].get("owner_function"),
        "v1320_line_metadata": binding["group"].get("lines"),
        "rebound_calls": [
            {
                "line": rec["line"],
                "col": rec["col"],
                "arg0": rec["arg0"],
                "arg1": rec["arg1"],
                "function_name": rec["function_name"],
            }
            for rec in target_calls
        ],
        "quantile_replacements": replacer.replaced,
        "prepared_local": prepared_local,
        "original_sha256": sha256_file(original_source),
        "optimized_sha256": sha256_file(target_source),
    }


def run_tee(
    cmd: list[str],
    cwd: Path,
    env: dict[str, str],
    stdout_path: Path,
) -> tuple[int, float, str]:
    started = time.perf_counter()
    chunks = []

    with stdout_path.open("w", encoding="utf-8", newline="\n") as fh:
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
            chunks.append(line)

        code = proc.wait()

    return code, time.perf_counter() - started, "".join(chunks)


def accepted_record(text: str) -> dict[str, Any] | None:
    matches = list(ACCEPTED_RE.finditer(text))
    if not matches:
        return None
    m = matches[-1]
    return {
        "index": int(m.group(1)),
        "total": int(m.group(2)),
        "date": m.group(3),
        "elapsed_seconds": float(m.group(4)),
    }


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line in fh:
            s = line.strip()
            if s:
                rows.append(json.loads(s))
    return rows


def find_replay(root: Path, decision_date: str) -> Path:
    candidates = []
    for path in root.rglob("signalforge_calibrated_forecast_replay_v148.jsonl"):
        try:
            rows = load_jsonl(path)
        except Exception:
            continue
        score = 0
        if decision_date in str(path):
            score += 100
        if len(rows) == 965:
            score += 50
        if rows:
            d = str(
                rows[0].get("decision_date")
                or rows[0].get("date")
                or ""
            )[:10]
            if d == decision_date:
                score += 100
        candidates.append((score, path.resolve(), len(rows)))

    if not candidates:
        raise RuntimeError(f"no replay file found under {root}")

    candidates.sort(key=lambda r: (-r[0], str(r[1]).lower()))
    if candidates[0][0] < 100:
        raise RuntimeError(
            f"could not confidently bind replay file for {decision_date}"
        )
    return candidates[0][1]


def normalized_sha(rows: list[dict[str, Any]]) -> str:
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


def contract(rows: list[dict[str, Any]]) -> dict[str, Any]:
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
    return {
        "row_count": len(rows),
        "symbol_count": len(
            {
                str(row.get("symbol"))
                for row in rows
                if row.get("symbol") is not None
            }
        ),
        "horizons": sorted(
            {
                row.get("horizon")
                for row in rows
                if row.get("horizon") is not None
            }
        ),
        "missing_field_counts": {
            field: sum(1 for row in rows if row.get(field) is None)
            for field in required
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    e1320_path = repo / V1320_REL
    e1321_path = repo / V1321_REL

    for label, path in (("v1320", e1320_path), ("v1321", e1321_path)):
        if not path.is_file():
            raise RuntimeError(f"missing {label} evidence: {path}")

    e1320 = read_json(e1320_path)
    e1321 = read_json(e1321_path)

    if e1320.get("decision") != "V148_QUANTILE_HOT_PATH_AND_REUSE_SHAPE_BOUND":
        raise RuntimeError("v1320 hot-path binding not accepted")
    if (
        e1321.get("decision")
        != "V148_PREPARE_ONCE_TWO_QUANTILE_SHADOW_EXACT_PARITY_PROVEN"
    ):
        raise RuntimeError("v1321 exact-parity shadow not accepted")
    if e1321.get("parity", {}).get("failure_count") != 0:
        raise RuntimeError("v1321 contains parity failures")

    canonical_root = (
        repo
        / "artifacts/current_run"
        / CANONICAL_TOKEN
    ).resolve()

    if not canonical_root.is_dir():
        raise RuntimeError(f"canonical resumable root missing: {canonical_root}")

    canonical_bytes, canonical_files = tree_size(canonical_root)
    free = free_gib(repo)
    copy_gib = 2 * canonical_bytes / (1024 ** 3)

    if free - copy_gib - RESERVE_GIB < HARD_FLOOR_GIB:
        raise RuntimeError(
            f"disk floor prevents two shadow copies: free={free:.3f} GiB, "
            f"copy_estimate={copy_gib:.3f} GiB"
        )

    out_dir = repo / OUT_REL
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    baseline_root = (repo / BASELINE_REL).resolve()
    optimized_root = (repo / OPTIMIZED_REL).resolve()

    print("--- v1.4.8 one-date quantile optimized shadow v1.0.323 ---")
    print(f"repository root:              {repo}")
    print(f"canonical resumable root:     {canonical_root}")
    print(f"canonical root files:         {canonical_files}")
    print(f"canonical root GiB:           {canonical_bytes / (1024 ** 3):.3f}")
    print(f"baseline shadow root:         {baseline_root}")
    print(f"optimized shadow root:        {optimized_root}")
    print("canonical progress mutation:  NO")
    print("frozen source mutation:       NO")
    print()

    print("--- rebuild isolated resumable states ---")
    clean_copytree(canonical_root, baseline_root)
    print("baseline shadow:              READY")
    clean_copytree(canonical_root, optimized_root)
    print("optimized shadow:             READY")
    print()

    runner = find_runner(repo)
    baseline_runner = out_dir / "run_v1269_baseline_shadow_v1323.py"
    optimized_runner = out_dir / "run_v1269_optimized_shadow_v1323.py"

    baseline_runner_binding = patch_runner_output(
        runner, baseline_runner, BASELINE_TOKEN
    )
    optimized_runner_binding = patch_runner_output(
        runner, optimized_runner, OPTIMIZED_TOKEN
    )

    original_module = Path(e1320["source_module"]).resolve()
    src_root = (repo / "src").resolve()

    try:
        module_rel = original_module.relative_to(src_root)
    except ValueError:
        raise RuntimeError("bound calibrated_multi_target.py is not under repo/src")

    optimized_src = out_dir / "optimized_src_shadow"
    shutil.copytree(src_root, optimized_src)
    optimized_module = optimized_src / module_rel

    optimization_binding = build_optimized_module(
        original_module,
        optimized_module,
        e1320,
    )

    print("--- corrected AST binding ---")
    print(f"owner function:               {optimization_binding['owner_function']}")
    print(f"v1320 owner metadata:         {optimization_binding['v1320_owner_metadata']}")
    print(f"v1320 line metadata:          {optimization_binding['v1320_line_metadata']}")
    print(f"rebound call count:           {len(optimization_binding['rebound_calls'])}")
    for rec in optimization_binding["rebound_calls"]:
        print(
            f"  line={rec['line']} col={rec['col']} "
            f"q={rec['arg1']} input={rec['arg0']}"
        )
    print(f"quantile replacements:        {optimization_binding['quantile_replacements']}")
    print()

    baseline_stdout = out_dir / "baseline_one_date_stdout_v1323.txt"
    optimized_stdout = out_dir / "optimized_one_date_stdout_v1323.txt"

    canonical_src = str(src_root)
    base_env = os.environ.copy()
    base_env["PYTHONPATH"] = (
        canonical_src
        if not base_env.get("PYTHONPATH")
        else canonical_src + os.pathsep + base_env["PYTHONPATH"]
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

    print("--- baseline shadow: one date ---")
    baseline_code, baseline_wall, baseline_text = run_tee(
        baseline_cmd, repo, base_env, baseline_stdout
    )
    if baseline_code != 0:
        raise RuntimeError(f"baseline shadow exit code {baseline_code}")

    baseline_accept = accepted_record(baseline_text)
    if baseline_accept is None:
        raise RuntimeError("baseline shadow produced no ACCEPTED record")

    optimized_env = os.environ.copy()
    optimized_env["PYTHONPATH"] = (
        str(optimized_src)
        + os.pathsep
        + canonical_src
        + (
            os.pathsep + optimized_env["PYTHONPATH"]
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

    print()
    print("--- optimized shadow: same one date ---")
    optimized_code, optimized_wall, optimized_text = run_tee(
        optimized_cmd, repo, optimized_env, optimized_stdout
    )
    if optimized_code != 0:
        raise RuntimeError(f"optimized shadow exit code {optimized_code}")

    optimized_accept = accepted_record(optimized_text)
    if optimized_accept is None:
        raise RuntimeError("optimized shadow produced no ACCEPTED record")

    blockers = []

    if baseline_accept["date"] != optimized_accept["date"]:
        blockers.append(
            f"decision_date_mismatch:{baseline_accept['date']}!="
            f"{optimized_accept['date']}"
        )

    decision_date = baseline_accept["date"]

    baseline_replay = find_replay(baseline_root, decision_date)
    optimized_replay = find_replay(optimized_root, decision_date)

    baseline_rows = load_jsonl(baseline_replay)
    optimized_rows = load_jsonl(optimized_replay)

    baseline_contract = contract(baseline_rows)
    optimized_contract = contract(optimized_rows)

    exact_row_parity = baseline_rows == optimized_rows
    exact_bytes = baseline_replay.read_bytes() == optimized_replay.read_bytes()

    if not exact_row_parity:
        blockers.append("forecast_rows_not_exactly_equal")

    if baseline_contract != optimized_contract:
        blockers.append("forecast_contracts_differ")

    if baseline_contract["row_count"] != 965:
        blockers.append(
            f"baseline_row_count:{baseline_contract['row_count']}!=965"
        )
    if baseline_contract["symbol_count"] != 193:
        blockers.append(
            f"baseline_symbol_count:{baseline_contract['symbol_count']}!=193"
        )
    if len(baseline_contract["horizons"]) != 5:
        blockers.append(
            f"baseline_horizon_count:{len(baseline_contract['horizons'])}!=5"
        )

    missing_total = sum(baseline_contract["missing_field_counts"].values())
    if missing_total != 0:
        blockers.append(f"baseline_missing_required_fields:{missing_total}")

    baseline_compute = baseline_accept["elapsed_seconds"]
    optimized_compute = optimized_accept["elapsed_seconds"]

    compute_speedup = (
        baseline_compute / optimized_compute
        if optimized_compute > 0
        else float("inf")
    )
    wall_speedup = (
        baseline_wall / optimized_wall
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
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V148_ONE_DATE_QUANTILE_BATCH_SHADOW_EXACT_PARITY_AND_SPEEDUP_PROVEN"
            if ready
            else "V148_ONE_DATE_QUANTILE_BATCH_SHADOW_BLOCKED"
        ),
        "decision_date": decision_date,
        "canonical_state": {
            "root": str(canonical_root),
            "mutated": False,
            "bytes": canonical_bytes,
            "file_count": canonical_files,
        },
        "ast_binding": optimization_binding,
        "baseline": {
            "root": str(baseline_root),
            "accepted": baseline_accept,
            "wall_seconds": baseline_wall,
            "replay": str(baseline_replay),
            "contract": baseline_contract,
            "runner_binding": baseline_runner_binding,
            "stdout": str(baseline_stdout),
        },
        "optimized": {
            "root": str(optimized_root),
            "accepted": optimized_accept,
            "wall_seconds": optimized_wall,
            "replay": str(optimized_replay),
            "contract": optimized_contract,
            "runner_binding": optimized_runner_binding,
            "stdout": str(optimized_stdout),
            "optimized_src_root": str(optimized_src),
        },
        "parity": {
            "exact_file_bytes_equal": exact_bytes,
            "exact_row_objects_equal": exact_row_parity,
            "baseline_file_sha256": sha256_file(baseline_replay),
            "optimized_file_sha256": sha256_file(optimized_replay),
            "baseline_normalized_sha256": normalized_sha(baseline_rows),
            "optimized_normalized_sha256": normalized_sha(optimized_rows),
        },
        "performance": {
            "baseline_date_compute_seconds": baseline_compute,
            "optimized_date_compute_seconds": optimized_compute,
            "date_compute_speedup": compute_speedup,
            "baseline_wall_seconds": baseline_wall,
            "optimized_wall_seconds": optimized_wall,
            "wall_speedup": wall_speedup,
        },
        "forecast_source_mutation": False,
        "canonical_progress_mutation": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "INTEGRATE_PROVEN_QUANTILE_BATCHING_IN_RESUMABLE_SHADOW_ADAPTER_AND_VALIDATE_TWO_DATE_PARITY"
            if ready
            else "RECONCILE_ONLY_REPORTED_ONE_DATE_OPTIMIZED_SHADOW_BLOCKER"
        ),
    }

    result_path = out_dir / "v148_one_date_quantile_optimized_shadow_v1323.json"
    write_json(result_path, result)

    print()
    print("--- exact Forecast parity ---")
    print(f"decision date:                {decision_date}")
    print(f"exact file bytes equal:       {exact_bytes}")
    print(f"exact row objects equal:      {exact_row_parity}")
    print(
        f"baseline normalized sha256:   "
        f"{result['parity']['baseline_normalized_sha256']}"
    )
    print(
        f"optimized normalized sha256:  "
        f"{result['parity']['optimized_normalized_sha256']}"
    )
    print()

    print("--- one-date performance ---")
    print(f"baseline date compute:        {baseline_compute:.3f}s")
    print(f"optimized date compute:       {optimized_compute:.3f}s")
    print(f"date compute speedup:         {compute_speedup:.3f}x")
    print(f"baseline wall:                {baseline_wall:.3f}s")
    print(f"optimized wall:               {optimized_wall:.3f}s")
    print(f"wall speedup:                 {wall_speedup:.3f}x")
    print()

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {result['decision']}")
    print(f"decision_date:                {decision_date}")
    print(f"exact_row_parity:             {exact_row_parity}")
    print(f"baseline_date_compute_seconds: {baseline_compute:.3f}")
    print(f"optimized_date_compute_seconds: {optimized_compute:.3f}")
    print(f"date_compute_speedup:         {compute_speedup:.3f}")
    print("canonical_progress_mutation:  False")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {result['next_gate']}")
    print(f"evidence:                     {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
