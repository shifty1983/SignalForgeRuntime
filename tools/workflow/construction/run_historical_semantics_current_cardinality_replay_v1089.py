from __future__ import annotations

import argparse
import importlib
import importlib.util
import inspect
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
STAGE04_RUNNER_REL = Path(
    "tools/workflow/eligibility/run_stage04_feature_native_eligibility_v1065.py"
)
OPTION_ROOT_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/"
    "options_data/thetadata_option_normalized_authority_v1576"
)

HISTORICAL_UNIVERSE_MODULE = (
    "signalforge.engines.strategy_selection.all_rule_compliant_structure_universe"
)
LEG_SELECTION_MODULE = "signalforge.engines.strategy_selection.leg_selection"
ALIGNMENT_MODULE = "signalforge.engines.strategy_selection.leg_execution_rule_alignment"

MAX_SPREAD_PCT = 0.5
EXIT_BUFFER_DAYS = 1
WORKERS_DEFAULT = 10


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def read_json(path: Path) -> dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"expected JSON object: {path}")
    return obj


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for i, line in enumerate(f, start=1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"{path}:{i}: expected JSON object")
            rows.append(obj)
    return rows


def load_stage04(repo: Path):
    path = repo / STAGE04_RUNNER_REL
    if not path.is_file():
        raise RuntimeError(f"Stage 04 runner missing: {path}")
    name = "_sf_stage04_v1065_for_historical_replay_v1089"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not import Stage 04 runner: {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for fn in ("zrows", "chain_rows"):
        if not callable(getattr(mod, fn, None)):
            raise RuntimeError(f"Stage 04 runner missing callable {fn}")
    return mod


def stream_paths(option_root: Path, symbol: str) -> dict[str, Path]:
    normalized = option_root / "normalized"
    out = {
        stream: normalized / stream / f"symbol={symbol}" / "year=2026" / "q=3.ndjson.zst"
        for stream in ("at_time_quote", "greeks_eod", "open_interest")
    }
    missing = [str(p) for p in out.values() if not p.is_file()]
    if missing:
        raise RuntimeError(f"{symbol}: missing normalized option streams: {missing}")
    return out


def first(row: dict[str, Any], names: tuple[str, ...]):
    for name in names:
        value = row.get(name)
        if value not in (None, ""):
            return value
    return None


def finite(value: Any):
    if value is None or isinstance(value, bool):
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def canonical_right(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in {"c", "call"}:
        return "call"
    if text in {"p", "put"}:
        return "put"
    return text


def calendar_dte(expiration: str) -> int | None:
    text = str(expiration or "")[:10]
    if not text:
        return None
    try:
        exp = date.fromisoformat(text)
        dec = date.fromisoformat(DAY)
    except ValueError:
        return None
    return (exp - dec).days


def historical_option_rows(symbol: str, merged: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    seen = set()

    for row in merged:
        expiration = str(first(row, ("expiration", "expiration_date")) or "")[:10]
        strike = finite(first(row, ("strike", "strike_price")))
        right = canonical_right(
            first(row, ("right", "option_right", "put_call", "call_put"))
        )
        if not expiration or strike is None or right not in {"call", "put"}:
            continue

        option_symbol = str(
            first(
                row,
                (
                    "option_symbol",
                    "contract_symbol",
                    "occ_symbol",
                    "symbol_id",
                    "contract_id",
                ),
            )
            or f"{symbol}|{expiration}|{strike:.8f}|{right}"
        )

        key = (option_symbol, expiration, strike, right)
        if key in seen:
            continue
        seen.add(key)

        bid = finite(first(row, ("bid", "bid_price")))
        ask = finite(first(row, ("ask", "ask_price")))
        mid = (bid + ask) / 2.0 if bid is not None and ask is not None else None

        option = {
            "option_symbol": option_symbol,
            "contract_id": option_symbol,
            "symbol": symbol,
            "underlying_symbol": symbol,
            "decision_date": DAY,
            "quote_date": DAY,
            "observation_date": DAY,
            "expiration": expiration,
            "expiration_date": expiration,
            "dte": calendar_dte(expiration),
            "days_to_expiration": calendar_dte(expiration),
            "strike": strike,
            "right": right,
            "option_right": right,
            "bid": bid,
            "ask": ask,
            "mid": mid,
            "mid_price": mid,
            "delta": finite(first(row, ("delta",))),
            "gamma": finite(first(row, ("gamma",))),
            "theta": finite(first(row, ("theta",))),
            "vega": finite(first(row, ("vega",))),
            "implied_volatility": finite(
                first(row, ("implied_volatility", "implied_vol", "iv"))
            ),
            "open_interest": finite(first(row, ("open_interest", "oi"))),
            "volume": finite(first(row, ("volume",))),
        }

        if bid is not None and ask is not None and ask > 0 and ask >= bid:
            option["spread_pct"] = (ask - bid) / ask
            option["quote_complete"] = True
        else:
            option["spread_pct"] = None
            option["quote_complete"] = False

        out.append(option)

    missing_dte = sum(1 for row in out if row.get("dte") is None)
    if missing_dte:
        raise RuntimeError(
            f"{symbol}: replay adapter produced {missing_dte} rows without DTE"
        )
    return out


def allowed_holdings(row: dict[str, Any]) -> list[int]:
    value = row.get("allowed_holding_period_days")
    if not isinstance(value, list) or not value:
        raise RuntimeError(
            f"current candidate lacks non-empty allowed_holding_period_days list: "
            f"{row.get('strategy_candidate_basis_id')}"
        )

    holdings = []
    for raw in value:
        if isinstance(raw, bool):
            continue
        try:
            h = int(raw)
        except (TypeError, ValueError):
            continue
        if h > 0 and h not in holdings:
            holdings.append(h)

    if not holdings:
        raise RuntimeError(
            f"current candidate has no positive allowed holdings: "
            f"{row.get('strategy_candidate_basis_id')}"
        )
    return holdings


def expand_candidate(raw: dict[str, Any], holding: int) -> dict[str, Any]:
    c = dict(raw)

    # Historical enumerator requires one scalar holding period.
    c["holding_period_days"] = int(holding)
    c["date"] = DAY
    c["decision_date"] = DAY

    # Important identity rule:
    # historical candidate_id() only treats these fields as explicit IDs.
    # Current strategy_candidate_basis_id does NOT include the holding horizon.
    # Remove any inherited explicit historical-style IDs so candidate_id()
    # falls back to symbol|date|strategy|holding|instance and preserves the
    # horizon-specific historical identity contract.
    for key in (
        "strategy_candidate_id",
        "candidate_row_id",
        "source_strategy_candidate_id",
    ):
        c.pop(key, None)

    return c


def summary_count(obj: Any) -> int:
    for name in (
        "structure_count",
        "candidate_count",
        "total_structure_count",
        "estimated_structure_count",
        "count",
    ):
        value = getattr(obj, name, None)
        if value is None and isinstance(obj, dict):
            value = obj.get(name)
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)

    if hasattr(obj, "_asdict"):
        return summary_count(obj._asdict())
    if hasattr(obj, "__dict__"):
        return summary_count(vars(obj))

    raise RuntimeError(
        f"unable to locate structure count in summary "
        f"type={type(obj).__name__} repr={obj!r}"
    )


def summary_field(obj: Any, name: str, default=None):
    value = getattr(obj, name, None)
    if value is None and isinstance(obj, dict):
        value = obj.get(name)
    if value is None and hasattr(obj, "_asdict"):
        return obj._asdict().get(name, default)
    if value is None and hasattr(obj, "__dict__"):
        return vars(obj).get(name, default)
    return default if value is None else value


def call_historical_summary(
    fn,
    candidate: dict[str, Any],
    options: list[dict[str, Any]],
    strategy_map: dict[str, Any],
    leg_module,
    alignment_module,
):
    sig = inspect.signature(fn)
    kwargs = {}

    for name, param in sig.parameters.items():
        if name in {"candidate", "candidate_row", "row"}:
            kwargs[name] = candidate
        elif name in {"options", "option_rows", "contracts", "contract_rows"}:
            kwargs[name] = options
        elif name == "strategy_map":
            kwargs[name] = strategy_map
        elif name == "max_spread_pct":
            kwargs[name] = MAX_SPREAD_PCT
        elif name == "exit_buffer_days":
            kwargs[name] = EXIT_BUFFER_DAYS
        elif name in {"leg_selection_module", "leg_module"}:
            kwargs[name] = leg_module
        elif name in {"alignment_module", "execution_alignment_module"}:
            kwargs[name] = alignment_module
        elif name == "sample_limit":
            # Historical sizing used 1. Samples do not affect structure_count,
            # but matching its invocation avoids semantic drift.
            kwargs[name] = 1
        elif param.default is not inspect._empty:
            continue
        else:
            raise RuntimeError(
                f"unresolved required summarize_candidate_structures parameter: "
                f"{name}; signature={sig}"
            )

    return fn(**kwargs)


def worker(
    repo_text: str,
    symbol: str,
    candidate_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    repo = Path(repo_text)

    src_path = str(repo / "src")
    if src_path not in os.sys.path:
        os.sys.path.insert(0, src_path)

    hist = importlib.import_module(HISTORICAL_UNIVERSE_MODULE)
    leg = importlib.import_module(LEG_SELECTION_MODULE)
    alignment = importlib.import_module(ALIGNMENT_MODULE)

    summarize = getattr(hist, "summarize_candidate_structures", None)
    load_map = getattr(alignment, "load_default_base_strategy_map", None)
    if not callable(summarize):
        raise RuntimeError("historical summarize_candidate_structures unavailable")
    if not callable(load_map):
        raise RuntimeError("historical load_default_base_strategy_map unavailable")

    strategy_map = load_map()
    if not isinstance(strategy_map, dict):
        # Mapping is sufficient semantically, but make a real dict for stable
        # process serialization/reporting.
        strategy_map = dict(strategy_map)

    stage04 = load_stage04(repo)
    paths = stream_paths(repo / OPTION_ROOT_REL, symbol)

    q = stage04.zrows(paths["at_time_quote"], DAY)
    g = stage04.zrows(paths["greeks_eod"], DAY)
    oi = stage04.zrows(paths["open_interest"], DAY)
    merged, chain_stats = stage04.chain_rows(symbol, q, g, oi)
    options = historical_option_rows(symbol, merged)

    strategy_counts = Counter()
    strategy_holding_counts = Counter()
    state_counts = Counter()
    block_reason_counts = Counter()
    candidate_results = []

    expanded_count = 0

    for raw in candidate_rows:
        basis_id = str(
            raw.get("strategy_candidate_basis_id")
            or f"{symbol}|{DAY}|{raw.get('strategy')}"
        )

        for holding in allowed_holdings(raw):
            expanded_count += 1
            candidate = expand_candidate(raw, holding)

            result = call_historical_summary(
                summarize,
                candidate,
                options,
                strategy_map,
                leg,
                alignment,
            )

            count = summary_count(result)
            state = str(summary_field(result, "enumeration_state", "unknown"))
            reasons = summary_field(result, "block_reasons", ()) or ()
            if isinstance(reasons, str):
                reasons = (reasons,)

            strategy = str(candidate.get("strategy") or "")
            strategy_counts[strategy] += count
            strategy_holding_counts[(strategy, holding)] += count
            state_counts[state] += 1
            block_reason_counts.update(str(x) for x in reasons)

            cid = hist.candidate_id(candidate)

            candidate_results.append(
                {
                    "current_strategy_candidate_basis_id": basis_id,
                    "historical_source_strategy_candidate_id": cid,
                    "symbol": symbol,
                    "strategy": strategy,
                    "holding_period_days": holding,
                    "historical_structure_count": count,
                    "historical_leg_row_count": int(
                        summary_field(result, "leg_row_count", 0) or 0
                    ),
                    "historical_expiration_count_with_structures": int(
                        summary_field(
                            result,
                            "expiration_count_with_structures",
                            0,
                        )
                        or 0
                    ),
                    "historical_enumeration_state": state,
                    "historical_block_reasons": [str(x) for x in reasons],
                }
            )

    return {
        "symbol": symbol,
        "base_candidate_count": len(candidate_rows),
        "expanded_candidate_count": expanded_count,
        "historical_option_row_count": len(options),
        "stage04_chain_stats": chain_stats,
        "strategy_counts": dict(strategy_counts),
        "strategy_holding_counts": {
            f"{strategy}|{holding}": count
            for (strategy, holding), count in strategy_holding_counts.items()
        },
        "state_counts": dict(state_counts),
        "block_reason_counts": dict(block_reason_counts),
        "candidate_rows": candidate_results,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--workers", type=int, default=WORKERS_DEFAULT)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    workers = max(1, args.workers)

    src_path = str(repo / "src")
    if src_path not in os.sys.path:
        os.sys.path.insert(0, src_path)

    candidate_path = repo / CANDIDATE_REL
    current_preflight_path = repo / CURRENT_PREFLIGHT_REL

    if not candidate_path.is_file():
        raise RuntimeError(f"current Stage 04 candidate basis missing: {candidate_path}")
    if not current_preflight_path.is_file():
        raise RuntimeError(
            f"current Stage 05 preflight summary missing: {current_preflight_path}"
        )

    rows = read_jsonl(candidate_path)
    if len(rows) != 360:
        raise RuntimeError(
            f"expected 360 current Stage 04 candidate rows, found {len(rows)}"
        )

    bad_dates = sorted(
        {
            str(r.get("decision_date") or "")[:10]
            for r in rows
            if str(r.get("decision_date") or "")[:10] != DAY
        }
    )
    if bad_dates:
        raise RuntimeError(f"non-current candidate dates: {bad_dates}")

    by_symbol = defaultdict(list)
    holding_set_counts = Counter()
    expected_expanded = 0

    for row in rows:
        symbol = str(row.get("symbol") or "").upper()
        if not symbol:
            raise RuntimeError("candidate with missing symbol")
        by_symbol[symbol].append(row)

        holdings = tuple(allowed_holdings(row))
        holding_set_counts[holdings] += 1
        expected_expanded += len(holdings)

    if len(by_symbol) != 36:
        raise RuntimeError(f"expected 36 candidate symbols, found {len(by_symbol)}")

    # Contract proven by v1.0.84:
    # 288 rows x 4 holdings + 72 rows x 3 holdings = 1,368.
    if expected_expanded != 1368:
        raise RuntimeError(
            f"expected 1,368 historical-style expanded candidates, "
            f"found {expected_expanded}; holding_sets={dict(holding_set_counts)}"
        )

    current = read_json(current_preflight_path)
    current_total = int(current.get("total_rule_compliant_structure_count") or 0)
    current_adapted = int(current.get("adapted_option_contract_count") or 0)

    # Fail early on historical runtime contracts.
    hist = importlib.import_module(HISTORICAL_UNIVERSE_MODULE)
    leg = importlib.import_module(LEG_SELECTION_MODULE)
    alignment = importlib.import_module(ALIGNMENT_MODULE)

    summarize = getattr(hist, "summarize_candidate_structures", None)
    load_map = getattr(alignment, "load_default_base_strategy_map", None)
    if not callable(summarize):
        raise RuntimeError("historical summarize_candidate_structures unavailable")
    if not callable(load_map):
        raise RuntimeError("historical load_default_base_strategy_map unavailable")

    strategy_map = load_map()
    strategy_map_keys = sorted(str(k) for k in strategy_map.keys())

    print("--- historical semantics -> current cardinality replay v1.0.89 ---")
    print(f"decision date:                 {DAY}")
    print(f"current Stage04 basis rows:    {len(rows)}")
    print(f"historical-style candidates:   {expected_expanded}")
    print(f"current candidate symbols:     {len(by_symbol)}")
    print(f"current Stage05 structures:    {current_total:,}")
    print(f"current adapted contracts:     {current_adapted:,}")
    print(f"historical authority:          {HISTORICAL_UNIVERSE_MODULE}")
    print(f"historical strategy map:       {ALIGNMENT_MODULE}.load_default_base_strategy_map")
    print(f"strategy-map entries:          {len(strategy_map_keys)}")
    print("historical DTE adapter:        calendar_days(decision_date, expiration)")
    print(f"historical max spread pct:     {MAX_SPREAD_PCT}")
    print(f"historical exit buffer days:   {EXIT_BUFFER_DAYS}")
    print(f"workers:                       {workers}")
    print("materialization:               none")
    print("future outcomes:               none")
    print("expectancy/ranking:            none")
    print("source mutation:               none")
    print()
    print("--- holding expansion ---")
    for holdings, count in sorted(holding_set_counts.items()):
        print(f"{list(holdings)}: {count} basis rows")
    print()

    results = []
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futures = {
            ex.submit(worker, str(repo), symbol, symbol_rows): symbol
            for symbol, symbol_rows in sorted(by_symbol.items())
        }

        done = 0
        for fut in as_completed(futures):
            result = fut.result()
            results.append(result)
            done += 1
            if done % 5 == 0 or done == len(futures):
                print(
                    f"historical cardinality replay symbols: "
                    f"{done}/{len(futures)}"
                )

    strategy_counts = Counter()
    strategy_holding_counts = Counter()
    state_counts = Counter()
    block_reason_counts = Counter()
    candidate_results = []
    option_rows_total = 0
    expanded_actual = 0

    for result in results:
        option_rows_total += int(result["historical_option_row_count"])
        expanded_actual += int(result["expanded_candidate_count"])
        strategy_counts.update(result["strategy_counts"])
        strategy_holding_counts.update(result["strategy_holding_counts"])
        state_counts.update(result["state_counts"])
        block_reason_counts.update(result["block_reason_counts"])
        candidate_results.extend(result["candidate_rows"])

    if expanded_actual != expected_expanded:
        raise RuntimeError(
            f"expanded candidate mismatch: expected={expected_expanded} "
            f"actual={expanded_actual}"
        )

    historical_total = sum(strategy_counts.values())

    # v1.0.88 proved the historical engine requires explicit row-level DTE.
    # A universal no_eligible_expiration result after this repair would indicate
    # a new contract mismatch, not a legitimate zero-cardinality result.
    if state_counts.get("no_eligible_expiration", 0) == expanded_actual:
        raise RuntimeError(
            "all historical-style candidates still report no_eligible_expiration "
            "after explicit DTE repair; do not interpret cardinality"
        )

    reduction = current_total - historical_total
    ratio = (current_total / historical_total) if historical_total > 0 else None

    with_structures = sum(
        1 for r in candidate_results if r["historical_structure_count"] > 0
    )
    without_structures = len(candidate_results) - with_structures

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = (
        repo
        / "artifacts"
        / f"historical_semantics_current_cardinality_replay_v1089_{stamp}"
    )
    out_dir.mkdir(parents=True, exist_ok=False)

    report = {
        "audit": "signalforge_historical_semantics_current_cardinality_replay_v1_0_85",
        "created_utc": utcnow(),
        "decision_date": DAY,
        "source_current_candidate_basis": str(candidate_path),
        "source_current_preflight": str(current_preflight_path),
        "historical_authority_module": HISTORICAL_UNIVERSE_MODULE,
        "historical_leg_selection_module": LEG_SELECTION_MODULE,
        "historical_alignment_module": ALIGNMENT_MODULE,
        "historical_strategy_map_loader": "load_default_base_strategy_map",
        "historical_strategy_map_keys": strategy_map_keys,
        "historical_parameters": {
            "dte_adapter": "calendar_days_decision_date_to_expiration",
            "max_spread_pct": MAX_SPREAD_PCT,
            "exit_buffer_days": EXIT_BUFFER_DAYS,
            "sample_limit": 1,
        },
        "holding_contract": {
            "source": "v1.0.84 historical source contract",
            "current_basis_row_count": len(rows),
            "holding_set_counts": {
                json.dumps(list(k)): v
                for k, v in sorted(holding_set_counts.items())
            },
            "historical_style_candidate_count": expected_expanded,
            "mapping": "one scalar holding_period_days row per allowed current holding",
            "identity_policy": (
                "do not map strategy_candidate_basis_id into historical explicit ID; "
                "allow historical candidate_id fallback to include holding horizon"
            ),
        },
        "current_stage05": {
            "candidate_basis_count": len(rows),
            "symbol_count": len(by_symbol),
            "adapted_option_contract_count": current_adapted,
            "total_rule_compliant_structure_count": current_total,
        },
        "historical_semantic_replay": {
            "candidate_instance_count": expanded_actual,
            "historical_option_rows_after_schema_adapter": option_rows_total,
            "total_rule_compliant_structure_count": historical_total,
            "strategy_structure_counts": dict(
                sorted(strategy_counts.items())
            ),
            "strategy_holding_structure_counts": dict(
                sorted(strategy_holding_counts.items())
            ),
            "enumeration_state_counts": dict(
                sorted(state_counts.items())
            ),
            "block_reason_counts": dict(
                sorted(block_reason_counts.items())
            ),
            "candidate_with_structure_count": with_structures,
            "candidate_without_structure_count": without_structures,
        },
        "comparison": {
            "absolute_structure_difference_current_minus_historical": reduction,
            "current_to_historical_structure_ratio": ratio,
            "historical_share_of_current": (
                historical_total / current_total if current_total else None
            ),
        },
        "per_symbol": sorted(results, key=lambda r: r["symbol"]),
        "per_candidate_instance": sorted(
            candidate_results,
            key=lambda r: (
                r["symbol"],
                r["strategy"],
                r["holding_period_days"],
                r["historical_source_strategy_candidate_id"],
            ),
        ),
        "mutation": "none",
        "materialization": "none",
        "expectancy_used": False,
        "outcomes_used": False,
        "arbitrary_combination_cap": None,
    }

    report_path = (
        out_dir
        / "signalforge_historical_semantics_current_cardinality_replay_v1089.json"
    )
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print()
    print("--- historical semantics current-cardinality compact ---")
    print(f"current Stage05 structures:       {current_total:,}")
    print(f"historical-semantic structures:   {historical_total:,}")
    print(f"current minus historical:         {reduction:,}")
    if ratio is not None:
        print(f"current / historical ratio:       {ratio:,.3f}x")
    print(f"historical option rows:           {option_rows_total:,}")
    print(f"historical candidate instances:   {expanded_actual:,}")
    print(f"candidate instances with structs: {with_structures:,}")
    print(f"candidate instances without:      {without_structures:,}")
    print()

    print("--- historical-semantic structures by strategy ---")
    for strategy, count in sorted(
        strategy_counts.items(),
        key=lambda kv: (-kv[1], kv[0]),
    ):
        print(f"{strategy:<28} {count:>18,}")

    print()
    print("--- historical-semantic structures by strategy + holding ---")
    for key, count in sorted(
        strategy_holding_counts.items(),
        key=lambda kv: (-kv[1], kv[0]),
    ):
        print(f"{key:<36} {count:>18,}")

    print()
    print("--- enumeration states ---")
    for state, count in sorted(
        state_counts.items(),
        key=lambda kv: (-kv[1], kv[0]),
    ):
        print(f"{state:<40} {count:>8,}")

    print()
    print("--- block reasons ---")
    if block_reason_counts:
        for reason, count in sorted(
            block_reason_counts.items(),
            key=lambda kv: (-kv[1], kv[0]),
        ):
            print(f"{reason:<50} {count:>8,}")
    else:
        print("NONE")

    print()
    print(f"full report: {report_path}")
    print(
        "next action: if historical semantics collapse current cardinality, "
        "promote the proven historical enumeration contract into core Construction "
        "before rerunning Stage 05."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
