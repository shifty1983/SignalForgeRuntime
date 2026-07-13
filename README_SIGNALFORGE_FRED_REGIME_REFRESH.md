# SignalForge FRED Regime Refresh

This workflow updates the canonical FRED regime support root while reusing the existing SignalForge regime engine.

Canonical root:

```text
data/canonical/signalforge_pipeline/00_qc_source_root/source_support/fred_regime
```

The workflow:

1. Loads `FRED_API_KEY` from the process environment or the repository `.env` path.
2. Reads the configured series IDs from `config/regime_fred_series.yaml`.
3. Fetches FRED observations for the requested date window.
4. Builds a complete candidate copy of the canonical `fred_regime` support root.
5. Adds absent observations and records exact matches.
6. Blocks revised existing values unless `-AllowRevisions` is explicitly supplied.
7. Rebuilds the existing `signalforge_fred_regime_pipeline` using the core regime engine.
8. Promotes the complete support root with a guarded directory swap and post-verification.

The historical regime date map is preserved. It is quote-date dependent and should be rebuilt by its existing workflow when new contract/decision quote dates require it.

## Backfill 2026-05-31 through 2026-06-10

```powershell
.\tools\run_fred_regime_refresh.ps1 prepare `
    -StartDate "2026-05-31" `
    -EndDate "2026-06-10"
```

If prepare reports FRED revisions, review them and authorize the current-latest FRED revision policy explicitly:

```powershell
.\tools\run_fred_regime_refresh.ps1 prepare `
    -StartDate "2026-05-31" `
    -EndDate "2026-06-10" `
    -AllowRevisions
```

Promote only after prepare is ready:

```powershell
.\tools\run_fred_regime_refresh.ps1 promote
.\tools\run_fred_regime_refresh.ps1 status
```

## Daily refresh

With no dates supplied, prepare uses today as the end date and overlaps the latest canonical observation by ten days. The overlap captures delayed daily observations and surfaces revisions.

```powershell
.\tools\run_fred_regime_refresh.ps1 prepare
.\tools\run_fred_regime_refresh.ps1 promote
.\tools\run_fred_regime_refresh.ps1 status
```

No weekend observations are fabricated. Missing FRED values (`.`) are ignored. Weekly, monthly, and quarterly series retain their native observation dates and are forward-filled only by the existing monthly regime pipeline logic.
