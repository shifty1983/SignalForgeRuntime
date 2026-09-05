
from __future__ import annotations

import argparse
import ast
import collections
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

VERSION = "1.0.189"

ACCEPTED_DATE = "2026-08-27"
ACCEPTED_COMPACT = "20260827"
TARGET_DATE = "2026-07-10"
TARGET_COMPACT = "20260710"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)

V171_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_search_request_dependency_recovery_v1171/"
    "historical_search_request_dependency_summary_v1171.json"
)
V171_EVIDENCE_REL = Path(
    "artifacts/current_run/04_historical_search_request_dependency_recovery_v1171/"
    "historical_search_request_dependency_evidence_v1171.json"
)
V179_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_req_summary_reconstruction_v1179/"
    "historical_req_summary_reconstruction_summary_v1179.json"
)
V179_CONTRACT_REL = Path(
    "artifacts/current_run/04_historical_req_summary_reconstruction_v1179/"
    "historical_req_summary_reconstruction_contract_v1179.json"
)
V184_EVIDENCE_REL = Path(
    "artifacts/current_run/04_load_symbols_historical_binding_repair_v1184/"
    "load_symbols_historical_binding_repair_evidence_v1184.json"
)
V184_CONTRACT_REL = Path(
    "artifacts/current_run/04_load_symbols_historical_binding_repair_v1184/"
    "load_symbols_historical_binding_repair_contract_v1184.json"
)
V184_SUMMARY_REL = Path(
    "artifacts/current_run/04_load_symbols_historical_binding_repair_v1184/"
    "load_symbols_historical_binding_repair_summary_v1184.json"
)
V186_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_v1185_failure_attribution_v1186/"
    "historical_v1185_failure_attribution_summary_v1186.json"
)
V186_CONTRACT_REL = Path(
    "artifacts/current_run/04_historical_v1185_failure_attribution_v1186/"
    "historical_v1185_failure_attribution_contract_v1186.json"
)
V168_EVIDENCE_REL = Path(
    "artifacts/current_run/04_stage04a_multiprocessing_shadow_parity_v1168/"
    "stage04a_multiprocessing_shadow_parity_evidence_v1168.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_historical_expected_population_operand_final_canary_v1189"
)

SHADOW_OUTPUT_LITERAL = (
    "artifacts/current_run/"
    "04_historical_expected_population_operand_final_canary_v1189/"
    "historical_20260710"
)

TEMP_SHADOW_NAME = (
    "_run_exact_current_option_chain_materialization_v1120_"
    "historical_expected_population_operand_final_20260710_v1189.py"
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
}

DATE_FIELD_ALIASES = {
    "decision_date",
    "quote_date",
    "as_of_date",
    "as_of",
    "trade_date",
    "date",
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def norm(v: Any) -> str:
    return str(v).strip().lower().replace("-", "_").replace(" ", "_")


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
            "end_line_number": getattr(node, "end_lineno", None),
            "end_col_offset": getattr(node, "end_col_offset", None),
        })
    return rows


def exact_output_literal(source: str) -> dict[str, Any]:
    matches = [
        r for r in source_string_literals(source)
        if r["value"] == "artifacts/current_run/04_current_option_chain"
    ]
    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one Stage 04a output literal, found {len(matches)}"
        )
    return matches[0]


def date_literals(source: str) -> list[dict[str, Any]]:
    return sorted(
        [
            r for r in source_string_literals(source)
            if ACCEPTED_DATE in r["value"] or ACCEPTED_COMPACT in r["value"]
        ],
        key=lambda r: (
            r["line_number"] or 10**9,
            r["col_offset"] or 0,
        ),
    )


def search_request_literals(source: str) -> list[dict[str, Any]]:
    rows = []
    for rec in source_string_literals(source):
        value = rec["value"]
        low = value.lower().replace("\\", "/")
        if "search_request" not in low:
            continue
        if not low.endswith((".jsonl", ".json", ".csv", ".parquet")):
            continue
        rows.append(rec)
    return sorted(
        rows,
        key=lambda r: (
            r["line_number"] or 10**9,
            r["col_offset"] or 0,
        ),
    )


def resolve_literal_path(repo: Path, value: str) -> Path:
    p = Path(value)
    if p.is_absolute():
        return p
    return repo / value


def inspect_request_jsonl(path: Path) -> dict[str, Any]:
    rows = 0
    dates = collections.Counter()
    fields = None
    symbols = set()
    horizons = set()

    with path.open("r", encoding="utf-8-sig", errors="strict") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"{path}:{line_no}: expected JSON object")
            rows += 1
            if fields is None:
                fields = list(obj.keys())

            for k, v in obj.items():
                nk = norm(k)
                if nk in DATE_FIELD_ALIASES and v is not None:
                    dates[str(v)[:10]] += 1

            for key in ("symbol", "ticker", "underlying"):
                if key in obj and obj[key] is not None:
                    symbols.add(str(obj[key]).upper().strip())
                    break

            for key in ("horizon", "horizon_days", "forecast_horizon"):
                if key in obj and obj[key] is not None:
                    try:
                        horizons.add(int(float(obj[key])))
                    except Exception:
                        pass
                    break

    return {
        "row_count": rows,
        "decision_date_counts": dict(sorted(dates.items())),
        "fields": fields or [],
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
    }


def choose_current_request_literal(
    source: str,
    repo: Path,
    v171_evidence: dict[str, Any],
) -> dict[str, Any]:
    literals = search_request_literals(source)

    current_paths = v171_evidence.get("explicit_current_search_request_paths") or []
    evidence_values = set()
    for rec in current_paths:
        for key in ("raw", "value", "resolved"):
            if rec.get(key):
                evidence_values.add(
                    str(rec[key]).lower().replace("\\", "/")
                )

    scored = []
    for rec in literals:
        value_norm = rec["value"].lower().replace("\\", "/")
        p = resolve_literal_path(repo, rec["value"])

        score = 0
        reasons = []

        if p.exists():
            score += 100
            reasons.append("literal_path_exists")

        if any(
            value_norm == ev
            or ev.endswith(value_norm)
            or value_norm.endswith(ev)
            for ev in evidence_values
        ):
            score += 200
            reasons.append("matches_v171_explicit_current_path")

        if "04_construction_search_request" in value_norm:
            score += 80
            reasons.append("accepted_current_search_request_stage")

        if "v1125" in value_norm:
            score += 50
            reasons.append("accepted_v1125_search_request")

        inspected = None
        if p.is_file() and p.suffix.lower() == ".jsonl":
            try:
                inspected = inspect_request_jsonl(p)
                if ACCEPTED_DATE in inspected["decision_date_counts"]:
                    score += 150
                    reasons.append("current_decision_date_2026_08_27")
            except Exception as exc:
                inspected = {"inspection_error": f"{type(exc).__name__}: {exc}"}

        scored.append({
            **rec,
            "resolved": str(p),
            "exists": p.exists(),
            "score": score,
            "reasons": reasons,
            "inspection": inspected,
        })

    scored.sort(
        key=lambda x: (
            -x["score"],
            x["line_number"] or 10**9,
        )
    )

    if not scored:
        raise RuntimeError("no search-request path literal found in accepted producer")

    top = scored[0]
    second = scored[1] if len(scored) > 1 else None
    unique = second is None or top["score"] > second["score"]

    if not unique or top["score"] < 100:
        raise RuntimeError(
            "accepted current search-request path literal not uniquely recovered: "
            + json.dumps(scored[:10], default=str)
        )

    return {
        "selected": top,
        "all_candidates": scored,
    }


