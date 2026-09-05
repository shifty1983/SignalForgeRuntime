
from __future__ import annotations

import argparse
import ast
import copy
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.326"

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

V1325_REL = Path(
    "artifacts/current_run/"
    "04_v148_two_date_quantile_resumable_shadow_v1325/"
    "v148_two_date_quantile_resumable_shadow_v1325.json"
)

ADAPTER_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_v148_quantile_batched_resumable_adapter_v1326"
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="ignore")


def is_quantile_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    if isinstance(node.func, ast.Name):
        return node.func.id == "_quantile"
    if isinstance(node.func, ast.Attribute):
        return node.func.attr == "_quantile"
    return False


def parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    out = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            out[child] = parent
    return out


def nearest_function(
    node: ast.AST,
    parents: dict[ast.AST, ast.AST],
):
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
    while cur in parents:
        par = parents[cur]
        if par is fn:
            if not isinstance(cur, ast.stmt):
                raise RuntimeError(
                    "quantile call is not inside a top-level function statement"
                )
            return cur
        cur = par
    raise RuntimeError("failed to bind containing statement")


def find_function(tree: ast.Module, name: str) -> ast.FunctionDef:
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise RuntimeError(f"function {name} not found")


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
            return stmt, target_name

    raise RuntimeError(
        "could not bind frozen _quantile preparation assignment"
    )


class ReplacePreparedLocal(ast.NodeTransformer):
    def __init__(self, old: str, new: str):
        self.old = old
        self.new = new

    def visit_Name(self, node: ast.Name):
        if isinstance(node.ctx, ast.Load) and node.id == self.old:
            return ast.copy_location(
                ast.Name(id=self.new, ctx=ast.Load()),
                node,
            )
        return node


