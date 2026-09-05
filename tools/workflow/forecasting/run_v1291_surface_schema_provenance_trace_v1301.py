
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.301"

V1291_PANEL_REL = Path(
    "artifacts/current_run/"
    "04_Greek_only_quarter_native_full_surface_targets_v1291/"
    "historical_physical_surface_panel_v1291.jsonl"
)
V220_PANEL_REL = Path(
    "artifacts/current_run/"
    "04_full_physical_surface_targets_v1220/"
    "historical_physical_surface_panel_v1220.jsonl"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1291_surface_schema_provenance_trace_v1301"
)


def load_first_dict(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            row = json.loads(s)
            if isinstance(row, dict):
                return row
    raise RuntimeError(f"no dict rows in {path}")


def union_keys(path: Path, limit: int | None = None) -> tuple[set[str], int]:
    keys: set[str] = set()
    rows = 0
    with path.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            row = json.loads(s)
            if not isinstance(row, dict):
                continue
            rows += 1
            keys.update(row.keys())
            if limit is not None and rows >= limit:
                break
    return keys, rows


def find_python_files(repo: Path, predicate) -> list[Path]:
    out = []
    for root in (
        repo / "tools",
        repo / "src",
    ):
        if not root.exists():
            continue
        for path in root.rglob("*.py"):
            try:
                text = path.read_text(
                    encoding="utf-8-sig",
                    errors="ignore",
                )
            except Exception:
                continue
            if predicate(path, text):
                out.append(path)
    return sorted(set(out))


def function_node(text: str, name: str):
    tree = ast.parse(text)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    return None


def source_segment(text: str, node: ast.AST) -> str:
    return ast.get_source_segment(text, node) or ""


def trace_surface_function(path: Path) -> dict[str, Any]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    node = function_node(text, "surface_from_rows")
    if node is None:
        return {}

    assignments = []
    literals = set()

    for child in ast.walk(node):
        if isinstance(child, ast.Constant) and isinstance(child.value, str):
            low = child.value.lower()
            if any(
                token in low
                for token in (
                    "atm_iv",
                    "skew",
                    "term",
                    "delta_error",
                    "dte_error",
                    "surface",
                )
            ):
                literals.add(child.value)

        if isinstance(child, (ast.Assign, ast.AnnAssign, ast.Dict)):
            snippet = source_segment(text, child)
            low = snippet.lower()
            if any(
                token in low
                for token in (
                    "atm_iv",
                    "skew",
                    "term",
                    "delta_error",
                    "dte_error",
                )
            ):
                assignments.append(
                    {
                        "lineno": getattr(child, "lineno", None),
                        "type": type(child).__name__,
                        "source": snippet,
                    }
                )

    seen = set()
    deduped = []
    for rec in sorted(
        assignments,
        key=lambda r: (r["lineno"] or 0, r["type"]),
    ):
        key = (rec["lineno"], rec["source"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(rec)

    return {
        "path": str(path),
        "function_source": source_segment(text, node),
        "target_literals": sorted(literals),
        "target_assignments": deduped[:200],
    }


def trace_v1291_runner(path: Path) -> dict[str, Any]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(text)

    interesting = []
    literals = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            low = node.value.lower()
            if any(
                token in low
                for token in (
                    "atm_iv",
                    "skew",
                    "term",
                    "surface",
                    "forward_target",
                )
            ):
                literals.add(node.value)

        if isinstance(
            node,
            (
                ast.Assign,
                ast.AnnAssign,
                ast.Dict,
                ast.Call,
                ast.Return,
            ),
        ):
            snippet = source_segment(text, node)
            low = snippet.lower()
            if any(
                token in low
                for token in (
                    "surface_from_rows",
                    "atm_iv",
                    "skew",
                    "term",
                    "historical_physical_surface_panel",
                    "json.dumps",
                    "forward_target",
                )
            ):
                interesting.append(
                    {
                        "lineno": getattr(node, "lineno", None),
                        "type": type(node).__name__,
                        "source": snippet,
                    }
                )

    seen = set()
    deduped = []
    for rec in sorted(
        interesting,
        key=lambda r: (r["lineno"] or 0, r["type"]),
    ):
        key = (rec["lineno"], rec["source"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(rec)

    return {
        "path": str(path),
        "target_literals": sorted(literals),
        "interesting_nodes": deduped[:300],
    }


def discover_checkpoint_jsonl(repo: Path) -> list[Path]:
    roots = [
        repo / "artifacts/current_run",
    ]
    out = []
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*.jsonl"):
            low = str(path).lower()
            if (
                "1291" in low
                and any(
                    token in low
                    for token in (
                        "checkpoint",
                        "quarter",
                        "surface",
                    )
                )
                and path.name != "historical_physical_surface_panel_v1291.jsonl"
                and path.name != "historical_physical_surface_forward_targets_v1291.jsonl"
            ):
                out.append(path)
    return sorted(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    v1291_panel = repo / V1291_PANEL_REL
    v220_panel = repo / V220_PANEL_REL

    for label, path in (
        ("v1291 panel", v1291_panel),
        ("v220 panel", v220_panel),
    ):
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    v1291_keys, v1291_rows = union_keys(v1291_panel)
    v220_keys, v220_rows = union_keys(v220_panel)

    v1195_candidates = find_python_files(
        repo,
        lambda p, t: (
            "surface_from_rows" in t
            and ("1195" in p.name or "v1195" in t)
        ),
    )
    if not v1195_candidates:
        # Fallback: exact semantic owner by function name.
        v1195_candidates = find_python_files(
            repo,
            lambda p, t: "def surface_from_rows" in t,
        )

    v1291_candidates = find_python_files(
        repo,
        lambda p, t: (
            "1291" in p.name
            or "v1.0.291" in t
            or "v1291" in t
        ) and (
            "surface_from_rows" in t
            or "historical_physical_surface_panel_v1291" in t
        ),
    )

    surface_traces = [
        trace_surface_function(path)
        for path in v1195_candidates[:10]
    ]
    runner_traces = [
        trace_v1291_runner(path)
        for path in v1291_candidates[:10]
    ]

    checkpoints = discover_checkpoint_jsonl(repo)
    checkpoint_schema = []

    for path in checkpoints[:30]:
        try:
            keys, rows = union_keys(path, limit=1000)
        except Exception:
            continue
        checkpoint_schema.append(
            {
                "path": str(path),
                "sample_rows": rows,
                "keys": sorted(keys),
                "has_skew_25delta": "skew_25delta" in keys,
                "has_atm_term_slope": "atm_term_slope" in keys,
            }
        )

    target_fields = {
        "atm_iv_30d",
        "skew_25delta",
        "atm_term_slope",
    }

    missing_vs_v220 = sorted(
        target_fields.intersection(v220_keys) - v1291_keys
    )
    alternate_candidates = sorted(
        key
        for key in v1291_keys
        if any(
            token in key.lower()
            for token in (
                "skew",
                "term",
                "slope",
                "atm",
                "iv",
            )
        )
    )

    blockers = []

    if not v1195_candidates:
        blockers.append("surface_from_rows_source_not_found")
    if not v1291_candidates:
        blockers.append("v1291_runner_source_not_found")

    ready = not blockers

    if ready:
        decision = "V1291_SURFACE_SCHEMA_PROVENANCE_BOUND"
        next_gate = (
            "REPAIR_ONLY_PROVEN_V1291_SURFACE_SCHEMA_LOSS_OR_ALIAS"
        )
    else:
        decision = "V1291_SURFACE_SCHEMA_PROVENANCE_BINDING_BLOCKED"
        next_gate = "RECONCILE_ONLY_REPORTED_PROVENANCE_BLOCKER"

    result = {
        "artifact_type": (
            "signalforge_v1291_surface_schema_provenance_trace"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "surface_rerun": False,
        "target_regeneration": False,
        "forecast_replay": False,
        "v1291_panel_rows": v1291_rows,
        "v1291_panel_keys": sorted(v1291_keys),
        "v220_panel_rows": v220_rows,
        "v220_panel_keys": sorted(v220_keys),
        "missing_required_physical_fields_vs_v220": missing_vs_v220,
        "v1291_surface_like_alternate_keys": alternate_candidates,
        "surface_from_rows_candidates": [
            str(p) for p in v1195_candidates
        ],
        "surface_from_rows_traces": surface_traces,
        "v1291_runner_candidates": [
            str(p) for p in v1291_candidates
        ],
        "v1291_runner_traces": runner_traces,
        "v1291_checkpoint_schema": checkpoint_schema,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = (
        out_dir
        / "v1291_surface_schema_provenance_trace_v1301.json"
    )
    out_path.write_text(
        json.dumps(
            result,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )

    print("--- v1291 surface-schema provenance trace v1.0.301 ---")
    print(f"repository root:              {repo}")
    print("surface rerun:                NO")
    print("target regeneration:          NO")
    print("Forecast replay:              NO")
    print()
    print("--- panel schema comparison ---")
    print(f"v220 keys ({len(v220_keys)}):")
    print(f"  {sorted(v220_keys)}")
    print(f"v1291 keys ({len(v1291_keys)}):")
    print(f"  {sorted(v1291_keys)}")
    print(
        "missing required physical:    "
        f"{missing_vs_v220}"
    )
    print(
        "v1291 surface-like alternates:"
        f" {alternate_candidates}"
    )
    print()
    print("--- source bindings ---")
    print(
        f"surface_from_rows candidates: {len(v1195_candidates)}"
    )
    for path in v1195_candidates[:10]:
        print(f"  {path}")
    print(
        f"v1291 runner candidates:      {len(v1291_candidates)}"
    )
    for path in v1291_candidates[:10]:
        print(f"  {path}")
    print()
    print("--- checkpoint schema ---")
    print(f"checkpoint_files_found:       {len(checkpoint_schema)}")
    for rec in checkpoint_schema[:20]:
        print(
            f"  {rec['path']}: "
            f"skew={rec['has_skew_25delta']} "
            f"term={rec['has_atm_term_slope']} "
            f"keys={rec['keys']}"
        )
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(
        "missing_required_fields:      "
        f"{missing_vs_v220}"
    )
    print(
        "surface_like_alternate_keys:  "
        f"{alternate_candidates}"
    )
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
