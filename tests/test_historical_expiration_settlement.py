from __future__ import annotations
import importlib.util, sys, types
from pathlib import Path

# Load the package module directly while supplying the capacity-policy contract
# used by the real repository.
capacity=types.ModuleType('signalforge.engines.execution.capacity_policy')
capacity.CONTRACT_MULTIPLIER=100.0
def entry_max_loss_per_contract(*,price_kind,initial_limit_price,defined_risk_width):
    if price_kind=='net_debit': return initial_limit_price*100.0,'net_debit_paid'
    if defined_risk_width is None: return None,'defined_risk_width_missing'
    return max(defined_risk_width-initial_limit_price,0.0)*100.0,'defined_risk_credit_width_less_credit'
capacity.entry_max_loss_per_contract=entry_max_loss_per_contract
sys.modules['signalforge']=types.ModuleType('signalforge')
sys.modules['signalforge.engines']=types.ModuleType('signalforge.engines')
sys.modules['signalforge.engines.execution']=types.ModuleType('signalforge.engines.execution')
sys.modules['signalforge.engines.execution.capacity_policy']=capacity
MODULE=Path(__file__).parents[1]/'src'/'signalforge'/'engines'/'execution'/'historical_expiration_settlement.py'
spec=importlib.util.spec_from_file_location('settlement_engine',MODULE); module=importlib.util.module_from_spec(spec); assert spec and spec.loader; sys.modules[spec.name]=module; spec.loader.exec_module(module)

def leg(action,right,strike,bid,ask,mid):
    return {'action':action,'option_right':right,'strike':strike,'bid':bid,'ask':ask,'mid_price':mid,'quantity':1}

def test_intrinsic_values():
    assert module.intrinsic_value(right='call',strike=100,underlying_price=105)==5
    assert module.intrinsic_value(right='put',strike=100,underlying_price=95)==5
    assert module.intrinsic_value(right='put',strike=100,underlying_price=105)==0

def test_long_call_expiration_proxy():
    row={'strategy':'long_call','selected_legs':[leg('buy','call',100,4.8,5.2,5.0)],'entry_net_mid_debit':5.0}
    result=module.evaluate_expiration_close_proxy(row=row,underlying_close_proxy=110)
    assert result['data_state']=='complete'
    assert result['expiration_intrinsic_strategy_value']==10
    assert result['entry_net_executable_debit']==5.05
    assert result['net_pnl_per_contract_dollars']>490

def test_credit_spread_bounded():
    row={'strategy':'put_credit_spread','selected_legs':[leg('sell','put',100,2.8,3.2,3.0),leg('buy','put',95,0.8,1.2,1.0)],'entry_net_mid_debit':-2.0}
    result=module.evaluate_expiration_close_proxy(row=row,underlying_close_proxy=110)
    assert result['data_state']=='complete'
    assert result['price_kind']=='net_credit'
    assert result['net_pnl_per_contract_dollars']>180

def test_pin_risk_flag():
    row={'strategy':'long_call','selected_legs':[leg('buy','call',100,1.8,2.2,2.0)],'entry_net_mid_debit':2.0}
    result=module.evaluate_expiration_close_proxy(row=row,underlying_close_proxy=100.04)
    assert result['pin_risk_within_0_05'] is True

def test_crossed_entry_quote_fails_closed():
    row={'strategy':'long_call','selected_legs':[leg('buy','call',100,2.2,1.8,2.0)],'entry_net_mid_debit':2.0}
    result=module.evaluate_expiration_close_proxy(row=row,underlying_close_proxy=110)
    assert result['data_state']=='partial_entry_or_contract_fields_missing'

# Load the adapter directly so the lifecycle partition can be regression-tested
# without relying on the repository package namespace.
sys.modules['signalforge.engines.execution.historical_expiration_settlement']=module
ADAPTER=Path(__file__).parents[1]/'src'/'signalforge'/'backtesting'/'feature_native_same_expiration_settlement_feasibility_ablation.py'
adapter_spec=importlib.util.spec_from_file_location('settlement_adapter',ADAPTER)
adapter=importlib.util.module_from_spec(adapter_spec); assert adapter_spec and adapter_spec.loader
sys.modules[adapter_spec.name]=adapter; adapter_spec.loader.exec_module(adapter)

def test_lifecycle_partition_uses_mutually_exclusive_audit_category():
    rows=[
        {'structure_id':'same','lifecycle_audit_category':'same_expiration_quote_cessation_review','lifecycle_type':'same_expiration'},
        {'structure_id':'multi','lifecycle_audit_category':'multi_expiration_state_machine_required','lifecycle_type':'multi_expiration'},
        # Price-kind is the primary audit category even when the row is also
        # structurally multi-expiration.
        {'structure_id':'flip','lifecycle_audit_category':'execution_price_kind_policy_required','lifecycle_type':'multi_expiration'},
        {'structure_id':'late','lifecycle_audit_category':'late_common_quote_policy_review','lifecycle_type':'same_expiration'},
    ]
    result=adapter.partition_lifecycle_rows(rows)
    assert set(result['candidates'])=={'same'}
    excluded=result['excluded_category_counts']
    assert excluded['multi_expiration_state_machine_required']==1
    assert excluded['execution_price_kind_policy_required']==1
    assert excluded['late_common_quote_policy_review']==1
    assert result['candidate_multi_expiration_count']==0
    assert result['unknown_lifecycle_category_count']==0

def test_same_expiration_category_with_multi_lifecycle_fails_closed():
    result=adapter.partition_lifecycle_rows([
        {'structure_id':'bad','lifecycle_audit_category':'same_expiration_quote_cessation_review','lifecycle_type':'multi_expiration'},
    ])
    assert not result['candidates']
    assert result['candidate_multi_expiration_count']==1
