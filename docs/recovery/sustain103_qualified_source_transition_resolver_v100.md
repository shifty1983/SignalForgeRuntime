# sustain103 Qualified Source-Transition Resolver v100

## Status

This is an isolated qualification adapter, not an activated production resolver. It recognizes two exact, independently bound source transitions while preserving the original Gate 536 manifest and pins:

- `src/signalforge/runtime/storage_governance_v100.py`: Gate 547's byte-exact one-guard amendment, verified by `failed_lease_source_compatibility_v100.verify_amendment()`.
- `tests/test_production_recovery_execution_v100.py`: Gate 536's accepted successor test source, used only as qualification-test dependency evidence. Its owner decision explicitly grants no production authority.

No other source mismatch is accepted. The effective qualification map is separate from the historical source map and is bound to the Gate 536 package, both transition records, the accepted registry event, and this successor candidate. The original Gate 536 package and all 60 historical pins remain unchanged.

## Resolver result

The real `production_configuration_qualification_v100._qualification("2023-06-27")` body was exercised in an isolated Windows test with only its exact source-hash comparison adapted. Both `QUALIFIED_PRODUCTION_OWNER_CHANGED` mismatches pass under the scoped map. The unchanged resolver then fails closed with `QUALIFICATION_EVIDENCE_MISSING`, caused by `KeyError('forecast_binding')` in date/configuration identity qualification.

Therefore, Gate 547 and Gate 536 transitions resolve the two hash mismatches but do not qualify June 27 production output. The missing date/configuration evidence is a separate blocker. No default or inferred `forecast_binding` was added.

## Scope and safety

- The adapter requires the isolated qualification scope, exact successor lineage, date `2023-06-27`, an effective-map digest binding, and a lease identity different from the original failed lease.
- It cannot issue a permit, create a lease, execute reconstruction, publish a result, or grant production authority.
- It rejects a changed candidate, altered evidence, invalid registry chain, unrelated source changes, a changed map, or the original failed lease.
- The frozen v103 ZIP, original failed attempt, accepted-prefix evidence, trading workflow, and production state were not modified.

## Validation evidence

See `artifacts/current_run/sustain103_qualified_source_transition_resolver_v100/validation_report_v100.json` and `source_inventory_v100.json`. The focused Windows suite covers exact Gate 547 and Gate 536 evidence, scoped mapping, corruption/revocation, unrelated sources, altered maps, original-lease rejection, and the real resolver's next fail-closed boundary.

Decision: `SOURCE_TRANSITIONS_RECOGNIZED; JUNE27_QUALIFICATION_BLOCKED`.
