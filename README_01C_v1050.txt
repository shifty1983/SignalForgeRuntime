SignalForge 01C Streaming Historical Option State v1.0.50

Repair
------
v1.0.49 correctly stopped when the normalization-state SQLite retained_rows
was stale after incremental Q3 promotion. SPY_2026Q3 proved the condition:
SQLite retained_rows = 531430; promoted receipt retained_normalized_rows = 571234.

v1.0.50 keeps SQLite as the inventory/completion index but binds physical row
accounting, normalized path, and normalized SHA256 to the promoted receipt.
It preserves the v1.0.49 state DB path and recognizes the exact v1.0.49 legacy
fingerprint so already completed current-run partitions can be reused and
migrated when their durable output SHA still matches.

Run bounded repair canary first:
powershell -ExecutionPolicy Bypass -File .\tools\workflow\state\run_01C_receipt_authority_canary_v1050.ps1

Then resume full run:
powershell -ExecutionPolicy Bypass -File .\tools\workflow\state\run_01C_full_v1050.ps1

Packaging repair v1.0.50a
-------------------------
PowerShell wrapper files now contain physical CRLF newlines rather than literal \\n text.
Python runtime semantics are unchanged from v1.0.50.
