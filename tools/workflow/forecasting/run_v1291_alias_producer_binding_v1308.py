
from __future__ import annotations

import argparse
import ast
import json
from collections import deque
from pathlib import Path
from typing import Any

VERSION = "1.0.308"

V1306_REL = Path(
    "artifacts/current_run/"
    "04_v1291_surface_call_chain_binding_v1306/"
    "v1291_surface_call_chain_binding_v1306.json"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1291_alias_producer_binding_v1308"
)

ALIASES = (
    "skew_25delta_iv_30d",
    "atm_term_slope_annualized",
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="strict")


def seg(text: str, node: ast.AST) -> str:
    return ast.get_source_segment(text, node) or ""


def top_functions(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }


def local_calls(fn: ast.FunctionDef, known: set[str]) -> set[str]:
    out = set()

    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue

        if isinstance(node.func, ast.Name) and node.func.id in known:
            out.add(node.func.id)

        elif (
            isinstance(node.func, ast.Attribute)
            and node.func.attr in known
        ):
            out.add(node.func.attr)

    return out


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


def alias_hits_in_function(
    fn: ast.FunctionDef,
    text: str,
) -> list[dict[str, Any]]:
    hits = []

    for node in ast.walk(fn):
        snippet = seg(text, node)

        if not snippet:
            continue

        aliases = [
            alias
            for alias in ALIASES
            if alias in snippet
        ]

        if not aliases:
            continue

        # Keep only syntactically meaningful ownership clues.
        if isinstance(
            node,
            (
                ast.Assign,
                ast.AnnAssign,
                ast.Dict,
                ast.Subscript,
                ast.Return,
                ast.Call,
            ),
        ):
            hits.append(
                {
                    "lineno": getattr(node, "lineno", None),
                    "end_lineno": getattr(node, "end_lineno", None),
                    "type": type(node).__name__,
                    "aliases": aliases,
                    "source": snippet,
                }
            )

    seen = set()
    dedup = []

    for rec in sorted(
        hits,
        key=lambda r: (
            r["lineno"] or 0,
            r["type"],
            r["source"],
        ),
    ):
        key = (
            rec["lineno"],
            rec["type"],
            rec["source"],
        )

        if key in seen:
            continue

        seen.add(key)
        dedup.append(rec)

    return dedup


