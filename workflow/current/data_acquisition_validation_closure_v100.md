# SignalForge Data Acquisition + Validation Closure

```text
closure_state : CLOSED_DATA_ACQUISITION_AND_SOURCE_VALIDATION
coverage      : through 2026-08-27
blockers      : 0
canonical     : unchanged
reruns        : none
decision      : DATA_ACQUISITION_AND_VALIDATION_CLOSED
next          : RECONCILE_EXISTING_SOURCE_MATERIALIZATION_WITH_PERMANENT_AUTHORITIES
```

## Proven evidence

- acquisition:
  - `DATA_ACQUISITION_READY` in `artifacts\current_run\00_sources\data_acquisition\signalforge_data_acquisition_manifest.json`
  - `DATA_ACQUISITION_READY` in `artifacts\current_run\00_sources\data_acquisition\signalforge_data_acquisition_manifest_v105.json`
  - `DATA_ACQUISITION_READY` in `workflow\current\workflow_contract.json`
  - `DATA_ACQUISITION_READY` in `workflow\current\workflow_contract.json`
  - `DATA_ACQUISITION_READY` in `workflow\current\workflow_contract.json`
- options_incremental_validation:
  - `OPTION_DATASET_INCREMENTAL_READY_FOR_STATE` in `artifacts\current_run\00_sources\options\incremental_normalization_q3_promotion_v1020\signalforge_options_incremental_normalization_q3_promotion_v1020_summary.json`
  - `OPTION_DATASET_INCREMENTAL_READY_FOR_STATE` in `workflow\current\workflow_contract.json`
  - `OPTION_DATASET_INCREMENTAL_READY_FOR_STATE` in `data\canonical\signalforge_pipeline\00_qc_source_root\source_normalized\options_data\thetadata_option_normalized_authority_v1576\manifests\option_dataset_incremental_ready_v1020.json`

## Return-to-workflow rule

Do not build another provider-to-State adapter.
Use the existing source-materialization workflow that owns the standard
`current_run\00_sources` FRED and Market payloads, then allow the
existing State workflow to consume those normal outputs.

## Superseded scaffolding removed

- `FRED_AUTHORITY_CONTRACT_BRIDGE_V1026.txt`
- `FRED_BRIDGE_SHAPE_ATTRIBUTION_V1029.txt`
- `FRED_PIT_CORE_REGIME_BRIDGE_V1030.txt`
- `FRED_PIT_STATEFUL_BRIDGE_V1028.txt`
- `FRED_PIT_TO_V1511_BRIDGE_V1027.txt`
- `INCREMENTAL_FRED_MARKET_DERIVATIONS_V1024.txt`
- `INCREMENTAL_FRED_MARKET_DERIVATIONS_V1025.txt`
- `INCREMENTAL_STATE_DERIVATION_INTERFACE_V1023.txt`
- `INCREMENTAL_STATE_EXACT_BINDING_V1022.txt`
- `INCREMENTAL_STATE_SOURCE_BINDING_V1021.txt`
- `artifacts\current_run\01_state\fred_authority_contract_bridge_v1026`
- `artifacts\current_run\01_state\fred_bridge_shape_attribution_v1029`
- `artifacts\current_run\01_state\fred_pit_core_regime_bridge_v1030`
- `artifacts\current_run\01_state\fred_pit_stateful_bridge_v1028`
- `artifacts\current_run\01_state\fred_pit_to_v1511_bridge_v1027`
- `artifacts\current_run\01_state\incremental_source_derivations_v1025`
- `artifacts\current_run\01_state\incremental_state_derivation_interface_v1023`
- `artifacts\current_run\01_state\incremental_state_exact_binding_v1022`
- `artifacts\current_run\01_state\incremental_state_source_binding_v1021`
- `run_signalforge_fred_authority_contract_bridge_v1026.ps1`
- `run_signalforge_fred_bridge_shape_attribution_v1029.ps1`
- `run_signalforge_fred_pit_core_regime_bridge_v1030.ps1`
- `run_signalforge_fred_pit_stateful_bridge_v1028.ps1`
- `run_signalforge_fred_pit_to_v1511_bridge_v1027.ps1`
- `run_signalforge_incremental_fred_market_derivations_v1024.ps1`
- `run_signalforge_incremental_fred_market_derivations_v1025.ps1`
- `run_signalforge_incremental_state_derivation_interface_v1023.ps1`
- `run_signalforge_incremental_state_exact_binding_v1022.ps1`
- `run_signalforge_incremental_state_source_binding_v1021.ps1`
- `tools\workflow\state\inspect_fred_authority_contract_bridge_v1026.py`
- `tools\workflow\state\resolve_incremental_state_exact_binding_v1022.py`
- `tools\workflow\state\run_fred_pit_core_regime_bridge_v1030.py`
- `tools\workflow\state\run_fred_pit_stateful_bridge_v1028.py`
- `tools\workflow\state\run_fred_pit_to_v1511_bridge_v1027.py`
- `tools\workflow\state\run_incremental_fred_market_derivations_v1024.py`
- `tools\workflow\state\run_incremental_fred_market_derivations_v1025.py`
- `workflow\current\incremental_state_exact_binding_contract_v1022.json`

## Workflow-current correction

The data stage is closed through 2026-08-27, but the existing current-source
staging wrappers still reference historical source payloads and the FRED
Weekly wrapper is still targeted to 2026-08-24. State execution remains
unauthorized until source materialization is reconciled with the permanent
acquisition authorities.
