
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

VERSION = "1.0.325"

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

V1324_REL = Path(
    "artifacts/current_run/"
    "04_v148_one_date_quantile_shadow_validator_reconciliation_v1324/"
    "v148_one_date_quantile_shadow_validator_reconciliation_v1324.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v148_two_date_quantile_resumable_shadow_v1325"
)

CANONICAL_TOKEN = "04_v148_native_horizon_ramp_full_materialization_v1268"
BASELINE_TOKEN = "04_v148_native_horizon_ramp_baseline_shadow_v1325"
OPTIMIZED_TOKEN = "04_v148_native_horizon_ramp_optimized_shadow_v1325"

BASELINE_REL = Path("artifacts/current_run") / BASELINE_TOKEN
OPTIMIZED_REL = Path("artifacts/current_run") / OPTIMIZED_TOKEN

HARD_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0

ACCEPTED_RE = re.compile(
    r"\[(\d+)/(\d+)\]\s+(\d{4}-\d{2}-\d{2})\s+"
    r"ACCEPTED\b.*?rows=(\d+)\s+horizons=\[([^\]]+)\]\s+"
    r"elapsed=([0-9.]+)s\s+completed=(\d+)\s+remaining=(\d+)",
    re.IGNORECASE,
)

COMPACT_START = "--- calibrated Forecasting freeze replay compact ---"
KV_RE = re.compile(r"^\s*([^:]+):\s*(.*?)\s*$")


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
    path = (
        repo
        / "tools/workflow/forecasting/"
        "run_v148_native_horizon_ramp_full_materialization_v1269.py"
    )
    if not path.is_file():
        raise RuntimeError(f"missing accepted v1269 runner: {path}")
    return path.resolve()


def patch_runner_output(
    source: Path,
    target: Path,
    replacement: str,
) -> dict[str, Any]:
    text = read_text(source)
    count = text.count(CANONICAL_TOKEN)
    if count <= 0:
        raise RuntimeError(
            "accepted v1269 runner does not reference expected canonical "
            f"artifact token {CANONICAL_TOKEN}"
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
    out = {}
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
    while cur in parents:
        parent = parents[cur]
        if parent is fn:
            if not isinstance(cur, ast.stmt):
                raise RuntimeError(
                    "rebound quantile call is not inside a top-level "
                    f"statement of {fn.name}"
                )
            return cur
        cur = parent
    raise RuntimeError("failed to bind top-level containing statement")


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
        "could not bind frozen _quantile vector-preparation assignment"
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
                    id="_sf_quantile_prepared_v1325",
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
    e1320: dict[str, Any],
) -> dict[str, Any]:
    groups = e1320.get("repeated_input_groups") or []

    if len(groups) != 1:
        raise RuntimeError(
            f"expected one v1320 repeated-input group, got {len(groups)}"
        )

    group = groups[0]

    if int(group.get("call_count", 0)) != 2:
        raise RuntimeError(
            f"expected v1320 repeated-input call_count 2, got "
            f"{group.get('call_count')}"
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
            "exact repeated-input AST binding did not yield two calls: "
            + json.dumps(
                [
                    {
                        k: v
                        for k, v in rec.items()
                        if k not in ("node", "function")
                    }
                    for rec in matches
                ],
                default=str,
            )
        )

    function_ids = {
        id(rec["function"]): rec["function"]
        for rec in matches
    }

    if len(function_ids) != 1:
        raise RuntimeError(
            "repeated quantile calls are not in one lexical function"
        )

    owner = next(iter(function_ids.values()))

    if owner is None:
        raise RuntimeError(
            "repeated quantile calls have no lexical owner"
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
    e1320: dict[str, Any],
) -> dict[str, Any]:
    text = read_text(original_source)
    tree = ast.parse(text, filename=str(original_source))

    qfn = find_function(tree, "_quantile")
    prep_assignment, prep_local = find_prepared_assignment(qfn)

    if len(qfn.args.args) < 2:
        raise RuntimeError("_quantile signature lacks values,q")

    values_param = qfn.args.args[0].arg
    q_param = qfn.args.args[1].arg

    binding = resolve_repeated_calls(tree, e1320)
    owner = binding["owner"]

    prepare_fn = ast.FunctionDef(
        name="_sf_prepare_quantile_v1325",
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
                value=copy.deepcopy(prep_assignment.value)
            )
        ],
        decorator_list=[],
    )

    prepared_param = "_sf_prepared_values_v1325"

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
        name="_sf_quantile_prepared_v1325",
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
        "_sf_prepared_quantile_values_v1325"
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
                id="_sf_prepare_quantile_v1325",
                ctx=ast.Load(),
            ),
            args=[
                copy.deepcopy(first_call.args[0])
            ],
            keywords=[],
        ),
    )

    first_stmt = owner.body[
        binding["insertion_index"]
    ]
    ast.copy_location(prep_stmt, first_stmt)

    call_replacer = ReplaceSpecificCalls(
        signatures,
        prepared_runtime_var,
    )
    call_replacer.visit(owner)

    if call_replacer.replaced != 2:
        raise RuntimeError(
            f"expected 2 exact quantile replacements, "
            f"got {call_replacer.replaced}"
        )

    owner.body.insert(
        binding["insertion_index"],
        prep_stmt,
    )

    q_index = next(
        i
        for i, node in enumerate(tree.body)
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
        "owner_function": binding["owner_name"],
        "rebound_calls": [
            {
                "line": rec["line"],
                "col": rec["col"],
                "arg0": rec["arg0"],
                "arg1": rec["arg1"],
            }
            for rec in binding["calls"]
        ],
        "quantile_replacements":
            call_replacer.replaced,
        "frozen_prepared_local":
            prep_local,
        "original_sha256":
            sha256_file(original_source),
        "optimized_sha256":
            sha256_file(target_source),
    }


