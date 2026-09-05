from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

VERSION = "1.0.3"

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--sample-count", type=int, default=10)
    p.add_argument("--anchor-date", default="2026-08-24")
    p.add_argument("--output", required=True)
    a = p.parse_args()

    repo = Path(a.repository_root).resolve()
    db = (
        repo / "data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/"
        "options_data/thetadata_option_observation_authority_v1571/state/"
        "acquisition_state_v1571.sqlite"
    )
    if not db.exists():
        raise RuntimeError(f"Certified ThetaData state DB missing: {db}")

    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row

    # Prefer requested certified historical anchor. If coverage is unexpectedly
    # thin, step backward to the latest date with broad quote coverage.
    dates = [
        r[0] for r in conn.execute(
            """select quote_date from requests
               where stream='at_time_quote' and status='complete'
                 and quote_date<=?
               group by quote_date
               having count(distinct symbol)>=150
               order by quote_date desc limit 20""",
            (a.anchor_date,)
        )
    ]
    if not dates:
        raise RuntimeError("No historical at_time_quote date with >=150 complete symbols.")
    anchor = dates[0]

    rows = conn.execute(
        """select symbol,row_count
           from requests
           where stream='at_time_quote' and status='complete' and quote_date=?
             and row_count>0
           order by row_count asc, symbol asc""",
        (anchor,)
    ).fetchall()
    conn.close()

    population = [(str(r["symbol"]).upper(), int(r["row_count"])) for r in rows]
    if len(population) < a.sample_count:
        raise RuntimeError(
            f"Anchor {anchor} has only {len(population)} positive-row symbols."
        )

    n = max(3, int(a.sample_count))
    # Evenly sample the empirical chain-size distribution while forcing the
    # smallest and largest observations into the canary.
    indices = []
    if n == 1:
        indices = [len(population)//2]
    else:
        for i in range(n):
            idx = round(i * (len(population)-1) / (n-1))
            indices.append(idx)

    selected = []
    seen = set()
    for idx in indices:
        symbol, row_count = population[idx]
        if symbol not in seen:
            seen.add(symbol)
            selected.append({
                "symbol": symbol,
                "historical_quote_rows": row_count,
                "population_rank_ascending": idx + 1,
                "population_size": len(population),
                "percentile": round(idx / max(1, len(population)-1), 4),
            })

    # Backfill in the unlikely event rounded indices collided.
    if len(selected) < n:
        for idx, (symbol, row_count) in enumerate(population):
            if symbol in seen:
                continue
            seen.add(symbol)
            selected.append({
                "symbol": symbol,
                "historical_quote_rows": row_count,
                "population_rank_ascending": idx + 1,
                "population_size": len(population),
                "percentile": round(idx / max(1, len(population)-1), 4),
            })
            if len(selected) == n:
                break

    payload = {
        "artifact_type": "signalforge_thetadata_throughput_canary_selection",
        "version": VERSION,
        "historical_anchor_date": anchor,
        "population_count": len(population),
        "sample_count": len(selected),
        "selection_method": "even empirical quantiles of certified at_time_quote row counts",
        "selected": selected,
        "symbols_csv": ",".join(x["symbol"] for x in selected),
        "decision": "THROUGHPUT_CANARY_SAMPLE_READY",
    }

    out = Path(a.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")

    print("\n--- v1.0.3 representative options canary selection ---")
    print(f"historical anchor:      {anchor}")
    print(f"population:             {len(population)}")
    print(f"sample count:           {len(selected)}")
    print("\npercentile   symbol   historical quote rows")
    for x in selected:
        print(
            f"{x['percentile']:>9.1%}   "
            f"{x['symbol']:<6}   "
            f"{x['historical_quote_rows']:>10,}"
        )
    print(f"\nsymbols: {payload['symbols_csv']}")
    print(f"output:  {out}")
    print("decision: THROUGHPUT_CANARY_SAMPLE_READY")

if __name__ == "__main__":
    main()
