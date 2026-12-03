from collections import Counter
import json
from pathlib import Path
import pytest
from tools.workflow.research_v2.replay_sixteen_family_lifecycle_rules_v104 import (
    FAMILIES, P563, P565, canonical_replay_result, canon, ordered_transition_rows,
)

def genuine_transition_fixture():
    lifecycle=[json.loads(x) for x in (P565/'lifecycle_outcomes_v100.jsonl').read_text(encoding='utf-8-sig').splitlines() if x.strip()]
    selected=[x for x in lifecycle if x.get('strategy_family') in FAMILIES and x.get('terminal_disposition')=='UNSUPPORTED_MANAGEMENT_POLICY']
    keys={(x['candidate_key'],x['scenario']) for x in selected}
    candidates=[]
    for part in sorted((P563/'date_partitions_v100').iterdir()):
        p=part/'candidate_evidence.jsonl'
        if p.is_file():
            candidates.extend(x for x in (json.loads(y) for y in p.read_text(encoding='utf-8-sig').splitlines() if y.strip()) if x['candidate_identity']['candidate_key'] in {k for k,_ in keys})
    counts=Counter()
    for old in selected:
        counts[(old['strategy_family'],old['terminal_disposition'],'TEST_CANONICALIZATION_ONLY')]+=1
    return selected,candidates,counts

def test_genuine_composite_transition_identity_preserves_all_components():
    selected,candidates,counts=genuine_transition_fixture()
    rows=ordered_transition_rows(counts)
    assert len(selected)==495
    assert len({x['candidate_identity']['candidate_key'] for x in candidates})==99
    assert len(rows)==4
    assert sum(x['candidate_scenario_count'] for x in rows)==495
    assert {x['strategy_family'] for x in rows}==FAMILIES
    assert len({(x['strategy_family'],x['prior_disposition'],x['terminal_disposition']) for x in rows})==4

def test_nested_genuine_records_compare_deterministically_across_insertion_order():
    selected,candidates,counts=genuine_transition_fixture()
    nested=candidates[:8]
    left_inputs={'source':{'candidates':[x['candidate_identity']['candidate_key'] for x in nested]},'selected_window_length_distribution':{0:4,10:95}}
    left=(nested,[],left_inputs,counts,{'TEST_SIGNAL':2})
    reversed_counts=Counter(dict(reversed(list(counts.items()))))
    right_inputs={'source':{'candidates':[x['candidate_identity']['candidate_key'] for x in nested]},'selected_window_length_distribution':[{'window_session_count':0,'candidate_count':4},{'window_session_count':10,'candidate_count':95}]}
    right=(nested,[],right_inputs,reversed_counts,{'TEST_SIGNAL':2})
    assert canonical_replay_result(left)==canonical_replay_result(right)

def test_duplicate_composite_transition_identity_fails_closed():
    key=('long_straddle','BEFORE','AFTER')
    with pytest.raises(ValueError,match='DUPLICATE_TRANSITION_IDENTITY'):
        ordered_transition_rows([(key,1),(key,2)])

def test_malformed_or_tuple_keyed_persisted_mapping_is_rejected():
    with pytest.raises(ValueError,match='TRANSITION_IDENTITY_INVALID'):
        ordered_transition_rows([(('long_straddle','BEFORE'),1)])
    with pytest.raises(TypeError):
        canon({'nested':{('family','before','after'):1}})
    with pytest.raises(TypeError,match='NON_STRING_CANONICAL_KEY'):
        canon({'window_length_distribution':{0:4,10:95}})

def test_canonical_rows_sort_transition_components_not_stringified_keys():
    items=[(('long_strangle','Z_BEFORE','AFTER'),1),(('long_call_butterfly','A_BEFORE','AFTER'),2)]
    rows=ordered_transition_rows(items)
    assert [(x['strategy_family'],x['prior_disposition'],x['terminal_disposition']) for x in rows]==[
      ('long_call_butterfly','A_BEFORE','AFTER'),('long_strangle','Z_BEFORE','AFTER')]
    assert rows[0]['candidate_scenario_count']==2

def test_duplicate_window_length_identity_fails_closed():
    with pytest.raises(ValueError,match='DUPLICATE_WINDOW_LENGTH_KEY'):
        from tools.workflow.research_v2.replay_sixteen_family_lifecycle_rules_v104 import ordered_window_distribution
        ordered_window_distribution([{'window_session_count':10,'candidate_count':4},{'window_session_count':10,'candidate_count':95}])