def _byte_col_to_char_col(line_text: str, byte_col: int) -> int:
    """
    Python AST column offsets are UTF-8 byte offsets. Convert safely back to a
    Python character index so source slicing remains correct even if a future
    source line contains non-ASCII text.
    """
    raw = line_text.encode("utf-8")
    prefix = raw[:byte_col]
    return len(prefix.decode("utf-8"))


def _absolute_offset(
    source_lines: list[str],
    line_number: int,
    byte_col: int,
) -> int:
    if line_number < 1 or line_number > len(source_lines):
        raise RuntimeError(
            f"AST source span line out of range: line={line_number}"
        )

    line_text = source_lines[line_number - 1]
    char_col = _byte_col_to_char_col(line_text, byte_col)

    return sum(len(x) for x in source_lines[: line_number - 1]) + char_col


def apply_replacements(
    source: str,
    replacements: list[dict[str, Any]],
) -> tuple[str, list[dict[str, Any]]]:
    """
    Replace complete AST Constant source spans rather than individual STRING
    tokens.

    This is required because Python implicitly concatenates adjacent string
    literals at parse time, e.g.:

        Path(
            "artifacts/.../"
            "file.jsonl"
        )

    AST correctly reports one Constant with the full logical value and a source
    span covering both quoted tokens. Token-level replacement at the Constant's
    starting coordinate sees only the first physical token and therefore cannot
    validate against the folded AST value.
    """
    source_lines = source.splitlines(keepends=True)

    normalized = []

    for rec in replacements:
        required = (
            "line_number",
            "col_offset",
            "end_line_number",
            "end_col_offset",
            "expected",
            "replacement",
            "reason",
        )
        missing = [key for key in required if rec.get(key) is None]
        if missing:
            raise RuntimeError(
                f"replacement missing AST span fields {missing}: {rec}"
            )

        start = _absolute_offset(
            source_lines,
            int(rec["line_number"]),
            int(rec["col_offset"]),
        )
        end = _absolute_offset(
            source_lines,
            int(rec["end_line_number"]),
            int(rec["end_col_offset"]),
        )

        if end <= start:
            raise RuntimeError(
                f"invalid AST source span {start}..{end}: {rec}"
            )

        actual_source = source[start:end]

        # Evaluate the complete source expression. This works for both one
        # quoted string and implicitly concatenated adjacent string literals.
        try:
            # The AST Constant may span multiple adjacent quoted tokens whose
            # continuation indentation was legal only because the original
            # expression was inside Path(...). Recreate that expression context
            # explicitly before literal evaluation.
            validation_expression = "(" + actual_source + ")"
            actual_value = ast.literal_eval(validation_expression)
        except Exception as exc:
            raise RuntimeError(
                "failed to evaluate complete AST string span "
                f"{rec['line_number']}:{rec['col_offset']}.."
                f"{rec['end_line_number']}:{rec['end_col_offset']}: "
                f"{actual_source!r}: wrapped={validation_expression!r}: "
                f"{type(exc).__name__}: {exc}"
            )

        if actual_value != rec["expected"]:
            raise RuntimeError(
                "AST span value mismatch at "
                f"{rec['line_number']}:{rec['col_offset']}.."
                f"{rec['end_line_number']}:{rec['end_col_offset']}: "
                f"expected {rec['expected']!r}, got {actual_value!r}; "
                f"source={actual_source!r}"
            )

        normalized.append({
            **rec,
            "start_absolute": start,
            "end_absolute": end,
            "original_source_expression": actual_source,
        })

    # No semantic dependencies may overlap.
    ordered = sorted(
        normalized,
        key=lambda x: (x["start_absolute"], x["end_absolute"]),
    )
    for left, right in zip(ordered, ordered[1:]):
        if right["start_absolute"] < left["end_absolute"]:
            raise RuntimeError(
                "overlapping AST replacement spans are not allowed: "
                f"{left['reason']} {left['start_absolute']}..{left['end_absolute']} "
                f"overlaps {right['reason']} "
                f"{right['start_absolute']}..{right['end_absolute']}"
            )

    patched = source
    applied = []

    # Descending offsets preserve earlier coordinates.
    for rec in sorted(
        normalized,
        key=lambda x: x["start_absolute"],
        reverse=True,
    ):
        start = rec["start_absolute"]
        end = rec["end_absolute"]
        replacement_source = repr(rec["replacement"])

        patched = patched[:start] + replacement_source + patched[end:]

        applied.append({
            "span": {
                "line_number": rec["line_number"],
                "col_offset": rec["col_offset"],
                "end_line_number": rec["end_line_number"],
                "end_col_offset": rec["end_col_offset"],
            },
            "original": rec["expected"],
            "original_source_expression": rec["original_source_expression"],
            "replacement": rec["replacement"],
            "replacement_source_expression": replacement_source,
            "reason": rec["reason"],
        })

    applied.reverse()

    # Final syntax proof before the shadow file is ever written/executed.
    try:
        ast.parse(patched)
    except SyntaxError as exc:
        raise RuntimeError(
            f"AST-span replacement produced invalid Python: {exc}"
        ) from exc

    return patched, applied

def exact_search_request_summary_literal(source: str) -> dict[str, Any]:
    matches = []
    for rec in source_string_literals(source):
        value = rec["value"]
        low = value.lower().replace("\\", "/")
        if (
            "search_request" in low
            and "summary" in low
            and low.endswith(".json")
        ):
            matches.append(rec)

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one accepted Stage 04a request-summary literal; "
            f"found {len(matches)}: {matches}"
        )

    return matches[0]


