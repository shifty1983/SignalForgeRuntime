"""Pinned configuration qualification; date-local frozen hashes remain mandatory.

Rebind only the three accepted single-pass methods' qualification dependency.
No global monkeypatch, producer change, or fabricated second replay.
"""
import json
import re
import types
from pathlib import Path
from signalforge.runtime.storage_governance_v100 import digest, require, sha
from tools.workflow.historical_replay import production_storage_governed_recovery_lifecycle_v100 as old
from tools.workflow.historical_replay import storage_governed_recovery_lifecycle_v100 as base
from tools.workflow.historical_replay.production_date_owned_scratch_release_v100 import DateOwnedScratchRecoveryLifecycle


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def certificate_identity(row):
    b, m = row['binding'], row['metadata']
    # Date-local inputs and output hashes are NOT configuration identities.
    identity = {k:b[k] for k in ('producer_configuration_group','stage06_source_sha256',
        'stage13_source_sha256','stage06_chain_storage_mode','forecast_binding','forecast_explicit_reuse_marker')}
    identity['multiplier_registry_binding'] = b['multiplier_registry_binding']
    identity['stage02_contract'] = {k:m['02_HISTORICAL_OPTION_CHAIN.COMPLETE.json'][k]
        for k in ('adapter_id','schema_version')}
    identity['stage05_contract'] = {k:m['05_OPPORTUNITY.COMPLETE.json'][k]
        for k in ('adapter_id','adapter_sha256','adapter_version','production_engine_id','production_engine_version')}
    identity['stage06_contract'] = {k:m['06_CONSTRUCTION.COMPLETE.json']['result'][k]
        for k in ('adapter_id','adapter_sha256','adapter_version','bounded_search_only')}
    identity['stage06_implementation'] = m['06_CONSTRUCTION.COMPLETE.json']['implementation_hash']
    identity['stage07_contract'] = {k:m['07_SURFACE_ELIGIBILITY.COMPLETE.json'][k]
        for k in ('implementation_hash','preserves_construction_payload')}
    identity['stage12_contract'] = {k:m['08_12_VALUATION.COMPLETE.json'][k]
        for k in ('corrected_forecast_resolver','stages_completed')}
    identity['stage12_configuration'] = {k:m['08_12_VALUATION.COMPLETE.json']['valuation_result'][k]
        for k in ('horizons','forecast_horizon_count','scenario_nodes_per_candidate_horizon')}
    identity['stage13_contract'] = {k:m['13_PARETO_RETENTION.COMPLETE.json'][k]
        for k in ('pareto_adapter_path','pareto_adapter_sha256')}
    identity['stage13_configuration'] = {k:m['13_PARETO_RETENTION.COMPLETE.json']['result'][k]
        for k in ('horizons','horizon_count')}
    # Serialization and other stage owners are bound by the unchanged exact core,
    # AST binding and package certificates, rather than inferred from group names.
    identity['core_sha256'] = base.CORE_SHA
    identity['serialization_contract'] = {
        'source_snapshots_manifest_sha256':'5693f2b14e99fcdb0c2e2493fdd92851797baf23d9291bc74bd939e684fee465',
        'stage08_ast_sha256':'b9297c5da62e075cfc6631b0df3659c8ccc64897f4d0f2653bfa44199fe49c9e',
        'qualification_package_sha256':old.QUALIFICATION_SHA}
    return identity


def frozen_payloads(row):
    date, b, m, a = row['decision_date'], row['binding'], row['metadata'], row['historical_manifest_record']
    require(b['decision_date'] == a['decision_date'] == date, 'QUALIFICATION_DATE_IDENTITY_MISMATCH')
    require(m['13_PARETO_RETENTION.COMPLETE.json']['stage12_input_sha256'] ==
            b['stage12_sha256'] == a['expected_stage12_sha256'] ==
            m['08_12_VALUATION.COMPLETE.json']['valuation_output_sha256'], 'STAGE12_FROZEN_ORACLE_CONFLICT')
    require(b['stage13_sha256'] == a['expected_stage13_sha256'] ==
            m['13_PARETO_RETENTION.COMPLETE.json']['pareto_output_sha256'], 'STAGE13_FROZEN_ORACLE_CONFLICT')
    require(all(type(a[k]) is int and a[k] > 0 for k in ('expected_stage12_row_count',
        'expected_stage12_candidate_count','expected_stage13_row_count','expected_stage13_total_disposition_count')),
        'FROZEN_ORACLE_COUNTS_REQUIRED')
    expected = {'construction.jsonl':b['construction_output_sha256'],
        'forecast.jsonl':b['forecast_source_sha256'],'corrected_forecast.jsonl':b['corrected_forecast_sha256'],
        'opportunity.jsonl':b['opportunity_output_sha256'],'multiplier_authority_slice.jsonl':b['multiplier_slice_sha256'],
        'surface_valuation_eligible.jsonl':b['stage07_eligible_sha256'],
        'surface_non_valuatable.jsonl':m['07_SURFACE_ELIGIBILITY.COMPLETE.json']['non_valuatable_output_sha256'],
        'surface_for_valuation.jsonl':m['08_12_VALUATION.COMPLETE.json']['surface_for_valuation_sha256'],
        'valuation_stage08_12.jsonl':a['expected_stage12_sha256'],'pareto_dispositions.jsonl':a['expected_stage13_sha256']}
    if b['stage06_chain_storage_mode'] == 'raw_JSONL':
        expected['historical_option_chain.jsonl'] = b['stage02_original_raw_sha256']
    else:require(b['stage06_chain_storage_mode'] == 'zstd', 'UNCOVERED_SERIALIZATION_MODE')
    require(all(isinstance(v,str) and re.fullmatch('[0-9a-f]{64}',v) for v in expected.values()),
            'FROZEN_PAYLOAD_HASH_REQUIRED')
    return expected


