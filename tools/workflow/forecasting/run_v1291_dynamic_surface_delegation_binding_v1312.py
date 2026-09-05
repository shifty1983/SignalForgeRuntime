
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.312"

V1310_REL = Path(
    "artifacts/current_run/"
    "04_v1291_runner_to_surface_semantic_lineage_v1310/"
    "v1291_runner_to_surface_semantic_lineage_v1310.json"
)
V1311_REL = Path(
    "artifacts/current_run/"
    "04_v1291_intermediate_surface_helper_binding_v1311/"
    "v1291_intermediate_surface_helper_binding_v1311.json"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1291_dynamic_surface_delegation_binding_v1312"
)

TARGET_FN = "materialize_symbol_surface"
DYNAMIC_CALL_TOKENS = (
    "spec_from_file_location",
    "module_from_spec",
    "exec_module",
    "import_module",
    "run_path",
    "run_module",
    "subprocess",
    "popen",
    "check_call",
    "check_output",
    "run(",
    "exec(",
    "eval(",
    "compile(",
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="ignore")


def seg(text: str, node: ast.AST) -> str:
    return ast.get_source_segment(text, node) or ""


def exact_target_sources(repo: Path) -> list[Path]:
    out = []
    for root in (repo / "tools", repo / "src"):
        if not root.exists():
            continue
        for path in root.rglob("*.py"):
            try:
                text = read_text(path)
            except Exception:
                continue
            if f"def {TARGET_FN}" in text:
                out.append(path.resolve())
    return sorted(set(out))


def dynamic_calls(text: str, tree: ast.Module) -> list[dict[str, Any]]:
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        try:
            func = ast.unparse(node.func)
        except Exception:
            func = ""

        src = seg(text, node)
        low = (func + " " + src).lower()

        if any(token in low for token in (
            "spec_from_file_location",
            "module_from_spec",
            "exec_module",
            "import_module",
            "run_path",
            "run_module",
            "subprocess",
            "popen",
            "check_call",
            "check_output",
            "exec(",
            "eval(",
            "compile(",
        )):
            out.append({
                "lineno": node.lineno,
                "end_lineno": getattr(node, "end_lineno", node.lineno),
                "func": func,
                "args": [ast.unparse(a) for a in node.args],
                "keywords": {
                    kw.arg if kw.arg is not None else "**":
                        ast.unparse(kw.value)
                    for kw in node.keywords
                },
                "source": src,
            })
    return out


def path_assignments(text: str, tree: ast.Module) -> list[dict[str, Any]]:
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        src = seg(text, node)
        low = src.lower()
        if (
            ".py" in low
            or "materialize_symbol_surface" in low
            or "physical_surface" in low
            or "surface" in low and any(
                token in low
                for token in ("path", "script", "module", "source", "helper")
            )
        ):
            out.append({
                "lineno": getattr(node, "lineno", None),
                "end_lineno": getattr(node, "end_lineno", None),
                "source": src,
            })
    return out


def relevant_string_literals(text: str, tree: ast.Module) -> list[dict[str, Any]]:
    out = []
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
        ):
            continue
        s = node.value
        low = s.lower()
        if (
            ".py" in low
            or "materialize_symbol_surface" in low
            or "physical_surface" in low
            or "surface" in low
            or "v1193" in low
        ):
            out.append({
                "lineno": getattr(node, "lineno", None),
                "value": s,
            })
    return out


def function_owner(tree: ast.Module, lineno: int) -> str | None:
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        if node.lineno <= lineno <= node.end_lineno:
            return node.name
    return None


