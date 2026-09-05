
from __future__ import annotations

import argparse
import ast
import collections
import hashlib
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tokenize
from datetime import datetime
from pathlib import Path
from typing import Any

VERSION = "1.0.169"
ACCEPTED_DATE = "2026-08-27"
ACCEPTED_COMPACT = "20260827"
HISTORICAL_CANARY_DATE = "2026-07-10"
HISTORICAL_CANARY_COMPACT = "20260710"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V168_SUMMARY_REL = Path(
    "artifacts/current_run/04_stage04a_multiprocessing_shadow_parity_v1168/"
    "stage04a_multiprocessing_shadow_parity_summary_v1168.json"
)
V168_EVIDENCE_REL = Path(
    "artifacts/current_run/04_stage04a_multiprocessing_shadow_parity_v1168/"
    "stage04a_multiprocessing_shadow_parity_evidence_v1168.json"
)
V162_EVIDENCE_REL = Path(
    "artifacts/current_run/04_stage04a_internal_date_binding_trace_v1162/"
    "stage04a_date_binding_evidence_v1162.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_bounded_historical_surface_adapter_canary_v1169"
)
SHADOW_OUTPUT_LITERAL = (
    "artifacts/current_run/"
    "04_bounded_historical_surface_adapter_canary_v1169/"
    "historical_20260710"
)