def run_tee(
    cmd: list[str],
    cwd: Path,
    env: dict[str, str],
    stdout_path: Path,
) -> tuple[int, float, str]:
    started = time.perf_counter()
    chunks = []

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
            chunks.append(line)

        code = proc.wait()

    return (
        code,
        time.perf_counter() - started,
        "".join(chunks),
    )


def parse_missing_counts(text: str) -> dict[str, int] | None:
    import ast as _ast

    try:
        obj = _ast.literal_eval(text.strip())
    except Exception:
        return None

    if not isinstance(obj, dict):
        return None

    out = {}

    for key, val in obj.items():
        try:
            out[str(key)] = int(val)
        except Exception:
            return None

    return out


def parse_bool(text: str) -> bool | None:
    low = text.strip().lower()
    if low == "true":
        return True
    if low == "false":
        return False
    return None


def parse_int(text: str) -> int | None:
    try:
        return int(text.strip().replace(",", ""))
    except Exception:
        return None


def parse_compact_blocks(text: str) -> list[dict[str, Any]]:
    lines = text.splitlines()
    blocks = []

    for idx, line in enumerate(lines):
        if line.strip() != COMPACT_START:
            continue

        raw = {}

        for next_line in lines[idx + 1:]:
            if next_line.startswith("--- ") and raw:
                break

            m = KV_RE.match(next_line)
            if not m:
                continue

            key = (
                m.group(1)
                .strip()
                .lower()
                .replace(" ", "_")
            )
            raw[key] = m.group(2).strip()

        blocks.append({
            "is_ready":
                parse_bool(raw.get("is_ready", "")),
            "decision_date":
                raw.get("decision_date"),
            "forecast_count":
                parse_int(raw.get("forecast_count", "")),
            "symbols":
                parse_int(raw.get("symbols", "")),
            "horizons":
                parse_int(raw.get("horizons", "")),
            "chronology_failures":
                parse_int(
                    raw.get("chronology_failures", "")
                ),
            "missing_field_counts":
                parse_missing_counts(
                    raw.get("missing_field_counts", "")
                ),
            "strategy_selection_used":
                parse_bool(
                    raw.get("strategy_selection_used", "")
                ),
            "current_workflow_changed":
                parse_bool(
                    raw.get("current_workflow_changed", "")
                ),
        })

    return blocks