def inspect_reconstructed_summary(path: Path) -> dict[str, Any]:
    obj = read_json(path)
    if not isinstance(obj, dict):
        raise RuntimeError(
            f"reconstructed req_summary is not a JSON object: {path}"
        )

    decision_date = None
    for key, value in obj.items():
        if norm(key) == "decision_date" and value is not None:
            decision_date = str(value)[:10]
            break

    if decision_date != TARGET_DATE:
        raise RuntimeError(
            f"reconstructed req_summary decision_date is not {TARGET_DATE}: "
            f"{decision_date}"
        )

    return {
        "path": str(path),
        "decision_date": decision_date,
        "keys": sorted(obj.keys()),
        "is_ready": obj.get("is_ready"),
    }


def recover_load_symbols_date_field_patch(
    source: str,
    v184_evidence: dict[str, Any],
    v184_contract: dict[str, Any],
) -> dict[str, Any]:
    if (
        v184_contract.get("decision")
        != "LOAD_SYMBOLS_HISTORICAL_BINDING_REPAIR_CONTRACT_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.184 contract did not prove load_symbols historical binding"
        )

    if (
        v184_contract.get("repair_type")
        != "PATCH_ONLY_LOAD_SYMBOLS_DATE_FIELD_TO_PROVEN_HISTORICAL_DATE_FIELD"
    ):
        raise RuntimeError(
            "v1.0.184 repair type is not the approved date-field-only repair"
        )

    chosen_date_field = v184_contract.get("chosen_date_field")
    chosen_symbol_field = v184_contract.get("chosen_symbol_field")

    if chosen_date_field != "as_of":
        raise RuntimeError(
            f"expected proven historical date field 'as_of', got "
            f"{chosen_date_field!r}"
        )

    if chosen_symbol_field != "symbol":
        raise RuntimeError(
            f"expected proven historical symbol field 'symbol', got "
            f"{chosen_symbol_field!r}"
        )

    classification = v184_evidence.get("classification") or {}
    mismatches = classification.get("field_mismatch") or []

    if len(mismatches) != 1:
        raise RuntimeError(
            f"expected exactly one proven load_symbols date-field mismatch; "
            f"found {len(mismatches)}: {mismatches}"
        )

    old_date_field = mismatches[0].get("key")
    if not old_date_field:
        raise RuntimeError(
            "v1.0.184 mismatch evidence contains no old date field"
        )

    if old_date_field == chosen_date_field:
        raise RuntimeError(
            "proven old and historical date fields are identical; "
            "no repair would occur"
        )

    tree = ast.parse(source)
    load_fns = [
        node for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "load_symbols"
    ]

    if len(load_fns) != 1:
        raise RuntimeError(
            f"expected exactly one load_symbols function; found {len(load_fns)}"
        )

    fn = load_fns[0]
    matches = []

    for node in ast.walk(fn):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value == old_date_field
        ):
            matches.append({
                "value": node.value,
                "line_number": getattr(node, "lineno", None),
                "col_offset": getattr(node, "col_offset", None),
                "end_line_number": getattr(node, "end_lineno", None),
                "end_col_offset": getattr(node, "end_col_offset", None),
            })

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one {old_date_field!r} literal inside "
            f"load_symbols; found {len(matches)}: {matches}"
        )

    return {
        "old_date_field": old_date_field,
        "new_date_field": chosen_date_field,
        "symbol_field": chosen_symbol_field,
        "literal": matches[0],
        "v184_field_mismatch": mismatches[0],
    }


def inspect_load_symbols_date_key_after_patch(
    source: str,
    expected_date_field: str,
) -> dict[str, Any]:
    tree = ast.parse(source)
    load_fns = [
        node for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "load_symbols"
    ]
    if len(load_fns) != 1:
        raise RuntimeError(
            f"expected exactly one patched load_symbols; found {len(load_fns)}"
        )

    fn = load_fns[0]
    string_values = [
        node.value
        for node in ast.walk(fn)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]

    return {
        "expected_date_field": expected_date_field,
        "expected_date_field_occurrences": sum(
            1 for value in string_values
            if value == expected_date_field
        ),
        "string_literals": string_values,
    }


def _ast_equivalent(a: ast.AST, b: ast.AST) -> bool:
    return ast.dump(a, annotate_fields=True, include_attributes=False) == ast.dump(
        b, annotate_fields=True, include_attributes=False
    )


def _parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    out: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            out[child] = parent
    return out


