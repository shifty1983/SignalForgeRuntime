import pytest

from tools.workflow.research_v2 import replay_sixteen_family_lifecycle_rules_v102 as replay
from tools.workflow.research_v2 import validate_sixteen_family_lifecycle_rules_v102 as validator
from tools.workflow.research_v2 import run_date_stratified_d1_package_limit_research_v100 as calendar


def _missing(contract, partition='SOURCE_PARTITION_PATH_UNAVAILABLE'):
    return {'contract_identifier': contract, 'status': 'MISSING_EXACT_CONTRACT',
            'source_partition_integrity': {'status': partition}}


def _available(contract, timestamp, session='2022-05-23'):
    return {'contract_identifier': contract, 'status': 'AVAILABLE',
            'observation_session': session, 'quote_timestamp': timestamp,
            'bid': 1.0, 'ask': 1.2, 'midpoint': 1.1,
            'source_row_sha256': 'a' * 64,
            'source_partition_integrity': {'sha256': 'b' * 64,
                'status': 'PHYSICAL_PARTITION_HASH_VERIFIED'},
            'source_chain_record': {'contract_id': contract,
                'decision_date': session, 'observation_date': session,
                'quote_date': session, 'quote_timestamp': timestamp,
                'bid': 1.0, 'ask': 1.2, 'mid_price': 1.1}}


def test_expired_and_nonexpired_missing_legs_are_availability_dispositions():
    expirations = {'EXPIRED': '2022-05-20', 'LIVE': '2022-06-17'}
    legs = [_missing('EXPIRED'), _missing('LIVE')]
    got = replay.validate_d1_quote_evidence(legs, '2022-05-23', expirations)
    assert got['aggregate_status'] == 'EXPIRED_OR_LIFECYCLE_BLOCKED'
    assert [x['status'] for x in got['leg_dispositions']] == [
        'EXPIRED_BEFORE_D1', 'MISSING_EXACT_CONTRACT']
    independent = validator._validate_d1_quote_evidence(legs, '2022-05-23', expirations)
    assert independent == got


def test_mapped_next_session_handles_weekend_without_fixed_day_assumption():
    assert calendar.next_session('2022-05-20', ['2022-05-20', '2022-05-23']) == '2022-05-23'


def test_asynchronous_exact_session_quotes_before_cutoff_are_valid():
    legs = [_available('A', '2022-05-23T15:42:00-04:00'),
            _available('B', '2022-05-23T19:44:59+00:00')]
    # The original frozen leg schema carries the session in its source row;
    # it does not require a duplicate observation_session field on each leg.
    legs[0].pop('observation_session')
    got = replay.validate_d1_quote_evidence(legs, '2022-05-23',
        {'A': '2022-06-17', 'B': '2022-06-17'})
    assert got['aggregate_status'] == 'ALL_LEGS_AVAILABLE'
    assert legs[0]['quote_timestamp'] != legs[1]['quote_timestamp']
    assert validator._validate_d1_quote_evidence(legs, '2022-05-23',
        {'A': '2022-06-17', 'B': '2022-06-17'}) == got


@pytest.mark.parametrize('leg, error', [
    (_available('A', '2022-05-24T15:00:00-04:00', '2022-05-24'), 'WRONG_SESSION'),
    (_available('A', '2022-05-23T15:45:01-04:00'), 'CHRONOLOGY_INVALID'),
])
def test_present_quote_with_wrong_session_or_after_cutoff_fails_closed(leg, error):
    with pytest.raises(RuntimeError, match=error):
        replay.validate_d1_quote_evidence([leg], '2022-05-23', {'A': '2022-06-17'})
    with pytest.raises(RuntimeError):
        validator._validate_d1_quote_evidence([leg], '2022-05-23', {'A': '2022-06-17'})


def test_missing_contract_identity_is_not_silently_accepted():
    with pytest.raises(RuntimeError, match='CONTRACT_IDENTITY'):
        replay.validate_d1_quote_evidence([_missing('OTHER')], '2022-05-23', {'A': '2022-06-17'})


def test_missing_disposition_cannot_hide_present_future_quote_data():
    leg = _missing('A')
    leg['quote_timestamp'] = '2022-05-24T15:50:00-04:00'
    with pytest.raises(RuntimeError, match='MISSING_STATUS_CONTRADICTS'):
        replay.validate_d1_quote_evidence([leg], '2022-05-23', {'A': '2022-06-17'})
