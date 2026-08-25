from __future__ import annotations

import argparse
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

DEFAULT_SOURCE = (
    r"artifacts\r5_additive_option_authority_candidate_rebuild_v103"
    r"\signalforge_option_contract_execution_features_v21_plus_recovered_320_candidate_v103.jsonl"
)

ALIASES = {
    "date": ("quote_date", "date", "as_of_date", "trade_date"),
    "symbol": ("underlying_symbol", "symbol", "ticker", "underlying"),
    "expiration": ("expiration", "expiration_date", "expiry", "expiry_date"),
    "strike": ("strike", "strike_price"),
    "right": ("right", "option_type", "put_call", "type"),
    "bid": ("bid", "bid_price"),
    "ask": ("ask", "ask_price"),
    "iv": ("iv", "implied_volatility", "implied_vol", "option_iv"),
    "delta": ("delta",),
    "underlying_price": (
        "underlying_price", "spot_price", "spot", "underlying_close",
        "underlying_last", "underlying_mark",
    ),
    "volume": ("volume", "option_volume"),
    "open_interest": ("open_interest", "openinterest", "oi"),
}


def _lower(row: Mapping[str, Any]) -> dict[str, Any]:
    return {str(k).strip().lower(): v for k, v in row.items()}


def _pick(row: Mapping[str, Any], aliases: tuple[str, ...]) -> Any:
    low = _lower(row)
    for key in aliases:
        value = low.get(key)
        if value not in (None, ""):
            return value
    return None


