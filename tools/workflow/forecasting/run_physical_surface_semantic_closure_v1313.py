
from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import math
import shutil
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.313"

V1291_PANEL_REL = Path(
    "artifacts/current_run/"
    "04_Greek_only_quarter_native_full_surface_targets_v1291/"
    "historical_physical_surface_panel_v1291.jsonl"
)
V1309_REL = Path(
    "artifacts/current_run/"
    "04_v1291_external_alias_producer_binding_v1309/"
    "v1291_external_alias_producer_binding_v1309.json"
)
V1304_REL = Path(
    "artifacts/current_run/"
    "04_canonical_surface_minimum_replay_scope_binding_v1304/"
    "canonical_surface_minimum_replay_scope_binding_v1304.json"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "04_physical_surface_semantic_closure_v1313"
)

HORIZONS = (5, 10, 20, 40, 60)
CANONICAL_COORDS = (
    "atm_iv_30d",
    "skew_25delta",
    "atm_term_slope",
)
ALIAS_TO_CANONICAL = {
    "skew_25delta_iv_30d": "skew_25delta",
    "atm_term_slope_annualized": "atm_term_slope",
}

HARD_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="ignore")


def free_gib(path: Path) -> float:
    return shutil.disk_usage(path).free / (1024 ** 3)


def seg(text: str, node: ast.AST) -> str:
    return ast.get_source_segment(text, node) or ""


def top_functions(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }


def assignment_map(fn: ast.FunctionDef) -> dict[str, ast.AST]:
    out: dict[str, ast.AST] = {}
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    out[target.id] = node.value
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.value is not None:
                out[node.target.id] = node.value
    return out


def find_dict_value_for_key(
    fn: ast.FunctionDef,
    key_name: str,
) -> ast.AST | None:
    candidates = []
    for node in ast.walk(fn):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values):
            if (
                isinstance(key, ast.Constant)
                and key.value == key_name
            ):
                candidates.append(value)
    if not candidates:
        return None
    return candidates[-1]


def find_any_value_for_key(
    funcs: dict[str, ast.FunctionDef],
    key_name: str,
) -> tuple[str, ast.AST] | None:
    preferred = [
        "materialize_symbol_surface",
        "surface_from_rows",
        "main",
    ]
    names = preferred + [
        n for n in funcs
        if n not in preferred
    ]
    for name in names:
        fn = funcs.get(name)
        if fn is None:
            continue
        value = find_dict_value_for_key(fn, key_name)
        if value is not None:
            return name, value
    return None


def expanded_text(
    expr: ast.AST,
    amap: dict[str, ast.AST],
    depth: int = 0,
    seen: set[str] | None = None,
) -> str:
    if seen is None:
        seen = set()
    if depth > 12:
        try:
            return ast.unparse(expr)
        except Exception:
            return ""

    if isinstance(expr, ast.Name) and expr.id in amap and expr.id not in seen:
        return expanded_text(
            amap[expr.id],
            amap,
            depth + 1,
            seen | {expr.id},
        )

    if isinstance(expr, ast.BinOp):
        left = expanded_text(expr.left, amap, depth + 1, seen)
        right = expanded_text(expr.right, amap, depth + 1, seen)
        op = type(expr.op).__name__
        return f"({left} {op} {right})"

    if isinstance(expr, ast.UnaryOp):
        operand = expanded_text(expr.operand, amap, depth + 1, seen)
        return f"{type(expr.op).__name__}({operand})"

    if isinstance(expr, ast.Call):
        try:
            fn = ast.unparse(expr.func)
        except Exception:
            fn = "call"
        args = [
            expanded_text(a, amap, depth + 1, seen)
            for a in expr.args
        ]
        return f"{fn}({', '.join(args)})"

    try:
        return ast.unparse(expr)
    except Exception:
        return ""