def _enclosing_if(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> ast.If | None:
    cur = node
    while cur in parents:
        cur = parents[cur]
        if isinstance(cur, ast.If):
            return cur
    return None


def _raise_joined_string(raise_node: ast.Raise) -> ast.JoinedStr | None:
    exc = raise_node.exc
    if not isinstance(exc, ast.Call):
        return None

    for arg in exc.args:
        if isinstance(arg, ast.JoinedStr):
            return arg
    return None


def _joined_string_text(joined: ast.JoinedStr) -> str:
    chunks = []
    for value in joined.values:
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            chunks.append(value.value)
        elif isinstance(value, ast.FormattedValue):
            chunks.append("{...}")
    return "".join(chunks)


def recover_expected_population_operand_patch(
    source: str,
    v186_summary: dict[str, Any],
    v186_contract: dict[str, Any],
) -> dict[str, Any]:
    if (
        v186_summary.get("decision")
        != "EXACT_V1185_HISTORICAL_FAILURE_ATTRIBUTED"
    ):
        raise RuntimeError(
            "v1.0.186 did not prove the exact post-load_symbols failure"
        )

    if not v186_summary.get("observed_123_vs_193_proven"):
        raise RuntimeError(
            "v1.0.186 did not prove exact observed 123 vs expected 193"
        )

    if (
        v186_summary.get("recommended_repair")
        != "PARAMETERIZE_ONLY_EXPECTED_SYMBOL_POPULATION_TO_GENUINE_HISTORICAL_123"
    ):
        raise RuntimeError(
            "v1.0.186 did not authorize expected-population-only parameterization"
        )

    if (
        v186_contract.get("decision")
        != "EXACT_V1185_HISTORICAL_FAILURE_ATTRIBUTED"
    ):
        raise RuntimeError(
            "v1.0.186 contract does not match the proven attribution"
        )

    tree = ast.parse(source)
    parents = _parent_map(tree)

    candidates = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Raise):
            continue

        joined = _raise_joined_string(node)
        if joined is None:
            continue

        rendered_shape = _joined_string_text(joined)
        if "current symbol count" not in rendered_shape:
            continue

        formatted = [
            value.value
            for value in joined.values
            if isinstance(value, ast.FormattedValue)
        ]

        if len(formatted) < 2:
            raise RuntimeError(
                "current-symbol-count Raise does not expose observed and expected "
                "formatted expressions"
            )

        observed_expr = formatted[0]
        expected_expr = formatted[1]

        if_node = _enclosing_if(node, parents)
        if if_node is None:
            raise RuntimeError(
                "current-symbol-count Raise has no enclosing If"
            )

        test = if_node.test
        if not isinstance(test, ast.Compare):
            raise RuntimeError(
                "current-symbol-count If condition is not an ast.Compare"
            )

        if len(test.ops) != 1 or len(test.comparators) != 1:
            raise RuntimeError(
                "current-symbol-count assertion must be a single comparison"
            )

        if not isinstance(test.ops[0], ast.NotEq):
            raise RuntimeError(
                "current-symbol-count assertion is not a != comparison"
            )

        left = test.left
        right = test.comparators[0]

        expected_side = None
        observed_side = None
        match_method = None

        if _ast_equivalent(expected_expr, left):
            expected_side = left
            observed_side = right
            match_method = "expected_fstring_expr_matches_compare_left"
        elif _ast_equivalent(expected_expr, right):
            expected_side = right
            observed_side = left
            match_method = "expected_fstring_expr_matches_compare_right"
        elif _ast_equivalent(observed_expr, left):
            observed_side = left
            expected_side = right
            match_method = "observed_fstring_expr_matches_compare_left"
        elif _ast_equivalent(observed_expr, right):
            observed_side = right
            expected_side = left
            match_method = "observed_fstring_expr_matches_compare_right"

        if expected_side is None:
            raise RuntimeError(
                "could not semantically match formatted observed/expected population "
                "expressions to enclosing comparison operands"
            )

        expected_source = ast.get_source_segment(source, expected_side) or ast.unparse(
            expected_side
        )
        observed_source = ast.get_source_segment(source, observed_side) or ast.unparse(
            observed_side
        )
        expected_message_source = (
            ast.get_source_segment(source, expected_expr) or ast.unparse(expected_expr)
        )
        observed_message_source = (
            ast.get_source_segment(source, observed_expr) or ast.unparse(observed_expr)
        )

        candidates.append({
            "raise_line": getattr(node, "lineno", None),
            "if_line": getattr(if_node, "lineno", None),
            "if_end_line": getattr(if_node, "end_lineno", None),
            "if_source": ast.get_source_segment(source, if_node) or ast.unparse(if_node),
            "comparison_source": ast.get_source_segment(source, test) or ast.unparse(test),
            "observed_operand_source": observed_source,
            "expected_operand_source": expected_source,
            "observed_message_expression_source": observed_message_source,
            "expected_message_expression_source": expected_message_source,
            "match_method": match_method,
            "operand_span": {
                "line_number": getattr(expected_side, "lineno", None),
                "col_offset": getattr(expected_side, "col_offset", None),
                "end_line_number": getattr(expected_side, "end_lineno", None),
                "end_col_offset": getattr(expected_side, "end_col_offset", None),
            },
        })

    if len(candidates) != 1:
        raise RuntimeError(
            f"expected exactly one semantic current-symbol-count assertion; "
            f"found {len(candidates)}: {candidates}"
        )

    rec = candidates[0]

    for key, value in rec["operand_span"].items():
        if value is None:
            raise RuntimeError(
                f"expected-population operand has incomplete AST source span: "
                f"{rec['operand_span']}"
            )

    return {
        **rec,
        "old_runtime_expected_population": 193,
        "new_historical_expected_population": 123,
    }


def apply_expected_population_operand_patch(
    source: str,
    patch: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    span = patch["operand_span"]
    source_lines = source.splitlines(keepends=True)

    def byte_col_to_char(line_text: str, byte_col: int) -> int:
        raw = line_text.encode("utf-8")
        return len(raw[:byte_col].decode("utf-8"))

    def absolute_offset(line_number: int, byte_col: int) -> int:
        line_text = source_lines[line_number - 1]
        char_col = byte_col_to_char(line_text, byte_col)
        return sum(len(x) for x in source_lines[: line_number - 1]) + char_col

    start = absolute_offset(
        int(span["line_number"]),
        int(span["col_offset"]),
    )
    end = absolute_offset(
        int(span["end_line_number"]),
        int(span["end_col_offset"]),
    )

    actual = source[start:end]
    expected_actual = patch["expected_operand_source"]

    if actual != expected_actual:
        raise RuntimeError(
            "expected-population operand source-span mismatch: "
            f"AST={expected_actual!r} physical={actual!r}"
        )

    patched = source[:start] + "123" + source[end:]

    # Reparse and re-prove that the same current-symbol-count assertion now
    # compares one side directly to literal integer 123.
    tree = ast.parse(patched)
    parents = _parent_map(tree)
    matches = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Raise):
            continue

        joined = _raise_joined_string(node)
        if joined is None:
            continue

        if "current symbol count" not in _joined_string_text(joined):
            continue

        if_node = _enclosing_if(node, parents)
        if if_node is None or not isinstance(if_node.test, ast.Compare):
            continue

        test = if_node.test
        if len(test.ops) != 1 or len(test.comparators) != 1:
            continue
        if not isinstance(test.ops[0], ast.NotEq):
            continue

        left = test.left
        right = test.comparators[0]

        literal_123_side = None
        other_side = None

        if isinstance(left, ast.Constant) and left.value == 123:
            literal_123_side = "left"
            other_side = right
        elif isinstance(right, ast.Constant) and right.value == 123:
            literal_123_side = "right"
            other_side = left

        if literal_123_side is not None:
            matches.append({
                "if_line": getattr(if_node, "lineno", None),
                "comparison_source": ast.get_source_segment(
                    patched, test
                ) or ast.unparse(test),
                "literal_123_side": literal_123_side,
                "other_operand_source": ast.get_source_segment(
                    patched, other_side
                ) or ast.unparse(other_side),
            })

    if len(matches) != 1:
        raise RuntimeError(
            f"patched source did not prove exactly one current-symbol-count "
            f"comparison against literal 123; found {len(matches)}: {matches}"
        )

    return patched, {
        "old_expected_operand_source": actual,
        "replacement_source": "123",
        "semantic_match_method": patch["match_method"],
        "patched_assertion": matches[0],
        "runtime_proof_source": "v1.0.186 exact 123 != 193 failure",
    }