def parse_accepted_records(text: str) -> list[dict[str, Any]]:
    out = []

    for m in ACCEPTED_RE.finditer(text):
        out.append({
            "index": int(m.group(1)),
            "total": int(m.group(2)),
            "decision_date": m.group(3),
            "rows": int(m.group(4)),
            "horizons": [
                int(x.strip())
                for x in m.group(5).split(",")
                if x.strip()
            ],
            "elapsed_seconds":
                float(m.group(6)),
            "completed":
                int(m.group(7)),
            "remaining":
                int(m.group(8)),
        })

    return out


def validate_stdout_contract(
    stdout_text: str,
    expected_dates: list[str],
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[str],
]:
    blocks = parse_compact_blocks(stdout_text)
    accepted = parse_accepted_records(stdout_text)
    blockers = []

    if len(blocks) != 2:
        blockers.append(
            f"compact_block_count:{len(blocks)}!=2"
        )

    if len(accepted) != 2:
        blockers.append(
            f"accepted_record_count:{len(accepted)}!=2"
        )

    dates_from_blocks = [
        rec.get("decision_date")
        for rec in blocks
    ]

    dates_from_accepted = [
        rec.get("decision_date")
        for rec in accepted
    ]

    if dates_from_blocks != expected_dates:
        blockers.append(
            f"compact_dates:{dates_from_blocks}!={expected_dates}"
        )

    if dates_from_accepted != expected_dates:
        blockers.append(
            f"accepted_dates:{dates_from_accepted}!={expected_dates}"
        )

    for idx, rec in enumerate(blocks):
        label = f"date{idx + 1}"

        if rec["is_ready"] is not True:
            blockers.append(
                f"{label}_compact_is_ready_not_true"
            )

        if rec["forecast_count"] != 965:
            blockers.append(
                f"{label}_forecast_count:"
                f"{rec['forecast_count']}!=965"
            )

        if rec["symbols"] != 193:
            blockers.append(
                f"{label}_symbol_count:"
                f"{rec['symbols']}!=193"
            )

        if rec["horizons"] != 5:
            blockers.append(
                f"{label}_horizon_count:"
                f"{rec['horizons']}!=5"
            )

        if rec["chronology_failures"] != 0:
            blockers.append(
                f"{label}_chronology_failures:"
                f"{rec['chronology_failures']}"
            )

        missing = rec["missing_field_counts"]

        if not isinstance(missing, dict):
            blockers.append(
                f"{label}_missing_field_counts_unparseable"
            )
        elif sum(missing.values()) != 0:
            blockers.append(
                f"{label}_missing_field_total:"
                f"{sum(missing.values())}"
            )

        if rec["strategy_selection_used"] is not False:
            blockers.append(
                f"{label}_strategy_selection_used_not_false"
            )

        if rec["current_workflow_changed"] is not False:
            blockers.append(
                f"{label}_workflow_changed_not_false"
            )

    for idx, rec in enumerate(accepted):
        label = f"date{idx + 1}"

        if rec["rows"] != 965:
            blockers.append(
                f"{label}_accepted_rows:"
                f"{rec['rows']}!=965"
            )

        if rec["horizons"] != [5, 10, 20, 40, 60]:
            blockers.append(
                f"{label}_accepted_horizons:"
                f"{rec['horizons']}"
            )

    return blocks, accepted, blockers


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