def resolve(row, selections, checks):
    expected = frozen_payloads(row)
    identity = certificate_identity(row)
    require(len({r['decision_date'] for r in selections})==len(selections) and
            len({r['decision_date'] for r in checks})==len(checks), 'AMBIGUOUS_QUALIFICATION_BINDING')
    candidates=[c for c in selections if all(c['binding'][k]==row['binding'][k]
        for k in ('producer_configuration_group','stage06_source_sha256','stage13_source_sha256','stage06_chain_storage_mode'))]
    matches=[c for c in candidates if certificate_identity(c)==identity]
    require(matches, 'UNCOVERED_PRODUCER_CONFIGURATION_REQUIRES_TWO_PASS')
    for certificate in matches:
        proof = next((r for r in checks if r['decision_date']==certificate['decision_date']),None)
        require(proof and proof['deterministic'] is True and
            proof['payload_file_sha256_replay1'] == proof['payload_file_sha256_replay2'] == frozen_payloads(certificate),
            'CONFIGURATION_CERTIFICATE_UNPROVEN')
    return expected


def verify_oracle_metadata(row, manifest):
    """Cross-check frozen call inputs against manifest and physical checkpoint metadata."""
    require(row['decision_date']==manifest['decision_date'] and
        row['binding']==manifest['producer_configuration_binding'], 'FROZEN_DATE_BINDING_CONFLICT')
    date=row['decision_date']; m=row['metadata']; a=row['historical_manifest_record']
    cp=base.ROOT/'artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints'/date
    for name in ('08_12_VALUATION.COMPLETE.json','13_PARETO_RETENTION.COMPLETE.json',
                 '14_CANDIDATE_SOURCE_BINDING.COMPLETE.json'):
        p=cp/name
        require(p.is_file() and sha(p)==manifest['metadata_sha256'][name] and read(p)==m[name],
                'FROZEN_ORACLE_METADATA_CHANGED')
        require(m[name]['decision_date']==date and m[name]['status']=='COMPLETE', 'ORACLE_METADATA_DATE_OR_STATUS')
    v=m['08_12_VALUATION.COMPLETE.json']['valuation_result']; p=m['13_PARETO_RETENTION.COMPLETE.json']['result']
    s12=manifest['expected_stage12_oracle']; s13=manifest['expected_stage13_oracle']
    require(s12['raw_sha256']==a['expected_stage12_sha256']==v['output_sha256'] and
        s12['row_count']==a['expected_stage12_row_count']==v['candidate_horizon_unit_count'] and
        s12['distinct_candidate_count']==a['expected_stage12_candidate_count']==v['candidate_count'],
        'STAGE12_ORACLE_METADATA_CONFLICT')
    require(s13['raw_sha256']==a['expected_stage13_sha256']==p['canonical_output_sha256'] and
        s13['retained_row_count']==a['expected_stage13_row_count']==p['retained_count'] and
        s13['full_disposition_count']==a['expected_stage13_total_disposition_count']==p['disposition_total'] and
        s13['distinct_retained_candidate_count']==m['14_CANDIDATE_SOURCE_BINDING.COMPLETE.json']['distinct_retained_candidate_keys'],
        'STAGE13_ORACLE_METADATA_CONFLICT')
    frozen_payloads(row)


