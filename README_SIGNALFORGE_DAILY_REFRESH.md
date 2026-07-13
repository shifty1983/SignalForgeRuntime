# SignalForge daily refresh workflow

This workflow coordinates the two guarded source refreshes:

1. QuantConnect EOD market-price and option data.
2. FRED regime source data using a 450-calendar-day rolling lookback.

The workflow preserves the existing component-level prepare, promotion,
post-verification, closure, and rollback controls.

## Normal daily operation

After 6:00 PM Eastern, run:

```powershell
.\tools\run_signalforge_daily_refresh.ps1 start
```

`start`:

- determines the latest completed NYSE session;
- extends the existing EOD queue without deleting its history;
- generates up to 40 pending trading dates and copies the QuantConnect script
  to the clipboard;
- prepares the FRED 450-day window;
- automatically promotes FRED when no unauthorized revisions are detected;
- leaves FRED blocked for explicit review when revisions are detected.

Run the clipboard script once in QuantConnect and copy the entire output from
`SF_BATCH_JSONL_BEGIN` through `SF_BATCH_JSONL_END`. Then run:

```powershell
.\tools\run_signalforge_daily_refresh.ps1 finish
```

When FRED revisions require approval, review the prepare report and run:

```powershell
.\tools\run_signalforge_daily_refresh.ps1 finish `
    -AllowFredRevisions
```

## Explicit dates

The defaults can be overridden:

```powershell
.\tools\run_signalforge_daily_refresh.ps1 start `
    -ThroughDate "2026-07-13" `
    -FredEndDate "2026-07-13"
```

## Status

```powershell
.\tools\run_signalforge_daily_refresh.ps1 status
```

## Weekend and holiday behavior

FRED still refreshes through the current calendar date. EOD generation uses the
latest completed NYSE session and does not fabricate weekend or holiday rows.

## Safety behavior

- Existing EOD queue history is extended, not replaced.
- A pending QuantConnect batch is reused rather than overwritten.
- EOD canonical mutation remains all-or-nothing for the generated batch.
- FRED revisions still require `-AllowFredRevisions`.
- The FRED API key is loaded by the existing FRED workflow from `.env` and is
  never printed.