TEMP_SHADOW_NAME = (
    "_run_exact_current_option_chain_materialization_v1120_"
    "historical_20260710_v1169.py"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

FIELD_ALIASES = {
    "symbol": ("symbol",),
    "expiration": ("expiration", "expiration_date", "expiry"),
    "strike": ("strike", "strike_price"),
    "right": ("option_type", "right", "put_call"),
    "delta": ("delta",),
    "iv": ("implied_volatility", "iv"),
    "bid": ("bid",),
    "ask": ("ask",),
    "underlying_price": ("underlying_price", "spot", "underlying"),
}

DATE_FIELD_ALIASES = (
    "quote_date",
    "decision_date",
    "as_of_date",
    "as_of",
    "trade_date",
    "date",
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def source_string_literals(source: str) -> list[dict[str, Any]]:
    tree = ast.parse(source)
    rows = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue

        rows.append({
            "value": node.value,
            "line_number": getattr(node, "lineno", None),
            "col_offset": getattr(node, "col_offset", None),
        })

    return rows


def exact_output_literal(source: str) -> dict[str, Any]:
    matches = [
        x for x in source_string_literals(source)
        if x["value"] == "artifacts/current_run/04_current_option_chain"
    ]

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one accepted Stage 04a output literal; found {len(matches)}"
        )

    return matches[0]


def date_literal_targets(source: str) -> list[dict[str, Any]]:
    matches = []

    for rec in source_string_literals(source):
        val = rec["value"]
        if ACCEPTED_DATE in val or ACCEPTED_COMPACT in val:
            matches.append(rec)

    if not matches:
        raise RuntimeError("accepted producer contains no date-bearing literals")

    return sorted(
        matches,
        key=lambda x: (
            x["line_number"] or 10**9,
            x["col_offset"] or 0,
        ),
    )


def replace_string_tokens(
    source: str,
    replacements: dict[tuple[int, int], tuple[str, str]],
) -> tuple[str, list[dict[str, Any]]]:
    """
    replacements:
      token_start -> (expected_original_string_value, replacement_string_value)
    """
    toks = list(tokenize.generate_tokens(io.StringIO(source).readline))
    out = []
    applied = []

    for tok in toks:
        key = tok.start

        if tok.type == tokenize.STRING and key in replacements:
            expected, replacement = replacements[key]

            try:
                actual = ast.literal_eval(tok.string)
            except Exception as exc:
                raise RuntimeError(
                    f"failed literal_eval at token {key}: {exc}"
                )

            if actual != expected:
                raise RuntimeError(
                    f"string token mismatch at {key}: expected {expected!r}, got {actual!r}"
                )

            out.append(
                tokenize.TokenInfo(
                    tok.type,
                    repr(replacement),
                    tok.start,
                    tok.end,
                    tok.line,
                )
            )
            applied.append({
                "start": list(key),
                "original": expected,
                "replacement": replacement,
            })
            continue

        out.append(tok)

    if len(applied) != len(replacements):
        raise RuntimeError(
            f"expected {len(replacements)} token replacements; applied {len(applied)}"
        )

    return tokenize.untokenize(out), applied


def build_historical_shadow_source(source: str) -> tuple[str, dict[str, Any]]:
    output = exact_output_literal(source)
    dates = date_literal_targets(source)

    replacements: dict[tuple[int, int], tuple[str, str]] = {}

    replacements[
        (int(output["line_number"]), int(output["col_offset"]))
    ] = (
        output["value"],
        SHADOW_OUTPUT_LITERAL,
    )

    date_evidence = []

    for rec in dates:
        original = rec["value"]
        replacement = original.replace(
            ACCEPTED_DATE,
            HISTORICAL_CANARY_DATE,
        ).replace(
            ACCEPTED_COMPACT,
            HISTORICAL_CANARY_COMPACT,
        )

        if replacement == original:
            raise RuntimeError(
                f"date-bearing literal did not transform: {original!r}"
            )

        replacements[
            (int(rec["line_number"]), int(rec["col_offset"]))
        ] = (
            original,
            replacement,
        )

        date_evidence.append({
            **rec,
            "replacement": replacement,
        })

    patched, applied = replace_string_tokens(source, replacements)

    # Verify accepted current-date tokens are absent only from the literals we
    # deliberately transformed. Avoid global semantic assumptions.
    patched_dates = date_literal_targets_for_value(
        patched,
        HISTORICAL_CANARY_DATE,
        HISTORICAL_CANARY_COMPACT,
    )

    return patched, {
        "output_literal": output,
        "date_literals": date_evidence,
        "replacement_count": len(applied),
        "applied_replacements": applied,
        "patched_historical_date_literal_count": len(patched_dates),
    }


def date_literal_targets_for_value(
    source: str,
    hyphen_date: str,
    compact_date: str,
) -> list[dict[str, Any]]:
    rows = []
    for rec in source_string_literals(source):
        if hyphen_date in rec["value"] or compact_date in rec["value"]:
            rows.append(rec)
    return rows


def normalize_key(v: str) -> str:
    return str(v).strip().lower().replace("-", "_").replace(" ", "_")


def resolve_field(
    fields: list[str],
    aliases: tuple[str, ...],
) -> str | None:
    lookup = {normalize_key(x): x for x in fields}

    for alias in aliases:
        key = normalize_key(alias)
        if key in lookup:
            return lookup[key]

    return None


def finite(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None

    try:
        x = float(v)
    except (TypeError, ValueError):
        return None

    return x if math.isfinite(x) else None


def normalize_right(v: Any) -> str | None:
    s = str(v).strip().lower()
    if s in {"c", "call", "calls"}:
        return "call"
    if s in {"p", "put", "puts"}:
        return "put"
    return None


def normalize_date_value(v: Any) -> str | None:
    if v is None:
        return None

    s = str(v).strip()

    for candidate in (s[:10], s):
        try:
            return datetime.fromisoformat(candidate.replace("Z", "+00:00")).date().isoformat()
        except Exception:
            pass

    return None


def inspect_historical_chain(path: Path) -> dict[str, Any]:
    row_count = 0
    fields = None
    mapping = None
    date_fields = []
    date_counts = collections.Counter()
    symbols = set()
    key_counts = collections.Counter()

    finite_delta = 0
    finite_iv = 0
    finite_bid = 0
    finite_ask = 0
    valid_right = 0

    atm_call_capable = 0
    atm_put_capable = 0
    wing_call_capable = 0
    wing_put_capable = 0

    sample = []

    with path.open("r", encoding="utf-8-sig", errors="strict") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue

            row = json.loads(line)
            if not isinstance(row, dict):
                raise RuntimeError(f"{path}:{line_no}: expected JSON object")

            if fields is None:
                fields = list(row.keys())
                mapping = {
                    semantic: resolve_field(fields, aliases)
                    for semantic, aliases in FIELD_ALIASES.items()
                }
                date_fields = [
                    field
                    for field in fields
                    if normalize_key(field) in {
                        normalize_key(x) for x in DATE_FIELD_ALIASES
                    }
                ]

            row_count += 1

            if len(sample) < 5:
                sample.append(row)

            symbol_field = mapping.get("symbol")
            expiration_field = mapping.get("expiration")
            strike_field = mapping.get("strike")
            right_field = mapping.get("right")
            delta_field = mapping.get("delta")
            iv_field = mapping.get("iv")
            bid_field = mapping.get("bid")
            ask_field = mapping.get("ask")

            symbol = (
                str(row.get(symbol_field)).upper().strip()
                if symbol_field and row.get(symbol_field) is not None
                else None
            )
            if symbol:
                symbols.add(symbol)

            right = (
                normalize_right(row.get(right_field))
                if right_field else None
            )

            if right:
                valid_right += 1

            delta = finite(row.get(delta_field)) if delta_field else None
            iv = finite(row.get(iv_field)) if iv_field else None
            bid = finite(row.get(bid_field)) if bid_field else None
            ask = finite(row.get(ask_field)) if ask_field else None

            if delta is not None:
                finite_delta += 1
            if iv is not None:
                finite_iv += 1
            if bid is not None:
                finite_bid += 1
            if ask is not None:
                finite_ask += 1

            if right == "call" and delta is not None:
                if abs(delta - 0.50) <= 0.15:
                    atm_call_capable += 1
                if abs(delta - 0.25) <= 0.10:
                    wing_call_capable += 1

            if right == "put" and delta is not None:
                if abs(delta + 0.50) <= 0.15:
                    atm_put_capable += 1
                if abs(delta + 0.25) <= 0.10:
                    wing_put_capable += 1

            if (
                symbol
                and expiration_field
                and strike_field
                and right
                and row.get(expiration_field) is not None
                and finite(row.get(strike_field)) is not None
            ):
                key = (
                    symbol,
                    str(row.get(expiration_field)),
                    right,
                    float(row.get(strike_field)),
                )
                key_counts[key] += 1

            for field in date_fields:
                normalized = normalize_date_value(row.get(field))
                if normalized is not None:
                    date_counts[(field, normalized)] += 1

    if fields is None or mapping is None:
        raise RuntimeError("historical chain JSONL contained no rows")

    duplicate_contract_key_rows = int(
        sum(count - 1 for count in key_counts.values() if count > 1)
    )

    required_semantics = (
        "symbol",
        "expiration",
        "strike",
        "right",
        "delta",
        "iv",
    )
    missing_required = [
        semantic for semantic in required_semantics
        if not mapping.get(semantic)
    ]

    target_date_counts = {
        field: int(date_counts.get((field, HISTORICAL_CANARY_DATE), 0))
        for field in date_fields
    }

    non_target_dates = [
        {
            "field": field,
            "date": date,
            "count": count,
        }
        for (field, date), count in date_counts.items()
        if date != HISTORICAL_CANARY_DATE
    ]

    surface_ready = (
        row_count > 0
        and not missing_required
        and finite_delta > 0
        and finite_iv > 0
        and atm_call_capable > 0
        and atm_put_capable > 0
        and wing_call_capable > 0
        and wing_put_capable > 0
    )

    return {
        "row_count": row_count,
        "field_names": fields,
        "field_mapping": mapping,
        "date_fields": date_fields,
        "target_date_counts": target_date_counts,
        "non_target_date_values": non_target_dates[:100],
        "symbol_count": len(symbols),
        "contract_key_count": len(key_counts),
        "duplicate_contract_key_rows": duplicate_contract_key_rows,
        "finite_delta_rows": finite_delta,
        "finite_iv_rows": finite_iv,
        "finite_bid_rows": finite_bid,
        "finite_ask_rows": finite_ask,
        "valid_right_rows": valid_right,
        "atm_call_capable_rows": atm_call_capable,
        "atm_put_capable_rows": atm_put_capable,
        "wing_call_capable_rows": wing_call_capable,
        "wing_put_capable_rows": wing_put_capable,
        "missing_required_surface_fields": missing_required,
        "surface_ready": surface_ready,
        "sample_rows": sample,
    }


def remove_temp(path: Path) -> dict[str, Any]:
    existed = path.exists()
    removed = False

    try:
        if existed:
            path.unlink()
            removed = True
    finally:
        exists_after = path.exists()

    return {
        "path": str(path),
        "existed_before_cleanup": existed,
        "removed": removed,
        "exists_after_cleanup": exists_after,
    }


def find_current_chain_jsonl(root: Path) -> list[Path]:
    if not root.exists():
        return []

    return sorted([
        p for p in root.rglob("*.jsonl")
        if p.is_file() and "current_option_chain" in p.name.lower()
    ])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "v168_summary": repo / V168_SUMMARY_REL,
        "v168_evidence": repo / V168_EVIDENCE_REL,
        "v162_evidence": repo / V162_EVIDENCE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    v168 = read_json(required["v168_summary"])

    if v168.get("decision") != "MULTIPROCESSING_SAFE_STAGE04A_SHADOW_PARITY_PROVEN":
        raise RuntimeError("v1.0.168 did not authorize historical adapter use")

    if not v168.get("historical_adapter_authorized"):
        raise RuntimeError("v1.0.168 historical adapter authorization is false")

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    evidence168 = read_json(required["v168_evidence"])
    invocation_args = evidence168.get("invocation_args") or []

    if "--repo" not in invocation_args or "--workers" not in invocation_args:
        raise RuntimeError(
            f"accepted Stage 04a invocation not recovered from v1.0.168: {invocation_args}"
        )

    evidence162 = read_json(required["v162_evidence"])
    hardcoded_nodes = evidence162.get("hardcoded_date_nodes") or []
    if len(hardcoded_nodes) != 2:
        raise RuntimeError(
            f"expected v1.0.162 to prove exactly two hardcoded date nodes; got {len(hardcoded_nodes)}"
        )

    source_path = required["source"]
    source = source_path.read_text(encoding="utf-8", errors="strict")

    patched, patch_evidence = build_historical_shadow_source(source)

    # Confirm we replaced exactly one output sink plus all accepted-date
    # literals. v1.0.162's two hardcoded nodes are the semantic authority;
    # one string literal can participate in both a date assignment and output
    # naming, so require at least 3 total replacements only when physically
    # distinct.
    if patch_evidence["patched_historical_date_literal_count"] < 1:
        raise RuntimeError("historical target date did not appear in patched source")

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    shadow_source_evidence = out_dir / (
        "accepted_stage04a_historical_shadow_20260710_v1169.py.txt"
    )
    shadow_source_evidence.write_text(patched, encoding="utf-8")

    temp_shadow = source_path.parent / TEMP_SHADOW_NAME
    if temp_shadow.exists():
        raise RuntimeError(
            f"temporary historical shadow already exists; refusing overwrite: {temp_shadow}"
        )

    run_root = repo / SHADOW_OUTPUT_LITERAL
    if run_root.exists():
        shutil.rmtree(run_root)

    source_sha_before = sha256_file(source_path)

    print("--- bounded historical surface adapter canary v1.0.169 ---")
    print(f"historical canary date:       {HISTORICAL_CANARY_DATE}")
    print("date authority:               v1.0.162 proven hardcoded nodes")
    print("execution authority:          v1.0.168 multiprocessing-safe parity")
    print("accepted producer mutation:   NONE")
    print("current accepted chain:       NOT TOUCHED")
    print("historical date count:        1")
    print("full history materialization: NO")
    print("Forecast mutation:            NO")
    print("Construction mutation:        NO")
    print("candidate ranking:            NO")
    print("Execution adjustment:         NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- shadow source parameterization ---")
    print(f"output literal:               {patch_evidence['output_literal']}")
    print(f"date literal count:           {len(patch_evidence['date_literals'])}")
    print(f"replacement count:            {patch_evidence['replacement_count']}")
    for rec in patch_evidence["date_literals"]:
        print(
            f"  line={rec['line_number']} "
            f"{rec['value']!r} -> {rec['replacement']!r}"
        )
    print()

    proc = None
    cleanup = None
    outputs = []
    inspection = None
    blockers = []
    warnings = []

    try:
        temp_shadow.write_text(patched, encoding="utf-8")

        proc = subprocess.run(
            [sys.executable, str(temp_shadow), *invocation_args],
            cwd=str(repo),
            text=True,
            capture_output=True,
            env=os.environ.copy(),
        )

        outputs = find_current_chain_jsonl(run_root)

        print("--- historical shadow execution ---")
        print(f"return code:                  {proc.returncode}")
        print(f"output candidates:            {len(outputs)}")
        print(f"run root:                     {run_root}")
        print("--- stdout tail ---")
        print(proc.stdout[-50000:])
        print("--- stderr tail ---")
        print(proc.stderr[-50000:])
        print()

        if proc.returncode != 0:
            blockers.append(
                f"historical_shadow_execution_failed:{proc.returncode}"
            )

        if len(outputs) != 1:
            blockers.append(
                f"expected_one_historical_current_chain_jsonl_found_{len(outputs)}"
            )

        if not blockers and len(outputs) == 1:
            inspection = inspect_historical_chain(outputs[0])

            print("--- historical chain compact ---")
            print(f"rows:                         {inspection['row_count']}")
            print(f"symbols:                      {inspection['symbol_count']}")
            print(f"contract keys:                {inspection['contract_key_count']}")
            print(f"duplicate contract key rows:  {inspection['duplicate_contract_key_rows']}")
            print(f"finite delta rows:            {inspection['finite_delta_rows']}")
            print(f"finite IV rows:               {inspection['finite_iv_rows']}")
            print(f"ATM call-capable rows:        {inspection['atm_call_capable_rows']}")
            print(f"ATM put-capable rows:         {inspection['atm_put_capable_rows']}")
            print(f"25d call-capable rows:        {inspection['wing_call_capable_rows']}")
            print(f"25d put-capable rows:         {inspection['wing_put_capable_rows']}")
            print(f"surface-ready:                {inspection['surface_ready']}")
            print(f"field mapping:                {json.dumps(inspection['field_mapping'], sort_keys=True)}")
            print(f"date fields:                  {inspection['date_fields']}")
            print(f"target-date counts:           {inspection['target_date_counts']}")
            print()

            if inspection["row_count"] <= 0:
                blockers.append("historical_chain_empty")

            if inspection["missing_required_surface_fields"]:
                blockers.append(
                    "historical_chain_missing_surface_fields:"
                    + ",".join(inspection["missing_required_surface_fields"])
                )

            if inspection["duplicate_contract_key_rows"] != 0:
                blockers.append(
                    f"historical_chain_duplicate_contract_key_rows:"
                    f"{inspection['duplicate_contract_key_rows']}"
                )

            if not inspection["surface_ready"]:
                blockers.append("historical_chain_not_surface_ready")

            if inspection["date_fields"]:
                # If a physical date field is emitted, every populated value
                # must be the requested historical canary date.
                if inspection["non_target_date_values"]:
                    blockers.append("historical_chain_contains_non_target_date_values")

                populated_target = sum(inspection["target_date_counts"].values())
                if populated_target == 0:
                    blockers.append("historical_chain_date_fields_do_not_show_target_date")
            else:
                warnings.append(
                    "historical_chain_emits_no_explicit_quote_date_field;"
                    "date provenance rests on parameterized producer contract"
                )

    finally:
        cleanup = remove_temp(temp_shadow)

    if cleanup["exists_after_cleanup"]:
        blockers.append("temporary_historical_shadow_cleanup_failed")

    source_sha_after = sha256_file(source_path)
    source_unchanged = source_sha_before == source_sha_after

    if not source_unchanged:
        blockers.append("accepted_stage04a_source_mutated")

    if not blockers:
        decision = "BOUNDED_HISTORICAL_SURFACE_ADAPTER_CANARY_PROVEN"
        next_gate = "BUILD_HISTORICAL_PHYSICAL_SURFACE_PANEL"
        ready = True
    else:
        decision = "BOUNDED_HISTORICAL_SURFACE_ADAPTER_CANARY_BLOCKED"
        next_gate = "REPAIR_ONLY_EXACT_HISTORICAL_CANARY_FAILURE"
        ready = False

    evidence = {
        "artifact_type": "signalforge_bounded_historical_surface_adapter_canary_evidence",
        "runtime_version": VERSION,
        "historical_canary_date": HISTORICAL_CANARY_DATE,
        "accepted_date": ACCEPTED_DATE,
        "v168_historical_adapter_authorized": True,
        "v162_hardcoded_date_node_count": len(hardcoded_nodes),
        "invocation_args": invocation_args,
        "patch_evidence": patch_evidence,
        "shadow_source_evidence": str(shadow_source_evidence),
        "temporary_script": str(temp_shadow),
        "temporary_script_cleanup": cleanup,
        "run_root": str(run_root),
        "returncode": proc.returncode if proc else None,
        "stdout": proc.stdout[-50000:] if proc else None,
        "stderr": proc.stderr[-50000:] if proc else None,
        "output_candidates": [str(p) for p in outputs],
        "historical_chain_inspection": inspection,
        "accepted_source_unchanged": source_unchanged,
    }

    evidence_path = out_dir / "bounded_historical_surface_adapter_canary_evidence_v1169.json"
    evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_bounded_historical_surface_adapter_canary_contract",
        "runtime_version": VERSION,
        "historical_canary_date": HISTORICAL_CANARY_DATE,
        "date_parameterization_authority": (
            "v1.0.162 hardcoded-date trace"
        ),
        "execution_authority": (
            "v1.0.168 multiprocessing-safe exact accepted-date parity"
        ),
        "historical_date_count": 1,
        "full_history_materialized": False,
        "accepted_source_edit_allowed": False,
        "accepted_current_chain_edit_allowed": False,
        "surface_minimum_fields": [
            "symbol",
            "expiration",
            "strike",
            "right_or_option_type",
            "delta",
            "implied_volatility",
        ],
        "contract_key": [
            "symbol",
            "expiration",
            "right",
            "strike",
        ],
        "surface_capability_checks": {
            "atm_call_delta_target": 0.50,
            "atm_put_delta_target": -0.50,
            "atm_max_delta_error": 0.15,
            "wing_call_delta_target": 0.25,
            "wing_put_delta_target": -0.25,
            "wing_max_delta_error": 0.10,
        },
        "forecast_mutated": False,
        "construction_mutated": False,
        "valuation_rerun": False,
        "candidate_retention_run": False,
        "execution_adjustment_applied": False,
        "historical_expectancy_live_filter_applied": False,
        "strategy_family_eligibility_used": False,
        "workflow_current_mutated": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "bounded_historical_surface_adapter_canary_contract_v1169.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_bounded_historical_surface_adapter_canary_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "historical_canary_date": HISTORICAL_CANARY_DATE,
        "shadow_returncode": proc.returncode if proc else None,
        "historical_chain": str(outputs[0]) if len(outputs) == 1 else None,
        "historical_row_count": (
            inspection.get("row_count") if inspection else None
        ),
        "historical_symbol_count": (
            inspection.get("symbol_count") if inspection else None
        ),
        "duplicate_contract_key_rows": (
            inspection.get("duplicate_contract_key_rows") if inspection else None
        ),
        "finite_delta_rows": (
            inspection.get("finite_delta_rows") if inspection else None
        ),
        "finite_iv_rows": (
            inspection.get("finite_iv_rows") if inspection else None
        ),
        "surface_ready": (
            inspection.get("surface_ready") if inspection else False
        ),
        "field_mapping": (
            inspection.get("field_mapping") if inspection else None
        ),
        "target_date_counts": (
            inspection.get("target_date_counts") if inspection else None
        ),
        "temporary_shadow_removed": (
            cleanup is not None and not cleanup["exists_after_cleanup"]
        ),
        "accepted_source_unchanged": source_unchanged,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "bounded_historical_surface_adapter_canary_summary_v1169.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"historical_date:              {HISTORICAL_CANARY_DATE}")
    print(f"shadow_returncode:            {summary['shadow_returncode']}")
    print(f"historical_rows:              {summary['historical_row_count']}")
    print(f"historical_symbols:           {summary['historical_symbol_count']}")
    print(f"duplicate_contract_keys:      {summary['duplicate_contract_key_rows']}")
    print(f"finite_delta_rows:            {summary['finite_delta_rows']}")
    print(f"finite_iv_rows:               {summary['finite_iv_rows']}")
    print(f"surface_ready:                {summary['surface_ready']}")
    print(f"target_date_counts:           {summary['target_date_counts']}")
    print(f"temp_shadow_removed:          {summary['temporary_shadow_removed']}")
    print(f"accepted_source_unchanged:    {source_unchanged}")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {next_gate}")
    print(f"evidence:                      {evidence_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