def dependency_text(
    fn: ast.FunctionDef,
    expr: ast.AST,
) -> str:
    amap = assignment_map(fn)
    parts = [expanded_text(expr, amap)]
    names = {
        node.id
        for node in ast.walk(expr)
        if isinstance(node, ast.Name)
    }
    frontier = list(names)
    seen = set()

    while frontier and len(seen) < 100:
        name = frontier.pop()
        if name in seen:
            continue
        seen.add(name)
        value = amap.get(name)
        if value is None:
            continue
        try:
            parts.append(f"{name} = {ast.unparse(value)}")
        except Exception:
            pass
        for node in ast.walk(value):
            if isinstance(node, ast.Name) and node.id not in seen:
                frontier.append(node.id)

    return "\n".join(parts)


def subtree_dependency_text(
    expr: ast.AST,
    amap: dict[str, ast.AST],
) -> str:
    return expanded_text(expr, amap).lower()


def oriented_put_minus_call(
    expr: ast.AST,
    amap: dict[str, ast.AST],
    depth: int = 0,
    seen: set[str] | None = None,
) -> bool:
    if seen is None:
        seen = set()
    if depth > 12:
        return False

    if isinstance(expr, ast.Name) and expr.id in amap and expr.id not in seen:
        return oriented_put_minus_call(
            amap[expr.id],
            amap,
            depth + 1,
            seen | {expr.id},
        )

    if isinstance(expr, ast.BinOp):
        if isinstance(expr.op, ast.Sub):
            left = subtree_dependency_text(expr.left, amap)
            right = subtree_dependency_text(expr.right, amap)
            if "put" in left and "call" in right:
                return True

        return (
            oriented_put_minus_call(
                expr.left, amap, depth + 1, seen
            )
            or oriented_put_minus_call(
                expr.right, amap, depth + 1, seen
            )
        )

    for child in ast.iter_child_nodes(expr):
        if oriented_put_minus_call(
            child, amap, depth + 1, seen
        ):
            return True

    return False


def term_semantic_markers(
    fn: ast.FunctionDef,
    expr: ast.AST,
) -> dict[str, Any]:
    amap = assignment_map(fn)
    text = dependency_text(fn, expr).lower()

    has_sub = False
    has_div = False
    for node in ast.walk(expr):
        if isinstance(node, ast.Name) and node.id in amap:
            for sub in ast.walk(amap[node.id]):
                if isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.Sub):
                    has_sub = True
                if isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.Div):
                    has_div = True
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Sub):
            has_sub = True
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            has_div = True

    return {
        "dependency_text": text,
        "has_subtraction": has_sub,
        "has_division": has_div,
        "mentions_365_or_annualized":
            ("365" in text or "annual" in text),
        "mentions_term_or_near_far":
            (
                "term" in text
                or ("near" in text and "far" in text)
                or ("30" in text and "60" in text)
            ),
    }


def bind_field_semantics(
    source: Path,
    field_name: str,
) -> dict[str, Any]:
    text = read_text(source)
    tree = ast.parse(text, filename=str(source))
    funcs = top_functions(tree)
    found = find_any_value_for_key(funcs, field_name)

    if found is None:
        return {
            "field": field_name,
            "found": False,
            "source": str(source),
        }

    fn_name, expr = found
    fn = funcs[fn_name]
    amap = assignment_map(fn)

    try:
        expr_text = ast.unparse(expr)
    except Exception:
        expr_text = ""

    dep = dependency_text(fn, expr)

    return {
        "field": field_name,
        "found": True,
        "source": str(source),
        "owner_function": fn_name,
        "expression": expr_text,
        "dependency_text": dep,
        "put_minus_call":
            oriented_put_minus_call(expr, amap),
        "term_markers":
            term_semantic_markers(fn, expr),
    }


def finite(x: Any) -> bool:
    try:
        return math.isfinite(float(x))
    except Exception:
        return False