def normalized_sha(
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


def find_replay(
    root: Path,
    decision_date: str,
) -> Path:
    scored = []

    for path in root.rglob(
        "signalforge_calibrated_forecast_replay_v148.jsonl"
    ):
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
            row_date = str(
                rows[0].get("decision_date")
                or rows[0].get("date")
                or ""
            )[:10]

            if row_date == decision_date:
                score += 100

        scored.append(
            (score, path.resolve())
        )

    if not scored:
        raise RuntimeError(
            f"no Forecast replay JSONL found under {root}"
        )

    scored.sort(
        key=lambda rec: (
            -rec[0],
            str(rec[1]).lower(),
        )
    )

    if scored[0][0] < 100:
        raise RuntimeError(
            f"could not confidently bind replay for "
            f"{decision_date} under {root}"
        )

    return scored[0][1]


def compare_date_outputs(
    baseline_root: Path,
    optimized_root: Path,
    decision_date: str,
) -> dict[str, Any]:
    baseline_path = find_replay(
        baseline_root,
        decision_date,
    )

    optimized_path = find_replay(
        optimized_root,
        decision_date,
    )

    baseline_rows = load_jsonl(
        baseline_path
    )
    optimized_rows = load_jsonl(
        optimized_path
    )

    return {
        "decision_date":
            decision_date,
        "baseline_replay":
            str(baseline_path),
        "optimized_replay":
            str(optimized_path),
        "baseline_row_count":
            len(baseline_rows),
        "optimized_row_count":
            len(optimized_rows),
        "exact_file_bytes_equal":
            baseline_path.read_bytes()
            == optimized_path.read_bytes(),
        "exact_row_objects_equal":
            baseline_rows
            == optimized_rows,
        "baseline_file_sha256":
            sha256_file(baseline_path),
        "optimized_file_sha256":
            sha256_file(optimized_path),
        "baseline_normalized_sha256":
            normalized_sha(baseline_rows),
        "optimized_normalized_sha256":
            normalized_sha(optimized_rows),
    }


def snapshot_canonical_progress(
    root: Path,
) -> dict[str, Any]:
    progress = (
        root
        / "full_materialization_progress_v1268.json"
    )

    if not progress.is_file():
        raise RuntimeError(
            f"canonical progress file missing: {progress}"
        )

    return {
        "path": str(progress),
        "sha256": sha256_file(progress),
        "bytes": progress.stat().st_size,
        "mtime_ns": progress.stat().st_mtime_ns,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--repo",
        required=True,
    )
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    evidence_paths = {
        "v1320": repo / V1320_REL,
        "v1321": repo / V1321_REL,
        "v1324": repo / V1324_REL,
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
    e1324 = read_json(
        evidence_paths["v1324"]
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
        e1324.get("decision")
        != "V148_ONE_DATE_QUANTILE_BATCH_SHADOW_EXACT_PARITY_AND_SPEEDUP_PROVEN"
    ):
        raise RuntimeError(
            "v1324 one-date optimized shadow not accepted"
        )

    if e1324.get("blocker_count") != 0:
        raise RuntimeError(
            "v1324 has nonzero blockers"
        )

    canonical_root = (
        repo
        / "artifacts/current_run"
        / CANONICAL_TOKEN
    ).resolve()

    if not canonical_root.is_dir():
        raise RuntimeError(
            f"canonical resumable root missing: {canonical_root}"
        )

    canonical_bytes, canonical_files = tree_size(
        canonical_root
    )

    free = free_gib(repo)
    shadow_copy_gib = (
        2
        * canonical_bytes
        / (1024 ** 3)
    )

    if (
        free
        - shadow_copy_gib
        - RESERVE_GIB
        < HARD_FLOOR_GIB
    ):
        raise RuntimeError(
            "disk floor prevents two isolated shadow copies: "
            f"free={free:.3f} GiB "
            f"shadow_copy_estimate={shadow_copy_gib:.3f} GiB"
        )

    canonical_progress_before = (
        snapshot_canonical_progress(
            canonical_root
        )
    )

    out_dir = repo / OUT_REL

    if out_dir.exists():
        shutil.rmtree(out_dir)

    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    baseline_root = (
        repo / BASELINE_REL
    ).resolve()

    optimized_root = (
        repo / OPTIMIZED_REL
    ).resolve()

    print(
        "--- v1.4.8 two-date quantile resumable shadow v1.0.325 ---"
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
        "operational max new dates:    2"
    )
    print(
        "canonical progress mutation:  NO"
    )
    print(
        "frozen source mutation:       NO"
    )
    print()

    print(
        "--- clone identical resumable states ---"
    )

    clean_copytree(
        canonical_root,
        baseline_root,
    )
    print(
        "baseline shadow:              READY"
    )

    clean_copytree(
        canonical_root,
        optimized_root,
    )
    print(
        "optimized shadow:             READY"
    )
    print()

    runner = find_runner(
        repo
    )

    baseline_runner = (
        out_dir
        / "run_v1269_baseline_shadow_v1325.py"
    )

    optimized_runner = (
        out_dir
        / "run_v1269_optimized_shadow_v1325.py"
    )

    baseline_runner_binding = (
        patch_runner_output(
            runner,
            baseline_runner,
            BASELINE_TOKEN,
        )
    )

    optimized_runner_binding = (
        patch_runner_output(
            runner,
            optimized_runner,
            OPTIMIZED_TOKEN,
        )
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
        "--- optimized adapter binding ---"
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
    for rec in optimization_binding[
        "rebound_calls"
    ]:
        print(
            f"  line={rec['line']} "
            f"col={rec['col']} "
            f"q={rec['arg1']} "
            f"input={rec['arg0']}"
        )
    print()

    canonical_src = str(
        src_root
    )

    baseline_env = os.environ.copy()
    baseline_env["PYTHONPATH"] = (
        canonical_src
        if not baseline_env.get("PYTHONPATH")
        else (
            canonical_src
            + os.pathsep
            + baseline_env["PYTHONPATH"]
        )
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

    baseline_stdout = (
        out_dir
        / "baseline_two_date_stdout_v1325.txt"
    )

    optimized_stdout = (
        out_dir
        / "optimized_two_date_stdout_v1325.txt"
    )

    baseline_cmd = [
        sys.executable,
        "-u",
        str(baseline_runner),
        "--repo",
        str(repo),
        "--max-dates",
        "2",
    ]

    optimized_cmd = [
        sys.executable,
        "-u",
        str(optimized_runner),
        "--repo",
        str(repo),
        "--max-dates",
        "2",
    ]

    print(
        "--- baseline shadow: two dates ---"
    )

    (
        baseline_code,
        baseline_wall,
        baseline_text,
    ) = run_tee(
        baseline_cmd,
        repo,
        baseline_env,
        baseline_stdout,
    )

    if baseline_code != 0:
        raise RuntimeError(
            f"baseline two-date shadow failed "
            f"with exit code {baseline_code}"
        )

    baseline_accepted = (
        parse_accepted_records(
            baseline_text
        )
    )

    if len(baseline_accepted) != 2:
        raise RuntimeError(
            "baseline shadow did not accept exactly two dates"
        )

    expected_dates = [
        rec["decision_date"]
        for rec in baseline_accepted
    ]

    (
        baseline_blocks,
        _baseline_acc_check,
        baseline_contract_blockers,
    ) = validate_stdout_contract(
        baseline_text,
        expected_dates,
    )

    print()
    print(
        "--- optimized shadow: same two dates ---"
    )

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
            f"optimized two-date shadow failed "
            f"with exit code {optimized_code}"
        )

    optimized_accepted = (
        parse_accepted_records(
            optimized_text
        )
    )

    (
        optimized_blocks,
        _optimized_acc_check,
        optimized_contract_blockers,
    ) = validate_stdout_contract(
        optimized_text,
        expected_dates,
    )

    blockers = []

    blockers.extend(
        f"baseline:{x}"
        for x in baseline_contract_blockers
    )

    blockers.extend(
        f"optimized:{x}"
        for x in optimized_contract_blockers
    )

    optimized_dates = [
        rec["decision_date"]
        for rec in optimized_accepted
    ]

    if optimized_dates != expected_dates:
        blockers.append(
            f"optimized_dates:{optimized_dates}!={expected_dates}"
        )

    if baseline_blocks != optimized_blocks:
        blockers.append(
            "baseline_optimized_compact_contracts_differ"
        )

    if len(optimized_accepted) != 2:
        blockers.append(
            f"optimized_accepted_count:"
            f"{len(optimized_accepted)}!=2"
        )

    parity_by_date = []

    for decision_date in expected_dates:
        rec = compare_date_outputs(
            baseline_root,
            optimized_root,
            decision_date,
        )

        parity_by_date.append(
            rec
        )

        if rec["baseline_row_count"] != 965:
            blockers.append(
                f"{decision_date}:"
                f"baseline_row_count:"
                f"{rec['baseline_row_count']}!=965"
            )

        if rec["optimized_row_count"] != 965:
            blockers.append(
                f"{decision_date}:"
                f"optimized_row_count:"
                f"{rec['optimized_row_count']}!=965"
            )

        if not rec[
            "exact_file_bytes_equal"
        ]:
            blockers.append(
                f"{decision_date}:"
                "file_bytes_not_equal"
            )

        if not rec[
            "exact_row_objects_equal"
        ]:
            blockers.append(
                f"{decision_date}:"
                "row_objects_not_equal"
            )

        if (
            rec["baseline_normalized_sha256"]
            != rec["optimized_normalized_sha256"]
        ):
            blockers.append(
                f"{decision_date}:"
                "normalized_sha256_mismatch"
            )

    if (
        len(baseline_accepted) == 2
        and len(optimized_accepted) == 2
    ):
        baseline_completed = [
            rec["completed"]
            for rec in baseline_accepted
        ]
        optimized_completed = [
            rec["completed"]
            for rec in optimized_accepted
        ]

        baseline_remaining = [
            rec["remaining"]
            for rec in baseline_accepted
        ]
        optimized_remaining = [
            rec["remaining"]
            for rec in optimized_accepted
        ]

        if baseline_completed != optimized_completed:
            blockers.append(
                "baseline_optimized_completed_progress_differs"
            )

        if baseline_remaining != optimized_remaining:
            blockers.append(
                "baseline_optimized_remaining_progress_differs"
            )

        if (
            baseline_completed[1]
            != baseline_completed[0] + 1
        ):
            blockers.append(
                "baseline_second_date_did_not_advance_state_by_one"
            )

        if (
            optimized_completed[1]
            != optimized_completed[0] + 1
        ):
            blockers.append(
                "optimized_second_date_did_not_advance_state_by_one"
            )

    baseline_compute_total = sum(
        rec["elapsed_seconds"]
        for rec in baseline_accepted
    )

    optimized_compute_total = sum(
        rec["elapsed_seconds"]
        for rec in optimized_accepted
    )

    compute_speedup = (
        baseline_compute_total
        / optimized_compute_total
        if optimized_compute_total > 0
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
            f"two_date_compute_speedup_not_material:"
            f"{compute_speedup:.3f}"
        )

    canonical_progress_after = (
        snapshot_canonical_progress(
            canonical_root
        )
    )

    canonical_progress_unchanged = (
        canonical_progress_before
        == canonical_progress_after
    )

    if not canonical_progress_unchanged:
        blockers.append(
            "canonical_progress_file_changed"
        )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_v148_two_date_quantile_resumable_shadow",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "V148_TWO_DATE_QUANTILE_BATCH_RESUMABLE_SHADOW_EXACT_PARITY_AND_SPEEDUP_PROVEN"
            if ready
            else
            "V148_TWO_DATE_QUANTILE_BATCH_RESUMABLE_SHADOW_BLOCKED"
        ),
        "source_evidence": {
            "v1320": str(evidence_paths["v1320"]),
            "v1321": str(evidence_paths["v1321"]),
            "v1324": str(evidence_paths["v1324"]),
        },
        "canonical_state": {
            "root": str(canonical_root),
            "bytes": canonical_bytes,
            "file_count": canonical_files,
            "progress_before":
                canonical_progress_before,
            "progress_after":
                canonical_progress_after,
            "progress_unchanged":
                canonical_progress_unchanged,
        },
        "optimized_adapter":
            optimization_binding,
        "decision_dates":
            expected_dates,
        "baseline": {
            "shadow_root":
                str(baseline_root),
            "runner":
                str(baseline_runner),
            "runner_binding":
                baseline_runner_binding,
            "accepted":
                baseline_accepted,
            "compact_contracts":
                baseline_blocks,
            "wall_seconds":
                baseline_wall,
            "stdout":
                str(baseline_stdout),
        },
        "optimized": {
            "shadow_root":
                str(optimized_root),
            "runner":
                str(optimized_runner),
            "runner_binding":
                optimized_runner_binding,
            "optimized_src_root":
                str(optimized_src_root),
            "accepted":
                optimized_accepted,
            "compact_contracts":
                optimized_blocks,
            "wall_seconds":
                optimized_wall,
            "stdout":
                str(optimized_stdout),
        },
        "parity_by_date":
            parity_by_date,
        "performance": {
            "baseline_compute_total_seconds":
                baseline_compute_total,
            "optimized_compute_total_seconds":
                optimized_compute_total,
            "two_date_compute_speedup":
                compute_speedup,
            "baseline_wall_seconds":
                baseline_wall,
            "optimized_wall_seconds":
                optimized_wall,
            "wall_speedup":
                wall_speedup,
            "baseline_per_date_seconds": [
                rec["elapsed_seconds"]
                for rec in baseline_accepted
            ],
            "optimized_per_date_seconds": [
                rec["elapsed_seconds"]
                for rec in optimized_accepted
            ],
        },
        "forecast_source_mutation":
            False,
        "canonical_progress_mutation":
            False,
        "historical_materialization_canonical_advance":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "PROMOTE_QUANTILE_BATCHING_TO_RESUMABLE_FORECAST_MATERIALIZATION_ADAPTER_AND_RUN_BOUNDED_CANARY"
            if ready
            else
            "RECONCILE_ONLY_REPORTED_TWO_DATE_RESUMABLE_SHADOW_BLOCKER"
        ),
    }

    result_path = (
        out_dir
        / "v148_two_date_quantile_resumable_shadow_v1325.json"
    )

    write_json(
        result_path,
        result,
    )

    print()
    print(
        "--- two-date exact Forecast parity ---"
    )

    for rec in parity_by_date:
        print(
            f"{rec['decision_date']}: "
            f"rows={rec['baseline_row_count']} "
            f"bytes_equal={rec['exact_file_bytes_equal']} "
            f"rows_equal={rec['exact_row_objects_equal']}"
        )
        print(
            f"  baseline_sha="
            f"{rec['baseline_normalized_sha256']}"
        )
        print(
            f"  optimized_sha="
            f"{rec['optimized_normalized_sha256']}"
        )

    print()
    print(
        "--- two-date performance ---"
    )
    print(
        f"baseline per-date seconds:    "
        f"{[round(x['elapsed_seconds'], 3) for x in baseline_accepted]}"
    )
    print(
        f"optimized per-date seconds:   "
        f"{[round(x['elapsed_seconds'], 3) for x in optimized_accepted]}"
    )
    print(
        f"baseline compute total:       "
        f"{baseline_compute_total:.3f}s"
    )
    print(
        f"optimized compute total:      "
        f"{optimized_compute_total:.3f}s"
    )
    print(
        f"two-date compute speedup:     "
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
        f"decision_dates:               "
        f"{expected_dates}"
    )
    print(
        f"date1_exact_row_parity:       "
        f"{parity_by_date[0]['exact_row_objects_equal']}"
    )
    print(
        f"date2_exact_row_parity:       "
        f"{parity_by_date[1]['exact_row_objects_equal']}"
    )
    print(
        f"two_date_compute_speedup:     "
        f"{compute_speedup:.3f}"
    )
    print(
        f"canonical_progress_unchanged: "
        f"{canonical_progress_unchanged}"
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
