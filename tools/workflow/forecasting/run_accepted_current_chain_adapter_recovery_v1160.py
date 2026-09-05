
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.160"

V159_CONTEXTS_REL = Path(
    "artifacts/current_run/04_exact_option_authority_mapping_recovery_v1159/"
    "accepted_current_chain_source_contexts_v1159.json"
)
V159_AST_REL = Path(
    "artifacts/current_run/04_exact_option_authority_mapping_recovery_v1159/"
    "accepted_current_chain_mapping_ast_v1159.json"
)
V159_SUMMARY_REL = Path(
    "artifacts/current_run/04_exact_option_authority_mapping_recovery_v1159/"
    "exact_option_authority_mapping_summary_v1159.json"
)
WORKFLOW_STATUS_REL = Path("workflow/current/signalforge_current_stage_status.json")

OUT_DIR_REL = Path(
    "artifacts/current_run/04_accepted_current_chain_adapter_recovery_v1160"
)

AUTHORITY_TOKENS = (
    "thetadata_option_normalized_authority_v1576",
    "option_normalized_authority",
)
CURRENT_CHAIN_TOKENS = (
    "current_option_chain",
    "current option chain",
    "20260827",
    "v1120",
)

ADAPTER_WORDS = (
    "load", "read", "iter", "scan", "adapt", "normalize",
    "materialize", "build", "merge", "join", "chain", "option",
)
DATE_WORDS = (
    "decision_date", "as_of", "as_of_date", "quote_date",
    "trade_date", "date",
)
OUTPUT_WORDS = (
    "symbol", "expiration", "strike", "option_type", "right",
    "bid", "ask", "delta", "implied_volatility", "open_interest",
)

SEARCH_ROOTS = (
    Path("tools/workflow"),
    Path("src/signalforge"),
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0
MAX_SOURCE_BYTES = 5_000_000


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def norm(v: Any) -> str:
    return str(v).strip().lower().replace("-", "_").replace(" ", "_")


def load_referenced_python_files(
    repo: Path,
    contexts: list[dict[str, Any]],
    ast_events: list[dict[str, Any]],
) -> list[Path]:
    rels = []
    seen = set()

    for rec in contexts + ast_events:
        rel = rec.get("relative")
        if not rel:
            continue
        rel = str(rel).replace("\\", "/")
        if not rel.lower().endswith(".py"):
            continue
        if rel.lower() in seen:
            continue
        seen.add(rel.lower())
        p = repo / rel
        if p.is_file():
            rels.append(p)

    # The v159 evidence may have truncated contexts before the true materializer
    # file. Add only source files explicitly containing BOTH authority and
    # current-chain vocabulary.
    for root_rel in SEARCH_ROOTS:
        root = repo / root_rel
        if not root.exists():
            continue
        for p in root.rglob("*.py"):
            try:
                if p.stat().st_size > MAX_SOURCE_BYTES:
                    continue
                text = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue

            low = text.lower()
            if not any(t.lower() in low for t in AUTHORITY_TOKENS):
                continue
            if not any(t.lower() in low for t in CURRENT_CHAIN_TOKENS):
                continue

            rel = str(p.relative_to(repo)).replace("\\", "/")
            if rel.lower() in seen:
                continue
            seen.add(rel.lower())
            rels.append(p)

    return rels


def function_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, Any]:
    args = []

    all_pos = list(node.args.posonlyargs) + list(node.args.args)
    defaults = [None] * (len(all_pos) - len(node.args.defaults)) + list(node.args.defaults)

    for arg, default in zip(all_pos, defaults):
        try:
            default_src = ast.unparse(default) if default is not None else None
        except Exception:
            default_src = None
        args.append({
            "name": arg.arg,
            "kind": "positional",
            "default": default_src,
        })

    if node.args.vararg:
        args.append({
            "name": node.args.vararg.arg,
            "kind": "vararg",
            "default": None,
        })

    for arg, default in zip(node.args.kwonlyargs, node.args.kw_defaults):
        try:
            default_src = ast.unparse(default) if default is not None else None
        except Exception:
            default_src = None
        args.append({
            "name": arg.arg,
            "kind": "keyword_only",
            "default": default_src,
        })

    if node.args.kwarg:
        args.append({
            "name": node.args.kwarg.arg,
            "kind": "kwarg",
            "default": None,
        })

    return {
        "name": node.name,
        "async": isinstance(node, ast.AsyncFunctionDef),
        "arguments": args,
    }


def calls_in_function(node: ast.AST) -> list[dict[str, Any]]:
    rows = []
    for x in ast.walk(node):
        if not isinstance(x, ast.Call):
            continue
        try:
            src = ast.unparse(x)
        except Exception:
            src = "<unparse_failed>"

        if isinstance(x.func, ast.Name):
            callee = x.func.id
        elif isinstance(x.func, ast.Attribute):
            try:
                callee = ast.unparse(x.func)
            except Exception:
                callee = x.func.attr
        else:
            callee = None

        rows.append({
            "callee": callee,
            "line_number": getattr(x, "lineno", None),
            "source": src[:4000],
        })
    return rows


