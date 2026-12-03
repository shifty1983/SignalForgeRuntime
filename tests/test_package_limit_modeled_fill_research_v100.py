import unittest
from signalforge.runtime.historical_replay.package_limit_modeled_fill_research_v100 import package_quote,scenario_limit,classify,expected_attempt_value
class PackageLimitTests(unittest.TestCase):
 def test_single_buy(self):
  q=package_quote([{'action':'BUY','quantity_contracts':1,'bid':1,'ask':2}]); self.assertEqual((q['bid'],q['ask'],q['midpoint']),(1,2,1.5)); self.assertEqual(q['direction'],'NET_DEBIT')
 def test_credit_spread_and_quantity(self):
  q=package_quote([{'action':'SELL','quantity_contracts':2,'bid':3,'ask':4},{'action':'BUY','quantity_contracts':1,'bid':1,'ask':2}]); self.assertEqual((q['bid'],q['ask'],q['midpoint']),(-7,-4,-5.5)); self.assertEqual(q['direction'],'NET_CREDIT')
 def test_limit_scenario(self): self.assertEqual(scenario_limit({'ask':4,'midpoint':2},.25),3); self.assertEqual(scenario_limit({'ask':4,'midpoint':2},.5),2)
 def test_snapshot_crossing(self): self.assertEqual(classify({'bid':1,'ask':2},3,False),'MODELED_MARKETABLE_AT_D1_SNAPSHOT')
 def test_inside_hypothesis_and_no_fill(self): self.assertEqual(classify({'bid':2,'ask':4},3,False),'MODELED_INSIDE_SPREAD_FILL_ASSUMED'); self.assertEqual(classify({'bid':2,'ask':4},3,False,False),'MODELED_NO_FILL'); self.assertEqual(classify({'bid':3.5,'ask':4},3,False),'MODELED_NO_FILL')
 def test_unobservable_and_expired(self): self.assertEqual(classify(None,3,False),'UNOBSERVABLE_OR_INVALID'); self.assertEqual(classify({'ask':2},3,True),'EXPIRED_OR_LIFECYCLE_BLOCKED')
 def test_no_fill_sensitivity(self): self.assertEqual(expected_attempt_value(20,.25),5)
 def test_invalid_market(self):
  with self.assertRaises(ValueError): package_quote([{'action':'BUY','quantity_contracts':1,'bid':2,'ask':1}])
if __name__=='__main__': unittest.main()
