import json
from datetime import datetime,timezone
from signalforge.engines.expectancy.hierarchical_aggregation_v1531 import HierarchicalExpectancyStore

def rows(path):
    data=[
    {"realized_exit_date":"2025-02-01","realized_pnl":100.0,"return_on_debit":.5,"positive_outcome":True,
     "cohorts":{"family_horizon":"long_call|h=20|g=family_only|c=none","coarse_geometry":"long_call|h=20|g=coarseA|c=none","fine_geometry":"long_call|h=20|g=fineA|c=none"}},
    {"realized_exit_date":"2025-02-02","realized_pnl":-50.0,"return_on_debit":-.25,"positive_outcome":False,
     "cohorts":{"family_horizon":"long_call|h=20|g=family_only|c=none","coarse_geometry":"long_call|h=20|g=coarseA|c=none","fine_geometry":"long_call|h=20|g=fineB|c=none"}},
    {"realized_exit_date":"2026-08-01","realized_pnl":9999.0,"return_on_debit":99.0,"positive_outcome":True,
     "cohorts":{"family_horizon":"long_call|h=20|g=family_only|c=none","coarse_geometry":"long_call|h=20|g=coarseA|c=none","fine_geometry":"long_call|h=20|g=fineA|c=none"}},
    {"realized_exit_date":None,"realized_pnl":None,"return_on_debit":None,"positive_outcome":None,
     "cohorts":{"family_horizon":"long_call|h=20|g=family_only|c=none","coarse_geometry":"long_call|h=20|g=coarseB|c=none","fine_geometry":"long_call|h=20|g=fineC|c=none"}}]
    with path.open("w") as f:
        for r in data:f.write(json.dumps(r)+"\n")

def store(tmp_path):
    p=tmp_path/"x.jsonl"; rows(p); cut=datetime(2026,7,10,tzinfo=timezone.utc)
    return HierarchicalExpectancyStore.from_outcome_jsonl(p,history_cutoff=cut),cut

def test_cutoff(tmp_path):
    s,_=store(tmp_path); assert s.included_labeled_rows==2 and s.excluded_labeled_after_cutoff==1

def test_sparse_shrinks_not_rejects(tmp_path):
    s,c=store(tmp_path)
    a=s.attach(candidate_id="c",as_of=c,family_key="long_call|h=20|g=family_only|c=none",
               coarse_key="long_call|h=20|g=coarseA|c=none",fine_key="long_call|h=20|g=fineA|c=none")
    assert 0<a.ranking_features["hierarchical_probability_positive"]<1
    assert a.provenance["candidate_removed_for_sparse_history"] is False

def test_missing_child_uses_parent(tmp_path):
    s,c=store(tmp_path)
    a=s.attach(candidate_id="c",as_of=c,family_key="long_call|h=20|g=family_only|c=none",
               coarse_key="long_call|h=20|g=x|c=none",fine_key="long_call|h=20|g=y|c=none")
    assert a.ranking_features["coarse_labeled_support"]==0
    assert a.ranking_features["fine_labeled_support"]==0
    assert a.ranking_features["hierarchical_probability_positive"]==.5

def test_cutoff_bound(tmp_path):
    s,c=store(tmp_path)
    try:
        s.attach(candidate_id="c",as_of=datetime(2026,7,11,tzinfo=timezone.utc),
                 family_key="long_call|h=20|g=family_only|c=none",coarse_key="x",fine_key="y")
    except ValueError:pass
    else:raise AssertionError("cutoff mismatch must fail")