def build_shadow_source(
    source: str,
    historical_request_rel: str,
    reconstructed_summary_rel: str,
    current_request: dict[str, Any],
    load_symbols_patch: dict[str, Any],
    expected_population_patch: dict[str, Any],
    v186_summary_for_population_patch: dict[str, Any],
    v186_contract_for_population_patch: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    output = exact_output_literal(source)
    dates = date_literals(source)
    selected_request = current_request["selected"]
    selected_summary = exact_search_request_summary_literal(source)

    replacements: list[dict[str, Any]] = []

    def add_span(
        rec: dict[str, Any],
        replacement: str,
        reason: str,
    ) -> None:
        replacements.append({
            "line_number": int(rec["line_number"]),
            "col_offset": int(rec["col_offset"]),
            "end_line_number": int(rec["end_line_number"]),
            "end_col_offset": int(rec["end_col_offset"]),
            "expected": rec["value"],
            "replacement": replacement,
            "reason": reason,
        })

    add_span(
        output,
        SHADOW_OUTPUT_LITERAL,
        "shadow_output_sink",
    )

    add_span(
        selected_request,
        historical_request_rel,
        "historical_search_request_rows_path",
    )

    add_span(
        selected_summary,
        reconstructed_summary_rel,
        "historical_reconstructed_req_summary_path",
    )

    # New v1.0.185 repair: exactly one load_symbols row-date field alias.
    add_span(
        load_symbols_patch["literal"],
        load_symbols_patch["new_date_field"],
        "load_symbols_historical_date_field",
    )

    for rec in dates:
        replacement = (
            rec["value"]
            .replace(ACCEPTED_DATE, TARGET_DATE)
            .replace(ACCEPTED_COMPACT, TARGET_COMPACT)
        )

        if replacement == rec["value"]:
            raise RuntimeError(
                f"date literal failed to transform: {rec['value']!r}"
            )

        add_span(
            rec,
            replacement,
            "historical_decision_date",
        )

    patched, applied = apply_replacements(
        source,
        replacements,
    )

    # IMPORTANT v1.0.189 patcher correction:
    # Earlier string/path/date substitutions may shift physical source offsets.
    # Re-discover the expected-population operand semantically on the already
    # string-patched source before applying the population operand replacement.
    expected_population_patch_after_string_replacements = (
        recover_expected_population_operand_patch(
            patched,
            v186_summary_for_population_patch,
            v186_contract_for_population_patch,
        )
    )

    patched, expected_population_patch_evidence = (
        apply_expected_population_operand_patch(
            patched,
            expected_population_patch_after_string_replacements,
        )
    )

    shadow_literals = source_string_literals(patched)
    shadow_values = [rec["value"] for rec in shadow_literals]

    required_values = (
        SHADOW_OUTPUT_LITERAL,
        historical_request_rel,
        reconstructed_summary_rel,
    )
    for required_value in required_values:
        if required_value not in shadow_values:
            raise RuntimeError(
                f"required shadow dependency not present after patch: "
                f"{required_value}"
            )

    if any(
        ACCEPTED_DATE in value or ACCEPTED_COMPACT in value
        for value in shadow_values
    ):
        raise RuntimeError(
            "accepted current-date literal remains after historical parameterization"
        )

    if not any(
        TARGET_DATE in value or TARGET_COMPACT in value
        for value in shadow_values
    ):
        raise RuntimeError(
            "target historical date not present after parameterization"
        )

    load_symbols_after = inspect_load_symbols_date_key_after_patch(
        patched,
        load_symbols_patch["new_date_field"],
    )

    if load_symbols_after["expected_date_field_occurrences"] < 1:
        raise RuntimeError(
            "patched load_symbols does not contain proven historical date field"
        )

    return patched, {
        "replacement_engine": "complete_ast_constant_source_span_parenthesized_validation",
        "implicit_string_concatenation_supported": True,
        "output_literal": output,
        "current_search_request_selected": selected_request,
        "historical_search_request_relative": historical_request_rel,
        "current_search_request_summary_selected": selected_summary,
        "reconstructed_req_summary_relative": reconstructed_summary_rel,
        "load_symbols_date_field_patch": load_symbols_patch,
        "load_symbols_after_patch": load_symbols_after,
        "expected_population_operand_patch_original_source": (
            expected_population_patch
        ),
        "expected_population_operand_patch_after_string_replacements": (
            expected_population_patch_after_string_replacements
        ),
        "expected_population_operand_patch_evidence": (
            expected_population_patch_evidence
        ),
        "date_literals": dates,
        "applied_replacements": applied,
        "replacement_count": len(applied),
    }

def finite(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def resolve_field(fields: list[str], aliases: tuple[str, ...]) -> str | None:
    lookup = {norm(x): x for x in fields}
    for alias in aliases:
        if norm(alias) in lookup:
            return lookup[norm(alias)]
    return None


def normalize_right(v: Any) -> str | None:
    s = str(v).strip().lower()
    if s in {"c", "call", "calls"}:
        return "call"
    if s in {"p", "put", "puts"}:
        return "put"
    return None


def normalize_date(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    for candidate in (s[:10], s):
        try:
            return datetime.fromisoformat(
                candidate.replace("Z", "+00:00")
            ).date().isoformat()
        except Exception:
            pass
    return None


def inspect_chain(path: Path) -> dict[str, Any]:
    rows = 0
    fields = None
    mapping = None
    date_fields = []
    date_values = collections.Counter()
    symbols = set()
    contract_keys = collections.Counter()

    finite_delta = 0
    finite_iv = 0
    atm_call = 0
    atm_put = 0
    wing_call = 0
    wing_put = 0

    with path.open("r", encoding="utf-8-sig", errors="strict") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"{path}:{line_no}: expected JSON object")

            if fields is None:
                fields = list(obj.keys())
                mapping = {
                    semantic: resolve_field(fields, aliases)
                    for semantic, aliases in FIELD_ALIASES.items()
                }
                date_fields = [
                    field for field in fields
                    if norm(field) in DATE_FIELD_ALIASES
                ]

            rows += 1

            sf = mapping.get("symbol")
            ef = mapping.get("expiration")
            kf = mapping.get("strike")
            rf = mapping.get("right")
            df = mapping.get("delta")
            ivf = mapping.get("iv")

            symbol = (
                str(obj.get(sf)).upper().strip()
                if sf and obj.get(sf) is not None
                else None
            )
            if symbol:
                symbols.add(symbol)

            right = normalize_right(obj.get(rf)) if rf else None
            delta = finite(obj.get(df)) if df else None
            iv = finite(obj.get(ivf)) if ivf else None

            if delta is not None:
                finite_delta += 1
            if iv is not None:
                finite_iv += 1

            if right == "call" and delta is not None:
                if abs(delta - 0.50) <= 0.15:
                    atm_call += 1
                if abs(delta - 0.25) <= 0.10:
                    wing_call += 1

            if right == "put" and delta is not None:
                if abs(delta + 0.50) <= 0.15:
                    atm_put += 1
                if abs(delta + 0.25) <= 0.10:
                    wing_put += 1

            if (
                symbol
                and ef and obj.get(ef) is not None
                and kf and finite(obj.get(kf)) is not None
                and right
            ):
                contract_keys[
                    (
                        symbol,
                        str(obj.get(ef)),
                        right,
                        float(obj.get(kf)),
                    )
                ] += 1

            for field in date_fields:
                d = normalize_date(obj.get(field))
                if d:
                    date_values[(field, d)] += 1

    missing = [
        semantic for semantic in (
            "symbol", "expiration", "strike", "right", "delta", "iv"
        )
        if not mapping or not mapping.get(semantic)
    ]

    duplicate_rows = int(
        sum(v - 1 for v in contract_keys.values() if v > 1)
    )

    non_target_dates = [
        {
            "field": field,
            "date": date,
            "count": count,
        }
        for (field, date), count in date_values.items()
        if date != TARGET_DATE
    ]

    target_date_counts = {
        field: int(date_values.get((field, TARGET_DATE), 0))
        for field in date_fields
    }

    surface_ready = (
        rows > 0
        and not missing
        and finite_delta > 0
        and finite_iv > 0
        and atm_call > 0
        and atm_put > 0
        and wing_call > 0
        and wing_put > 0
    )

    return {
        "row_count": rows,
        "symbol_count": len(symbols),
        "field_mapping": mapping,
        "date_fields": date_fields,
        "target_date_counts": target_date_counts,
        "non_target_dates": non_target_dates[:100],
        "contract_key_count": len(contract_keys),
        "duplicate_contract_key_rows": duplicate_rows,
        "finite_delta_rows": finite_delta,
        "finite_iv_rows": finite_iv,
        "atm_call_capable_rows": atm_call,
        "atm_put_capable_rows": atm_put,
        "wing_call_capable_rows": wing_call,
        "wing_put_capable_rows": wing_put,
        "missing_required_surface_fields": missing,
        "surface_ready": surface_ready,
    }


def find_chain_jsonl(root: Path) -> list[Path]:
    if not root.exists():
        return []
    return sorted([
        p for p in root.rglob("*.jsonl")
        if p.is_file() and "current_option_chain" in p.name.lower()
    ])


def cleanup_temp(path: Path) -> dict[str, Any]:
    existed = path.exists()
    removed = False
    try:
        if existed:
            path.unlink()
            removed = True
    finally:
        after = path.exists()
    return {
        "path": str(path),
        "existed_before_cleanup": existed,
        "removed": removed,
        "exists_after_cleanup": after,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "v171_summary": repo / V171_SUMMARY_REL,
        "v171_evidence": repo / V171_EVIDENCE_REL,
        "v179_summary": repo / V179_SUMMARY_REL,
        "v179_contract": repo / V179_CONTRACT_REL,
        "v184_evidence": repo / V184_EVIDENCE_REL,
        "v184_contract": repo / V184_CONTRACT_REL,
        "v184_summary": repo / V184_SUMMARY_REL,
        "v186_summary": repo / V186_SUMMARY_REL,
        "v186_contract": repo / V186_CONTRACT_REL,
        "v168_evidence": repo / V168_EVIDENCE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    v171 = read_json(required["v171_summary"])
    if v171.get("decision") != "EXACT_20260710_SEARCH_REQUEST_ARTIFACT_RECOVERED":
        raise RuntimeError("v1.0.171 did not recover exact July 10 search request")
    if not v171.get("selected_unique"):
        raise RuntimeError("v1.0.171 selected July 10 request is not unique")

    selected = v171.get("selected_candidate") or {}
    historical_rel = selected.get("relative")
    if not historical_rel:
        raise RuntimeError("v1.0.171 selected candidate has no relative path")

    historical_request = repo / historical_rel
    if not historical_request.is_file():
        raise RuntimeError(
            f"selected July 10 search request is missing: {historical_request}"
        )

    request_inspection = inspect_request_jsonl(historical_request)

    if TARGET_DATE not in request_inspection["decision_date_counts"]:
        raise RuntimeError(
            "selected historical search request does not physically contain target decision date"
        )

    v179_summary = read_json(required["v179_summary"])
    if v179_summary.get("decision") != "20260710_REQ_SUMMARY_RECONSTRUCTION_PROVEN":
        raise RuntimeError(
            "v1.0.179 did not prove July 10 req_summary reconstruction"
        )

    if v179_summary.get("unresolved_required_fields"):
        raise RuntimeError(
            "v1.0.179 reconstruction still has unresolved required fields"
        )

    reconstructed_summary_raw = v179_summary.get("reconstructed_summary")
    if not reconstructed_summary_raw:
        raise RuntimeError(
            "v1.0.179 summary contains no reconstructed req_summary path"
        )

    reconstructed_summary_path = Path(reconstructed_summary_raw)
    if not reconstructed_summary_path.is_absolute():
        reconstructed_summary_path = repo / reconstructed_summary_raw

    if not reconstructed_summary_path.is_file():
        raise RuntimeError(
            f"reconstructed req_summary missing: {reconstructed_summary_path}"
        )

    reconstructed_summary_inspection = inspect_reconstructed_summary(
        reconstructed_summary_path
    )

    reconstructed_summary_rel = str(
        reconstructed_summary_path.resolve().relative_to(repo.resolve())
    ).replace("\\", "/")

    v184_summary = read_json(required["v184_summary"])
    if (
        v184_summary.get("decision")
        != "LOAD_SYMBOLS_HISTORICAL_BINDING_REPAIR_CONTRACT_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.184 did not prove load_symbols historical binding repair"
        )

    if v184_summary.get("historical_symbols") != 123:
        raise RuntimeError(
            f"v1.0.184 no longer proves 123 historical symbols: "
            f"{v184_summary.get('historical_symbols')}"
        )

    v184_evidence = read_json(required["v184_evidence"])
    v184_contract = read_json(required["v184_contract"])

    v186_summary = read_json(required["v186_summary"])
    v186_contract = read_json(required["v186_contract"])

    if (
        v186_summary.get("decision")
        != "EXACT_V1185_HISTORICAL_FAILURE_ATTRIBUTED"
    ):
        raise RuntimeError(
            "v1.0.186 did not prove exact v1.0.185 failure"
        )

    if not v186_summary.get("observed_123_vs_193_proven"):
        raise RuntimeError(
            "v1.0.186 did not prove exact observed 123 vs expected 193"
        )

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    v168 = read_json(required["v168_evidence"])
    invocation_args = v168.get("invocation_args") or []
    if "--repo" not in invocation_args or "--workers" not in invocation_args:
        raise RuntimeError("v1.0.168 accepted invocation contract missing")

    v171_evidence = read_json(required["v171_evidence"])

    source_path = required["source"]
    source = source_path.read_text(encoding="utf-8", errors="strict")

    current_request = choose_current_request_literal(
        source,
        repo,
        v171_evidence,
    )

    load_symbols_patch = recover_load_symbols_date_field_patch(
        source,
        v184_evidence,
        v184_contract,
    )

    expected_population_patch = recover_expected_population_operand_patch(
        source,
        v186_summary,
        v186_contract,
    )

    patched, patch_evidence = build_shadow_source(
        source,
        historical_rel,
        reconstructed_summary_rel,
        current_request,
        load_symbols_patch,
        expected_population_patch,
        v186_summary,
        v186_contract,
    )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    source_evidence_path = out_dir / (
        "accepted_stage04a_historical_expected_population_operand_final_shadow_v1189.py.txt"
    )
    source_evidence_path.write_text(patched, encoding="utf-8")

    temp_shadow = source_path.parent / TEMP_SHADOW_NAME
    if temp_shadow.exists():
        raise RuntimeError(
            f"temporary shadow script already exists; refusing overwrite: {temp_shadow}"
        )

    run_root = repo / SHADOW_OUTPUT_LITERAL
    if run_root.exists():
        shutil.rmtree(run_root)

    source_sha_before = sha256_file(source_path)

    print("--- historical expected-population-operand FINAL canary v1.0.189 ---")
    print(f"target date:                  {TARGET_DATE}")
    print(f"historical request:           {historical_rel}")
    print(f"request rows:                 {request_inspection['row_count']}")
    print(f"request symbols:              {request_inspection['symbol_count']}")
    print(f"request dates:                {request_inspection['decision_date_counts']}")
    print(f"request horizons:             {request_inspection['horizons']}")
    print(
        "reconstructed req_summary:   "
        + reconstructed_summary_rel
    )
    print(
        "req_summary decision date:    "
        + str(reconstructed_summary_inspection["decision_date"])
    )
    print(
        "v1.0.179 unresolved fields:   "
        + str(v179_summary.get("unresolved_required_fields"))
    )
    print(
        "load_symbols date field:      "
        + f"{load_symbols_patch['old_date_field']} -> "
        + f"{load_symbols_patch['new_date_field']}"
    )
    print(
        "load_symbols symbol field:    "
        + str(load_symbols_patch["symbol_field"])
    )
    print(
        "expected population operand:  "
        + expected_population_patch["expected_operand_source"]
        + " -> 123"
    )
    print(
        "population operand match:     "
        + expected_population_patch["match_method"]
    )
    print(
        "population span timing:       "
        + "rediscovered_after_string_replacements"
    )
    print("population assertion bypass:  NO")
    print("date mismatch bypass:         NO")
    print("search request synthesized:   NO")
    print("accepted producer mutation:   NONE")
    print("full history materialization: NO")
    print("Forecast mutation:            NO")
    print("Opportunity mutation:         NO")
    print("Construction mutation:        NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- current request binding recovered from accepted producer ---")
    sel = current_request["selected"]
    print(f"line:                         {sel['line_number']}")
    print(f"literal:                      {sel['value']}")
    print(f"resolved:                     {sel['resolved']}")
    print(f"score:                        {sel['score']}")
    print(f"reasons:                      {sel['reasons']}")
    print()

    print("--- shadow replacements ---")
    for rec in patch_evidence["applied_replacements"]:
        print(
            f"{rec['reason']}: {rec['original']!r} -> {rec['replacement']!r}"
        )
    print()

    proc = None
    outputs = []
    inspection = None
    cleanup = None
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

        outputs = find_chain_jsonl(run_root)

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
            blockers.append(f"historical_shadow_execution_failed:{proc.returncode}")

        if len(outputs) != 1:
            blockers.append(
                f"expected_one_historical_current_chain_jsonl_found_{len(outputs)}"
            )

        if not blockers and len(outputs) == 1:
            inspection = inspect_chain(outputs[0])

            print("--- historical chain compact ---")
            print(f"rows:                         {inspection['row_count']}")
            print(f"symbols:                      {inspection['symbol_count']}")
            print(f"contract keys:                {inspection['contract_key_count']}")
            print(f"duplicate key rows:           {inspection['duplicate_contract_key_rows']}")
            print(f"finite delta rows:            {inspection['finite_delta_rows']}")
            print(f"finite IV rows:               {inspection['finite_iv_rows']}")
            print(f"ATM call-capable rows:        {inspection['atm_call_capable_rows']}")
            print(f"ATM put-capable rows:         {inspection['atm_put_capable_rows']}")
            print(f"25d call-capable rows:        {inspection['wing_call_capable_rows']}")
            print(f"25d put-capable rows:         {inspection['wing_put_capable_rows']}")
            print(f"surface-ready:                {inspection['surface_ready']}")
            print(f"date fields:                  {inspection['date_fields']}")
            print(f"target-date counts:           {inspection['target_date_counts']}")
            print(f"field mapping:                {json.dumps(inspection['field_mapping'], sort_keys=True)}")
            print()

            if inspection["duplicate_contract_key_rows"] != 0:
                blockers.append(
                    f"duplicate_contract_key_rows:{inspection['duplicate_contract_key_rows']}"
                )

            if inspection["missing_required_surface_fields"]:
                blockers.append(
                    "missing_surface_fields:"
                    + ",".join(inspection["missing_required_surface_fields"])
                )

            if not inspection["surface_ready"]:
                blockers.append("historical_chain_not_surface_ready")

            if inspection["date_fields"]:
                if inspection["non_target_dates"]:
                    blockers.append("historical_chain_contains_non_target_date_values")
                if sum(inspection["target_date_counts"].values()) == 0:
                    blockers.append("historical_chain_date_fields_do_not_show_target_date")
            else:
                warnings.append(
                    "historical chain emits no explicit date field; "
                    "date provenance rests on producer + request binding"
                )

    finally:
        cleanup = cleanup_temp(temp_shadow)

    if cleanup["exists_after_cleanup"]:
        blockers.append("temporary_shadow_cleanup_failed")

    source_sha_after = sha256_file(source_path)
    source_unchanged = source_sha_before == source_sha_after

    if not source_unchanged:
        blockers.append("accepted_stage04a_source_mutated")

    if not blockers:
        decision = "HISTORICAL_EXPECTED_POPULATION_OPERAND_FINAL_CANARY_PROVEN"
        next_gate = "BUILD_HISTORICAL_PHYSICAL_SURFACE_PANEL"
        ready = True
    else:
        decision = "HISTORICAL_EXPECTED_POPULATION_OPERAND_FINAL_CANARY_BLOCKED"
        next_gate = "PIVOT_TO_CHAIN_LOADER_EXTRACTION_AFTER_FINAL_CANARY_FAILURE"
        ready = False

    evidence = {
        "artifact_type": "signalforge_historical_expected_population_operand_final_canary_evidence",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "historical_search_request": str(historical_request),
        "historical_search_request_inspection": request_inspection,
        "reconstructed_req_summary": reconstructed_summary_rel,
        "reconstructed_req_summary_inspection": reconstructed_summary_inspection,
        "v179_reconstruction_summary": v179_summary,
        "v184_binding_summary": v184_summary,
        "v184_binding_contract": v184_contract,
        "load_symbols_date_field_patch": load_symbols_patch,
        "expected_population_operand_patch": expected_population_patch,
        "v186_failure_summary": v186_summary,
        "current_search_request_binding": current_request,
        "patch_evidence": patch_evidence,
        "invocation_args": invocation_args,
        "shadow_source_evidence": str(source_evidence_path),
        "temporary_shadow": str(temp_shadow),
        "temporary_shadow_cleanup": cleanup,
        "run_root": str(run_root),
        "returncode": proc.returncode if proc else None,
        "stdout": proc.stdout[-50000:] if proc else None,
        "stderr": proc.stderr[-50000:] if proc else None,
        "output_candidates": [str(p) for p in outputs],
        "historical_chain_inspection": inspection,
        "accepted_source_unchanged": source_unchanged,
    }

    evidence_path = out_dir / "historical_expected_population_operand_final_canary_evidence_v1189.json"
    evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_historical_expected_population_operand_final_canary_contract",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "historical_search_request": historical_rel,
        "historical_search_request_synthesized": False,
        "search_request_date_mismatch_bypass_allowed": False,
        "accepted_invocation_reused": True,
        "real_script_multiprocessing_execution_used": True,
        "exact_dependency_parameterization": [
            "decision_date_literals",
            "search_request_rows_path",
            "reconstructed_req_summary_path",
            "load_symbols_date_field",
            "expected_symbol_population_operand",
            "output_sink",
        ],
        "req_summary_reconstruction_authority": (
            "v1.0.179 20260710_REQ_SUMMARY_RECONSTRUCTION_PROVEN"
        ),
        "req_summary_unresolved_required_fields_allowed": False,
        "load_symbols_date_field_authority": (
            "v1.0.184 LOAD_SYMBOLS_HISTORICAL_BINDING_REPAIR_CONTRACT_PROVEN"
        ),
        "population_assertion_bypass_allowed": False,
        "expected_population_operand_parameterization_authority": (
            "v1.0.186 exact runtime proof: current symbol count 123 != 193"
        ),
        "expected_population_parameterized_to": 123,
        "population_operand_span_policy": (
            "rediscover_semantically_after_all_prior_string_replacements"
        ),
        "accepted_source_edit_allowed": False,
        "full_history_materialized": False,
        "forecast_mutated": False,
        "opportunity_mutated": False,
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

    contract_path = out_dir / "historical_expected_population_operand_final_canary_contract_v1189.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_historical_expected_population_operand_final_canary_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "target_date": TARGET_DATE,
        "historical_search_request": historical_rel,
        "reconstructed_req_summary": reconstructed_summary_rel,
        "load_symbols_old_date_field": load_symbols_patch["old_date_field"],
        "load_symbols_new_date_field": load_symbols_patch["new_date_field"],
        "load_symbols_symbol_field": load_symbols_patch["symbol_field"],
        "expected_population_operand_before": (
            expected_population_patch["expected_operand_source"]
        ),
        "expected_population_after": 123,
        "expected_population_match_method": expected_population_patch[
            "match_method"
        ],
        "historical_request_rows": request_inspection["row_count"],
        "historical_request_symbols": request_inspection["symbol_count"],
        "shadow_returncode": proc.returncode if proc else None,
        "historical_chain": str(outputs[0]) if len(outputs) == 1 else None,
        "historical_rows": inspection.get("row_count") if inspection else None,
        "historical_symbols": inspection.get("symbol_count") if inspection else None,
        "duplicate_contract_key_rows": (
            inspection.get("duplicate_contract_key_rows") if inspection else None
        ),
        "finite_delta_rows": inspection.get("finite_delta_rows") if inspection else None,
        "finite_iv_rows": inspection.get("finite_iv_rows") if inspection else None,
        "surface_ready": inspection.get("surface_ready") if inspection else False,
        "target_date_counts": inspection.get("target_date_counts") if inspection else None,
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

    summary_path = out_dir / "historical_expected_population_operand_final_canary_summary_v1189.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"target_date:                  {TARGET_DATE}")
    print(f"historical_request:           {historical_rel}")
    print(f"reconstructed_req_summary:    {reconstructed_summary_rel}")
    print(
        f"load_symbols_date_field:      "
        f"{load_symbols_patch['old_date_field']} -> "
        f"{load_symbols_patch['new_date_field']}"
    )
    print(f"load_symbols_symbol_field:    {load_symbols_patch['symbol_field']}")
    print(
        "expected_population_operand:  "
        + expected_population_patch["expected_operand_source"]
        + " -> 123"
    )
    print(
        "population_operand_match:     "
        + expected_population_patch["match_method"]
    )
    print(
        "population_span_timing:       "
        + "rediscovered_after_string_replacements"
    )
    print(f"historical_request_rows:      {request_inspection['row_count']}")
    print(f"historical_request_symbols:   {request_inspection['symbol_count']}")
    print(f"shadow_returncode:            {summary['shadow_returncode']}")
    print(f"historical_rows:              {summary['historical_rows']}")
    print(f"historical_symbols:           {summary['historical_symbols']}")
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
