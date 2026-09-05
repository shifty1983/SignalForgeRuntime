
from __future__ import annotations

import argparse
import ast
import collections
import json
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.184"
TARGET_DATE = "2026-07-10"
CURRENT_DATE = "2026-08-27"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V183_EVIDENCE_REL = Path(
    "artifacts/current_run/04_load_symbols_population_source_trace_v1183/"
    "load_symbols_population_source_trace_evidence_v1183.json"
)
V183_SUMMARY_REL = Path(
    "artifacts/current_run/04_load_symbols_population_source_trace_v1183/"
    "load_symbols_population_source_trace_summary_v1183.json"
)
V180_EVIDENCE_REL = Path(
    "artifacts/current_run/04_historical_reconstructed_summary_bound_chain_canary_v1180/"
    "historical_reconstructed_summary_bound_chain_canary_evidence_v1180.json"
)
V179_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_req_summary_reconstruction_v1179/"
    "historical_req_summary_reconstruction_summary_v1179.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_load_symbols_historical_binding_repair_v1184"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

DATE_KEYS = {
    "decision_date",
    "date",
    "quote_date",
    "as_of",
    "as_of_date",
    "trade_date",
}

SYMBOL_KEYS = {
    "symbol",
    "ticker",
    "underlying",
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="ignore")


def norm_key(v: Any) -> str:
    return str(v).strip().lower().replace("-", "_").replace(" ", "_")


def node_source(text: str, node: ast.AST | None) -> str | None:
    if node is None:
        return None
    try:
        return ast.get_source_segment(text, node) or ast.unparse(node)
    except Exception:
        return None


def find_function_node(tree: ast.AST, name: str) -> ast.FunctionDef | ast.AsyncFunctionDef:
    matches = [
        n for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        and n.name == name
    ]
    if len(matches) != 1:
        raise RuntimeError(f"expected exactly one function {name}; found {len(matches)}")
    return matches[0]


def local_names(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    names = {a.arg for a in fn.args.args}
    for node in ast.walk(fn):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
    return names


def referenced_globals(
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
) -> set[str]:
    locals_ = local_names(fn)
    reads = {
        node.id
        for node in ast.walk(fn)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
    }
    builtins = {
        "str", "int", "float", "len", "set", "list", "dict", "tuple", "sorted",
        "Path", "json", "open", "range", "enumerate", "zip", "min", "max", "sum",
        "any", "all", "bool", "print", "isinstance", "Exception",
    }
    return reads - locals_ - builtins


def module_assignments(
    tree: ast.Module,
    source: str,
    names: set[str],
) -> dict[str, list[dict[str, Any]]]:
    out = {name: [] for name in names}

    for node in tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue

        targets = []
        value_node = None

        if isinstance(node, ast.Assign):
            targets = node.targets
            value_node = node.value
        else:
            targets = [node.target]
            value_node = node.value

        for target in targets:
            if isinstance(target, ast.Name) and target.id in names:
                out[target.id].append({
                    "line": getattr(node, "lineno", None),
                    "source": node_source(source, node),
                    "value_source": node_source(source, value_node),
                    "literal_value": (
                        value_node.value
                        if isinstance(value_node, ast.Constant)
                        else None
                    ),
                })

    return out


def get_key_references(
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
    source: str,
) -> list[dict[str, Any]]:
    rows = []

    for node in ast.walk(fn):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            rows.append({
                "line": getattr(node, "lineno", None),
                "key": node.args[0].value,
                "normalized_key": norm_key(node.args[0].value),
                "source": node_source(source, node),
            })

        if isinstance(node, ast.Subscript):
            sl = node.slice
            if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                rows.append({
                    "line": getattr(node, "lineno", None),
                    "key": sl.value,
                    "normalized_key": norm_key(sl.value),
                    "source": node_source(source, node),
                })

    # stable unique
    seen = set()
    deduped = []
    for rec in sorted(rows, key=lambda x: (x["line"] or 10**9, x["normalized_key"])):
        k = json.dumps(rec, sort_keys=True)
        if k in seen:
            continue
        seen.add(k)
        deduped.append(rec)
    return deduped


def inspect_jsonl(path: Path) -> dict[str, Any]:
    rows = 0
    fields = collections.Counter()
    field_nonempty = collections.Counter()
    date_counts_by_field: dict[str, collections.Counter] = {}
    symbol_values_by_field: dict[str, set[str]] = {}

    with path.open("r", encoding="utf-8-sig", errors="strict") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"{path}:{line_no}: expected JSON object")
            rows += 1

            for key, value in obj.items():
                nk = norm_key(key)
                fields[nk] += 1

                if value not in (None, ""):
                    field_nonempty[nk] += 1

                if nk in DATE_KEYS and value not in (None, ""):
                    date_counts_by_field.setdefault(nk, collections.Counter())
                    date_counts_by_field[nk][str(value)[:10]] += 1

                if nk in SYMBOL_KEYS and value not in (None, ""):
                    symbol_values_by_field.setdefault(nk, set())
                    symbol_values_by_field[nk].add(str(value).upper().strip())

    return {
        "row_count": rows,
        "fields": dict(sorted(fields.items())),
        "field_nonempty": dict(sorted(field_nonempty.items())),
        "date_counts_by_field": {
            key: dict(sorted(counter.items()))
            for key, counter in sorted(date_counts_by_field.items())
        },
        "symbol_count_by_field": {
            key: len(values)
            for key, values in sorted(symbol_values_by_field.items())
        },
    }


