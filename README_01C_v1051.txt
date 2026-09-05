SignalForge 01C Streaming Historical Option State v1.0.51

Repair
------
v1.0.50 correctly switched physical row accounting to promoted receipts and
reused the current-run partitions.  The full run then proved a second physical
property of incrementally promoted 2026Q3 files: some promoted streams are not
stored in monotonic observation_date order.  Example:
  QQQ_2026Q3 greeks_eod: 2026-08-27 -> 2026-08-25

That is physical ordering only; Option State semantics are date-local.

v1.0.51:
- keeps the existing quote-anchored Option State semantics unchanged;
- keeps receipt-authoritative row counts/path/SHA unchanged;
- keeps the existing v1.0.50 source fingerprint unchanged, so the 39 durable
  full-run partitions remain reusable;
- uses the original direct-streaming path for unchanged historical sources;
- only for receipt/SQLite count-drift sources, externally regroups rows into
  temporary per-date files and then yields dates chronologically;
- holds only one date group in memory at a time;
- temporary regroup files are removed automatically after each source stream;
- no workflow tracker mutation.

Run exact failure canary:
powershell -ExecutionPolicy Bypass -File .\tools\workflow\state\run_01C_promoted_order_canary_v1051.ps1

Then resume full:
powershell -ExecutionPolicy Bypass -File .\tools\workflow\state\run_01C_full_v1051.ps1