class ReplaceSpecificCalls(ast.NodeTransformer):
    def __init__(
        self,
        signatures: set[tuple[int, int, str, str]],
        prepared_var: str,
    ):
        self.signatures = signatures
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

        if sig not in self.signatures:
            return node

        self.replaced += 1

        return ast.copy_location(
            ast.Call(
                func=ast.Name(
                    id="_sf_quantile_prepared_v1326",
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


def resolve_repeated_calls(
    tree: ast.Module,
    evidence: dict[str, Any],
):
    groups = evidence.get("repeated_input_groups") or []

    if len(groups) != 1:
        raise RuntimeError(
            f"expected one repeated-input group, got {len(groups)}"
        )

    group = groups[0]

    if int(group.get("call_count", 0)) != 2:
        raise RuntimeError(
            f"expected repeated call_count=2, got {group.get('call_count')}"
        )

    expected_arg0 = group.get("arg0")
    parents = parent_map(tree)
    matches = []

    for node in ast.walk(tree):
        if not is_quantile_call(node) or len(node.args) < 2:
            continue

        arg0 = ast.unparse(node.args[0])

        if arg0 != expected_arg0:
            continue

        fn = nearest_function(node, parents)

        matches.append({
            "node": node,
            "function": fn,
            "function_name": fn.name if fn else None,
            "line": int(node.lineno),
            "col": int(node.col_offset),
            "arg0": arg0,
            "arg1": ast.unparse(node.args[1]),
        })

    if len(matches) != 2:
        raise RuntimeError(
            "exact repeated-input binding did not yield two calls"
        )

    owners = {
        id(rec["function"]): rec["function"]
        for rec in matches
    }

    if len(owners) != 1:
        raise RuntimeError(
            "repeated calls are not in one lexical function"
        )

    owner = next(iter(owners.values()))

    if owner is None:
        raise RuntimeError(
            "repeated calls have no lexical owner"
        )

    containing = [
        top_statement_within_function(
            rec["node"],
            owner,
            parents,
        )
        for rec in matches
    ]

    insertion_index = min(
        owner.body.index(stmt)
        for stmt in containing
    )

    return {
        "group": group,
        "calls": matches,
        "owner": owner,
        "owner_name": owner.name,
        "insertion_index": insertion_index,
    }


def build_optimized_module(
    original_source: Path,
    target_source: Path,
    evidence: dict[str, Any],
) -> dict[str, Any]:
    text = read_text(original_source)
    tree = ast.parse(
        text,
        filename=str(original_source),
    )

    qfn = find_function(tree, "_quantile")
    prep_assignment, prep_local = find_prepared_assignment(qfn)

    if len(qfn.args.args) < 2:
        raise RuntimeError(
            "_quantile signature lacks values,q"
        )

    values_param = qfn.args.args[0].arg
    q_param = qfn.args.args[1].arg

    binding = resolve_repeated_calls(
        tree,
        evidence,
    )

    owner = binding["owner"]

    prepare_fn = ast.FunctionDef(
        name="_sf_prepare_quantile_v1326",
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
                    prep_assignment.value
                )
            )
        ],
        decorator_list=[],
    )

    prepared_param = "_sf_prepared_values_v1326"

    remaining = copy.deepcopy(
        qfn.body[
            qfn.body.index(prep_assignment) + 1:
        ]
    )

    local_replacer = ReplacePreparedLocal(
        prep_local,
        prepared_param,
    )

    remaining = [
        local_replacer.visit(stmt)
        for stmt in remaining
    ]

    prepared_fn = ast.FunctionDef(
        name="_sf_quantile_prepared_v1326",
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
    )

    signatures = {
        (
            rec["line"],
            rec["col"],
            rec["arg0"],
            rec["arg1"],
        )
        for rec in binding["calls"]
    }

    prepared_runtime_var = (
        "_sf_prepared_quantile_values_v1326"
    )

    first_call = binding["calls"][0]["node"]

    prep_stmt = ast.Assign(
        targets=[
            ast.Name(
                id=prepared_runtime_var,
                ctx=ast.Store(),
            )
        ],
        value=ast.Call(
            func=ast.Name(
                id="_sf_prepare_quantile_v1326",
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

    first_stmt = owner.body[
        binding["insertion_index"]
    ]

    ast.copy_location(
        prep_stmt,
        first_stmt,
    )

    call_replacer = ReplaceSpecificCalls(
        signatures,
        prepared_runtime_var,
    )

    call_replacer.visit(owner)

    if call_replacer.replaced != 2:
        raise RuntimeError(
            f"expected exactly two quantile replacements, "
            f"got {call_replacer.replaced}"
        )

    owner.body.insert(
        binding["insertion_index"],
        prep_stmt,
    )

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
        "owner_function":
            binding["owner_name"],
        "quantile_replacements":
            call_replacer.replaced,
        "rebound_calls": [
            {
                "line": rec["line"],
                "col": rec["col"],
                "arg0": rec["arg0"],
                "arg1": rec["arg1"],
            }
            for rec in binding["calls"]
        ],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--repo",
        required=True,
    )
    ap.add_argument(
        "--max-dates",
        required=True,
        type=int,
    )
    args = ap.parse_args()

    if args.max_dates <= 0:
        raise RuntimeError(
            "--max-dates must be positive"
        )

    repo = Path(args.repo).resolve()

    evidence_paths = {
        "v1320": repo / V1320_REL,
        "v1321": repo / V1321_REL,
        "v1325": repo / V1325_REL,
    }

    for label, path in evidence_paths.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing {label} evidence: {path}"
            )

    e1320 = read_json(
        evidence_paths["v1320"]
    )
    e1321 = read_json(
        evidence_paths["v1321"]
    )
    e1325 = read_json(
        evidence_paths["v1325"]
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
            "v1321 exact-parity proof not accepted"
        )

    if (
        e1325.get("decision")
        != "V148_TWO_DATE_QUANTILE_BATCH_RESUMABLE_SHADOW_EXACT_PARITY_AND_SPEEDUP_PROVEN"
    ):
        raise RuntimeError(
            "v1325 resumability proof not accepted"
        )

    if e1325.get("blocker_count") != 0:
        raise RuntimeError(
            "v1325 contains blockers"
        )

    original_module = Path(
        e1320["source_module"]
    ).resolve()

    src_root = (
        repo / "src"
    ).resolve()

    try:
        module_rel = original_module.relative_to(
            src_root
        )
    except ValueError:
        raise RuntimeError(
            "bound calibrated_multi_target.py "
            "is not under repo/src"
        )

    adapter_root = (
        repo / ADAPTER_ROOT_REL
    ).resolve()

    optimized_src_root = (
        adapter_root
        / "optimized_src_shadow"
    )

    if optimized_src_root.exists():
        shutil.rmtree(
            optimized_src_root
        )

    adapter_root.mkdir(
        parents=True,
        exist_ok=True,
    )

    shutil.copytree(
        src_root,
        optimized_src_root,
    )

    optimized_module = (
        optimized_src_root
        / module_rel
    )

    binding = build_optimized_module(
        original_module,
        optimized_module,
        e1320,
    )

    runner = (
        repo
        / "tools/workflow/forecasting/"
        "run_v148_native_horizon_ramp_full_materialization_v1269.py"
    ).resolve()

    if not runner.is_file():
        raise RuntimeError(
            f"accepted v1269 runner missing: {runner}"
        )

    env = os.environ.copy()

    env["PYTHONPATH"] = (
        str(optimized_src_root)
        + os.pathsep
        + str(src_root)
        + (
            os.pathsep
            + env["PYTHONPATH"]
            if env.get("PYTHONPATH")
            else ""
        )
    )

    cmd = [
        sys.executable,
        "-u",
        str(runner),
        "--repo",
        str(repo),
        "--max-dates",
        str(args.max_dates),
    ]

    print(
        "--- v1.4.8 quantile-batched resumable materialization adapter v1.0.326 ---"
    )
    print(
        f"repository root:              {repo}"
    )
    print(
        f"accepted runner:              {runner}"
    )
    print(
        f"optimized src shadow:         {optimized_src_root}"
    )
    print(
        f"optimized module:             {module_rel}"
    )
    print(
        f"owner function:               "
        f"{binding['owner_function']}"
    )
    print(
        f"quantile replacements:        "
        f"{binding['quantile_replacements']}"
    )
    print(
        f"max new dates:                {args.max_dates}"
    )
    print(
        "frozen Forecast source mutation: NO"
    )
    print(
        "canonical materialization output: YES"
    )
    print()

    completed = subprocess.run(
        cmd,
        cwd=str(repo),
        env=env,
        check=False,
    )

    if completed.returncode != 0:
        raise RuntimeError(
            f"accepted v1269 runner under optimized adapter "
            f"failed with exit code {completed.returncode}"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