def string_literals(node: ast.AST) -> list[str]:
    vals = []
    seen = set()
    for x in ast.walk(node):
        if isinstance(x, ast.Constant) and isinstance(x.value, str):
            s = x.value
            if s in seen:
                continue
            seen.add(s)
            vals.append(s)
    return vals


def dict_output_keys(node: ast.AST) -> list[str]:
    keys = []
    seen = set()

    for x in ast.walk(node):
        if not isinstance(x, ast.Dict):
            continue
        for k in x.keys:
            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                val = k.value
                if val in seen:
                    continue
                seen.add(val)
                keys.append(val)

    return keys


def argparse_options(tree: ast.AST) -> list[dict[str, Any]]:
    rows = []

    for x in ast.walk(tree):
        if not isinstance(x, ast.Call):
            continue

        func_name = None
        if isinstance(x.func, ast.Attribute):
            func_name = x.func.attr
        elif isinstance(x.func, ast.Name):
            func_name = x.func.id

        if func_name != "add_argument":
            continue

        option_strings = []
        for arg in x.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                option_strings.append(arg.value)

        keywords = {}
        for kw in x.keywords:
            try:
                keywords[kw.arg] = ast.unparse(kw.value)
            except Exception:
                keywords[kw.arg] = None

        rows.append({
            "line_number": getattr(x, "lineno", None),
            "options": option_strings,
            "keywords": keywords,
        })

    return rows


def score_function(
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
    source_text: str,
) -> tuple[int, list[str]]:
    try:
        src = ast.get_source_segment(source_text, fn) or ast.unparse(fn)
    except Exception:
        src = ""

    low = src.lower()
    name = fn.name.lower()
    score = 0
    reasons = []

    if any(tok.lower() in low for tok in AUTHORITY_TOKENS):
        score += 100
        reasons.append("references_normalized_option_authority")

    if any(tok.lower() in low for tok in CURRENT_CHAIN_TOKENS):
        score += 70
        reasons.append("references_current_option_chain")

    word_hits = [w for w in ADAPTER_WORDS if w in name]
    if word_hits:
        score += min(40, 10 * len(word_hits))
        reasons.append("adapter_like_function_name:" + ",".join(word_hits))

    args = [a.arg.lower() for a in list(fn.args.args) + list(fn.args.kwonlyargs)]
    date_hits = [a for a in args if any(dw in a for dw in DATE_WORDS)]
    if date_hits:
        score += 30
        reasons.append("date_parameter:" + ",".join(date_hits))

    literals = [x.lower() for x in string_literals(fn)]
    output_hits = sorted({
        word for word in OUTPUT_WORDS
        if any(word in lit for lit in literals)
    })
    if len(output_hits) >= 4:
        score += 40
        reasons.append("option_contract_output_vocabulary:" + ",".join(output_hits[:10]))

    return score, reasons


