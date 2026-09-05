
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.278"

TARGETS = {
    "v1193": Path(
        "tools/workflow/forecasting/"
        "run_physical_surface_observation_materializer_v1193.py"
    ),
    "v1195": Path(
        "tools/workflow/forecasting/"
        "run_date_range_historical_surface_panel_v1195.py"
    ),
    "v1220": Path(
        "tools/workflow/forecasting/"
        "run_full_physical_surface_targets_v1220.py"
    ),
}

OUT_DIR_REL = Path(
    "artifacts/current_run/"
    "04_physical_surface_rebuild_callable_contract_binding_v1278"
)

INTERESTING_FN_RE = re.compile(
    r"(main|surface|material|target|forward|expiry|delta|atm|skew|term|"
    r"load|merge|chain|calendar|date|observation|build)",
    re.IGNORECASE,
)

INTERESTING_TEXT_RE = re.compile(
    r"(historical_physical_surface|physical_surface|forward_target|target_found|"
    r"surface_ready|atm|skew|term|delta_error|dte|expiry|expiration|"
    r"option_chain|normalized|v1192|v1193|v1195|v1220)",
    re.IGNORECASE,
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(1024 * 1024)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def safe_unparse(node: ast.AST | None) -> str | None:
    if node is None:
        return None
    try:
        return ast.unparse(node)
    except Exception:
        return None


def literal_or_source(node: ast.AST | None) -> Any:
    if node is None:
        return None
    try:
        return ast.literal_eval(node)
    except Exception:
        return safe_unparse(node)


def json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            str(k): json_safe(v)
            for k, v in value.items()
        }

    if isinstance(value, (list, tuple)):
        return [
            json_safe(v)
            for v in value
        ]

    if isinstance(value, set):
        return sorted(
            (json_safe(v) for v in value),
            key=lambda x: repr(x),
        )

    if isinstance(value, Path):
        return str(value)

    return value


def function_contract(node: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, Any]:
    args = []

    positional = list(node.args.posonlyargs) + list(node.args.args)
    defaults = [None] * (len(positional) - len(node.args.defaults)) + list(node.args.defaults)

    for arg, default in zip(positional, defaults):
        args.append(
            {
                "name": arg.arg,
                "kind": "positional",
                "annotation": safe_unparse(arg.annotation),
                "default": safe_unparse(default),
            }
        )

    if node.args.vararg:
        args.append(
            {
                "name": node.args.vararg.arg,
                "kind": "vararg",
                "annotation": safe_unparse(node.args.vararg.annotation),
                "default": None,
            }
        )

    for arg, default in zip(node.args.kwonlyargs, node.args.kw_defaults):
        args.append(
            {
                "name": arg.arg,
                "kind": "keyword_only",
                "annotation": safe_unparse(arg.annotation),
                "default": safe_unparse(default),
            }
        )

    if node.args.kwarg:
        args.append(
            {
                "name": node.args.kwarg.arg,
                "kind": "kwarg",
                "annotation": safe_unparse(node.args.kwarg.annotation),
                "default": None,
            }
        )

    calls = []
    returns = []
    assigned_names = set()

    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            rendered = safe_unparse(child.func)
            if rendered:
                calls.append(rendered)

        elif isinstance(child, ast.Return):
            rendered = safe_unparse(child.value)
            if rendered is not None:
                returns.append(rendered)

        elif isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
            assigned_names.add(child.id)

    return {
        "name": node.name,
        "lineno": node.lineno,
        "end_lineno": getattr(node, "end_lineno", None),
        "args": args,
        "returns_annotation": safe_unparse(node.returns),
        "calls": sorted(set(calls)),
        "assigned_names": sorted(assigned_names),
        "return_expressions": returns[:50],
        "docstring": ast.get_docstring(node),
    }


