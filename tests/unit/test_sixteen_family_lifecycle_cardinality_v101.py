import pytest
from tools.workflow.research_v2.replay_sixteen_family_lifecycle_rules_v101 import (
    assert_exact_identities, derive_observation_identities,
)

def _window(key, sessions, status=None):
    return {'candidate_key':key,'precommitted_observation_sessions':sessions,
      'source_session_count':len(sessions),'window_sessions_observed':len(sessions),
      'D_plus_1_session':'2025-12-31',
      'window_status':status or ('RIGHT_CENSORED_BEFORE_D_PLUS_2_NO_LATER_SUPPORTED_CHECKPOINT' if not sessions else 'RIGHT_CENSORED_AT_FIXED_TEN_SESSION_CAP')}

def test_variable_windows_create_only_source_derived_session_ids():
    rows=[_window('A',['2026-01-05','2026-01-06']),
          _window('B',[]),
          _window('C',['2026-02-02'])]
    _,sessions,session_ids,daily_ids=derive_observation_identities(rows,{('A','S1'),('A','S2'),('B','S1'),('C','S1')})
    assert sessions=={'A':['2026-01-05','2026-01-06'],'B':[],'C':['2026-02-02']}
    assert len(session_ids)==3
    assert len(daily_ids)==5
    assert ('B','S1','2026-08-28') not in daily_ids

def test_full_ten_session_window_is_preserved():
    dates=[f'2026-01-{d:02d}' for d in range(1,11)]
    _,sessions,session_ids,daily_ids=derive_observation_identities([_window('A',dates)],{('A','S1'),('A','S2')})
    assert len(sessions['A'])==10
    assert len(session_ids)==10
    assert len(daily_ids)==20

def test_duplicate_candidate_session_is_rejected():
    row=('A','2026-01-05')
    with pytest.raises(RuntimeError,match='DUPLICATE'):
        assert_exact_identities([row,row],{row},'SESSION')

def test_missing_or_extra_session_is_rejected():
    expected={('A','2026-01-05'),('A','2026-01-06')}
    with pytest.raises(RuntimeError,match='IDENTITY_SET_MISMATCH'):
        assert_exact_identities([('A','2026-01-05')],expected,'SESSION')
    with pytest.raises(RuntimeError,match='IDENTITY_SET_MISMATCH'):
        assert_exact_identities([('A','2026-01-05'),('A','2026-01-06'),('A','2026-01-07')],expected,'SESSION')

def test_empty_window_requires_explicit_right_censoring():
    bad=_window('A',[],'MISSING_WINDOW')
    with pytest.raises(RuntimeError,match='EMPTY_WINDOW'):
        derive_observation_identities([bad],{('A','S1')})
