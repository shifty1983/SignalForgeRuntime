SignalForge Forecast v1332 streaming 31-date additive sidecar
v1.0.380

v1379 reconciliation
--------------------
v1379 could not bind a unique aggregate output-row collection because the v1332
producer does not have one. It is a streaming writer:

    with panel_path.open(...) as out:
        for partition_date, replay_path in enumerate(forecast_files.items(), 1):
            read each Forecast JSONL row
            build output_row
            out.write(...)

Therefore the correct bounded sidecar control point is:
    forecast_files

not:
    blockers
    output_row
    an invented rows list

v1380 method
------------
1. Require exact frozen v1332 producer SHA.
2. Derive exact 31 additive decision dates from old v1256 vs corrected v1358.
3. Bind exactly:
       panel_path assignment
       with panel_path.open sink
       forecast_files.items() partition loop
4. Create an ephemeral derivative.
5. Replace the complete panel_path assignment with an absolute path under the
   v1380 artifact directory, so no sidecar file is written into the old v1332
   artifact root.
6. Before the existing panel write sink:
       filter forecast_files to the exact 31 additive dates
       require exact date-set parity
7. Leave the existing streaming row construction, target join, chronology,
   and serialization logic unchanged.
8. Execute.
9. Validate exact 31-date output and invariants.
10. Prove old v1332 panel, frozen producer, and v1314 targets unchanged.

No full v1332 rebuild.
No historical Forecast replay.
No workflow/current mutation.

Success:
    V1332_STREAMING_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_READY