def argparse_contract(tree: ast.AST) -> list[dict[str, Any]]:
    out = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        func = node.func
        if not (
            isinstance(func, ast.Attribute)
            and func.attr == "add_argument"
        ):
            continue

        positional = [literal_or_source(arg) for arg in node.args]
        kwargs = {
            kw.arg: literal_or_source(kw.value)
            for kw in node.keywords
            if kw.arg is not None
        }

        out.append(
            {
                "lineno": getattr(node, "lineno", None),
                "positional": positional,
                "kwargs": kwargs,
            }
        )

    return sorted(out, key=lambda x: x["lineno"] or 0)


def module_assignments(tree: ast.Module) -> list[dict[str, Any]]:
    out = []

    for node in tree.body:
        targets = []
        value_node = None

        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    targets.append(target.id)
            value_node = node.value

        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name):
                targets.append(node.target.id)
            value_node = node.value

        if not targets or value_node is None:
            continue

        value_text = safe_unparse(value_node) or ""
        joined = " ".join(targets) + " " + value_text

        if INTERESTING_TEXT_RE.search(joined):
            out.append(
                {
                    "names": targets,
                    "value_text": value_text,
                    "literal_value": json_safe(literal_or_source(value_node)),
                    "lineno": getattr(node, "lineno", None),
                }
            )

    return out


def string_literals(tree: ast.AST) -> list[str]:
    vals = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value.strip()
            if text and INTERESTING_TEXT_RE.search(text):
                vals.add(text)

    return sorted(vals)


def imports(tree: ast.Module) -> list[str]:
    out = []

    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.append(alias.name)

        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            names = ",".join(
                f"{alias.name} as {alias.asname}" if alias.asname else alias.name
                for alias in node.names
            )
            out.append(f"from {module} import {names}")

    return out


def source_snippets(
    lines: list[str],
    functions: list[dict[str, Any]],
) -> dict[str, str]:
    out = {}

    for fn in functions:
        if not INTERESTING_FN_RE.search(fn["name"]):
            continue

        lo = max(0, int(fn["lineno"]) - 2)
        hi = min(
            len(lines),
            int(fn["end_lineno"] or fn["lineno"]) + 1,
        )

        cap_hi = min(hi, lo + 140)

        out[fn["name"]] = "\n".join(
            f"{idx + 1:05d}: {lines[idx]}"
            for idx in range(lo, cap_hi)
        )

    return out


def inspect_script(path: Path, repo: Path) -> dict[str, Any]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(text, filename=str(path))
    lines = text.splitlines()

    functions = [
        function_contract(node)
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]

    interesting_functions = [
        fn
        for fn in functions
        if INTERESTING_FN_RE.search(fn["name"])
    ]

    predecessor_refs = sorted(
        {
            token
            for token in (
                "v1192",
                "v1193",
                "v1194",
                "v1195",
                "v1212",
                "v1218",
                "v1220",
                "merge_symbol",
                "load_symbols",
                "surface_ready",
                "target_found",
            )
            if token.lower() in text.lower()
        }
    )

    return {
        "path": str(path),
        "relative_path": str(path.relative_to(repo)),
        "sha256": sha256_file(path),
        "size_bytes": path.stat().st_size,
        "imports": imports(tree),
        "argparse": argparse_contract(tree),
        "module_assignments": module_assignments(tree),
        "interesting_string_literals": string_literals(tree),
        "function_count": len(functions),
        "functions": functions,
        "interesting_functions": interesting_functions,
        "predecessor_refs": predecessor_refs,
        "snippets": source_snippets(lines, interesting_functions),
    }


