from __future__ import annotations

import argparse
import importlib
import json
import math
import os
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any


DAY = "2026-08-27"

CANDIDATE_REL = Path(
    "artifacts/current_run/04_strategy_family_eligibility/"
    "signalforge_feature_native_strategy_candidate_basis_v1.jsonl"
)
CURRENT_PREFLIGHT_REL = Path(
    "artifacts/current_run/05_construction/preflight/"
    "construction_preflight_summary.json"
)
CANONICAL_V21_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/"
    "options_data/signalforge_option_contract_execution_features_v21.jsonl"
)

HIST_MODULE = "signalforge.engines.strategy_selection.all_rule_compliant_structure_universe"
LEG_MODULE = "signalforge.engines.strategy_selection.leg_selection"
ALIGN_MODULE = "signalforge.engines.strategy_selection.leg_execution_rule_alignment"

MAX_SPREAD_PCT = 0.5
EXIT_BUFFER_DAYS = 1
WORKERS = 10

# Surviving historical pipeline evidence:
# option_contract_execution_features_v21: 3,766,624 rows
# strategy_structure_availability_v21: 110,950 symbol-dates
HISTORICAL_V21_ROWS = 3_766_624
HISTORICAL_V21_SYMBOL_DATES = 110_950
HISTORICAL_AVG_CONTRACTS_PER_SYMBOL_DATE = (
    HISTORICAL_V21_ROWS / HISTORICAL_V21_SYMBOL_DATES
)


def read_json(path: Path) -> dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"expected JSON object: {path}")
    return obj


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            if isinstance(obj, dict):
                rows.append(obj)
    return rows


def clean(value: Any) -> str:
    return str(value or "").strip()


def first(row: dict[str, Any], names: tuple[str, ...]) -> Any:
    for name in names:
        value = row.get(name)
        if value not in (None, ""):
            return value
    return None


def row_date(row: dict[str, Any]) -> str:
    value = first(
        row,
        (
            "quote_date",
            "decision_date",
            "observation_date",
            "date",
            "as_of_date",
        ),
    )
    return clean(value)[:10]


def row_symbol(row: dict[str, Any]) -> str:
    return clean(
        first(
            row,
            (
                "underlying_symbol",
                "symbol",
                "underlying",
                "root_symbol",
            ),
        )
    ).upper()


def calendar_dte(expiration: Any) -> int | None:
    text = clean(expiration)[:10]
    if not text:
        return None
    try:
        return (date.fromisoformat(text) - date.fromisoformat(DAY)).days
    except ValueError:
        return None


def ensure_historical_dte(row: dict[str, Any]) -> tuple[dict[str, Any], str]:
    out = dict(row)
    if out.get("dte") not in (None, ""):
        return out, "native_dte"

    alias = first(out, ("days_to_expiration", "days_until_expiration"))
    if alias not in (None, ""):
        try:
            out["dte"] = int(float(alias))
            return out, "alias_dte"
        except (TypeError, ValueError):
            pass

    dte = calendar_dte(first(out, ("expiration", "expiration_date")))
    if dte is not None:
        out["dte"] = dte
        out.setdefault("days_to_expiration", dte)
        return out, "calendar_dte_adapter"

    return out, "missing_dte"


def allowed_holdings(row: dict[str, Any]) -> list[int]:
    value = row.get("allowed_holding_period_days")
    if not isinstance(value, list):
        raise RuntimeError(
            "current Stage04 allowed_holding_period_days is no longer list-valued"
        )
    out = []
    for item in value:
        if isinstance(item, bool):
            continue
        try:
            h = int(item)
        except (TypeError, ValueError):
            continue
        if h > 0 and h not in out:
            out.append(h)
    if not out:
        raise RuntimeError(
            f"candidate has no allowed holding periods: "
            f"{row.get('strategy_candidate_basis_id')}"
        )
    return out


def expand_candidate(raw: dict[str, Any], holding: int) -> dict[str, Any]:
    c = dict(raw)
    c["holding_period_days"] = holding
    c["decision_date"] = DAY
    c["date"] = DAY
    # Historical candidate_id fallback includes holding horizon. Do not map the
    # current basis id into an explicit historical id.
    for key in (
        "strategy_candidate_id",
        "candidate_row_id",
        "source_strategy_candidate_id",
    ):
        c.pop(key, None)
    return c


