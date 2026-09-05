SignalForge v1.4.8 reconciled historical materialization validation
v1.0.371

Purpose
-------
Replace the missing interrupted v1363 wrapper closure with the two accepted
reconciliation authorities:

    v1369 -> corrected 1,313-date materialization completion
    v1370 -> old 1,282 accepted partitions outside corrected resume write set

This validator also rebinds the accepted v1358 corrected date authority.

Success decision
----------------
V148_HISTORICAL_MATERIALIZATION_1313_DATE_SCOPE_VALIDATED_READY_FOR_WORKFLOW_RECLOSURE

Success proves:
    required dates = 1,313
    last required date = 2026-08-21
    physical all-date terminal = 2026-08-27
    right-censored Aug24-Aug27 excluded from required authority
    materialization completion proven by v1369
    old partition write-set preservation proven by v1370
    no historical Forecast replay required

The preservation claim remains intentionally:
    write_set_semantic_preservation

It does NOT claim a byte-for-byte snapshot survived the interrupted wrapper.

No workflow/current mutation.
No canonical mutation.

Next gate after success:
    BUILD_ATOMIC_WORKFLOW_CURRENT_HISTORICAL_V148_RECLOSURE