def classify_roles(records: dict[str, dict[str, Any]]) -> dict[str, Any]:
    roles = {}

    for name, rec in records.items():
        fn_names = {fn["name"] for fn in rec["functions"]}
        strings = " ".join(rec["interesting_string_literals"]).lower()

        # v1.0.278 repair:
        # explicit default=str makes this diagnostic robust even if a future
        # AST literal contains a non-JSON-native value. module_assignments is
        # already normalized by json_safe above.
        args = json.dumps(
            rec["argparse"],
            default=str,
            sort_keys=True,
        ).lower()

        assigns = json.dumps(
            rec["module_assignments"],
            default=str,
            sort_keys=True,
        ).lower()

        whole = f"{strings} {args} {assigns}"

        roles[name] = {
            "has_main": "main" in fn_names,
            "has_surface_materializer_function": any(
                token in fn.lower()
                for fn in fn_names
                for token in ("surface", "material", "observation")
            ),
            "has_target_function": any(
                "target" in fn.lower()
                for fn in fn_names
            ),
            "mentions_forward_targets": "forward" in whole and "target" in whole,
            "mentions_surface_panel": "surface" in whole and "panel" in whole,
            "mentions_normalized_authority": "normalized" in whole,
            "mentions_v1193": "v1193" in whole,
            "mentions_v1195": "v1195" in whole,
            "mentions_v1220": "v1220" in whole,
        }

    return roles


