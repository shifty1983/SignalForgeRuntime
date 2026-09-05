from __future__ import annotations

"""SignalForge Valuation stage v1.0.0.

Thin production-stage authority generated from accepted valuation topology.
The stage owns orchestration metadata and a deterministic generic execution
surface. No historical-replay module is imported.
"""

from importlib import import_module
from inspect import Parameter, signature
from typing import Any, Mapping

STAGE = 'VALUATION'
BINDING_KIND = 'COMPOSITE_PIPELINE'
PRODUCTION_COMPONENTS = [{'path': 'src/signalforge/engines/valuation/production_current_iv_market_anchor_authority_v100.py', 'sha256': 'ef1c21ba642d97d168a9a9206f2f79c7bde7a217c7499d08358ca4caac9b69b6', 'module': 'signalforge.engines.valuation.production_current_iv_market_anchor_authority_v100', 'callable': 'resolve_current_iv_market_anchor'}, {'path': 'src/signalforge/engines/valuation/production_forecast_conditioned_structure_valuation_v100.py', 'sha256': 'bfcf73dfb03d64b21f30a593ed51c868af44c8c0470aae7d547792909a791734', 'module': 'signalforge.engines.valuation.production_forecast_conditioned_structure_valuation_v100', 'callable': 'ProductionLegScenarioMark'}, {'path': 'src/signalforge/engines/valuation/production_nonnegative_scenario_iv_boundary_resolver_v100.py', 'sha256': 'dc18d730812ac58176e0f2c57ded98fe9aebeb57aeb43ee2051b364f0ac0c6c4', 'module': 'signalforge.engines.valuation.production_nonnegative_scenario_iv_boundary_resolver_v100', 'callable': 'resolve_contract_scenario_iv_nonnegative'}, {'path': 'src/signalforge/engines/valuation/production_contract_specific_scenario_iv_v100.py', 'sha256': '708683e2b7c4915934c35a52f5a615322a5f40d6603b3f29919bfd47b81122f8', 'module': 'signalforge.engines.valuation.production_contract_specific_scenario_iv_v100', 'callable': 'ContractScenarioIVInput'}, {'path': 'src/signalforge/engines/valuation/production_market_anchored_repricing_v100.py', 'sha256': '0e120a991ab60b544f51ceccd0bd212eaa9a4beef606fd8e7781e76981ea9cb4', 'module': 'signalforge.engines.valuation.production_market_anchored_repricing_v100', 'callable': 'production_market_anchored_reprice'}]
HISTORICAL_REPLAY_ADAPTER_PATH = 'src/signalforge/runtime/historical_replay/single_date_valuation_adapter_v100.py'
HISTORICAL_REPLAY_ADAPTER_SHA256 = '1e217d77c11e6778fe7dadc7432842565d0ecc60690e523f79447016123fb917'
HISTORICAL_REPLAY_ADAPTER_ENTRYPOINT = 'run_single_date_valuation'
TOPOLOGY_EVIDENCE = 'C:\\Users\\02011715\\Documents\\SignalForgeRuntime\\artifacts\\current_run\\55_forecast_valuation_production_stage_topology_trace_v1445mftfiddaeccbambtr\\forecast_valuation_production_stage_topology_evidence_v1445mftfiddaeccbambtr.json'
TOPOLOGY_EVIDENCE_SHA256 = 'ae515206146a2edecba37ba122957ef992918a4449be05b9e3293fd929630730'

def describe_valuation_stage() -> dict[str, Any]:
    return {
        'stage': STAGE,
        'binding_kind': BINDING_KIND,
        'production_components': list(PRODUCTION_COMPONENTS),
        'historical_replay_adapter_path': HISTORICAL_REPLAY_ADAPTER_PATH,
        'historical_replay_adapter_sha256': HISTORICAL_REPLAY_ADAPTER_SHA256,
        'historical_replay_adapter_entrypoint': HISTORICAL_REPLAY_ADAPTER_ENTRYPOINT,
        'topology_evidence': TOPOLOGY_EVIDENCE,
        'topology_evidence_sha256': TOPOLOGY_EVIDENCE_SHA256,
    }

def _call_with_context(fn: Any, context: dict[str, Any]) -> Any:
    sig = signature(fn)
    params = sig.parameters
    accepts_varkw = any(p.kind == Parameter.VAR_KEYWORD for p in params.values())
    if accepts_varkw:
        return fn(**context)
    call_kwargs: dict[str, Any] = {}
    missing: list[str] = []
    for name, p in params.items():
        if p.kind in (Parameter.VAR_POSITIONAL, Parameter.POSITIONAL_ONLY):
            continue
        if name in context:
            call_kwargs[name] = context[name]
        elif p.default is Parameter.empty:
            missing.append(name)
    if missing:
        raise TypeError(
            'VALUATION stage component missing required context keys '
            f'{missing} for {fn.__module__}.{fn.__name__}'
        )
    return fn(**call_kwargs)

def run_valuation_stage(*, context: Mapping[str, Any] | None = None, **stage_inputs: Any) -> dict[str, Any]:
    state: dict[str, Any] = dict(context or {})
    state.update(stage_inputs)
    trace: list[dict[str, Any]] = []
    for index, spec in enumerate(PRODUCTION_COMPONENTS, 1):
        module = import_module(spec['module'])
        fn = getattr(module, spec['callable'])
        result = _call_with_context(fn, state)
        if isinstance(result, Mapping):
            state.update(result)
            result_kind = 'MAPPING_MERGED'
        else:
            key = f'_valuation_component_{index}_result'
            state[key] = result
            result_kind = key
        trace.append({
            'index': index,
            'path': spec['path'],
            'sha256': spec['sha256'],
            'module': spec['module'],
            'callable': spec['callable'],
            'result_kind': result_kind,
        })
    return {
        'stage': STAGE,
        'binding_kind': BINDING_KIND,
        'context': state,
        'trace': trace,
    }
