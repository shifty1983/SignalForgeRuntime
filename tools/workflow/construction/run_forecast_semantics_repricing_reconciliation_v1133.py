from __future__ import annotations

import argparse
import ast
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.133"
DAY = "2026-08-27"

FORECAST_ROWS_REL = Path(
    "artifacts/current_run/02_forecast/02C_frozen_v148/"
    "signalforge_calibrated_forecast_replay_v148.jsonl"
)
SCORING_SUMMARY_REL = Path(
    "artifacts/current_run/04_forecast_distribution_scoring_contract_v1132/"
    "forecast_distribution_scoring_contract_summary_v1132.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_forecast_semantics_repricing_reconciliation_v1133"
)

FORECAST_SEARCH_ROOTS = (
    Path("src/signalforge/engines/forecasting"),
    Path("src/signalforge/engines/opportunity"),
    Path("src/signalforge/decision_architecture"),
    Path("artifacts/current_run/02_forecast"),
)

PRICING_SEARCH_ROOTS = (
    Path("src/signalforge/engines"),
    Path("src/signalforge/decision_architecture"),
    Path("src/signalforge/backtesting"),
)

SEMANTIC_FIELDS = (
    "expected_absolute_move",
    "expected_return",
    "probability_up",
)

MAX_TEXT_BYTES = 8_000_000
CONTEXT_RADIUS = 6


def read_json(path: Path) -> dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"expected JSON object: {path}")
    return obj


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"{path}:{line_no}: row is not object")
            rows.append(obj)
    return rows


def finite(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def flatten(obj: Any, prefix: str = "") -> dict[str, Any]:
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, dict):
                out.update(flatten(v, p))
            elif isinstance(v, list):
                out[p] = v
            else:
                out[p] = v
    return out


def collect_semantic_contexts(repo: Path) -> dict[str, list[dict[str, Any]]]:
    hits = {f: [] for f in SEMANTIC_FIELDS}

    for rel in FORECAST_SEARCH_ROOTS:
        root = repo / rel
        if not root.exists():
            continue

        for p in root.rglob("*"):
            if not p.is_file():
                continue
            if p.suffix.lower() not in {
                ".py", ".ps1", ".json", ".md", ".txt", ".yaml", ".yml", ".toml"
            }:
                continue
            try:
                if p.stat().st_size > MAX_TEXT_BYTES:
                    continue
                text = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue

            lines = text.splitlines()
            for idx, line in enumerate(lines):
                low = line.lower()
                for field in SEMANTIC_FIELDS:
                    if field not in low:
                        continue
                    start = max(0, idx - CONTEXT_RADIUS)
                    end = min(len(lines), idx + CONTEXT_RADIUS + 1)
                    hits[field].append({
                        "path": str(p),
                        "relative": str(p.relative_to(repo)),
                        "line_number": idx + 1,
                        "context": lines[start:end],
                    })
    return hits


def classify_expected_absolute_move(hits: list[dict[str, Any]]) -> dict[str, Any]:
    strong = []
    suggestive = []
    conflicting = []

    strong_patterns = (
        r"expected_absolute_move.{0,220}(?:e\[?\|?r\|?\]?|expected absolute return|mean absolute return|mean abs return|absolute return target|forward_absolute_return|abs_return)",
        r"(?:e\[?\|?r\|?\]?|expected absolute return|mean absolute return|mean abs return|absolute return target|forward_absolute_return|abs_return).{0,220}expected_absolute_move",
        r"expected_absolute_move.{0,220}(?:mean|average|expected).{0,100}(?:absolute|abs).{0,100}(?:return|move)",
        r"(?:mean|average|expected).{0,100}(?:absolute|abs).{0,100}(?:return|move).{0,220}expected_absolute_move",
    )
    conflicting_patterns = (
        r"expected_absolute_move.{0,220}(?:median|quantile|p50|range|high_low|volatility|standard deviation|stddev|sigma)",
        r"(?:median|quantile|p50|range|high_low|volatility|standard deviation|stddev|sigma).{0,220}expected_absolute_move",
    )
    suggestive_patterns = (
        r"expected_absolute_move.{0,180}(?:absolute|abs|target|forecast)",
        r"(?:absolute|abs|target|forecast).{0,180}expected_absolute_move",
    )

    for hit in hits:
        blob = "\n".join(hit["context"]).lower()
        if any(re.search(p, blob, flags=re.S) for p in strong_patterns):
            strong.append(hit)
        elif any(re.search(p, blob, flags=re.S) for p in conflicting_patterns):
            conflicting.append(hit)
        elif any(re.search(p, blob, flags=re.S) for p in suggestive_patterns):
            suggestive.append(hit)

    if strong and not conflicting:
        status = "literal_expected_absolute_return_semantics_proven"
    elif conflicting:
        status = "nonliteral_or_conflicting_semantics_present"
    else:
        status = "literal_expected_absolute_return_semantics_not_proven"

    return {
        "status": status,
        "strong_evidence_count": len(strong),
        "suggestive_evidence_count": len(suggestive),
        "conflicting_evidence_count": len(conflicting),
        "strong_evidence": strong[:40],
        "suggestive_evidence": suggestive[:40],
        "conflicting_evidence": conflicting[:40],
    }


