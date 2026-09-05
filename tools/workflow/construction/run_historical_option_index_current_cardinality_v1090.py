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

HIST_MODULE = "signalforge.engines.strategy_selection.all_rule_compliant_structure_universe"
LEG_MODULE = "signalforge.engines.strategy_selection.leg_selection"
ALIGN_MODULE = "signalforge.engines.strategy_selection.leg_execution_rule_alignment"

MAX_SPREAD_PCT = 0.5
EXIT_BUFFER_DAYS = 1
WORKERS = 10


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


def load_stage04(repo: Path):
    path = repo / STAGE04_RUNNER_REL
    spec = importlib.util.spec_from_file_location("_sf_stage04_v1065_v1090", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not import {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def stream_paths(root: Path, symbol: str) -> dict[str, Path]:
    n = root / "normalized"
    return {
        s: n / s / f"symbol={symbol}" / "year=2026" / "q=3.ndjson.zst"
        for s in ("at_time_quote", "greeks_eod", "open_interest")
    }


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
    t = str(value or "").strip().lower()
    if t in {"c", "call"}:
        return "call"
    if t in {"p", "put"}:
        return "put"
    return t


def calendar_dte(expiration: str) -> int | None:
    try:
        return (date.fromisoformat(expiration[:10]) - date.fromisoformat(DAY)).days
    except Exception:
        return None


def historical_row(symbol: str, row: dict[str, Any]) -> dict[str, Any] | None:
    expiration = str(first(row, ("expiration", "expiration_date")) or "")[:10]
    strike = finite(first(row, ("strike", "strike_price")))
    right = canonical_right(first(row, ("right", "option_right", "put_call", "call_put")))
    if not expiration or strike is None or right not in {"call", "put"}:
        return None

    option_symbol = str(
        first(
            row,
            ("option_symbol", "contract_symbol", "occ_symbol", "symbol_id", "contract_id"),
        )
        or f"{symbol}|{expiration}|{strike:.8f}|{right}"
    )

    bid = finite(first(row, ("bid", "bid_price")))
    ask = finite(first(row, ("ask", "ask_price")))
    mid = (bid + ask) / 2.0 if bid is not None and ask is not None else None
    dte = calendar_dte(expiration)

    return {
        "option_symbol": option_symbol,
        "contract_id": option_symbol,
        "symbol": symbol,
        "underlying_symbol": symbol,
        "decision_date": DAY,
        "date": DAY,
        "quote_date": DAY,
        "observation_date": DAY,
        "expiration": expiration,
        "expiration_date": expiration,
        "dte": dte,
        "days_to_expiration": dte,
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
        "implied_volatility": finite(first(row, ("implied_volatility", "implied_vol", "iv"))),
        "open_interest": finite(first(row, ("open_interest", "oi"))),
        "volume": finite(first(row, ("volume",))),
        "spread_pct": ((ask - bid) / ask if bid is not None and ask is not None and ask > 0 and ask >= bid else None),
    }


def allowed_holdings(row: dict[str, Any]) -> list[int]:
    value = row.get("allowed_holding_period_days")
    if not isinstance(value, list):
        raise RuntimeError("current candidate holding contract is no longer list-valued")
    out = []
    for x in value:
        if isinstance(x, bool):
            continue
        try:
            h = int(x)
        except Exception:
            continue
        if h > 0 and h not in out:
            out.append(h)
    return out


def expand_candidate(raw: dict[str, Any], holding: int) -> dict[str, Any]:
    c = dict(raw)
    c["holding_period_days"] = holding
    c["decision_date"] = DAY
    c["date"] = DAY
    for k in ("strategy_candidate_id", "candidate_row_id", "source_strategy_candidate_id"):
        c.pop(k, None)
    return c


def index_key_candidates(index: Any, symbol: str):
    # Historical _build_option_index has changed shape across revisions.
    # Resolve only well-defined mapping forms; fail rather than guessing.
    if not isinstance(index, dict):
        raise RuntimeError(f"historical option index is not dict-like: {type(index).__name__}")

    candidates = [
        (symbol, DAY),
        (symbol.upper(), DAY),
        f"{symbol}|{DAY}",
        f"{symbol.upper()}|{DAY}",
    ]
    for key in candidates:
        if key in index:
            return list(index[key])

    # Inspect tuple keys semantically.
    for key, value in index.items():
        if isinstance(key, tuple) and len(key) >= 2:
            if str(key[0]).upper() == symbol.upper() and str(key[1])[:10] == DAY:
                return list(value)

    raise RuntimeError(
        f"unable to resolve historical index key for {symbol} {DAY}; "
        f"sample_keys={list(index.keys())[:5]}"
    )


def worker(repo_text: str, symbol: str, candidates: list[dict[str, Any]], indexed_options: list[dict[str, Any]]):
    repo = Path(repo_text)
    src = str(repo / "src")
    if src not in os.sys.path:
        os.sys.path.insert(0, src)

    hist = importlib.import_module(HIST_MODULE)
    leg = importlib.import_module(LEG_MODULE)
    align = importlib.import_module(ALIGN_MODULE)
    strategy_map = dict(align.load_default_base_strategy_map())

    counts = Counter()
    holding_counts = Counter()
    states = Counter()
    reasons = Counter()
    rows = []

    for raw in candidates:
        basis_id = raw.get("strategy_candidate_basis_id")
        for holding in allowed_holdings(raw):
            c = expand_candidate(raw, holding)
            result = hist.summarize_candidate_structures(
                c,
                indexed_options,
                strategy_map=strategy_map,
                max_spread_pct=MAX_SPREAD_PCT,
                exit_buffer_days=EXIT_BUFFER_DAYS,
                sample_limit=1,
                leg_selection_module=leg,
                alignment_module=align,
            )
            strategy = str(c.get("strategy") or "")
            count = int(result.structure_count)
            state = str(result.enumeration_state)
            counts[strategy] += count
            holding_counts[f"{strategy}|{holding}"] += count
            states[state] += 1
            reasons.update(str(x) for x in (result.block_reasons or ()))
            rows.append({
                "current_strategy_candidate_basis_id": basis_id,
                "historical_candidate_id": hist.candidate_id(c),
                "symbol": symbol,
                "strategy": strategy,
                "holding_period_days": holding,
                "structure_count": count,
                "enumeration_state": state,
                "block_reasons": list(result.block_reasons or ()),
            })

    return {
        "symbol": symbol,
        "indexed_option_count": len(indexed_options),
        "strategy_counts": dict(counts),
        "holding_counts": dict(holding_counts),
        "state_counts": dict(states),
        "reason_counts": dict(reasons),
        "candidate_rows": rows,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    src = str(repo / "src")
    if src not in os.sys.path:
        os.sys.path.insert(0, src)

    leg = importlib.import_module(LEG_MODULE)
    build_index = getattr(leg, "_build_option_index", None)
    if not callable(build_index):
        raise RuntimeError("historical leg_selection._build_option_index unavailable")

    stage04 = load_stage04(repo)
    candidate_rows = read_jsonl(repo / CANDIDATE_REL)
    by_symbol = defaultdict(list)
    for r in candidate_rows:
        by_symbol[str(r.get("symbol") or "").upper()].append(r)

    current = read_json(repo / CURRENT_PREFLIGHT_REL)
    current_total = int(current.get("total_rule_compliant_structure_count") or 0)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"historical_option_index_current_cardinality_v1090_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)

    option_path = out_dir / "current_normalized_chain_historical_schema_v1090.jsonl"
    raw_merged_total = 0
    adapted_total = 0
    per_symbol_raw = {}

    with option_path.open("w", encoding="utf-8", newline="\n") as f:
        for symbol in sorted(by_symbol):
            paths = stream_paths(repo / OPTION_ROOT_REL, symbol)
            q = stage04.zrows(paths["at_time_quote"], DAY)
            g = stage04.zrows(paths["greeks_eod"], DAY)
            oi = stage04.zrows(paths["open_interest"], DAY)
            merged, stats = stage04.chain_rows(symbol, q, g, oi)
            raw_merged_total += len(merged)
            kept = 0
            seen = set()
            for row in merged:
                h = historical_row(symbol, row)
                if h is None:
                    continue
                key = (h["option_symbol"], h["expiration"], h["strike"], h["right"])
                if key in seen:
                    continue
                seen.add(key)
                f.write(json.dumps(h, sort_keys=True) + "\n")
                kept += 1
                adapted_total += 1
            per_symbol_raw[symbol] = {
                "merged_rows": len(merged),
                "adapted_rows": kept,
                "chain_stats": stats,
            }

    needed = {(symbol, DAY) for symbol in by_symbol}
    index, index_stats = build_index(
        option_rows_path=option_path,
        needed_symbol_dates=needed,
    )

    indexed_by_symbol = {}
    indexed_total = 0
    for symbol in sorted(by_symbol):
        options = index_key_candidates(index, symbol)
        indexed_by_symbol[symbol] = options
        indexed_total += len(options)

    print("--- historical option-index -> current cardinality replay v1.0.90 ---")
    print(f"decision date:                  {DAY}")
    print(f"Stage04 basis rows:             {len(candidate_rows)}")
    print(f"historical-style candidates:    {sum(len(allowed_holdings(r)) for r in candidate_rows)}")
    print(f"symbols:                        {len(by_symbol)}")
    print(f"current Stage05 structures:     {current_total:,}")
    print(f"raw merged option rows:         {raw_merged_total:,}")
    print(f"historical-schema adapted rows: {adapted_total:,}")
    print(f"historical indexed option rows: {indexed_total:,}")
    print(f"index retention fraction:       {(indexed_total / adapted_total if adapted_total else 0):.6f}")
    print(f"_build_option_index signature:  {inspect.signature(build_index)}")
    print("materialization:                none")
    print("expectancy/ranking:             none")
    print("source mutation:                none")
    print()

    results = []
    with ProcessPoolExecutor(max_workers=WORKERS) as ex:
        futures = {
            ex.submit(worker, str(repo), symbol, by_symbol[symbol], indexed_by_symbol[symbol]): symbol
            for symbol in sorted(by_symbol)
        }
        done = 0
        for fut in as_completed(futures):
            results.append(fut.result())
            done += 1
            if done % 5 == 0 or done == len(futures):
                print(f"historical indexed replay symbols: {done}/{len(futures)}")

    strategy_counts = Counter()
    holding_counts = Counter()
    states = Counter()
    reasons = Counter()
    candidate_results = []
    for r in results:
        strategy_counts.update(r["strategy_counts"])
        holding_counts.update(r["holding_counts"])
        states.update(r["state_counts"])
        reasons.update(r["reason_counts"])
        candidate_results.extend(r["candidate_rows"])

    total = sum(strategy_counts.values())
    ratio = current_total / total if total else None

    report = {
        "audit": "signalforge_historical_option_index_current_cardinality_replay_v1_0_90",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "decision_date": DAY,
        "mutation": "none",
        "historical_build_option_index_signature": str(inspect.signature(build_index)),
        "historical_build_option_index_source": inspect.getsource(build_index),
        "historical_index_stats": index_stats,
        "option_counts": {
            "raw_merged": raw_merged_total,
            "adapted_historical_schema": adapted_total,
            "historical_indexed": indexed_total,
            "retention_fraction": indexed_total / adapted_total if adapted_total else None,
        },
        "per_symbol_raw": per_symbol_raw,
        "per_symbol_indexed_counts": {
            s: len(v) for s, v in sorted(indexed_by_symbol.items())
        },
        "current_stage05_structure_count": current_total,
        "historical_indexed_semantic_structure_count": total,
        "current_to_historical_indexed_ratio": ratio,
        "strategy_counts": dict(sorted(strategy_counts.items())),
        "strategy_holding_counts": dict(sorted(holding_counts.items())),
        "enumeration_state_counts": dict(sorted(states.items())),
        "block_reason_counts": dict(sorted(reasons.items())),
        "per_candidate": candidate_results,
        "temporary_historical_schema_option_rows": str(option_path),
    }
    report_path = out_dir / "signalforge_historical_option_index_current_cardinality_v1090.json"
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True, default=str), encoding="utf-8")

    print()
    print("--- historical indexed cardinality compact ---")
    print(f"current Stage05 structures:       {current_total:,}")
    print(f"historical indexed structures:    {total:,}")
    if ratio is not None:
        print(f"current / historical ratio:       {ratio:,.3f}x")
    print(f"adapted option rows:               {adapted_total:,}")
    print(f"historical indexed option rows:    {indexed_total:,}")
    print(f"option index retention:            {(indexed_total / adapted_total if adapted_total else 0):.6f}")
    print()

    print("--- structures by strategy ---")
    for strategy, count in sorted(strategy_counts.items(), key=lambda kv: (-kv[1], kv[0])):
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
        "next action: compare historical index retention and indexed cardinality "
        "with v1.0.89 before promoting any historical bounds into core Construction."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