def validate_term_identity(panel_path: Path) -> dict[str, Any]:
    compared = 0
    matched = 0
    max_abs_diff = 0.0
    max_rel_diff = 0.0
    mismatch_samples = []

    with panel_path.open(
        "r",
        encoding="utf-8-sig",
        errors="strict",
    ) as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            row = json.loads(s)

            vals = [
                row.get("atm_iv_30d"),
                row.get("atm_iv_60d"),
                row.get("term_dte_gap_days"),
                row.get("atm_term_slope_annualized"),
            ]
            if not all(finite(v) for v in vals):
                continue

            near_iv = float(vals[0])
            far_iv = float(vals[1])
            gap = float(vals[2])
            observed = float(vals[3])

            if gap == 0.0:
                continue

            expected = (
                (far_iv - near_iv)
                / (gap / 365.0)
            )
            compared += 1

            abs_diff = abs(observed - expected)
            denom = max(abs(observed), abs(expected), 1e-15)
            rel_diff = abs_diff / denom
            max_abs_diff = max(max_abs_diff, abs_diff)
            max_rel_diff = max(max_rel_diff, rel_diff)

            if math.isclose(
                observed,
                expected,
                rel_tol=1e-10,
                abs_tol=1e-10,
            ):
                matched += 1
            elif len(mismatch_samples) < 20:
                mismatch_samples.append({
                    "symbol": row.get("symbol"),
                    "date": (
                        row.get("quote_date")
                        or row.get("decision_date")
                    ),
                    "near_iv": near_iv,
                    "far_iv": far_iv,
                    "gap_days": gap,
                    "observed": observed,
                    "expected": expected,
                    "abs_diff": abs_diff,
                })

    return {
        "compared_rows": compared,
        "matched_rows": matched,
        "match_fraction":
            (matched / compared if compared else 0.0),
        "max_abs_diff": max_abs_diff,
        "max_rel_diff": max_rel_diff,
        "mismatch_samples": mismatch_samples,
        "is_ready":
            compared > 0 and matched == compared,
    }


def discover_v1220_target_builder(repo: Path) -> Path:
    candidates = []
    root = repo / "tools/workflow/forecasting"
    for path in root.rglob("*.py"):
        try:
            text = read_text(path)
        except Exception:
            continue

        if (
            "def build_forward_targets" in text
            and "COORDINATES" in text
            and "HORIZONS" in text
        ):
            score = 0
            low = path.name.lower()
            if "1220" in low:
                score += 100
            if "physical" in low:
                score += 20
            if "surface" in low:
                score += 20
            candidates.append((score, path.resolve()))

    if not candidates:
        raise RuntimeError(
            "could not locate v1220-compatible build_forward_targets owner"
        )

    candidates.sort(
        key=lambda r: (
            -r[0],
            str(r[1]).lower(),
        )
    )

    top_score = candidates[0][0]
    tied = [
        p for score, p in candidates
        if score == top_score
    ]

    if len(tied) > 1 and top_score >= 100:
        raise RuntimeError(
            "ambiguous v1220 target builder candidates: "
            + ", ".join(str(p) for p in tied)
        )

    return candidates[0][1]