def invariant_exceptions(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []

    for r in rows:
        fc = r.get("forecast")
        if not isinstance(fc, dict):
            continue

        p = finite(fc.get("probability_up"))
        mu = finite(fc.get("expected_return"))
        a = finite(fc.get("expected_absolute_move"))
        if p is None or mu is None or a is None:
            continue

        if a + 1e-15 >= abs(mu):
            continue

        flat = flatten(r)
        diagnostics = {
            k: v for k, v in flat.items()
            if any(token in k.lower() for token in (
                "raw", "target", "model", "calibr", "source", "residual",
                "scale", "clip", "floor", "ceiling", "quantile", "interval",
            ))
        }

        out.append({
            "symbol": r.get("symbol"),
            "horizon_days": r.get("horizon_days"),
            "decision_date": r.get("decision_date"),
            "probability_up": p,
            "expected_return": mu,
            "expected_absolute_move": a,
            "abs_expected_return": abs(mu),
            "absolute_move_minus_abs_expected_return": a - abs(mu),
            "absolute_move_to_abs_expected_return_ratio": (
                a / abs(mu) if abs(mu) > 0 else None
            ),
            "forecast": fc,
            "diagnostics": diagnostics,
        })

    return out


def callable_inventory(repo: Path) -> list[dict[str, Any]]:
    items = []

    for rel in PRICING_SEARCH_ROOTS:
        root = repo / rel
        if not root.exists():
            continue

        for p in root.rglob("*.py"):
            if not p.is_file():
                continue
            try:
                if p.stat().st_size > MAX_TEXT_BYTES:
                    continue
                text = p.read_text(encoding="utf-8", errors="ignore")
                tree = ast.parse(text, filename=str(p))
            except (OSError, SyntaxError):
                continue

            relpath = str(p.relative_to(repo)).replace("\\", "/")
            path_low = relpath.lower()
            lines = text.splitlines()

            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue

                name = node.name
                low_name = name.lower()
                doc = (ast.get_docstring(node) or "").lower()
                src_line = (
                    lines[node.lineno - 1].strip()
                    if 0 < node.lineno <= len(lines)
                    else ""
                )
                blob = f"{low_name}\n{doc}\n{src_line.lower()}"

                pricing_name = any(token in low_name for token in (
                    "price", "pric", "reprice", "payoff", "settle",
                    "intrinsic", "black", "bsm", "mark_to_market",
                ))
                pricing_doc = any(token in blob for token in (
                    "black-scholes", "black scholes", "mark-to-market",
                    "mark to market", "theoretical price", "option price",
                    "reprice", "repricing", "payoff", "intrinsic value",
                    "settlement",
                ))
                if not (pricing_name or pricing_doc):
                    continue

                if isinstance(node, ast.ClassDef):
                    args = []
                    kind = "class"
                    signature = f"class {name}"
                else:
                    args = [a.arg for a in node.args.args]
                    kind = "function"
                    signature = f"{name}({', '.join(args)})"

                args_low = {a.lower() for a in args}

                has_spot = bool(args_low & {
                    "spot", "underlying", "underlying_price", "s", "stock_price"
                })
                has_strike = bool(args_low & {"strike", "k"})
                has_time = bool(args_low & {
                    "time_to_expiry", "tte", "t", "dte", "days_to_expiration",
                    "expiry", "expiration"
                })
                has_vol = bool(args_low & {
                    "vol", "volatility", "iv", "implied_volatility", "sigma"
                })
                has_rate = bool(args_low & {"rate", "risk_free_rate", "r"})

                historical_hint = (
                    "/backtesting/" in path_low
                    or "historical" in path_low
                    or "settlement" in low_name
                    or "settlement" in doc
                    or "outcome" in path_low
                )

                score = 0
                if "/engines/" in path_low and "/backtesting/" not in path_low:
                    score += 25
                if has_spot:
                    score += 20
                if has_strike:
                    score += 20
                if has_time:
                    score += 20
                if has_vol:
                    score += 20
                if has_rate:
                    score += 5
                if any(t in blob for t in (
                    "black-scholes", "black scholes", "bsm",
                    "mark-to-market", "mark to market", "reprice",
                    "theoretical price"
                )):
                    score += 30
                if historical_hint:
                    score -= 50

                items.append({
                    "path": str(p),
                    "relative": relpath,
                    "kind": kind,
                    "name": name,
                    "signature": signature,
                    "line_number": node.lineno,
                    "arguments": args,
                    "docstring": (ast.get_docstring(node) or "")[:1200],
                    "has_spot_input": has_spot,
                    "has_strike_input": has_strike,
                    "has_time_input": has_time,
                    "has_vol_input": has_vol,
                    "has_rate_input": has_rate,
                    "historical_only_hint": historical_hint,
                    "repricer_evidence_score": score,
                })

    items.sort(
        key=lambda x: (
            -x["repricer_evidence_score"],
            x["relative"],
            x["line_number"],
        )
    )
    return items


def source_context(path: Path, line_no: int, radius: int = 18) -> list[str]:
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return []
    start = max(0, line_no - 1 - radius)
    end = min(len(lines), line_no + radius)
    return lines[start:end]


def classify_repricer(repo: Path, inventory: list[dict[str, Any]]) -> dict[str, Any]:
    high = [
        x for x in inventory
        if x["repricer_evidence_score"] >= 90
        and not x["historical_only_hint"]
    ]
    medium = [
        x for x in inventory
        if x["repricer_evidence_score"] >= 55
        and not x["historical_only_hint"]
    ]

    if high:
        status = "callable_core_horizon_repricing_candidate_found"
        selected = high[0]
    elif medium:
        status = "possible_core_repricing_candidate_requires_api_validation"
        selected = medium[0]
    else:
        status = "no_callable_core_horizon_repricing_candidate_proven"
        selected = None

    top = []
    for item in inventory[:30]:
        rec = dict(item)
        rec["source_context"] = source_context(
            Path(item["path"]), item["line_number"]
        )
        top.append(rec)

    return {
        "status": status,
        "selected_candidate": selected,
        "high_confidence_candidate_count": len(high),
        "medium_confidence_candidate_count": len(medium),
        "top_candidates_with_context": top,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    forecast_path = repo / FORECAST_ROWS_REL
    scoring_path = repo / SCORING_SUMMARY_REL

    for p in (forecast_path, scoring_path):
        if not p.is_file():
            raise RuntimeError(f"missing required input: {p}")

    scoring = read_json(scoring_path)
    if scoring.get("decision") != "FORECAST_DISTRIBUTION_SCORING_CONTRACT_BLOCKED":
        raise RuntimeError(
            "v1.0.133 expects the v1.0.132 blocked scoring-contract artifact"
        )

    rows = [
        r for r in read_jsonl(forecast_path)
        if str(r.get("decision_date") or "")[:10] == DAY
    ]
    if len(rows) != 965:
        raise RuntimeError(f"forecast row count {len(rows)} != 965")

    print("--- forecast semantics + repricing reconciliation v1.0.133 ---", flush=True)
    print(f"decision date:               {DAY}", flush=True)
    print(f"frozen v1.4.8 rows:          {len(rows)}", flush=True)
    print("Forecast mutation:           NONE", flush=True)
    print("candidate ranking:           NOT RUN", flush=True)
    print("Construction materialize:    NOT RUN", flush=True)
    print("Strategy Family Eligibility: NOT USED", flush=True)
    print()

    exceptions = invariant_exceptions(rows)
    by_horizon = Counter(int(r["horizon_days"]) for r in exceptions)
    by_symbol = Counter(str(r["symbol"]) for r in exceptions)

    print("--- expected_absolute_move invariant inventory ---", flush=True)
    print(f"rows with abs_move < |E[R]|: {len(exceptions)}", flush=True)
    print(f"by horizon:                  {dict(sorted(by_horizon.items()))}", flush=True)
    print(f"unique symbols:              {len(by_symbol)}", flush=True)

    for r in exceptions[:25]:
        print(
            f"  {r['symbol']:<6} h={r['horizon_days']:>2} "
            f"p_up={r['probability_up']:.6f} "
            f"E[R]={r['expected_return']:.8f} "
            f"abs_move={r['expected_absolute_move']:.8f} "
            f"ratio={r['absolute_move_to_abs_expected_return_ratio']:.6f}",
            flush=True,
        )

    print()
    print("recover exact forecast-field semantic evidence...", flush=True)
    semantic_hits = collect_semantic_contexts(repo)
    abs_semantics = classify_expected_absolute_move(
        semantic_hits["expected_absolute_move"]
    )

    print("--- expected_absolute_move semantics ---", flush=True)
    print(f"status:                       {abs_semantics['status']}", flush=True)
    print(f"strong evidence count:        {abs_semantics['strong_evidence_count']}", flush=True)
    print(f"suggestive evidence count:    {abs_semantics['suggestive_evidence_count']}", flush=True)
    print(f"conflicting evidence count:   {abs_semantics['conflicting_evidence_count']}", flush=True)

    for hit in abs_semantics["strong_evidence"][:8]:
        print(
            f"  STRONG {hit['relative']}:{hit['line_number']}",
            flush=True,
        )
        for line in hit["context"]:
            print(f"    {line}", flush=True)

    print()
    print("inventory callable pricing/repricing APIs...", flush=True)
    calls = callable_inventory(repo)
    repricer = classify_repricer(repo, calls)

    print("--- callable horizon repricer classification ---", flush=True)
    print(f"status:                       {repricer['status']}", flush=True)
    print(f"high-confidence candidates:   {repricer['high_confidence_candidate_count']}", flush=True)
    print(f"medium-confidence candidates: {repricer['medium_confidence_candidate_count']}", flush=True)

    selected = repricer["selected_candidate"]
    if selected:
        print(
            f"selected:                     "
            f"{selected['relative']}::{selected['signature']}",
            flush=True,
        )
    else:
        print("selected:                     NONE", flush=True)

    print()
    print("--- top callable pricing candidates ---", flush=True)
    for item in calls[:25]:
        print(
            f"score={item['repricer_evidence_score']:>3} "
            f"historical={str(item['historical_only_hint']):<5} "
            f"{item['relative']}::{item['signature']}",
            flush=True,
        )

    blockers = []
    warnings = []

    semantic_status = abs_semantics["status"]

    if semantic_status == "literal_expected_absolute_return_semantics_proven":
        if exceptions:
            blockers.append(
                "frozen_v148_expected_absolute_move_violates_literal_E_abs_return_invariant"
            )
            semantic_next = (
                "TRACE_17_FROZEN_V148_ABSOLUTE_MOVE_EXCEPTIONS_TO_CALIBRATION_SOURCE"
            )
        else:
            semantic_next = "FORECAST_MOMENT_SEMANTICS_ACCEPTED"
    elif semantic_status == "nonliteral_or_conflicting_semantics_present":
        warnings.append(
            "v1132_moment_test_not_authorized_as_hard_gate_under_nonliteral_semantics"
        )
        semantic_next = "REPLACE_MOMENT_TEST_WITH_PRODUCER_NATIVE_FORECAST_SEMANTICS"
    else:
        warnings.append(
            "literal_E_abs_return_semantics_not_proven_from_frozen_producer"
        )
        semantic_next = "RECOVER_EXACT_V148_TARGET_SEMANTICS_BEFORE_DISTRIBUTION_BUILD"

    repricer_status = repricer["status"]
    if repricer_status == "callable_core_horizon_repricing_candidate_found":
        repricer_next = "VALIDATE_CORE_HORIZON_REPRICER_ON_20_CANARY_STRUCTURES"
    elif repricer_status == "possible_core_repricing_candidate_requires_api_validation":
        repricer_next = "VALIDATE_POSSIBLE_HORIZON_REPRICER_API_ON_CANARY"
    else:
        repricer_next = "BUILD_FORECAST_HORIZON_MARK_TO_MARKET_REPRICER_CANARY"

    if blockers:
        is_ready = False
        decision = "FORECAST_SEMANTICS_RECONCILIATION_BLOCKED"
        next_gate = semantic_next
    else:
        is_ready = True
        decision = "FORECAST_SEMANTICS_REPRICING_PATH_CHARACTERIZED"
        if semantic_next != "FORECAST_MOMENT_SEMANTICS_ACCEPTED":
            next_gate = semantic_next
        else:
            next_gate = repricer_next

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    exceptions_path = out_dir / "forecast_abs_move_invariant_exceptions_v1133.jsonl"
    with exceptions_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in exceptions:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    semantic_path = out_dir / "forecast_semantic_source_evidence_v1133.json"
    semantic_path.write_text(
        json.dumps({
            "field_hits": semantic_hits,
            "expected_absolute_move_classification": abs_semantics,
        }, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    repricer_path = out_dir / "callable_pricing_api_inventory_v1133.json"
    repricer_path.write_text(
        json.dumps({
            "callables": calls,
            "classification": repricer,
        }, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_forecast_semantics_and_repricing_reconciliation",
        "runtime_version": VERSION,
        "created_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "decision_date": DAY,
        "forecast_row_count": len(rows),
        "v1132_blocker": (
            "probability_up_expected_return_expected_absolute_move_not_jointly_moment_coherent"
        ),
        "jensen_invariant_exception_count": len(exceptions),
        "jensen_exception_horizon_counts": dict(sorted(by_horizon.items())),
        "jensen_exception_symbol_count": len(by_symbol),
        "expected_absolute_move_semantics": abs_semantics,
        "callable_repricer_classification": repricer,
        "is_ready": is_ready,
        "decision": decision,
        "warnings": warnings,
        "warning_count": len(warnings),
        "blockers": blockers,
        "blocker_count": len(blockers),
        "policy": {
            "forecast_mutated": False,
            "v1132_moment_test_reused_without_semantic_proof": False,
            "candidate_ranking_run": False,
            "construction_materialization_run": False,
            "execution_adjustment_applied": False,
            "historical_expectancy_filter_applied": False,
            "strategy_family_eligibility_used": False,
            "pricing_keyword_hits_treated_as_repricer_proof": False,
            "callable_api_inventory_used": True,
        },
        "next_gate": next_gate,
        "semantic_next_gate": semantic_next,
        "repricer_next_gate": repricer_next,
        "exceptions": str(exceptions_path),
        "semantic_evidence": str(semantic_path),
        "repricer_inventory": str(repricer_path),
    }

    summary_path = out_dir / "forecast_semantics_repricing_summary_v1133.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print()
    print("--- compact result ---", flush=True)
    print(f"is_ready:                     {is_ready}", flush=True)
    print(f"decision:                     {decision}", flush=True)
    print(f"abs-move exceptions:          {len(exceptions)}", flush=True)
    print(f"abs-move semantic status:     {semantic_status}", flush=True)
    print(f"repricer status:              {repricer_status}", flush=True)
    print(f"warning_count:                {len(warnings)}", flush=True)
    for w in warnings:
        print(f"  WARNING: {w}", flush=True)
    print(f"blocker_count:                 {len(blockers)}", flush=True)
    for b in blockers:
        print(f"  BLOCKER: {b}", flush=True)
    print(f"semantic next gate:           {semantic_next}", flush=True)
    print(f"repricer next gate:           {repricer_next}", flush=True)
    print(f"next_gate:                     {next_gate}", flush=True)
    print(f"exceptions:                    {exceptions_path}", flush=True)
    print(f"semantic evidence:             {semantic_path}", flush=True)
    print(f"repricer inventory:            {repricer_path}", flush=True)
    print(f"summary:                       {summary_path}", flush=True)

    if blockers:
        raise RuntimeError(
            "Forecast semantics reconciliation blocked: " + ",".join(blockers)
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