def ownership_score(
    fn_name: str,
    hits: list[dict[str, Any]],
    path: list[str] | None,
) -> tuple[int, list[str]]:
    score = 0
    reasons = []

    aliases = set()
    types = set()

    for hit in hits:
        aliases.update(hit["aliases"])
        types.add(hit["type"])

    if len(aliases) == 2:
        score += 100
        reasons.append("references_both_alias_fields")
    elif len(aliases) == 1:
        score += 35
        reasons.append("references_one_alias_field")

    if "Dict" in types:
        score += 25
        reasons.append("alias_in_dict_construction")

    if "Assign" in types or "AnnAssign" in types:
        score += 20
        reasons.append("alias_in_assignment")

    if "Return" in types:
        score += 15
        reasons.append("alias_in_return_payload")

    if "Call" in types:
        score += 5
        reasons.append("alias_in_call")

    if path:
        dist = len(path) - 1
        score += max(1, 20 - dist)
        reasons.append(f"reachable_from_main_distance:{dist}")

    if "compare" in fn_name.lower():
        score -= 50
        reasons.append("comparison_function_penalty")

    if "validate" in fn_name.lower() or "audit" in fn_name.lower():
        score -= 25
        reasons.append("validation_function_penalty")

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

    runner = Path(
        evidence["selected_runner"]
    ).resolve()

    if not runner.is_file():
        raise RuntimeError(
            f"selected runner missing: {runner}"
        )

    text = read_text(runner)
    tree = ast.parse(text, filename=str(runner))
    funcs = top_functions(tree)
    known = set(funcs)

    graph = {
        name: local_calls(fn, known)
        for name, fn in funcs.items()
    }

    paths = (
        shortest_paths(graph, "main")
        if "main" in funcs
        else {}
    )

    producers = []

    for name, fn in funcs.items():
        hits = alias_hits_in_function(fn, text)

        if not hits:
            continue

        score, reasons = ownership_score(
            name,
            hits,
            paths.get(name),
        )

        producers.append(
            {
                "function": name,
                "lineno": fn.lineno,
                "end_lineno": fn.end_lineno,
                "score": score,
                "reasons": reasons,
                "main_call_path": paths.get(name),
                "reachable_from_main": name in paths,
                "local_calls": sorted(
                    graph.get(name, set())
                ),
                "alias_hits": hits,
                "function_source": seg(text, fn),
            }
        )

    producers.sort(
        key=lambda r: (
            -r["score"],
            r["lineno"],
            r["function"],
        )
    )

    blockers = []

    if not producers:
        blockers.append(
            "no_function_in_selected_runner_references_alias_fields"
        )

    selected = producers[0] if producers else None

    if selected:
        selected_aliases = sorted(
            {
                alias
                for hit in selected["alias_hits"]
                for alias in hit["aliases"]
            }
        )

        if selected_aliases != sorted(ALIASES):
            blockers.append(
                "top_alias_producer_does_not_reference_both_aliases"
            )

        if not selected["reachable_from_main"]:
            blockers.append(
                "top_alias_producer_not_reachable_from_main"
            )

        if len(producers) > 1:
            if producers[1]["score"] == selected["score"]:
                blockers.append(
                    "top_alias_producer_score_tied"
                )

    ready = not blockers

    decision = (
        "V1291_NONCANONICAL_SURFACE_ALIAS_PRODUCER_EXACTLY_BOUND"
        if ready
        else "V1291_ALIAS_PRODUCER_BINDING_BLOCKED"
    )

    next_gate = (
        "PATCH_ONLY_BOUND_ALIAS_PRODUCER_TO_CANONICAL_SURFACE_SEMANTICS"
        if ready
        else "RECONCILE_ONLY_REPORTED_ALIAS_PRODUCER_BINDING_BLOCKER"
    )

    result = {
        "artifact_type": (
            "signalforge_v1291_alias_producer_binding"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "selected_runner": str(runner),
        "alias_fields": list(ALIASES),
        "alias_producer_candidate_count":
            len(producers),
        "selected_alias_producer": selected,
        "ranked_alias_producer_candidates":
            producers,
        "local_call_graph": {
            key: sorted(value)
            for key, value in graph.items()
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
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    out_path = (
        out_dir
        / "v1291_alias_producer_binding_v1308.json"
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

    print("--- v1291 alias-producer binding v1.0.308 ---")
    print(f"repository root:              {repo}")
    print(f"selected runner:              {runner}")
    print("Greek reads:                  NO")
    print("surface replay:               NO")
    print("target regeneration:          NO")
    print("Forecast replay:              NO")
    print()

    print("--- alias producer candidates ---")
    print(
        f"candidate_count:              "
        f"{len(producers)}"
    )

    for i, rec in enumerate(
        producers[:20],
        start=1,
    ):
        aliases = sorted(
            {
                alias
                for hit in rec["alias_hits"]
                for alias in hit["aliases"]
            }
        )

        print(
            f"{i:02d}. {rec['function']} "
            f"line={rec['lineno']} "
            f"score={rec['score']} "
            f"aliases={aliases} "
            f"reachable={rec['reachable_from_main']}"
        )

        if rec["main_call_path"]:
            print(
                "    path="
                + " -> ".join(
                    rec["main_call_path"]
                )
            )

        print(
            f"    reasons={rec['reasons']}"
        )

        for hit in rec["alias_hits"][:8]:
            one_line = " ".join(
                hit["source"].split()
            )
            print(
                f"    hit line {hit['lineno']} "
                f"{hit['type']}: "
                f"{one_line[:400]}"
            )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(
        "decision:                     "
        f"{decision}"
    )

    if selected:
        print(
            "selected_alias_producer:      "
            f"{selected['function']}"
        )
        print(
            "selected_producer_line_range: "
            f"{selected['lineno']}-{selected['end_lineno']}"
        )
        print(
            "selected_producer_call_path:  "
            f"{selected['main_call_path']}"
        )

    print(
        f"blocker_count:                "
        f"{len(blockers)}"
    )

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(
        "next_gate:                    "
        f"{next_gate}"
    )
    print(f"evidence:                     {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