def load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(
        name,
        path,
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(
            f"cannot load module: {path}"
        )
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def project_panel(
    panel_path: Path,
    projected_path: Path,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = []
    counts = {
        "rows": 0,
        "skew_projected": 0,
        "term_projected": 0,
        "atm_finite": 0,
        "skew_finite": 0,
        "term_finite": 0,
    }
    symbols = set()
    dates = set()

    with (
        panel_path.open(
            "r",
            encoding="utf-8-sig",
            errors="strict",
        ) as src,
        projected_path.open(
            "w",
            encoding="utf-8",
            newline="\n",
        ) as dst,
    ):
        for line in src:
            s = line.strip()
            if not s:
                continue

            row = json.loads(s)
            out = dict(row)

            if "skew_25delta" not in out:
                out["skew_25delta"] = out.get(
                    "skew_25delta_iv_30d"
                )
                counts["skew_projected"] += 1

            if "atm_term_slope" not in out:
                out["atm_term_slope"] = out.get(
                    "atm_term_slope_annualized"
                )
                counts["term_projected"] += 1

            counts["rows"] += 1
            if finite(out.get("atm_iv_30d")):
                counts["atm_finite"] += 1
            if finite(out.get("skew_25delta")):
                counts["skew_finite"] += 1
            if finite(out.get("atm_term_slope")):
                counts["term_finite"] += 1

            symbol = str(out.get("symbol") or "").strip().upper()
            day = str(
                out.get("quote_date")
                or out.get("decision_date")
                or ""
            )[:10]
            if symbol:
                symbols.add(symbol)
            if len(day) == 10:
                dates.add(day)

            dst.write(
                json.dumps(
                    out,
                    separators=(",", ":"),
                    allow_nan=False,
                )
                + "\n"
            )
            rows.append(out)

    counts["symbol_count"] = len(symbols)
    counts["date_count"] = len(dates)
    counts["first_date"] = min(dates) if dates else None
    counts["last_date"] = max(dates) if dates else None

    return rows, counts


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as fh:
        for row in rows:
            fh.write(
                json.dumps(
                    row,
                    separators=(",", ":"),
                    allow_nan=False,
                )
                + "\n"
            )


def validate_targets(
    target_rows: list[dict[str, Any]],
    expected_row_count: int,
) -> dict[str, Any]:
    expected_keys = {
        f"{coord}|{h}"
        for coord in CANONICAL_COORDS
        for h in HORIZONS
    }
    root_union = set()
    target_found = {k: 0 for k in expected_keys}
    finite_change = {k: 0 for k in expected_keys}
    rows_with_forward_targets = 0

    for row in target_rows:
        ft = row.get("forward_targets")
        if not isinstance(ft, dict):
            continue

        rows_with_forward_targets += 1
        root_union.update(ft.keys())

        for key in expected_keys:
            payload = ft.get(key)
            if not isinstance(payload, dict):
                continue
            if payload.get("target_found") is True:
                target_found[key] += 1
            if finite(payload.get("change")):
                finite_change[key] += 1

    blockers = []

    if len(target_rows) != expected_row_count:
        blockers.append(
            f"target_row_count:{len(target_rows)}"
            f"!={expected_row_count}"
        )

    if rows_with_forward_targets != expected_row_count:
        blockers.append(
            "rows_without_forward_targets:"
            f"{expected_row_count - rows_with_forward_targets}"
        )

    if root_union != expected_keys:
        blockers.append(
            "forward_target_root_keys_not_exact_15"
        )

    for key in sorted(expected_keys):
        if target_found[key] <= 0:
            blockers.append(
                f"{key}:zero_target_found_true"
            )
        if finite_change[key] <= 0:
            blockers.append(
                f"{key}:zero_finite_change"
            )

    return {
        "is_ready": not blockers,
        "target_row_count": len(target_rows),
        "rows_with_forward_targets":
            rows_with_forward_targets,
        "target_root_key_count": len(root_union),
        "target_root_keys": sorted(root_union),
        "target_found_true_counts": target_found,
        "finite_change_counts": finite_change,
        "blocker_count": len(blockers),
        "blockers": blockers,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    panel_path = repo / V1291_PANEL_REL
    p1309 = repo / V1309_REL
    p1304 = repo / V1304_REL

    for label, path in (
        ("v1291 panel", panel_path),
        ("v1309 evidence", p1309),
        ("v1304 evidence", p1304),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"missing {label}: {path}"
            )

    free = free_gib(repo)
    if free - RESERVE_GIB < HARD_FLOOR_GIB:
        raise RuntimeError(
            f"disk floor failed: free={free:.3f} GiB, "
            f"reserve={RESERVE_GIB:.1f}, "
            f"hard_floor={HARD_FLOOR_GIB:.1f}"
        )

    e1309 = read_json(p1309)
    e1304 = read_json(p1304)

    producer_rec = e1309.get(
        "selected_external_alias_producer"
    )
    if not isinstance(producer_rec, dict):
        raise RuntimeError(
            "v1309 lacks selected external alias producer"
        )

    v1193_source = Path(
        producer_rec["path"]
    ).resolve()

    owner_rec = e1304.get(
        "canonical_surface_owner"
    )
    if not isinstance(owner_rec, dict):
        raise RuntimeError(
            "v1304 lacks canonical surface owner"
        )

    v1195_source = Path(
        owner_rec["path"]
    ).resolve()

    for label, path in (
        ("v1193 producer", v1193_source),
        ("v1195 canonical owner", v1195_source),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"missing {label}: {path}"
            )

    print("--- physical-surface semantic closure v1.0.313 ---")
    print(f"repository root:              {repo}")
    print(f"v1291 panel:                  {panel_path}")
    print(f"v1193 producer:               {v1193_source}")
    print(f"v1195 canonical owner:        {v1195_source}")
    print("Greek reads:                  NO")
    print("v220 numeric parity:          NOT REQUIRED")
    print("Forecast replay:              NO")
    print("Opportunity/Construction:     NO")
    print()

    # Bind source semantics.
    alias_skew = bind_field_semantics(
        v1193_source,
        "skew_25delta_iv_30d",
    )
    alias_term = bind_field_semantics(
        v1193_source,
        "atm_term_slope_annualized",
    )
    canonical_skew = bind_field_semantics(
        v1195_source,
        "skew_25delta",
    )
    canonical_term = bind_field_semantics(
        v1195_source,
        "atm_term_slope",
    )

    source_blockers = []

    if not alias_skew.get("found"):
        source_blockers.append(
            "v1193_skew_alias_not_source_bound"
        )
    if not canonical_skew.get("found"):
        source_blockers.append(
            "v1195_canonical_skew_not_source_bound"
        )

    if (
        alias_skew.get("found")
        and not alias_skew.get("put_minus_call")
    ):
        source_blockers.append(
            "v1193_skew_not_proven_put_iv_minus_call_iv"
        )

    if (
        canonical_skew.get("found")
        and not canonical_skew.get("put_minus_call")
    ):
        source_blockers.append(
            "v1195_skew_not_proven_put_iv_minus_call_iv"
        )

    if not alias_term.get("found"):
        source_blockers.append(
            "v1193_term_alias_not_source_bound"
        )
    if not canonical_term.get("found"):
        source_blockers.append(
            "v1195_canonical_term_not_source_bound"
        )

    for label, rec in (
        ("v1193", alias_term),
        ("v1195", canonical_term),
    ):
        if rec.get("found"):
            markers = rec["term_markers"]
            if not markers["has_subtraction"]:
                source_blockers.append(
                    f"{label}_term_missing_iv_difference"
                )
            if not markers["mentions_365_or_annualized"]:
                source_blockers.append(
                    f"{label}_term_missing_annualization"
                )
            if not markers["mentions_term_or_near_far"]:
                source_blockers.append(
                    f"{label}_term_missing_near_far_semantics"
                )

    print("--- semantic source binding ---")
    print(
        "v1193 skew put-minus-call:     "
        f"{alias_skew.get('put_minus_call')}"
    )
    print(
        "v1195 skew put-minus-call:     "
        f"{canonical_skew.get('put_minus_call')}"
    )
    print(
        "v1193 term markers:            "
        f"{alias_term.get('term_markers')}"
    )
    print(
        "v1195 term markers:            "
        f"{canonical_term.get('term_markers')}"
    )
    print(
        f"source_semantic_blockers:     "
        f"{len(source_blockers)}"
    )
    for blocker in source_blockers:
        print(f"  BLOCKER: {blocker}")
    print()

    # Independent numeric identity from v1291 panel.
    term_identity = validate_term_identity(
        panel_path
    )

    print("--- v1291 term-slope numeric identity ---")
    print(
        f"compared_rows:                "
        f"{term_identity['compared_rows']}"
    )
    print(
        f"matched_rows:                 "
        f"{term_identity['matched_rows']}"
    )
    print(
        f"match_fraction:               "
        f"{term_identity['match_fraction']:.12f}"
    )
    print(
        f"max_abs_diff:                 "
        f"{term_identity['max_abs_diff']:.12g}"
    )
    print()

    semantic_ready = (
        not source_blockers
        and term_identity["is_ready"]
    )

    if not semantic_ready:
        out_dir = repo / OUT_REL
        out_dir.mkdir(
            parents=True,
            exist_ok=True,
        )
        fail = {
            "artifact_type":
                "signalforge_physical_surface_semantic_closure",
            "runtime_version": VERSION,
            "is_ready": False,
            "decision":
                "PHYSICAL_SURFACE_SEMANTIC_CLOSURE_BLOCKED",
            "source_blockers": source_blockers,
            "term_identity": term_identity,
            "alias_skew": alias_skew,
            "alias_term": alias_term,
            "canonical_skew": canonical_skew,
            "canonical_term": canonical_term,
            "next_gate":
                "RECONCILE_ONLY_REPORTED_PHYSICAL_SEMANTIC_BLOCKER",
        }
        fail_path = (
            out_dir
            / "physical_surface_semantic_closure_v1313.json"
        )
        fail_path.write_text(
            json.dumps(
                fail,
                indent=2,
                sort_keys=True,
                default=str,
            ) + "\n",
            encoding="utf-8",
        )
        print("--- compact result ---")
        print("is_ready:                     False")
        print(
            "decision:                     "
            "PHYSICAL_SURFACE_SEMANTIC_CLOSURE_BLOCKED"
        )
        print(
            f"blocker_count:                "
            f"{len(source_blockers) + (0 if term_identity['is_ready'] else 1)}"
        )
        print(
            "next_gate:                    "
            "RECONCILE_ONLY_REPORTED_PHYSICAL_SEMANTIC_BLOCKER"
        )
        print(f"evidence:                     {fail_path}")
        return 1

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    projected_panel_path = (
        out_dir
        / "historical_physical_surface_panel_canonical_v1313.jsonl"
    )
    target_path = (
        out_dir
        / "historical_physical_surface_forward_targets_canonical_v1313.jsonl"
    )

    rows, projection = project_panel(
        panel_path,
        projected_panel_path,
    )

    target_builder_path = discover_v1220_target_builder(
        repo
    )
    target_module = load_module(
        target_builder_path,
        "sf_v1220_target_builder_v1313",
    )
    builder = getattr(
        target_module,
        "build_forward_targets",
        None,
    )
    if not callable(builder):
        raise RuntimeError(
            "bound v1220 source lacks callable build_forward_targets"
        )

    print("--- canonical coordinate projection ---")
    print(f"projected_rows:               {projection['rows']}")
    print(f"symbols:                      {projection['symbol_count']}")
    print(f"dates:                        {projection['date_count']}")
    print(f"first_date:                   {projection['first_date']}")
    print(f"last_date:                    {projection['last_date']}")
    print(f"ATM finite:                   {projection['atm_finite']}")
    print(f"skew finite:                  {projection['skew_finite']}")
    print(f"term finite:                  {projection['term_finite']}")
    print(f"v1220 target builder:         {target_builder_path}")
    print()

    built = builder(rows)
    if (
        not isinstance(built, tuple)
        or len(built) < 1
    ):
        raise RuntimeError(
            "v1220 build_forward_targets returned unexpected shape"
        )

    target_rows = built[0]
    target_coverage = (
        built[1] if len(built) > 1 else None
    )

    if not isinstance(target_rows, list):
        target_rows = list(target_rows)

    write_jsonl(
        target_path,
        target_rows,
    )

    target_validation = validate_targets(
        target_rows,
        projection["rows"],
    )

    blockers = list(
        target_validation["blockers"]
    )

    if projection["rows"] != 250239:
        blockers.append(
            f"projected_panel_rows:{projection['rows']}!=250239"
        )
    if projection["symbol_count"] != 193:
        blockers.append(
            f"symbol_count:{projection['symbol_count']}!=193"
        )
    if projection["date_count"] != 1317:
        blockers.append(
            f"date_count:{projection['date_count']}!=1317"
        )
    if projection["first_date"] != "2021-06-01":
        blockers.append(
            "unexpected_first_date:"
            f"{projection['first_date']}"
        )
    if projection["last_date"] != "2026-08-27":
        blockers.append(
            "unexpected_last_date:"
            f"{projection['last_date']}"
        )
    if projection["skew_finite"] <= 0:
        blockers.append("zero_finite_canonical_skew")
    if projection["term_finite"] <= 0:
        blockers.append("zero_finite_canonical_term")

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_physical_surface_semantic_closure",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "PHYSICAL_SURFACE_SEMANTICS_AND_FULL_15_KEY_TARGETS_CLOSED"
            if ready
            else "PHYSICAL_SURFACE_TARGET_CLOSURE_BLOCKED"
        ),
        "governance": {
            "v220_numeric_parity_required": False,
            "v220_role":
                "historical semantic/schema reference only; stale physical base",
            "greek_partition_reread": False,
            "quote_reread": False,
            "open_interest_reread": False,
            "forecast_replay": False,
            "downstream_advance": False,
        },
        "semantic_binding": {
            "v1193_alias_skew": alias_skew,
            "v1193_alias_term": alias_term,
            "v1195_canonical_skew": canonical_skew,
            "v1195_canonical_term": canonical_term,
            "source_blockers": source_blockers,
            "term_numeric_identity": term_identity,
        },
        "canonical_projection": {
            "mapping": ALIAS_TO_CANONICAL,
            "panel": str(projected_panel_path),
            **projection,
        },
        "target_generation": {
            "builder": str(target_builder_path),
            "targets": str(target_path),
            "coverage_return": target_coverage,
            **target_validation,
        },
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "DOCUMENT_AND_MARK_PHYSICAL_SURFACE_TARGET_SUBLAYER_COMPLETE_ACCEPTED"
            if ready
            else "RECONCILE_ONLY_REPORTED_PHYSICAL_SURFACE_TARGET_BLOCKER"
        ),
    }

    out_path = (
        out_dir
        / "physical_surface_semantic_closure_v1313.json"
    )
    out_path.write_text(
        json.dumps(
            result,
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    print("--- target closure ---")
    print(
        f"target_rows:                  "
        f"{target_validation['target_row_count']}"
    )
    print(
        f"target_root_key_count:        "
        f"{target_validation['target_root_key_count']}"
    )
    print(
        f"target_blocker_count:         "
        f"{target_validation['blocker_count']}"
    )
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(
        "decision:                     "
        f"{result['decision']}"
    )
    print(
        "v220_numeric_parity_required: False"
    )
    print(
        "greek_partition_reread:       False"
    )
    print(
        f"canonical_panel_rows:         "
        f"{projection['rows']}"
    )
    print(
        f"canonical_symbols:            "
        f"{projection['symbol_count']}"
    )
    print(
        f"canonical_dates:              "
        f"{projection['date_count']}"
    )
    print(
        f"target_root_key_count:        "
        f"{target_validation['target_root_key_count']}"
    )
    print(f"blocker_count:                {len(blockers)}")
    print(
        "next_gate:                    "
        f"{result['next_gate']}"
    )
    print(f"evidence:                     {out_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
