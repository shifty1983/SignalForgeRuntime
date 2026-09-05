
from __future__ import annotations

import argparse
import ast
import json
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

VERSION = "1.0.307"

V1306_REL = Path(
    "artifacts/current_run/"
    "04_v1291_surface_call_chain_binding_v1306/"
    "v1291_surface_call_chain_binding_v1306.json"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1291_surface_wrapper_seam_disambiguation_v1307"
)

ALIAS_FIELDS = (
    "skew_25delta_iv_30d",
    "atm_term_slope_annualized",
)
CANONICAL_FIELDS = (
    "skew_25delta",
    "atm_term_slope",
)
SURFACE_FIELDS = (
    "atm_iv_30d",
    "atm_iv_60d",
    "skew_25delta_iv_30d",
    "atm_term_slope_annualized",
    "term_iv_change_30d_to_60d",
    "term_dte_gap_days",
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="strict")


def seg(text: str, node: ast.AST) -> str:
    return ast.get_source_segment(text, node) or ""


def top_level_functions(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }


def call_names(fn: ast.FunctionDef) -> list[str]:
    out = []
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        try:
            out.append(ast.unparse(node.func))
        except Exception:
            pass
    return sorted(set(out))


def local_call_targets(fn: ast.FunctionDef, known: set[str]) -> set[str]:
    out = set()
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue

        if isinstance(node.func, ast.Name):
            if node.func.id in known:
                out.add(node.func.id)
        elif isinstance(node.func, ast.Attribute):
            if node.func.attr in known:
                out.add(node.func.attr)
    return out


def string_literals(fn: ast.FunctionDef) -> set[str]:
    return {
        node.value
        for node in ast.walk(fn)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
    }


def assignments(fn: ast.FunctionDef, text: str) -> list[dict[str, Any]]:
    out = []

    for node in ast.walk(fn):
        if not isinstance(
            node,
            (
                ast.Assign,
                ast.AnnAssign,
                ast.Return,
                ast.Dict,
                ast.Call,
            ),
        ):
            continue

        snippet = seg(text, node)
        low = snippet.lower()

        if any(
            token in low
            for token in (
                "skew_25delta",
                "atm_term_slope",
                "atm_iv_30d",
                "atm_iv_60d",
                "term_iv_change",
                "surface",
            )
        ):
            out.append(
                {
                    "lineno": getattr(node, "lineno", None),
                    "type": type(node).__name__,
                    "source": snippet,
                }
            )

    seen = set()
    dedup = []
    for rec in sorted(
        out,
        key=lambda r: (r["lineno"] or 0, r["type"]),
    ):
        key = (rec["lineno"], rec["source"])
        if key in seen:
            continue
        seen.add(key)
        dedup.append(rec)

    return dedup


def shortest_paths(
    graph: dict[str, set[str]],
    start: str,
) -> dict[str, list[str]]:
    if start not in graph:
        return {}

    paths = {start: [start]}
    q = deque([start])

    while q:
        cur = q.popleft()
        for nxt in sorted(graph.get(cur, set())):
            if nxt in paths:
                continue
            paths[nxt] = paths[cur] + [nxt]
            q.append(nxt)

    return paths