def analyze_file(repo: Path, path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8", errors="ignore")
    tree = ast.parse(text, filename=str(path))

    functions = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue

        score, reasons = score_function(node, text)

        calls = calls_in_function(node)
        literals = string_literals(node)
        output_keys = dict_output_keys(node)

        function_rec = {
            "function": node.name,
            "line_number": getattr(node, "lineno", None),
            "end_line_number": getattr(node, "end_lineno", None),
            "signature": function_signature(node),
            "score": score,
            "reasons": reasons,
            "date_argument_names": [
                a["name"]
                for a in function_signature(node)["arguments"]
                if any(dw in a["name"].lower() for dw in DATE_WORDS)
            ],
            "calls": calls,
            "output_dict_keys": output_keys,
            "relevant_string_literals": [
                s for s in literals
                if (
                    any(tok.lower() in s.lower() for tok in AUTHORITY_TOKENS)
                    or any(tok.lower() in s.lower() for tok in CURRENT_CHAIN_TOKENS)
                    or any(w.lower() in s.lower() for w in OUTPUT_WORDS)
                )
            ][:100],
        }
        functions.append(function_rec)

    options = argparse_options(tree)

    relative = str(path.relative_to(repo)).replace("\\", "/")

    date_cli_options = []
    for rec in options:
        opts = rec.get("options") or []
        if any(any(dw.replace("_", "-") in opt.lower() for dw in DATE_WORDS) for opt in opts):
            date_cli_options.append(rec)

    return {
        "relative": relative,
        "size_bytes": path.stat().st_size,
        "functions": sorted(
            functions,
            key=lambda x: (-x["score"], x["line_number"] or 10**9),
        ),
        "argparse_options": options,
        "date_cli_options": date_cli_options,
    }


def build_local_call_graph(report: dict[str, Any]) -> dict[str, list[str]]:
    local = {f["function"] for f in report["functions"]}
    graph = {}

    for fn in report["functions"]:
        called = []
        for call in fn.get("calls") or []:
            callee = call.get("callee")
            if not callee:
                continue
            terminal = callee.split(".")[-1]
            if terminal in local:
                called.append(terminal)
        graph[fn["function"]] = sorted(set(called))

    return graph


def root_to_candidate_paths(
    report: dict[str, Any],
    candidates: set[str],
) -> list[dict[str, Any]]:
    graph = build_local_call_graph(report)

    roots = []
    for fn in report["functions"]:
        if fn["function"] in {"main", "run"} or fn["function"].startswith("main_"):
            roots.append(fn["function"])

    if not roots:
        # Functions not called by any other local function are roots.
        called = {c for vals in graph.values() for c in vals}
        roots = [fn for fn in graph if fn not in called]

    paths = []

    for root in roots:
        queue = [(root, [root])]
        seen = set()

        while queue:
            cur, path = queue.pop(0)
            if (cur, tuple(path)) in seen:
                continue
            seen.add((cur, tuple(path)))

            if cur in candidates:
                paths.append({
                    "root": root,
                    "candidate": cur,
                    "path": path,
                })

            if len(path) >= 10:
                continue

            for nxt in graph.get(cur, []):
                if nxt in path:
                    continue
                queue.append((nxt, path + [nxt]))

    return paths


def candidate_summary(reports: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []

    for report in reports:
        for fn in report["functions"]:
            if fn["score"] <= 0:
                continue

            output_keys = {norm(x) for x in fn.get("output_dict_keys") or []}
            output_coverage = sorted({
                word for word in OUTPUT_WORDS
                if norm(word) in output_keys
            })

            rows.append({
                "relative": report["relative"],
                "function": fn["function"],
                "line_number": fn["line_number"],
                "score": fn["score"],
                "reasons": fn["reasons"],
                "signature": fn["signature"],
                "date_argument_names": fn["date_argument_names"],
                "output_contract_coverage": output_coverage,
                "date_cli_options": report["date_cli_options"],
            })

    rows.sort(
        key=lambda x: (
            -x["score"],
            -len(x["output_contract_coverage"]),
            x["relative"],
            x["line_number"] or 10**9,
        )
    )
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "v159_contexts": repo / V159_CONTEXTS_REL,
        "v159_ast": repo / V159_AST_REL,
        "v159_summary": repo / V159_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }
    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    v159 = read_json(required["v159_summary"])
    if v159.get("next_gate") != "USE_ACCEPTED_CURRENT_CHAIN_MATERIALIZER_AS_SURFACE_DATA_ADAPTER":
        raise RuntimeError(
            "v1.0.159 did not authorize switching to the accepted current-chain materializer"
        )

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j_structure_valuation")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    contexts = read_json(required["v159_contexts"])
    ast_events = read_json(required["v159_ast"])

    paths = load_referenced_python_files(repo, contexts, ast_events)
    if not paths:
        raise RuntimeError("no accepted current-chain Python producer sources recovered")

    reports = []
    parse_failures = []

    for path in paths:
        try:
            reports.append(analyze_file(repo, path))
        except Exception as exc:
            parse_failures.append({
                "relative": str(path.relative_to(repo)).replace("\\", "/"),
                "error": f"{type(exc).__name__}: {exc}",
            })

    candidates = candidate_summary(reports)

    # Unique high-confidence adapter candidate.
    high = [
        c for c in candidates
        if c["score"] >= 100
    ]

    top = high[0] if high else (candidates[0] if candidates else None)
    unique = False

    if top is not None:
        second_score = high[1]["score"] if len(high) > 1 else None
        if second_score is None or top["score"] > second_score:
            unique = True
        elif len(top["output_contract_coverage"]) > (
            len(high[1]["output_contract_coverage"]) if len(high) > 1 else -1
        ):
            unique = True

    historical_date_proven = bool(
        top
        and (
            top["date_argument_names"]
            or top["date_cli_options"]
        )
    )

    selected_paths = []
    if top:
        report = next(r for r in reports if r["relative"] == top["relative"])
        selected_paths = root_to_candidate_paths(
            report,
            {top["function"]},
        )

    print("--- accepted current-chain materializer adapter recovery v1.0.160 ---")
    print("v1.0.159 directive:          reuse accepted materializer")
    print("source execution:            NO")
    print("dynamic import:              NO")
    print("source search scope:         v1.0.159 referenced producer sources")
    print("goal:                        recover callable adapter + historical-date binding")
    print("Forecast mutation:           NO")
    print("Construction mutation:       NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- producer source inventory ---")
    print(f"Python sources analyzed:      {len(reports)}")
    print(f"parse failures:               {len(parse_failures)}")
    for report in reports:
        top_fn = report["functions"][0] if report["functions"] else None
        print(
            f"{report['relative']}: functions={len(report['functions'])} "
            f"date_cli_options={len(report['date_cli_options'])} "
            f"top={top_fn['function'] if top_fn else None} "
            f"score={top_fn['score'] if top_fn else None}"
        )
    print()

    print("--- adapter candidates ---")
    for c in candidates[:30]:
        print(
            f"{c['relative']}:{c['line_number']}::{c['function']} "
            f"score={c['score']}"
        )
        print(f"  reasons: {c['reasons']}")
        print(f"  signature: {json.dumps(c['signature'], sort_keys=True)}")
        print(f"  date args: {c['date_argument_names']}")
        print(f"  output fields: {c['output_contract_coverage']}")
        if c["date_cli_options"]:
            print(f"  date CLI: {json.dumps(c['date_cli_options'], sort_keys=True)}")
    print()

    if top:
        print("--- selected adapter candidate ---")
        print(f"source:                       {top['relative']}")
        print(f"function:                     {top['function']}")
        print(f"line:                         {top['line_number']}")
        print(f"score:                        {top['score']}")
        print(f"unique:                       {unique}")
        print(f"historical date proven:       {historical_date_proven}")
        print(f"date arguments:               {top['date_argument_names']}")
        print(f"output fields:                {top['output_contract_coverage']}")
        print(f"root-to-adapter paths:        {len(selected_paths)}")
        for p in selected_paths[:20]:
            print(f"  {p['path']}")
        print()

    blockers = []

    if top is None:
        blockers.append("no_current_chain_adapter_candidate")
    elif not unique:
        blockers.append("current_chain_adapter_candidate_not_unique")

    if top is not None and unique and not historical_date_proven:
        # Not fatal to adapter recovery, but it blocks immediate historical canary.
        decision = "CURRENT_CHAIN_ADAPTER_RECOVERED_HISTORICAL_DATE_BINDING_NOT_PROVEN"
        next_gate = "RECOVER_ACCEPTED_MATERIALIZER_DATE_BINDING_OR_INTERNAL_LOADER_CALL"
        ready = True
    elif top is not None and unique and historical_date_proven:
        decision = "ACCEPTED_CURRENT_CHAIN_ADAPTER_HISTORICAL_DRIVE_PATH_RECOVERED"
        next_gate = "RUN_BOUNDED_HISTORICAL_SURFACE_ADAPTER_CANARY"
        ready = True
    else:
        decision = "ACCEPTED_CURRENT_CHAIN_ADAPTER_RECOVERY_INCOMPLETE"
        next_gate = "DISAMBIGUATE_CURRENT_CHAIN_MATERIALIZER_ENTRYPOINT"
        ready = False

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    report_path = out_dir / "accepted_current_chain_source_analysis_v1160.json"
    report_path.write_text(
        json.dumps(
            {
                "reports": reports,
                "parse_failures": parse_failures,
            },
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    candidate_path = out_dir / "accepted_current_chain_adapter_candidates_v1160.json"
    candidate_path.write_text(
        json.dumps(
            {
                "candidates": candidates,
                "selected": top,
                "selected_unique": unique,
                "historical_date_proven": historical_date_proven,
                "root_to_selected_paths": selected_paths,
            },
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_accepted_current_chain_adapter_recovery_contract",
        "runtime_version": VERSION,
        "source_execution_used": False,
        "dynamic_import_used": False,
        "selected_adapter": top,
        "selected_unique": unique,
        "historical_date_binding_proven": historical_date_proven,
        "root_to_selected_paths": selected_paths,
        "forecast_mutated": False,
        "construction_mutated": False,
        "valuation_rerun": False,
        "strategy_family_eligibility_used": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "accepted_current_chain_adapter_contract_v1160.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_accepted_current_chain_adapter_recovery_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "python_source_count": len(reports),
        "adapter_candidate_count": len(candidates),
        "selected_adapter": top,
        "selected_unique": unique,
        "historical_date_binding_proven": historical_date_proven,
        "warning_count": 0,
        "warnings": [],
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "source_analysis": str(report_path),
        "candidate_evidence": str(candidate_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "accepted_current_chain_adapter_summary_v1160.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"adapter_candidate_count:      {len(candidates)}")
    print(f"selected_source:              {top['relative'] if top else None}")
    print(f"selected_function:            {top['function'] if top else None}")
    print(f"selected_unique:              {unique}")
    print(f"historical_date_binding:      {historical_date_proven}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {next_gate}")
    print(f"candidate evidence:            {candidate_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
