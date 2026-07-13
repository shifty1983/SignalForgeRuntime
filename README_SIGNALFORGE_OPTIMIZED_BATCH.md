# SignalForge selectable optimized daily EOD backfill

This patch upgrades the multi-date backfill workflow to:

- accept up to 40 trading dates in one QuantConnect Research run;
- select dates with `-ThroughDate`, `-TradingDays`, or `-Dates`;
- decode and validate every date before mutation;
- combine all option deltas and run one canonical option preflight per batch;
- load and merge the canonical market-price artifact once per batch preflight;
- promote each component once per batch;
- run one shared post-verification per component;
- preserve one daily report and one daily closure for every date;
- retain and upgrade the existing `current_backfill.json` queue.

Guardrails:

- maximum 40 trading dates;
- maximum 250,000 decoded option rows;
- maximum 500 MiB decoded option delta;
- minimum 10 GiB free local disk;
- the full batch is preflighted before canonical mutation;
- local work is two canonical passes per component per batch: one prepare pass and one post-verification pass.

The existing completed dates remain completed. A generated but unrun current batch can be replaced safely by `generate`.
