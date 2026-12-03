import pytest
from tools.workflow.research_v2.replay_sixteen_family_lifecycle_rules_v100 import verify_asof_source_legs

def _legs():
    return [{'contract_identifier':'SPY|2026-12-18|call|500.00000000','quote_timestamp':'2026-11-30T15:44:00-05:00',
      'bid':1.0,'ask':1.2,'midpoint':1.1,'source_chain_record':{'contract_id':'SPY|2026-12-18|call|500.00000000'}}]

def test_exact_asof_contract_and_quote_values_accepted():
    verify_asof_source_legs(_legs(),'2026-11-30',['SPY|2026-12-18|call|500.00000000'],'FIXTURE')

def test_wrong_contract_rejected():
    with pytest.raises(RuntimeError,match='EXACT_CONTRACT'):
        verify_asof_source_legs(_legs(),'2026-11-30',['SPY|2026-12-18|call|501.00000000'],'FIXTURE')

def test_post_cutoff_rejected():
    row=_legs();row[0]['quote_timestamp']='2026-11-30T15:45:01-05:00'
    with pytest.raises(RuntimeError,match='ASOF_SESSION'):
        verify_asof_source_legs(row,'2026-11-30',['SPY|2026-12-18|call|500.00000000'],'FIXTURE')
