# sustain103 June 27 Forecast Binding Qualification v100

## Decision

`FORECAST_BINDING_QUALIFIED` for read-only production qualification. This is not
production execution authority, a June 27 disposition, or an accepted historical
result. No forecast was regenerated; no production state was mutated.

## Root cause

The June 27 binding is present in both the frozen call-input record and the bulk
recovery manifest. It is `EXACT_ACCEPTED_ARTIFACT_CONSUMPTION_ORACLE`, with an
explicit reuse marker and a bound forecast SHA-256. The original qualification
failed while comparing certificate candidates: a legacy `2022-06-27` selection
row matched the four coarse producer-group fields but had only eight binding
fields and lacked `forecast_binding` and `forecast_explicit_reuse_marker`.
`certificate_identity()` raised `KeyError` while evaluating that row. It was not
the June 27 frozen binding that was missing.

The isolated adapter omits only coarse-matching selection records that cannot
produce a complete certificate identity. It does not fill or infer their fields.
The unchanged production `resolve()` still requires exact full identity and
deterministic replay evidence. Three complete same-identity selections pass those
checks. If those records are absent or fail, the original resolver remains
blocked.

## Authoritative forecast record

- Frozen date: `2023-06-27`.
- Binding: `EXACT_ACCEPTED_ARTIFACT_CONSUMPTION_ORACLE`.
- Explicit reuse: `true`.
- Source path: `artifacts/current_run/04_v148_native_horizon_ramp_full_materialization_v1268/decision_date=2023-06-27/signalforge_calibrated_forecast_replay_v148.jsonl`.
- Source SHA-256: `c486174f0f5a71ec2195a9744d3646dcc343ecbc02491c3afee0e984da9ac0dd`.
- Physical size: 2,081,145 bytes; 965 rows, 193 symbols, horizons 5/10/20/40/60, zero duplicate `(symbol,horizon)` keys.
- Reported producer: `CalibratedMultiTargetForecastingEngine`, version `1.4.8`; materialization runtime `1.0.269`.
- Chronology: row provenance records `target_end_strictly_before_decision_as_of`; producer summary reports zero chronology failures.
- The Stage 04 frozen checkpoint marks the artifact `COMPLETE` and `reused: true`. The frozen call row, manifest authority, checkpoint metadata, physical forecast bytes, partition acceptance, and producer summary agree.

The inspected producer receipts identify the engine and version and bind the
forecast output bytes. They do not provide a separate historical SHA-256 for the
producer's Python source file. The current file hash is therefore not represented
as proof of the exact historical producer source bytes.

## Qualification result and limits

The Windows tests call the actual `production_configuration_qualification_v100`
qualification body with its already-qualified source-transition adapter and the
verified frozen forecast evidence. The candidate-certificate adapter changes no
production function. It removes one incomplete, non-certifying candidate; three
complete candidates remain and pass the original identity and deterministic
checks. The real function returns the ten frozen payload hashes, including the
expected Stage 12 and Stage 13 digests.

This qualifies the read-only configuration evidence only. It does not run
historical reconstruction, accept/publish a result, grant a permit, create a
lease, resolve `UNKNOWN_PHASE`, or authorize a live exceptional attempt. The
original June 27 failed attempt and attempt policy remain unchanged.