def recover_historical_rows(v179_summary: dict[str, Any], repo: Path) -> Path:
    evidence_path = Path(v179_summary["evidence"])
    if not evidence_path.is_absolute():
        evidence_path = repo / evidence_path
    evidence = read_json(evidence_path)

    rel = (evidence.get("historical_rows") or {}).get("relative_path")
    if not rel:
        raise RuntimeError("v1.0.179 evidence missing historical row path")

    p = repo / rel
    if not p.is_file():
        raise RuntimeError(f"historical rows missing: {p}")
    return p


def recover_current_rows_from_v180(v180: dict[str, Any], repo: Path) -> Path:
    binding = v180.get("current_search_request_binding") or {}
    selected = binding.get("selected") or {}
    resolved = selected.get("resolved")
    if not resolved:
        raise RuntimeError("v1.0.180 evidence missing current request binding path")
    p = Path(resolved)
    if not p.is_absolute():
        p = repo / p
    if not p.is_file():
        raise RuntimeError(f"current request rows missing: {p}")
    return p


def literal_value_from_assignment(rec: dict[str, Any]) -> Any:
    return rec.get("literal_value")


def classify_binding(
    global_assignments: dict[str, list[dict[str, Any]]],
    key_refs: list[dict[str, Any]],
    hist_inspection: dict[str, Any],
    current_inspection: dict[str, Any],
    v180_patch_evidence: dict[str, Any],
) -> dict[str, Any]:
    date_refs = [
        r for r in key_refs
        if r["normalized_key"] in DATE_KEYS
    ]
    symbol_refs = [
        r for r in key_refs
        if r["normalized_key"] in SYMBOL_KEYS
    ]

    globals_flat = []
    for name, rows in global_assignments.items():
        for rec in rows:
            globals_flat.append({"name": name, **rec})

    current_date_globals = [
        rec for rec in globals_flat
        if (
            isinstance(rec.get("literal_value"), str)
            and (
                CURRENT_DATE in rec["literal_value"]
                or CURRENT_DATE.replace("-", "") in rec["literal_value"]
            )
        )
    ]

    request_path_globals = [
        rec for rec in globals_flat
        if (
            isinstance(rec.get("literal_value"), str)
            and "search_request" in rec["literal_value"].lower()
            and rec["literal_value"].lower().endswith(".jsonl")
        )
    ]

    # v180 patch evidence proves which static dependencies were already rewritten.
    applied = v180_patch_evidence.get("applied_replacements") or []
    patched_reasons = [rec.get("reason") for rec in applied]

    field_mismatch = []
    for rec in date_refs:
        key = rec["normalized_key"]
        hist_target = (
            hist_inspection["date_counts_by_field"]
            .get(key, {})
            .get(TARGET_DATE, 0)
        )
        current_target = (
            current_inspection["date_counts_by_field"]
            .get(key, {})
            .get(CURRENT_DATE, 0)
        )
        if current_target > 0 and hist_target == 0:
            field_mismatch.append({
                "key": key,
                "current_matches": current_target,
                "historical_matches": hist_target,
            })

    symbol_mismatch = []
    for rec in symbol_refs:
        key = rec["normalized_key"]
        hcount = hist_inspection["symbol_count_by_field"].get(key, 0)
        ccount = current_inspection["symbol_count_by_field"].get(key, 0)
        if ccount > 0 and hcount == 0:
            symbol_mismatch.append({
                "key": key,
                "current_symbol_count": ccount,
                "historical_symbol_count": hcount,
            })

    # Determine the narrowest repair.
    if field_mismatch:
        repair = "PATCH_ONLY_LOAD_SYMBOLS_DATE_FIELD_TO_PROVEN_HISTORICAL_DATE_FIELD"
        reason = (
            "load_symbols references a date key that is populated for the accepted "
            "current request but has zero target-date matches in the genuine July 10 rows."
        )
    elif symbol_mismatch:
        repair = "PATCH_ONLY_LOAD_SYMBOLS_SYMBOL_FIELD_TO_PROVEN_HISTORICAL_SYMBOL_FIELD"
        reason = (
            "load_symbols references a symbol key populated in the current request but "
            "absent from the historical rows."
        )
    elif current_date_globals:
        repair = "PATCH_ONLY_LOAD_SYMBOLS_CURRENT_DATE_GLOBAL_TO_20260710"
        reason = (
            "load_symbols depends on a module-level current-date literal that remains "
            "current-bound."
        )
    elif request_path_globals and "historical_search_request_rows_path" not in patched_reasons:
        repair = "PATCH_ONLY_LOAD_SYMBOLS_REQUEST_PATH_GLOBAL_TO_GENUINE_20260710_ROWS"
        reason = (
            "load_symbols depends on a module-level request JSONL path that was not "
            "proven patched in v1.0.180."
        )
    else:
        repair = "PATCH_LOAD_SYMBOLS_TO_USE_BOUND_HISTORICAL_REQUEST_ROWS_AND_PROVEN_DATE_FIELD"
        reason = (
            "No field alias or remaining literal mismatch is proven. The historical "
            "rows themselves are valid, so the narrow repair is to bind load_symbols "
            "directly to the already-proven historical request rows while preserving "
            "its symbol/date extraction semantics."
        )

    return {
        "date_key_references": date_refs,
        "symbol_key_references": symbol_refs,
        "current_date_globals": current_date_globals,
        "request_path_globals": request_path_globals,
        "field_mismatch": field_mismatch,
        "symbol_mismatch": symbol_mismatch,
        "v180_patched_reasons": patched_reasons,
        "recommended_repair": repair,
        "reason": reason,
    }