def select_callable_plan(records: dict[str, dict[str, Any]]) -> dict[str, Any]:
    plan = {
        "surface_observation_owner": None,
        "date_range_panel_owner": None,
        "forward_target_owner": None,
        "notes": [],
    }

    v1193 = records["v1193"]
    v1195 = records["v1195"]
    v1220 = records["v1220"]

    plan["surface_observation_owner"] = {
        "script": v1193["relative_path"],
        "candidate_functions": [
            fn["name"]
            for fn in v1193["interesting_functions"]
            if any(
                token in fn["name"].lower()
                for token in (
                    "surface",
                    "material",
                    "observation",
                    "main",
                )
            )
        ],
        "cli": v1193["argparse"],
    }

    plan["date_range_panel_owner"] = {
        "script": v1195["relative_path"],
        "candidate_functions": [
            fn["name"]
            for fn in v1195["interesting_functions"]
            if any(
                token in fn["name"].lower()
                for token in (
                    "range",
                    "panel",
                    "surface",
                    "build",
                    "main",
                )
            )
        ],
        "cli": v1195["argparse"],
    }

    plan["forward_target_owner"] = {
        "script": v1220["relative_path"],
        "candidate_functions": [
            fn["name"]
            for fn in v1220["interesting_functions"]
            if any(
                token in fn["name"].lower()
                for token in (
                    "target",
                    "forward",
                    "main",
                    "process",
                    "surface",
                    "build",
                )
            )
        ],
        "cli": v1220["argparse"],
    }

    plan["notes"] = [
        "v1193 is the accepted single-date physical-surface semantics owner.",
        "v1195 owns historical date-range surface orchestration.",
        "v1220 owns full physical-surface/forward-target semantics.",
        "The next implementation should import/call accepted helpers where practical rather than duplicate ATM/skew/term formulas.",
        "If only main() exposes orchestration, reuse the existing CLI contract and validate outputs before promotion.",
    ]

    return plan


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    records = {}

    print(
        "--- physical-surface rebuild callable contract binding v1.0.278 ---"
    )
    print(f"repository root:              {repo}")
    print("v1277 repair scope:           JSON-safe reporting only")
    print("source mutation:              NO")
    print()

    for name, rel in TARGETS.items():
        path = repo / rel

        if not path.is_file():
            raise RuntimeError(
                f"missing accepted producer candidate {name}: {path}"
            )

        rec = inspect_script(path, repo)
        records[name] = rec

        print(f"--- {name} ---")
        print(f"path:                         {rec['relative_path']}")
        print(f"sha256:                       {rec['sha256']}")
        print(f"function_count:               {rec['function_count']}")
        print(
            "interesting_functions:        "
            f"{[fn['name'] for fn in rec['interesting_functions']]}"
        )
        print(f"cli_argument_count:           {len(rec['argparse'])}")
        print(f"predecessor_refs:             {rec['predecessor_refs']}")
        print()

    roles = classify_roles(records)
    plan = select_callable_plan(records)

    blockers = []

    if not records["v1193"]["functions"]:
        blockers.append("v1193_no_functions_found")
    if not records["v1195"]["functions"]:
        blockers.append("v1195_no_functions_found")
    if not records["v1220"]["functions"]:
        blockers.append("v1220_no_functions_found")

    if not plan["surface_observation_owner"]["candidate_functions"]:
        blockers.append("v1193_surface_callable_not_identified")
    if not plan["date_range_panel_owner"]["candidate_functions"]:
        blockers.append("v1195_date_range_callable_not_identified")
    if not plan["forward_target_owner"]["candidate_functions"]:
        blockers.append("v1220_forward_target_callable_not_identified")

    if not blockers:
        ready = True
        decision = "PHYSICAL_SURFACE_REBUILD_CALLABLE_CONTRACTS_BOUND"
        conclusion = (
            "The accepted v1193, v1195, and v1220 producer implementations "
            "are structurally bound. The prior v1277 failure was diagnostic "
            "JSON serialization only and did not invalidate any producer binding."
        )
        next_gate = (
            "IMPLEMENT_FRESH_NORMALIZED_AUTHORITY_PHYSICAL_SURFACE_AND_TARGET_REBUILD"
        )
    else:
        ready = False
        decision = "PHYSICAL_SURFACE_REBUILD_CALLABLE_CONTRACT_BINDING_BLOCKED"
        conclusion = (
            "Only the reported callable-binding blocker remains. Reconcile it "
            "before implementing the rebuild."
        )
        next_gate = "RECONCILE_ONLY_CALLABLE_CONTRACT_BINDING_BLOCKERS"

    summary = json_safe(
        {
            "artifact_type": (
                "signalforge_physical_surface_rebuild_callable_contract_binding_summary"
            ),
            "runtime_version": VERSION,
            "is_ready": ready,
            "decision": decision,
            "roles": roles,
            "callable_plan": plan,
            "scripts": {
                name: {
                    "relative_path": rec["relative_path"],
                    "sha256": rec["sha256"],
                    "size_bytes": rec["size_bytes"],
                    "argparse": rec["argparse"],
                    "module_assignments": rec["module_assignments"],
                    "interesting_functions": rec["interesting_functions"],
                    "predecessor_refs": rec["predecessor_refs"],
                }
                for name, rec in records.items()
            },
            "blocker_count": len(blockers),
            "blockers": blockers,
            "source_mutation": False,
            "repair_from": "v1.0.277",
            "repair_scope": "JSON-safe diagnostic/report serialization only",
            "conclusion": conclusion,
            "next_gate": next_gate,
        }
    )

    evidence = json_safe(
        {
            **summary,
            "full_script_contracts": records,
        }
    )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    summary_path = (
        out_dir
        / "physical_surface_rebuild_callable_contract_binding_summary_v1278.json"
    )
    evidence_path = (
        out_dir
        / "physical_surface_rebuild_callable_contract_binding_evidence_v1278.json"
    )

    summary_path.write_text(
        json.dumps(
            summary,
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    evidence_path.write_text(
        json.dumps(
            evidence,
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")

    for name in ("v1193", "v1195", "v1220"):
        rec = records[name]
        print(
            f"{name}_functions:                "
            f"{[fn['name'] for fn in rec['interesting_functions']]}"
        )
        print(
            f"{name}_cli_args:                 "
            f"{[arg['positional'] for arg in rec['argparse']]}"
        )

    print(
        "surface_observation_owner:     "
        f"{plan['surface_observation_owner']}"
    )
    print(
        "date_range_panel_owner:        "
        f"{plan['date_range_panel_owner']}"
    )
    print(
        "forward_target_owner:          "
        f"{plan['forward_target_owner']}"
    )

    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"conclusion:                   {conclusion}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