def _finite(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _right(value: Any) -> str | None:
    text = str(value or "").strip().upper()
    if text in {"CALL", "C"}:
        return "C"
    if text in {"PUT", "P"}:
        return "P"
    return None


def _sql_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def detect_schema(path: Path, sample_limit: int = 1000) -> dict[str, str | None]:
    seen = {}
    with path.open("r", encoding="utf-8", errors="ignore") as fh:
        n = 0
        for line in fh:
            if n >= sample_limit:
                break
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if not isinstance(obj, Mapping):
                continue
            n += 1
            for key in obj:
                seen.setdefault(str(key).strip().lower(), str(key))

    resolved: dict[str, str | None] = {}
    for role, aliases in ALIASES.items():
        resolved[role] = next((seen[a] for a in aliases if a in seen), None)

    required = ("date", "symbol", "expiration", "strike", "right", "bid", "ask", "iv")
    missing = [role for role in required if not resolved[role]]
    if missing:
        raise RuntimeError(f"Required option fields missing: {missing}; resolved={resolved}")
    return resolved


def aggregate_small_rows(rows: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Pure-Python reference aggregation used by unit tests."""
    from collections import defaultdict
    from statistics import median

    groups = defaultdict(list)
    for raw in rows:
        date_val = _pick(raw, ALIASES["date"])
        symbol_val = _pick(raw, ALIASES["symbol"])
        if date_val in (None, "") or symbol_val in (None, ""):
            continue
        groups[(str(symbol_val).upper(), str(date_val)[:10])].append(raw)

    result = []
    for (symbol, qdate), items in sorted(groups.items()):
        spot_vals = [_finite(_pick(r, ALIASES["underlying_price"])) for r in items]
        spot_vals = [x for x in spot_vals if x is not None and x > 0]
        spot = median(spot_vals) if spot_vals else None

        valid_quotes = 0
        rel_spreads = []
        ivs = []
        atm_ivs = []
        front_ivs = []
        back_ivs = []
        puts25 = []
        calls25 = []
        expirations = set()

        qdt = datetime.fromisoformat(qdate).date()
        for r in items:
            bid = _finite(_pick(r, ALIASES["bid"]))
            ask = _finite(_pick(r, ALIASES["ask"]))
            iv = _finite(_pick(r, ALIASES["iv"]))
            delta = _finite(_pick(r, ALIASES["delta"]))
            strike = _finite(_pick(r, ALIASES["strike"]))
            exp_raw = _pick(r, ALIASES["expiration"])
            try:
                exp = datetime.fromisoformat(str(exp_raw)[:10]).date()
            except Exception:
                exp = None
            if exp:
                expirations.add(exp.isoformat())
            dte = (exp - qdt).days if exp else None

            if bid is not None and ask is not None and bid >= 0 and ask >= bid:
                valid_quotes += 1
                mid = (bid + ask) / 2.0
                if mid > 0:
                    rel_spreads.append((ask - bid) / mid)

            if iv is None or iv < 0:
                continue
            ivs.append(iv)

            atm = False
            if delta is not None:
                atm = 0.40 <= abs(delta) <= 0.60
            elif spot is not None and strike is not None and spot > 0:
                atm = 0.95 <= strike / spot <= 1.05

            if atm:
                atm_ivs.append(iv)
                if dte is not None and 20 <= dte <= 45:
                    front_ivs.append(iv)
                if dte is not None and 60 <= dte <= 120:
                    back_ivs.append(iv)

            rr = _right(_pick(r, ALIASES["right"]))
            if dte is not None and 20 <= dte <= 60 and delta is not None:
                if rr == "P" and 0.20 <= abs(delta) <= 0.30:
                    puts25.append(iv)
                elif rr == "C" and 0.20 <= abs(delta) <= 0.30:
                    calls25.append(iv)

        def med(values):
            return median(values) if values else None

        front = med(front_ivs)
        back = med(back_ivs)
        result.append({
            "underlying_symbol": symbol,
            "quote_date": qdate,
            "underlying_price": spot,
            "contract_count": len(items),
            "expiration_count": len(expirations),
            "valid_bid_ask_count": valid_quotes,
            "valid_bid_ask_fraction": valid_quotes / len(items) if items else 0.0,
            "median_relative_spread": med(rel_spreads),
            "atm_iv": med(atm_ivs) if atm_ivs else med(ivs),
            "front_iv_20_45d": front,
            "back_iv_60_120d": back,
            "skew": (
                med(puts25) - med(calls25)
                if puts25 and calls25
                else None
            ),
            "term_structure": (
                back - front if back is not None and front is not None else None
            ),
        })
    return result


def run_duckdb(source: Path, output: Path, schema: Mapping[str, str | None]) -> dict[str, Any]:
    try:
        import duckdb
    except ImportError as exc:
        raise RuntimeError("duckdb is required for 4M-row daily option aggregation") from exc

    q = {role: (_sql_ident(name) if name else None) for role, name in schema.items()}
    source_sql = str(source).replace("'", "''")
    output_sql = str(output).replace("'", "''")

    # Expressions are cast through VARCHAR/DOUBLE to tolerate schema drift.
    def d(role: str) -> str:
        return f"try_cast({q[role]} AS DOUBLE)" if q.get(role) else "NULL::DOUBLE"

    def s(role: str) -> str:
        return f"cast({q[role]} AS VARCHAR)" if q.get(role) else "NULL::VARCHAR"

    sql = f"""
    COPY (
    WITH src AS (
        SELECT
            upper(trim({s('symbol')})) AS underlying_symbol,
            try_cast(substr({s('date')}, 1, 10) AS DATE) AS quote_date,
            try_cast(substr({s('expiration')}, 1, 10) AS DATE) AS expiration,
            {d('strike')} AS strike,
            upper(trim({s('right')})) AS right_raw,
            {d('bid')} AS bid,
            {d('ask')} AS ask,
            {d('iv')} AS iv,
            {d('delta')} AS delta,
            {d('underlying_price')} AS underlying_price,
            {d('volume')} AS volume,
            {d('open_interest')} AS open_interest
        FROM read_json_auto('{source_sql}',
            format='newline_delimited',
            maximum_object_size=16777216,
            ignore_errors=true
        )
    ),
    normalized AS (
        SELECT
            *,
            CASE
                WHEN right_raw IN ('CALL','C') THEN 'C'
                WHEN right_raw IN ('PUT','P') THEN 'P'
                ELSE NULL
            END AS option_right,
            date_diff('day', quote_date, expiration) AS dte,
            CASE
                WHEN bid IS NOT NULL AND ask IS NOT NULL AND bid >= 0 AND ask >= bid
                THEN 1 ELSE 0
            END AS valid_quote,
            CASE
                WHEN bid IS NOT NULL AND ask IS NOT NULL
                 AND bid >= 0 AND ask >= bid AND (bid + ask) > 0
                THEN (ask - bid) / ((bid + ask) / 2.0)
                ELSE NULL
            END AS relative_spread
        FROM src
        WHERE underlying_symbol IS NOT NULL
          AND underlying_symbol <> ''
          AND quote_date IS NOT NULL
    ),
    spot AS (
        SELECT
            underlying_symbol,
            quote_date,
            median(underlying_price) FILTER (
                WHERE underlying_price IS NOT NULL AND underlying_price > 0
            ) AS underlying_price
        FROM normalized
        GROUP BY 1,2
    ),
    enriched AS (
        SELECT
            n.*,
            s.underlying_price AS daily_underlying_price,
            CASE
                WHEN n.delta IS NOT NULL
                THEN abs(n.delta) BETWEEN 0.40 AND 0.60
                WHEN s.underlying_price IS NOT NULL AND s.underlying_price > 0
                 AND n.strike IS NOT NULL
                THEN n.strike / s.underlying_price BETWEEN 0.95 AND 1.05
                ELSE FALSE
            END AS atm_candidate,
            CASE
                WHEN n.option_right='P' AND n.delta IS NOT NULL
                 AND abs(n.delta) BETWEEN 0.20 AND 0.30
                 AND n.dte BETWEEN 20 AND 60 THEN TRUE
                ELSE FALSE
            END AS put_25d_candidate,
            CASE
                WHEN n.option_right='C' AND n.delta IS NOT NULL
                 AND abs(n.delta) BETWEEN 0.20 AND 0.30
                 AND n.dte BETWEEN 20 AND 60 THEN TRUE
                ELSE FALSE
            END AS call_25d_candidate
        FROM normalized n
        LEFT JOIN spot s USING (underlying_symbol, quote_date)
    ),
    daily AS (
        SELECT
            underlying_symbol,
            quote_date,
            median(daily_underlying_price) AS underlying_price,
            count(*) AS contract_count,
            count(DISTINCT expiration) AS expiration_count,

            sum(valid_quote) AS valid_bid_ask_count,
            sum(valid_quote)::DOUBLE / count(*) AS valid_bid_ask_fraction,
            median(relative_spread) FILTER (
                WHERE relative_spread IS NOT NULL
            ) AS median_relative_spread,

            median(iv) FILTER (
                WHERE iv IS NOT NULL AND iv >= 0
            ) AS median_iv_all_contracts,

            median(iv) FILTER (
                WHERE iv IS NOT NULL AND iv >= 0 AND atm_candidate
            ) AS atm_iv_strict,

            median(iv) FILTER (
                WHERE iv IS NOT NULL AND iv >= 0
                  AND atm_candidate AND dte BETWEEN 20 AND 45
            ) AS front_iv_20_45d,

            median(iv) FILTER (
                WHERE iv IS NOT NULL AND iv >= 0
                  AND atm_candidate AND dte BETWEEN 60 AND 120
            ) AS back_iv_60_120d,

            median(iv) FILTER (
                WHERE iv IS NOT NULL AND iv >= 0 AND put_25d_candidate
            ) AS put_25d_iv,

            median(iv) FILTER (
                WHERE iv IS NOT NULL AND iv >= 0 AND call_25d_candidate
            ) AS call_25d_iv,

            sum(CASE WHEN atm_candidate AND iv IS NOT NULL AND iv >= 0 THEN 1 ELSE 0 END)
                AS atm_contract_count,
            sum(CASE WHEN put_25d_candidate AND iv IS NOT NULL AND iv >= 0 THEN 1 ELSE 0 END)
                AS put_25d_contract_count,
            sum(CASE WHEN call_25d_candidate AND iv IS NOT NULL AND iv >= 0 THEN 1 ELSE 0 END)
                AS call_25d_contract_count,

            sum(coalesce(volume,0)) AS total_option_volume,
            sum(coalesce(open_interest,0)) AS total_open_interest
        FROM enriched
        GROUP BY 1,2
    )
    SELECT
        underlying_symbol,
        cast(quote_date AS VARCHAR) AS quote_date,
        underlying_price,
        contract_count,
        expiration_count,
        valid_bid_ask_count,
        valid_bid_ask_fraction,
        median_relative_spread,

        coalesce(atm_iv_strict, median_iv_all_contracts) AS atm_iv,
        atm_iv_strict,
        median_iv_all_contracts,
        front_iv_20_45d,
        back_iv_60_120d,

        CASE
            WHEN put_25d_iv IS NOT NULL AND call_25d_iv IS NOT NULL
            THEN put_25d_iv - call_25d_iv
            ELSE NULL
        END AS skew,

        CASE
            WHEN front_iv_20_45d IS NOT NULL AND back_iv_60_120d IS NOT NULL
            THEN back_iv_60_120d - front_iv_20_45d
            ELSE NULL
        END AS term_structure,

        put_25d_iv,
        call_25d_iv,
        atm_contract_count,
        put_25d_contract_count,
        call_25d_contract_count,
        total_option_volume,
        total_open_interest,

        CASE
            WHEN underlying_price IS NOT NULL
             AND coalesce(atm_iv_strict, median_iv_all_contracts) IS NOT NULL
             AND valid_bid_ask_fraction >= 0.80
            THEN 'ready'
            ELSE 'partial'
        END AS daily_option_state_quality,

        'recovered_320_v103' AS contract_universe_authority,
        'post_r5_excluded_after_v142d' AS post_r5_policy
    FROM daily
    ORDER BY quote_date, underlying_symbol
    ) TO '{output_sql}' (FORMAT JSON, ARRAY false);
    """

    con = duckdb.connect()
    try:
        con.execute("SET preserve_insertion_order=false")
        con.execute("SET threads=4")
        con.execute("SET memory_limit='8GB'")
        con.execute(sql)
    finally:
        con.close()

    return summarize_jsonl(output)


def summarize_jsonl(path: Path) -> dict[str, Any]:
    row_count = 0
    symbols = set()
    dates = set()
    ready = 0
    underlying = atm = skew = term = liquidity = 0
    min_date = None
    max_date = None

    with path.open("r", encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            try:
                row = json.loads(line)
            except Exception:
                continue
            if not isinstance(row, Mapping):
                continue
            row_count += 1
            sym = row.get("underlying_symbol")
            qd = row.get("quote_date")
            if sym:
                symbols.add(str(sym))
            if qd:
                qd = str(qd)
                dates.add(qd)
                min_date = qd if min_date is None or qd < min_date else min_date
                max_date = qd if max_date is None or qd > max_date else max_date
            ready += int(row.get("daily_option_state_quality") == "ready")
            underlying += int(row.get("underlying_price") is not None)
            atm += int(row.get("atm_iv") is not None)
            skew += int(row.get("skew") is not None)
            term += int(row.get("term_structure") is not None)
            liquidity += int(row.get("median_relative_spread") is not None)

    def frac(x):
        return x / row_count if row_count else 0.0

    return {
        "row_count": row_count,
        "symbol_count": len(symbols),
        "quote_date_count": len(dates),
        "min_quote_date": min_date,
        "max_quote_date": max_date,
        "ready_count": ready,
        "ready_fraction": frac(ready),
        "underlying_price_coverage": frac(underlying),
        "atm_iv_coverage": frac(atm),
        "skew_coverage": frac(skew),
        "term_structure_coverage": frac(term),
        "liquidity_coverage": frac(liquidity),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    ap.add_argument("--output-root", required=True)
    ap.add_argument("--source")
    args = ap.parse_args()

    repo = Path(args.repository_root).resolve()
    out = Path(args.output_root).resolve()
    out.mkdir(parents=True, exist_ok=True)

    source = (repo / (args.source or DEFAULT_SOURCE)).resolve()
    if not source.exists():
        raise RuntimeError(f"Forecasting option authority source missing: {source}")

    schema = detect_schema(source)
    output = out / "signalforge_daily_option_market_state_v143.jsonl"

    print()
    print("--- daily option market state source ---")
    print(f"source:   {source}")
    print(f"schema:   {schema}")
    print("authority: recovered_320_v103")
    print("post-R5:   excluded")
    print()

    stats = run_duckdb(source, output, schema)

    summary = {
        "artifact_type": "signalforge_daily_option_market_state",
        "version": "1.4.3",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "source": str(source),
        "source_authority": "recovered_320_v103",
        "post_r5_policy": "excluded_after_v1.4.2d",
        "schema": schema,
        "aggregation": {
            "grain": "underlying_symbol+quote_date",
            "atm_iv": "median IV of abs(delta) 0.40-0.60 or 5pct moneyness fallback; all-contract median fallback",
            "skew": "20-60DTE median 25-delta put IV minus call IV",
            "term_structure": "60-120DTE ATM IV minus 20-45DTE ATM IV",
            "liquidity": "median valid relative bid-ask spread and valid quote fraction",
            "strategy_inputs_used": False,
            "future_data_used": False,
        },
        "stats": stats,
        "canonical_mutation": False,
        "output_path": str(output),
        "next_gate": "FORECAST_TARGET_HISTORY_MATERIALIZATION_WITH_DAILY_OPTION_STATE",
    }
    summary_path = out / "daily_option_market_state_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print("--- daily option market state compact ---")
    print(f"rows:                         {stats['row_count']:,}")
    print(f"symbols:                      {stats['symbol_count']:,}")
    print(f"quote dates:                  {stats['quote_date_count']:,}")
    print(f"date range:                   {stats['min_quote_date']} -> {stats['max_quote_date']}")
    print(f"ready fraction:               {stats['ready_fraction']:.6f}")
    print(f"underlying price coverage:    {stats['underlying_price_coverage']:.6f}")
    print(f"ATM IV coverage:              {stats['atm_iv_coverage']:.6f}")
    print(f"skew coverage:                {stats['skew_coverage']:.6f}")
    print(f"term structure coverage:      {stats['term_structure_coverage']:.6f}")
    print(f"liquidity coverage:           {stats['liquidity_coverage']:.6f}")
    print("strategy inputs used:         False")
    print("future data used:             False")
    print("post-R5 included:             False")
    print("canonical mutation:           False")
    print("next gate:                    FORECAST_TARGET_HISTORY_MATERIALIZATION_WITH_DAILY_OPTION_STATE")
    print()
    print(f"Daily state: {output}")
    print(f"Summary:     {summary_path}")


if __name__ == "__main__":
    main()

