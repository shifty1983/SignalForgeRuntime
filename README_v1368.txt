SignalForge v1.4.8 interrupted v1363 closure recovery v1.0.368

This version removes the failed v1367 inference entirely.

Exact path bindings:
  corrected authority:
    artifacts/current_run/04_v1256_corrected_current_scope_date_authority_v1358/
    required_forecast_decision_dates_current_scope_v1358.json

  original authority:
    artifacts/current_run/04_v148_full_history_materialization_design_wide_v1256/
    required_forecast_decision_dates_v1256.json

  canonical materialization:
    artifacts/current_run/04_v148_native_horizon_ramp_full_materialization_v1268

No Forecast replay.
No canonical mutation.
No workflow/current mutation.

The script proves 1,313-date completion independently and then reports whether
the old-1,282 partition preservation evidence survived the interrupted wrapper.

If preservation evidence did not survive, the next gate is a narrow producer
write-set proof. Do not rerun historical partitions.
