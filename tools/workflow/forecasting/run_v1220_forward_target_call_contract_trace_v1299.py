
from __future__ import annotations

import argparse
import ast
import inspect
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.299"

V1220_REL = Path(
    "tools/workflow/forecasting/"
    "run_full_physical_surface_targets_v1220.py"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1220_forward_target_call_contract_trace_v1299"
)


def source_segment(text: str, node: ast.AST) -> str:
    return ast.get_source_segment(text, node) or ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    src = repo / V1220_REL

    if not src.is_file():
        raise RuntimeError(f"missing accepted v1220 source: {src}")

    text = src.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )
    tree = ast.parse(text, filename=str(src))

    funcs = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }

    build = funcs.get("build_forward_targets")
    main_fn = funcs.get("main")

    if build is None:
        raise RuntimeError("build_forward_targets not found")
    if main_fn is None:
        raise RuntimeError("main not found")

    # Extract build function signature from AST without importing module.
    arg_names = [a.arg for a in build.args.args]
    defaults = []
    offset = len(arg_names) - len(build.args.defaults)

    for i, name in enumerate(arg_names):
        if i >= offset:
            defaults.append(
                {
                    "name": name,
                    "default": ast.unparse(
                        build.args.defaults[i - offset]
                    ),
                }
            )
        else:
            defaults.append(
                {
                    "name": name,
                    "default": None,
                }
            )

    # Trace all calls to build_forward_targets anywhere in v1220.
    calls = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        try:
            func_text = ast.unparse(node.func)
        except Exception:
            func_text = ""

        if not func_text.endswith("build_forward_targets"):
            continue

        calls.append(
            {
                "lineno": node.lineno,
                "function": func_text,
                "args": [ast.unparse(a) for a in node.args],
                "keywords": {
                    kw.arg if kw.arg is not None else "**":
                        ast.unparse(kw.value)
                    for kw in node.keywords
                },
                "source": source_segment(text, node),
            }
        )

    # Gather assignments/constants relevant to target specification.
    assignments = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue

        snippet = source_segment(text, node)
        low = snippet.lower()

        if any(
            token in low
            for token in (
                "atm_iv_30d",
                "skew_25delta",
                "atm_term_slope",
                "forward_target",
                "change_field",
                "target_field",
                "horizon",
            )
        ):
            assignments.append(
                {
                    "lineno": getattr(node, "lineno", None),
                    "type": type(node).__name__,
                    "source": snippet,
                }
            )

    # Trace loops in build function to see how target specs are consumed.
    build_nodes = []
    for node in ast.walk(build):
        if isinstance(
            node,
            (
                ast.For,
                ast.Assign,
                ast.AnnAssign,
                ast.Dict,
                ast.List,
                ast.Tuple,
                ast.Call,
                ast.If,
            ),
        ):
            snippet = source_segment(text, node)
            low = snippet.lower()

            if any(
                token in low
                for token in (
                    "change_field",
                    "forward_targets",
                    "target_found",
                    "horizon",
                    "atm_iv_30d",
                    "skew_25delta",
                    "atm_term_slope",
                )
            ):
                build_nodes.append(
                    {
                        "lineno": getattr(node, "lineno", None),
                        "type": type(node).__name__,
                        "source": snippet,
                    }
                )

    # Deduplicate.
    def dedup(records):
        seen = set()
        out = []
        for rec in sorted(
            records,
            key=lambda r: (
                r.get("lineno") or 0,
                r.get("type") or "",
            ),
        ):
            key = (
                rec.get("lineno"),
                rec.get("source"),
            )
            if key in seen:
                continue
            seen.add(key)
            out.append(rec)
        return out

    assignments = dedup(assignments)
    build_nodes = dedup(build_nodes)

    string_literals = sorted({
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and any(
            token in node.value.lower()
            for token in (
                "atm_iv_30d",
                "skew_25delta",
                "atm_term_slope",
                "change_field",
                "forward_targets",
            )
        )
    })

    evidence = {
        "artifact_type": (
            "signalforge_v1220_forward_target_call_contract_trace"
        ),
        "runtime_version": VERSION,
        "is_ready": True,
        "decision": (
            "V1220_FORWARD_TARGET_CALL_CONTRACT_SOURCE_BOUND"
        ),
        "source": str(src),
        "build_forward_targets_parameters": defaults,
        "build_forward_targets_source": source_segment(text, build),
        "build_forward_targets_calls": calls,
        "target_related_assignments": assignments,
        "target_related_build_nodes": build_nodes,
        "target_related_string_literals": string_literals,
        "surface_rerun": False,
        "target_regeneration": False,
        "forecast_replay": False,
        "next_gate": (
            "REPAIR_ONLY_MISSING_SKEW_TERM_TARGET_INVOCATION_USING_BOUND_V1220_CALL_CONTRACT"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence_path = (
        out_dir
        / "v1220_forward_target_call_contract_trace_v1299.json"
    )
    evidence_path.write_text(
        json.dumps(
            evidence,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )

    print("--- v1220 forward-target call-contract trace v1.0.299 ---")
    print(f"repository root:              {repo}")
    print(f"accepted source:              {src}")
    print("surface rerun:                NO")
    print("target regeneration:          NO")
    print("Forecast replay:              NO")
    print()

    print("--- build_forward_targets parameters ---")
    for rec in defaults:
        print(
            f"{rec['name']}: default={rec['default']}"
        )
    print()

    print("--- build_forward_targets call sites ---")
    print(f"call_count:                   {len(calls)}")
    for rec in calls:
        print(
            f"line {rec['lineno']}: "
            f"args={rec['args']} "
            f"keywords={rec['keywords']}"
        )
        print(f"  {rec['source']}")
    print()

    print("--- target-related assignments ---")
    for rec in assignments:
        one_line = " ".join(
            rec["source"].split()
        )
        print(
            f"line {rec['lineno']}: {one_line[:500]}"
        )
    print()

    print("--- compact result ---")
    print("is_ready:                     True")
    print(
        "decision:                     "
        "V1220_FORWARD_TARGET_CALL_CONTRACT_SOURCE_BOUND"
    )
    print(
        f"parameter_names:              {arg_names}"
    )
    print(
        f"call_site_count:              {len(calls)}"
    )
    print(
        f"target_literals:              {string_literals}"
    )
    print(
        "next_gate:                    "
        "REPAIR_ONLY_MISSING_SKEW_TERM_TARGET_INVOCATION_USING_BOUND_V1220_CALL_CONTRACT"
    )
    print(f"evidence:                     {evidence_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