def choose_historical_date_field(
    refs: list[dict[str, Any]],
    hist: dict[str, Any],
) -> str | None:
    # Prefer a referenced key if it already works.
    for rec in refs:
        key = rec["normalized_key"]
        if hist["date_counts_by_field"].get(key, {}).get(TARGET_DATE, 0) > 0:
            return key

    # Otherwise choose the unique date field that physically carries target date.
    candidates = [
        key for key, counts in hist["date_counts_by_field"].items()
        if counts.get(TARGET_DATE, 0) > 0
    ]
    if len(candidates) == 1:
        return candidates[0]
    return None


def choose_historical_symbol_field(
    refs: list[dict[str, Any]],
    hist: dict[str, Any],
) -> str | None:
    for rec in refs:
        key = rec["normalized_key"]
        if hist["symbol_count_by_field"].get(key, 0) == 123:
            return key

    candidates = [
        key for key, count in hist["symbol_count_by_field"].items()
        if count == 123
    ]
    if len(candidates) == 1:
        return candidates[0]
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "v183_evidence": repo / V183_EVIDENCE_REL,
        "v183_summary": repo / V183_SUMMARY_REL,
        "v180_evidence": repo / V180_EVIDENCE_REL,
        "v179_summary": repo / V179_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    v183 = read_json(required["v183_summary"])
    if v183.get("decision") != "LOAD_SYMBOLS_AND_EXPECTED_POPULATION_SOURCE_TRACED":
        raise RuntimeError("v1.0.183 did not establish load_symbols source trace")
    if v183.get("recommended_repair") != "REPAIR_ONLY_LOAD_SYMBOLS_HISTORICAL_FILTER_PRODUCING_ZERO":
        raise RuntimeError(
            f"unexpected v1.0.183 repair gate: {v183.get('recommended_repair')}"
        )

    v179 = read_json(required["v179_summary"])
    if v179.get("decision") != "20260710_REQ_SUMMARY_RECONSTRUCTION_PROVEN":
        raise RuntimeError("v1.0.179 reconstruction is not proven")

    v180 = read_json(required["v180_evidence"])

    hist_path = recover_historical_rows(v179, repo)
    current_path = recover_current_rows_from_v180(v180, repo)

    hist = inspect_jsonl(hist_path)
    current = inspect_jsonl(current_path)

    if hist["row_count"] != 615:
        raise RuntimeError(f"unexpected historical row count: {hist['row_count']}")

    if 123 not in hist["symbol_count_by_field"].values():
        raise RuntimeError(
            f"no historical symbol field proves 123 symbols: "
            f"{hist['symbol_count_by_field']}"
        )

    source = read_text(required["source"])
    tree = ast.parse(source, filename=str(required["source"]))
    fn = find_function_node(tree, "load_symbols")
    globals_ = referenced_globals(fn)
    assignments = module_assignments(tree, source, globals_)
    key_refs = get_key_references(fn, source)

    patch_evidence = v180.get("patch_evidence") or {}
    classification = classify_binding(
        assignments,
        key_refs,
        hist,
        current,
        patch_evidence,
    )

    chosen_date_field = choose_historical_date_field(
        classification["date_key_references"],
        hist,
    )
    chosen_symbol_field = choose_historical_symbol_field(
        classification["symbol_key_references"],
        hist,
    )

    if chosen_date_field is None:
        raise RuntimeError(
            "could not uniquely prove historical date field carrying 2026-07-10"
        )
    if chosen_symbol_field is None:
        raise RuntimeError(
            "could not uniquely prove historical symbol field carrying 123 symbols"
        )

    print("--- load_symbols historical binding repair proof v1.0.184 ---")
    print(f"target date:                  {TARGET_DATE}")
    print(f"historical rows:              {hist_path}")
    print(f"historical row count:         {hist['row_count']}")
    print(f"historical symbol fields:     {hist['symbol_count_by_field']}")
    print(f"historical date fields:       {hist['date_counts_by_field']}")
    print(f"current rows:                 {current_path}")
    print(f"current symbol fields:        {current['symbol_count_by_field']}")
    print(f"current date fields:          {current['date_counts_by_field']}")
    print("new Stage 04a run:            NO")
    print("accepted source mutation:     NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- exact load_symbols source ---")
    print(node_source(source, fn))
    print()

    print("--- load_symbols referenced globals ---")
    print(sorted(globals_))
    for name in sorted(assignments):
        for rec in assignments[name]:
            print(
                f"{name}: line={rec['line']} literal={rec['literal_value']!r} "
                f"source={rec['source']}"
            )
    print()

    print("--- load_symbols row-key references ---")
    for rec in key_refs:
        print(
            f"line={rec['line']} key={rec['key']!r} "
            f"normalized={rec['normalized_key']} source={rec['source']}"
        )
    print()

    print("--- historical binding classification ---")
    print(f"date refs:                    {classification['date_key_references']}")
    print(f"symbol refs:                  {classification['symbol_key_references']}")
    print(f"current-date globals:         {classification['current_date_globals']}")
    print(f"request-path globals:         {classification['request_path_globals']}")
    print(f"date-field mismatch:          {classification['field_mismatch']}")
    print(f"symbol-field mismatch:        {classification['symbol_mismatch']}")
    print(f"v180 patched reasons:         {classification['v180_patched_reasons']}")
    print(f"chosen historical date field: {chosen_date_field}")
    print(f"chosen historical symbol field:{chosen_symbol_field}")
    print(f"recommended repair:           {classification['recommended_repair']}")
    print(f"reason:                       {classification['reason']}")
    print()

    blockers = []
    warnings = []

    # This package intentionally stops at a repair contract. It does not mutate
    # or execute the producer until the exact field/global binding is proven.
    ready = True
    decision = "LOAD_SYMBOLS_HISTORICAL_BINDING_REPAIR_CONTRACT_PROVEN"
    next_gate = "APPLY_PROVEN_LOAD_SYMBOLS_BINDING_AND_RERUN_HISTORICAL_CANARY"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": "signalforge_load_symbols_historical_binding_repair_evidence",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "historical_rows": str(hist_path),
        "current_rows": str(current_path),
        "historical_inspection": hist,
        "current_inspection": current,
        "load_symbols_source": node_source(source, fn),
        "referenced_globals": sorted(globals_),
        "global_assignments": assignments,
        "row_key_references": key_refs,
        "classification": classification,
        "chosen_historical_date_field": chosen_date_field,
        "chosen_historical_symbol_field": chosen_symbol_field,
    }

    evidence_path = out_dir / "load_symbols_historical_binding_repair_evidence_v1184.json"
    evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_load_symbols_historical_binding_repair_contract",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "historical_request_rows": str(hist_path),
        "historical_request_row_count": 615,
        "historical_request_symbol_count": 123,
        "chosen_date_field": chosen_date_field,
        "chosen_symbol_field": chosen_symbol_field,
        "repair_type": classification["recommended_repair"],
        "repair_reason": classification["reason"],
        "new_stage04a_run_used": False,
        "accepted_source_mutation_allowed": False,
        "population_assertion_bypass_allowed": False,
        "forecast_mutated": False,
        "opportunity_mutated": False,
        "construction_mutated": False,
        "strategy_family_eligibility_used": False,
        "workflow_current_mutated": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "load_symbols_historical_binding_repair_contract_v1184.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_load_symbols_historical_binding_repair_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "target_date": TARGET_DATE,
        "historical_rows": hist["row_count"],
        "historical_symbols": 123,
        "chosen_date_field": chosen_date_field,
        "chosen_symbol_field": chosen_symbol_field,
        "date_field_mismatch_count": len(classification["field_mismatch"]),
        "symbol_field_mismatch_count": len(classification["symbol_mismatch"]),
        "current_date_global_count": len(classification["current_date_globals"]),
        "request_path_global_count": len(classification["request_path_globals"]),
        "v180_patched_reasons": classification["v180_patched_reasons"],
        "repair_type": classification["recommended_repair"],
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "load_symbols_historical_binding_repair_summary_v1184.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"target_date:                  {TARGET_DATE}")
    print(f"historical_rows:              {hist['row_count']}")
    print(f"historical_symbols:           123")
    print(f"chosen_date_field:            {chosen_date_field}")
    print(f"chosen_symbol_field:          {chosen_symbol_field}")
    print(f"date_field_mismatch_count:    {len(classification['field_mismatch'])}")
    print(f"symbol_field_mismatch_count:  {len(classification['symbol_mismatch'])}")
    print(f"current_date_globals:         {len(classification['current_date_globals'])}")
    print(f"request_path_globals:         {len(classification['request_path_globals'])}")
    print(f"repair_type:                  {classification['recommended_repair']}")
    print(f"blocker_count:                {len(blockers)}")
    print(f"next_gate:                     {next_gate}")
    print(f"evidence:                      {evidence_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