def score_function(
    name: str,
    fn: ast.FunctionDef,
    text: str,
    paths_from_main: dict[str, list[str]],
) -> tuple[int, list[str]]:
    src = seg(text, fn)
    low = src.lower()
    lits = string_literals(fn)

    score = 0
    reasons = []

    for field in ALIAS_FIELDS:
        if field in src or field in lits:
            score += 20
            reasons.append(f"emits_or_references_alias:{field}")

    for field in CANONICAL_FIELDS:
        if field in src or field in lits:
            score += 8
            reasons.append(f"references_canonical:{field}")

    if "surface" in name.lower():
        score += 8
        reasons.append("surface_named_function")

    if "surface" in low:
        score += 4
        reasons.append("surface_logic_present")

    if "atm_iv_30d" in low:
        score += 6
        reasons.append("atm_iv_30d_present")

    if "atm_iv_60d" in low:
        score += 5
        reasons.append("atm_iv_60d_present")

    if "term_iv_change_30d_to_60d" in low:
        score += 5
        reasons.append("term_iv_change_present")

    if "term_dte_gap_days" in low:
        score += 5
        reasons.append("term_dte_gap_present")

    if name in paths_from_main:
        distance = max(0, len(paths_from_main[name]) - 1)
        bonus = max(1, 10 - distance)
        score += bonus
        reasons.append(
            f"reachable_from_main_distance:{distance}"
        )

    calls = call_names(fn)

    if any(
        "quality_snapshot" in c
        or "build_forward_targets" in c
        for c in calls
    ):
        score -= 5
        reasons.append("downstream_target_logic_not_surface_owner")

    return score, reasons


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    evidence_path = repo / V1306_REL

    if not evidence_path.is_file():
        raise RuntimeError(
            f"missing v1306 evidence: {evidence_path}"
        )

    evidence = read_json(evidence_path)

    if (
        evidence.get("decision")
        != "V1291_SURFACE_CALL_CHAIN_AND_PATCH_SEAM_BOUND"
    ):
        raise RuntimeError(
            "v1306 decision is not accepted"
        )

    runner = Path(evidence["selected_runner"]).resolve()

    if not runner.is_file():
        raise RuntimeError(
            f"selected runner missing: {runner}"
        )

    text = read_text(runner)
    tree = ast.parse(text, filename=str(runner))
    funcs = top_level_functions(tree)
    known = set(funcs)

    graph = {
        name: local_call_targets(fn, known)
        for name, fn in funcs.items()
    }

    start = "main" if "main" in funcs else None
    paths = (
        shortest_paths(graph, start)
        if start is not None
        else {}
    )

    seam_names = set()

    for rec in evidence.get("surface_patch_seam_candidates", []):
        if rec.get("location") == str(runner):
            fn = rec.get("function")
            if fn in funcs:
                seam_names.add(fn)

    if not seam_names:
        seam_names = {
            name
            for name, fn in funcs.items()
            if "surface" in seg(text, fn).lower()
        }

    candidates = []

    for name in sorted(seam_names):
        fn = funcs[name]
        score, reasons = score_function(
            name,
            fn,
            text,
            paths,
        )

        src = seg(text, fn)
        lits = string_literals(fn)

        aliases = [
            f for f in ALIAS_FIELDS
            if f in src or f in lits
        ]
        canonicals = [
            f for f in CANONICAL_FIELDS
            if f in src or f in lits
        ]
        surface_fields = [
            f for f in SURFACE_FIELDS
            if f in src or f in lits
        ]

        candidates.append(
            {
                "function": name,
                "lineno": fn.lineno,
                "end_lineno": fn.end_lineno,
                "score": score,
                "reasons": reasons,
                "aliases_referenced": aliases,
                "canonical_fields_referenced": canonicals,
                "surface_fields_referenced": surface_fields,
                "reachable_from_main": name in paths,
                "main_call_path": paths.get(name),
                "local_calls": sorted(graph.get(name, set())),
                "all_calls": call_names(fn),
                "assignments": assignments(fn, text),
                "source": src,
            }
        )

    candidates.sort(
        key=lambda r: (
            -r["score"],
            r["lineno"],
            r["function"],
        )
    )

    blockers = []

    if not candidates:
        blockers.append("no_runner_seam_candidates_bound")

    selected = candidates[0] if candidates else None

    if selected:
        if not selected["aliases_referenced"]:
            blockers.append(
                "top_seam_does_not_reference_v1291_alias_fields"
            )

        if not selected["reachable_from_main"]:
            blockers.append(
                "top_seam_not_reachable_from_main"
            )

        if len(candidates) > 1:
            second = candidates[1]
            if second["score"] == selected["score"]:
                blockers.append(
                    "top_surface_seam_score_tied"
                )

    ready = not blockers

    decision = (
        "V1291_NONCANONICAL_SURFACE_WRAPPER_OWNER_EXACTLY_BOUND"
        if ready
        else "V1291_SURFACE_WRAPPER_SEAM_DISAMBIGUATION_BLOCKED"
    )

    next_gate = (
        "PATCH_ONLY_SELECTED_SURFACE_WRAPPER_AND_EXECUTE_BOUND_GREEK_REPLAY"
        if ready
        else "RECONCILE_ONLY_REPORTED_SURFACE_SEAM_AMBIGUITY"
    )

    result = {
        "artifact_type": (
            "signalforge_v1291_surface_wrapper_seam_disambiguation"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "selected_runner": str(runner),
        "function_count": len(funcs),
        "runner_seam_candidate_count": len(candidates),
        "selected_surface_wrapper": selected,
        "ranked_surface_wrapper_candidates": candidates,
        "local_call_graph": {
            k: sorted(v)
            for k, v in graph.items()
        },
        "paths_from_main": paths,
        "surface_replay": False,
        "target_regeneration": False,
        "forecast_replay": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    out_path = (
        out_dir
        / "v1291_surface_wrapper_seam_disambiguation_v1307.json"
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

    print("--- v1291 surface-wrapper seam disambiguation v1.0.307 ---")
    print(f"repository root:              {repo}")
    print(f"selected runner:              {runner}")
    print("surface replay:               NO")
    print("target regeneration:          NO")
    print("Forecast replay:              NO")
    print()
    print("--- ranked runner seam candidates ---")
    for i, rec in enumerate(candidates[:20], start=1):
        print(
            f"{i:02d}. {rec['function']} "
            f"line={rec['lineno']} "
            f"score={rec['score']} "
            f"reachable={rec['reachable_from_main']} "
            f"aliases={rec['aliases_referenced']} "
            f"surface_fields={rec['surface_fields_referenced']}"
        )
        if rec["main_call_path"]:
            print(
                f"    path={' -> '.join(rec['main_call_path'])}"
            )
        print(
            f"    reasons={rec['reasons']}"
        )
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")

    if selected:
        print(
            "selected_surface_wrapper:     "
            f"{selected['function']}"
        )
        print(
            "selected_wrapper_line_range:  "
            f"{selected['lineno']}-{selected['end_lineno']}"
        )
        print(
            "selected_wrapper_aliases:     "
            f"{selected['aliases_referenced']}"
        )
        print(
            "selected_wrapper_call_path:   "
            f"{selected['main_call_path']}"
        )

    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