def scan_current_v21(
    path: Path,
    symbols: set[str],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    by_symbol: dict[str, list[dict[str, Any]]] = defaultdict(list)
    total_lines = 0
    parsed_rows = 0
    exact_date_rows = 0
    exact_date_target_rows = 0
    malformed = 0
    dte_modes = Counter()
    field_shapes = Counter()
    duplicate_keys = Counter()

    seen_by_symbol: dict[str, set[tuple[Any, ...]]] = defaultdict(set)

    with path.open("r", encoding="utf-8-sig") as f:
        for line in f:
            total_lines += 1
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except Exception:
                malformed += 1
                continue
            if not isinstance(row, dict):
                malformed += 1
                continue
            parsed_rows += 1

            if row_date(row) != DAY:
                continue
            exact_date_rows += 1

            symbol = row_symbol(row)
            if symbol not in symbols:
                continue
            exact_date_target_rows += 1

            adapted, dte_mode = ensure_historical_dte(row)
            dte_modes[dte_mode] += 1

            # Historical index ultimately uses option identity, date, expiration,
            # right and strike. Do not silently duplicate the same physical row.
            option_symbol = clean(
                first(
                    adapted,
                    (
                        "option_symbol",
                        "contract_symbol",
                        "occ_symbol",
                        "symbol_id",
                        "contract_id",
                    ),
                )
            )
            expiration = clean(
                first(adapted, ("expiration", "expiration_date"))
            )[:10]
            right = clean(
                first(adapted, ("right", "option_right", "put_call", "call_put"))
            ).lower()
            strike = first(adapted, ("strike", "strike_price"))
            key = (option_symbol, expiration, right, str(strike))

            if key in seen_by_symbol[symbol]:
                duplicate_keys[symbol] += 1
                continue
            seen_by_symbol[symbol].add(key)

            field_shapes[
                (
                    "bid" if adapted.get("bid") is not None else "no_bid",
                    "ask" if adapted.get("ask") is not None else "no_ask",
                    "delta" if adapted.get("delta") is not None else "no_delta",
                    "dte" if adapted.get("dte") is not None else "no_dte",
                )
            ] += 1
            by_symbol[symbol].append(adapted)

    stats = {
        "source_path": str(path),
        "total_lines_scanned": total_lines,
        "parsed_rows": parsed_rows,
        "malformed_rows": malformed,
        "exact_date_all_symbol_rows": exact_date_rows,
        "exact_date_target_symbol_rows_before_dedupe": exact_date_target_rows,
        "exact_date_target_symbol_rows_after_dedupe": sum(
            len(v) for v in by_symbol.values()
        ),
        "dte_modes": dict(dte_modes),
        "duplicate_key_counts_by_symbol": dict(duplicate_keys),
        "field_shape_counts": {
            "|".join(k): v for k, v in field_shapes.items()
        },
        "per_symbol_counts": {
            symbol: len(by_symbol.get(symbol, []))
            for symbol in sorted(symbols)
        },
    }
    return by_symbol, stats


def worker(
    repo_text: str,
    symbol: str,
    candidates: list[dict[str, Any]],
    options: list[dict[str, Any]],
) -> dict[str, Any]:
    repo = Path(repo_text)
    src = str(repo / "src")
    if src not in os.sys.path:
        os.sys.path.insert(0, src)

    hist = importlib.import_module(HIST_MODULE)
    leg = importlib.import_module(LEG_MODULE)
    align = importlib.import_module(ALIGN_MODULE)
    strategy_map = dict(align.load_default_base_strategy_map())

    strategy_counts = Counter()
    holding_counts = Counter()
    states = Counter()
    reasons = Counter()
    per_candidate = []

    for raw in candidates:
        for holding in allowed_holdings(raw):
            c = expand_candidate(raw, holding)
            result = hist.summarize_candidate_structures(
                c,
                options,
                strategy_map=strategy_map,
                max_spread_pct=MAX_SPREAD_PCT,
                exit_buffer_days=EXIT_BUFFER_DAYS,
                sample_limit=1,
                leg_selection_module=leg,
                alignment_module=align,
            )
            strategy = clean(c.get("strategy"))
            count = int(result.structure_count)
            state = clean(result.enumeration_state)
            strategy_counts[strategy] += count
            holding_counts[f"{strategy}|{holding}"] += count
            states[state] += 1
            reasons.update(str(x) for x in (result.block_reasons or ()))
            per_candidate.append(
                {
                    "current_strategy_candidate_basis_id": raw.get(
                        "strategy_candidate_basis_id"
                    ),
                    "historical_candidate_id": hist.candidate_id(c),
                    "symbol": symbol,
                    "strategy": strategy,
                    "holding_period_days": holding,
                    "option_row_count": len(options),
                    "structure_count": count,
                    "enumeration_state": state,
                    "block_reasons": list(result.block_reasons or ()),
                }
            )

    return {
        "symbol": symbol,
        "option_row_count": len(options),
        "strategy_counts": dict(strategy_counts),
        "holding_counts": dict(holding_counts),
        "state_counts": dict(states),
        "reason_counts": dict(reasons),
        "per_candidate": per_candidate,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    src = str(repo / "src")
    if src not in os.sys.path:
        os.sys.path.insert(0, src)

    candidate_path = repo / CANDIDATE_REL
    v21_path = repo / CANONICAL_V21_REL
    preflight_path = repo / CURRENT_PREFLIGHT_REL

    for path in (candidate_path, v21_path, preflight_path):
        if not path.is_file():
            raise FileNotFoundError(path)

    candidates = read_jsonl(candidate_path)
    if len(candidates) != 360:
        raise RuntimeError(
            f"expected exact current Stage04 basis of 360 rows; found {len(candidates)}"
        )

    by_candidate_symbol: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in candidates:
        symbol = clean(row.get("symbol")).upper()
        if not symbol:
            raise RuntimeError("Stage04 candidate missing symbol")
        by_candidate_symbol[symbol].append(row)

    symbols = set(by_candidate_symbol)
    if len(symbols) != 36:
        raise RuntimeError(
            f"expected exact current Stage04 basis of 36 symbols; found {len(symbols)}"
        )

    expanded_count = sum(len(allowed_holdings(r)) for r in candidates)
    if expanded_count != 1368:
        raise RuntimeError(
            f"expected 1,368 historical-style candidate instances; found {expanded_count}"
        )

    preflight = read_json(preflight_path)
    current_stage05_structures = int(
        preflight.get("total_rule_compliant_structure_count") or 0
    )
    current_normalized_contracts = int(
        preflight.get("adapted_option_contract_count") or 0
    )

    v21_by_symbol, scan_stats = scan_current_v21(v21_path, symbols)
    current_v21_contracts = sum(len(v) for v in v21_by_symbol.values())
    current_v21_symbols_with_rows = sum(
        1 for s in symbols if v21_by_symbol.get(s)
    )

    if current_v21_contracts == 0:
        raise RuntimeError(
            f"canonical v21 authority contains no {DAY} rows for current Stage04 symbols"
        )

    # If no rows have any DTE after exact alias/calendar compatibility, the
    # historical enumerator cannot be interpreted.
    if scan_stats["dte_modes"].get("missing_dte", 0) == current_v21_contracts:
        raise RuntimeError(
            "all current v21 rows lack usable DTE; historical replay not interpretable"
        )

    print("--- current v21 -> historical semantics cardinality replay v1.0.94 ---")
    print(f"decision date:                       {DAY}")
    print(f"Stage04 basis rows:                  {len(candidates)}")
    print(f"historical-style candidates:         {expanded_count}")
    print(f"Stage04 symbols:                     {len(symbols)}")
    print(f"current Stage05 structures:          {current_stage05_structures:,}")
    print(f"current normalized Stage05 contracts:{current_normalized_contracts:,}")
    print(f"current canonical v21 contracts:     {current_v21_contracts:,}")
    print(f"v21 symbols with rows:               {current_v21_symbols_with_rows}/{len(symbols)}")
    print(f"historical v21 avg contracts/sym-date:{HISTORICAL_AVG_CONTRACTS_PER_SYMBOL_DATE:,.3f}")
    print(
        f"current v21 avg contracts/sym-date:  "
        f"{(current_v21_contracts / len(symbols)):,.3f}"
    )
    print(
        f"normalized/v21 density ratio:        "
        f"{(current_normalized_contracts / current_v21_contracts):,.3f}x"
    )
    print(
        f"current-v21/historical-v21 avg ratio:"
        f"{((current_v21_contracts / len(symbols)) / HISTORICAL_AVG_CONTRACTS_PER_SYMBOL_DATE):,.3f}x"
    )
    print(f"DTE modes:                           {scan_stats['dte_modes']}")
    print("historical max spread pct:           0.5")
    print("historical exit buffer days:         1")
    print("materialization:                     none")
    print("expectancy/ranking:                  none")
    print("source mutation:                     none")
    print()

    results = []
    with ProcessPoolExecutor(max_workers=WORKERS) as ex:
        futs = {
            ex.submit(
                worker,
                str(repo),
                symbol,
                by_candidate_symbol[symbol],
                v21_by_symbol.get(symbol, []),
            ): symbol
            for symbol in sorted(symbols)
        }
        done = 0
        for fut in as_completed(futs):
            results.append(fut.result())
            done += 1
            if done % 5 == 0 or done == len(futs):
                print(f"current-v21 historical replay symbols: {done}/{len(futs)}")

    strategy_counts = Counter()
    holding_counts = Counter()
    states = Counter()
    reasons = Counter()
    per_candidate = []

    for result in results:
        strategy_counts.update(result["strategy_counts"])
        holding_counts.update(result["holding_counts"])
        states.update(result["state_counts"])
        reasons.update(result["reason_counts"])
        per_candidate.extend(result["per_candidate"])

    historical_semantic_total = sum(strategy_counts.values())
    ratio = (
        current_stage05_structures / historical_semantic_total
        if historical_semantic_total
        else None
    )

    if states.get("no_eligible_expiration", 0) == expanded_count:
        raise RuntimeError(
            "all candidates failed no_eligible_expiration; do not interpret cardinality"
        )

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"current_v21_historical_semantics_cardinality_v1094_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    report_path = (
        out_dir / "signalforge_current_v21_historical_semantics_cardinality_v1094.json"
    )

    report = {
        "audit": "signalforge_current_v21_historical_semantics_cardinality_replay_v1_0_94",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "decision_date": DAY,
        "mutation": "none",
        "current_stage04_basis_row_count": len(candidates),
        "historical_style_candidate_instance_count": expanded_count,
        "current_stage04_symbol_count": len(symbols),
        "current_stage05_structure_count": current_stage05_structures,
        "current_normalized_stage05_contract_count": current_normalized_contracts,
        "current_v21_contract_count": current_v21_contracts,
        "current_v21_symbol_count_with_rows": current_v21_symbols_with_rows,
        "historical_v21_baseline": {
            "row_count": HISTORICAL_V21_ROWS,
            "symbol_date_count": HISTORICAL_V21_SYMBOL_DATES,
            "avg_contracts_per_symbol_date": HISTORICAL_AVG_CONTRACTS_PER_SYMBOL_DATE,
        },
        "density": {
            "current_normalized_contracts_per_current_symbol_date": (
                current_normalized_contracts / len(symbols)
            ),
            "current_v21_contracts_per_current_symbol_date": (
                current_v21_contracts / len(symbols)
            ),
            "normalized_to_current_v21_ratio": (
                current_normalized_contracts / current_v21_contracts
                if current_v21_contracts else None
            ),
            "current_v21_to_historical_v21_average_ratio": (
                (current_v21_contracts / len(symbols))
                / HISTORICAL_AVG_CONTRACTS_PER_SYMBOL_DATE
            ),
        },
        "v21_scan": scan_stats,
        "historical_semantic_structure_count_from_current_v21": historical_semantic_total,
        "current_stage05_to_current_v21_historical_semantic_ratio": ratio,
        "strategy_counts": dict(sorted(strategy_counts.items())),
        "strategy_holding_counts": dict(sorted(holding_counts.items())),
        "enumeration_state_counts": dict(sorted(states.items())),
        "block_reason_counts": dict(sorted(reasons.items())),
        "per_candidate": per_candidate,
        "historical_contract": {
            "authority": HIST_MODULE,
            "strategy_map": (
                "signalforge.engines.strategy_selection."
                "leg_execution_rule_alignment.load_default_base_strategy_map"
            ),
            "option_input_class": "option_contract_execution_features_v21",
            "max_spread_pct": MAX_SPREAD_PCT,
            "exit_buffer_days": EXIT_BUFFER_DAYS,
            "expectancy_or_ranking": False,
            "materialization": False,
        },
    }
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print()
    print("--- current-v21 historical-semantic cardinality compact ---")
    print(f"current Stage05 structures:       {current_stage05_structures:,}")
    print(f"current-v21 historical structures:{historical_semantic_total:,}")
    if ratio is not None:
        print(f"current / current-v21 ratio:      {ratio:,.3f}x")
    print(f"normalized Stage05 contracts:     {current_normalized_contracts:,}")
    print(f"current canonical v21 contracts:  {current_v21_contracts:,}")
    print(
        f"normalized / current-v21 contracts:"
        f"{(current_normalized_contracts/current_v21_contracts):,.3f}x"
    )
    print()

    print("--- structures by strategy ---")
    for strategy, count in sorted(
        strategy_counts.items(),
        key=lambda kv: (-kv[1], kv[0]),
    ):
        print(f"{strategy:<28} {count:>18,}")

    print()
    print("--- enumeration states ---")
    for state, count in sorted(states.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"{state:<40} {count:>8,}")

    print()
    print("--- block reasons ---")
    if reasons:
        for reason, count in sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0])):
            print(f"{reason:<50} {count:>8,}")
    else:
        print("NONE")

    print()
    print(f"full report: {report_path}")
    print(
        "next action: if current-v21 cardinality returns to a tractable range, "
        "make the v21 execution-feature population contract an explicit upstream "
        "input/qualification stage for Construction rather than adding arbitrary "
        "Construction caps."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
