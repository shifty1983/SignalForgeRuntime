# Forecast Historical v1.4.8 Materialization Closure

**Closure version:** v1.0.372  
**Status:** COMPLETE_ACCEPTED  
**Forecast overall status:** ACTIVE_UPDATE  
**Downstream advance authorized:** False

## Accepted current scope

- Required Forecast decision dates: **1313**
- First required date: **2021-06-01**
- Last required/materialized date: **2026-08-21**
- Physical all-date/target edge: **2026-08-27**
- Right-censored / zero-usable physical target dates:
  - 2026-08-24
  - 2026-08-25
  - 2026-08-26
  - 2026-08-27

## Corrected date-scope change

The previously accepted historical materialization covered 1,282 required dates
through 2026-07-10. The corrected current authority contains 1,313 required dates.

The additive change is exactly 31 dates:

- recovered historical required date: **2022-01-20**
- post-2026-07-10 required dates: **30**
- first additive date in corrected authority: **2022-01-20** (index 163/1313)
- last additive date in corrected authority: **2026-08-21** (index 1313/1313)

The old 1,282-date scope is retained only as prior-scope provenance and is not
the current historical materialization authority.

## Current authority chain

- Physical surface/target authority: **v1314**
- Corrected required-date authority: `C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\04_v1256_corrected_current_scope_date_authority_v1358\required_forecast_decision_dates_current_scope_v1358.json`
- Canonical historical v1.4.8 materialization root: `C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\04_v148_native_horizon_ramp_full_materialization_v1268`
- Corrected 1,313-date completion reconciliation: `C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\04_v148_corrected_completion_reconciliation_v1369\v148_corrected_completion_reconciliation_v1369.json`
- Old 1,282 partition preservation proof: `C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\04_v148_old_partition_write_set_preservation_audit_v1370\v148_old_partition_write_set_preservation_audit_v1370.json`
- Final reconciled historical-materialization validation: `C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\04_v148_reconciled_historical_materialization_validation_v1371\v148_reconciled_historical_materialization_validation_v1371.json`

## Preservation statement

The interrupted v1363 wrapper did not preserve its intended byte-for-byte
snapshot evidence. Preservation is therefore accepted at the narrower and
accurate level proven by v1370:

**write_set_semantic_preservation**

The old 1,282 accepted partitions were outside the corrected resume write set.
No byte-for-byte snapshot claim is made.

## Acceptance decision

```text
FORECAST_HISTORICAL_V148_MATERIALIZATION
COMPLETE_ACCEPTED

required_date_count = 1313
last_required_date = 2026-08-21
physical_all_date_terminal = 2026-08-27
right_censored = 2026-08-24 through 2026-08-27
historical_forecast_replay_required = False
```

Forecast overall remains **ACTIVE_UPDATE** because physical calibration,
physical output lock, current-date application, and final Forecast closure are
still pending.

No advance to Opportunity/Construction is authorized by this closure.