def candidate_relationships(
    runner_text: str,
    runner_tree: ast.Module,
    target_sources: list[Path],
    dyn_calls: list[dict[str, Any]],
    assignments: list[dict[str, Any]],
    literals: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    records = []

    target_tokens = []
    for path in target_sources:
        target_tokens.extend([
            path.name.lower(),
            path.stem.lower(),
            str(path).replace("\\", "/").lower(),
        ])

    for rec in dyn_calls:
        low = rec["source"].replace("\\", "/").lower()
        matched = sorted({
            token
            for token in target_tokens
            if token and token in low
        })
        records.append({
            "kind": "dynamic_call",
            "lineno": rec["lineno"],
            "owner_function": function_owner(
                runner_tree, rec["lineno"]
            ),
            "matched_target_tokens": matched,
            "record": rec,
        })

    for rec in assignments:
        low = rec["source"].replace("\\", "/").lower()
        matched = sorted({
            token
            for token in target_tokens
            if token and token in low
        })
        records.append({
            "kind": "path_assignment",
            "lineno": rec["lineno"],
            "owner_function": function_owner(
                runner_tree, rec["lineno"]
            ),
            "matched_target_tokens": matched,
            "record": rec,
        })

    for rec in literals:
        low = rec["value"].replace("\\", "/").lower()
        matched = sorted({
            token
            for token in target_tokens
            if token and token in low
        })
        records.append({
            "kind": "string_literal",
            "lineno": rec["lineno"],
            "owner_function": (
                function_owner(runner_tree, rec["lineno"])
                if rec["lineno"] else None
            ),
            "matched_target_tokens": matched,
            "record": rec,
        })

    return records


def score_record(rec: dict[str, Any]) -> tuple[int, list[str]]:
    score = 0
    reasons = []

    matched = rec["matched_target_tokens"]
    if matched:
        score += 100
        reasons.append("matches_exact_materialize_source_path_or_name")

    if rec["kind"] == "dynamic_call":
        score += 40
        reasons.append("dynamic_execution_call")

        func = rec["record"]["func"].lower()
        if "spec_from_file_location" in func:
            score += 30
            reasons.append("dynamic_module_source_binding")
        if "exec_module" in func:
            score += 25
            reasons.append("dynamic_module_execution")
        if "run_path" in func or "subprocess" in func or "popen" in func:
            score += 25
            reasons.append("external_script_execution")
        if func in ("exec", "eval", "compile"):
            score += 20
            reasons.append("generated_source_execution")

    elif rec["kind"] == "path_assignment":
        score += 20
        reasons.append("dynamic_path_binding_candidate")

    elif rec["kind"] == "string_literal":
        score += 5

    if rec["owner_function"] == "main":
        score += 15
        reasons.append("owned_by_main")

    return score, reasons


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    p1310 = repo / V1310_REL
    p1311 = repo / V1311_REL

    for label, path in (
        ("v1310 evidence", p1310),
        ("v1311 evidence", p1311),
    ):
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    e1310 = read_json(p1310)
    e1311 = read_json(p1311)

    if (
        e1310.get("relationship")
        != "RUNNER_REACHES_V1193_SEMANTICS_THROUGH_OTHER_HELPER"
    ):
        raise RuntimeError(
            "v1310 does not authorize intermediate dynamic-delegation trace"
        )

    if (
        e1311.get("decision")
        != "V1291_INTERMEDIATE_SURFACE_HELPER_BINDING_BLOCKED"
    ):
        raise RuntimeError(
            "v1311 is not the expected blocked import-helper result"
        )

    runner = Path(e1310["runner"]).resolve()
    if not runner.is_file():
        raise RuntimeError(f"runner missing: {runner}")

    text = read_text(runner)
    tree = ast.parse(text, filename=str(runner))

    targets = exact_target_sources(repo)
    dyn = dynamic_calls(text, tree)
    assigns = path_assignments(text, tree)
    literals = relevant_string_literals(text, tree)

    relationships = candidate_relationships(
        text, tree, targets, dyn, assigns, literals
    )

    ranked = []
    for rec in relationships:
        score, reasons = score_record(rec)
        ranked.append({
            **rec,
            "score": score,
            "reasons": reasons,
        })

    ranked.sort(
        key=lambda r: (
            -r["score"],
            r["lineno"] or 0,
            r["kind"],
        )
    )

    blockers = []

    if not dyn:
        blockers.append(
            "no_dynamic_execution_calls_found_in_v1291_runner"
        )

    selected = ranked[0] if ranked else None

    if selected is None:
        blockers.append(
            "no_dynamic_surface_delegation_candidate"
        )
    else:
        if selected["kind"] != "dynamic_call":
            blockers.append(
                "top_candidate_is_not_dynamic_execution_call"
            )

        if len(ranked) > 1 and ranked[1]["score"] == selected["score"]:
            blockers.append(
                "top_dynamic_delegation_score_tied"
            )

    ready = not blockers

    decision = (
        "V1291_DYNAMIC_SURFACE_DELEGATION_EXACTLY_BOUND"
        if ready
        else "V1291_DYNAMIC_SURFACE_DELEGATION_BINDING_BLOCKED"
    )

    next_gate = (
        "TRACE_SELECTED_DYNAMIC_DELEGATION_TARGET_AND_PATCH_EXACT_SURFACE_SEMANTIC_SEAM"
        if ready
        else "RECONCILE_ONLY_REPORTED_DYNAMIC_DELEGATION_BLOCKER"
    )

    result = {
        "artifact_type":
            "signalforge_v1291_dynamic_surface_delegation_binding",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "runner": str(runner),
        "materialize_symbol_surface_sources": [
            str(p) for p in targets
        ],
        "dynamic_call_count": len(dyn),
        "dynamic_calls": dyn,
        "path_assignment_count": len(assigns),
        "path_assignments": assigns,
        "relevant_string_literal_count": len(literals),
        "relevant_string_literals": literals,
        "ranked_dynamic_delegation_candidates": ranked,
        "selected_dynamic_delegation": selected,
        "greek_reads": False,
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
        / "v1291_dynamic_surface_delegation_binding_v1312.json"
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

    print("--- v1291 dynamic surface-delegation binding v1.0.312 ---")
    print(f"repository root:              {repo}")
    print(f"runner:                       {runner}")
    print("Greek reads:                  NO")
    print("surface replay:               NO")
    print("target regeneration:          NO")
    print("Forecast replay:              NO")
    print()
    print("--- dynamic calls ---")
    print(f"dynamic_call_count:           {len(dyn)}")
    for rec in dyn[:40]:
        print(
            f"  line {rec['lineno']}: "
            f"{rec['func']} "
            f"args={rec['args']}"
        )
        one = " ".join(rec["source"].split())
        print(f"    {one[:500]}")
    print()
    print("--- ranked delegation candidates ---")
    for i, rec in enumerate(ranked[:30], start=1):
        print(
            f"{i:02d}. score={rec['score']} "
            f"kind={rec['kind']} "
            f"line={rec['lineno']} "
            f"owner={rec['owner_function']} "
            f"matched={rec['matched_target_tokens']}"
        )
        print(f"    reasons={rec['reasons']}")
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    if selected:
        print(
            "selected_dynamic_delegation:  "
            f"{selected['kind']} "
            f"line={selected['lineno']} "
            f"owner={selected['owner_function']}"
        )
        print(
            "selected_delegation_score:    "
            f"{selected['score']}"
        )
        print(
            "selected_matched_targets:     "
            f"{selected['matched_target_tokens']}"
        )
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