def _qualification(date):
    package = read(old.QUALIFICATION/'package_manifest_v102.json'); claim=package.pop('package_sha256')
    require(digest(package)==claim==old.QUALIFICATION_SHA, 'DETERMINISM_PACKAGE_CHANGED')
    require(package['runner']['sha256']==base.CORE_SHA and sha(base.CORE)==base.CORE_SHA,
        'QUALIFIED_SERIALIZATION_CORE_CHANGED')
    # Pin the complete accepted production owner set; group labels alone confer
    # no authority. These owners also govern the unchanged serialization/core.
    gp=base.ROOT/'artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/package_manifest_v100.json'
    require(sha(gp)=='8a190a17f80b83a91e50035b12aef48fbc023fd4c44b74a881a42c24ab04d66a', 'GATE536_PACKAGE_CHANGED')
    for name,value in read(gp)['accepted_infrastructure_source_pins'].items():
        require(sha(base.ROOT/name)==value, 'QUALIFIED_PRODUCTION_OWNER_CHANGED:'+name)
    names=('canary_selection_and_bound_inputs_v102.json','deterministic_replay_checks_v102.json',
           'per_date_results_v102.json','historical_stage08_input_binding_ast_v102.json')
    for name in names:
        p=old.QUALIFICATION/name
        require(sha(p)==package['evidence_files'][p.relative_to(base.ROOT).as_posix()], 'DETERMINISM_EVIDENCE_CHANGED')
    snapshots_path=base.ROOT/'artifacts/current_run/514_audit_stage02_to_stage13_missing_historical_producer_binding_evidence_v100/source_snapshots_manifest_v100.json'
    require(sha(snapshots_path)=='5693f2b14e99fcdb0c2e2493fdd92851797baf23d9291bc74bd939e684fee465',
        'QUALIFIED_SOURCE_SNAPSHOTS_CHANGED')
    for snapshot in read(snapshots_path):
        require(sha(base.ROOT/snapshot['path'])==snapshot['sha256'], 'QUALIFIED_HISTORICAL_PRODUCER_CHANGED')
    require(read(old.QUALIFICATION/names[3])['ast_sha256']=='b9297c5da62e075cfc6631b0df3659c8ccc64897f4d0f2653bfa44199fe49c9e',
        'QUALIFIED_SERIALIZATION_AST_CHANGED')
    require(sha(base.DESIGN/'frozen_reconstruction_call_inputs_v100.jsonl')==base.CALLS_SHA and
        sha(base.DESIGN/'bulk_recovery_manifest_v100.jsonl')==base.MANIFEST_SHA, 'FROZEN_AUTHORITY_CHANGED')
    with (base.DESIGN/'frozen_reconstruction_call_inputs_v100.jsonl').open(encoding='utf-8-sig') as f:
        rows=[r for line in f if (r:=json.loads(line))['decision_date']==date]
    require(len(rows)<=1, 'AMBIGUOUS_FROZEN_DATE')
    row=rows[0] if rows else None
    # Reuse-only accepted dates remain covered by the original exact-date route.
    if row is None:return old.qualification(date)
    selections=read(old.QUALIFICATION/names[0]); checks=read(old.QUALIFICATION/names[1])
    results=read(old.QUALIFICATION/names[2])
    for c in selections:
        records=[r for r in results if r['decision_date']==c['decision_date']]
        require(len(records)==2 and {r['replay'] for r in records}=={1,2} and
            all(r['classification']=='EXACT_HISTORICAL_PARITY' for r in records), 'CERTIFICATE_PARITY_UNPROVEN')
    try:
        with (base.DESIGN/'bulk_recovery_manifest_v100.jsonl').open(encoding='utf-8-sig') as f:
            manifests=[r for line in f if (r:=json.loads(line))['decision_date']==date]
        require(len(manifests)==1, 'AMBIGUOUS_OR_MISSING_ORACLE_MANIFEST')
        verify_oracle_metadata(row,manifests[0])
        if date in {c['decision_date'] for c in selections}:
            # Existing exact-date certificates remain valid without expanding
            # their scope to other configurations with incomplete identities.
            expected=old.qualification(date)
            require(expected==frozen_payloads(row), 'EXACT_DATE_FROZEN_PAYLOAD_CONFLICT')
            return expected
        return resolve(row,selections,checks)
    except (KeyError,TypeError) as e:raise RuntimeError('QUALIFICATION_EVIDENCE_MISSING') from e


def qualification(date):
    try:return _qualification(date)
    except (KeyError,TypeError,OSError,ValueError) as e:
        raise RuntimeError('QUALIFICATION_EVIDENCE_MISSING_OR_INVALID') from e


def rebound(method):
    namespace=dict(method.__globals__); namespace['qualification']=qualification
    return types.FunctionType(method.__code__,namespace,method.__name__,method.__defaults__,method.__closure__)


class ConfigurationQualifiedRecoveryLifecycle(DateOwnedScratchRecoveryLifecycle):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        if not self.fixture:
            require(self.g.snapshot()['leases'][self.lease]['permit'].get('qualification_resolver_sha256')==sha(Path(__file__)),
                    'QUALIFICATION_RESOLVER_NOT_BOUND')

    reconstruct_once = rebound(old.ProductionRecoveryLifecycle.reconstruct_once)
    accept_production_date = rebound(old.ProductionRecoveryLifecycle.accept_production_date)
    validate_receipt = rebound(old.ProductionRecoveryLifecycle.validate_receipt)
