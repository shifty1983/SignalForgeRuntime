import json
from datetime import datetime, timezone

from signalforge.engines.expectancy.hierarchical_aggregation_v1531a import (
    HierarchicalExpectancyStore,
)


def write_rows(path):
    rows = [
        # Same original fine key under TWO different coarse parents.
        {
            "realized_exit_date":"2025-02-01",
            "realized_pnl":100.0,
            "return_on_debit":0.5,
            "positive_outcome":True,
            "cohorts":{
                "family_horizon":"long_call|h=20|g=family_only|c=none",
                "coarse_geometry":"long_call|h=20|g=coarse_below|c=none",
                "fine_geometry":"long_call|h=20|g=fine_boundary|c=none",
            },
        },
        {
            "realized_exit_date":"2025-02-02",
            "realized_pnl":-50.0,
            "return_on_debit":-0.25,
            "positive_outcome":False,
            "cohorts":{
                "family_horizon":"long_call|h=20|g=family_only|c=none",
                "coarse_geometry":"long_call|h=20|g=coarse_near|c=none",
                "fine_geometry":"long_call|h=20|g=fine_boundary|c=none",
            },
        },
        {
            "realized_exit_date":"2026-08-01",
            "realized_pnl":9999.0,
            "return_on_debit":99.0,
            "positive_outcome":True,
            "cohorts":{
                "family_horizon":"long_call|h=20|g=family_only|c=none",
                "coarse_geometry":"long_call|h=20|g=coarse_near|c=none",
                "fine_geometry":"long_call|h=20|g=fine_boundary|c=none",
            },
        },
        {
            "realized_exit_date":None,
            "realized_pnl":None,
            "return_on_debit":None,
            "positive_outcome":None,
            "cohorts":{
                "family_horizon":"long_call|h=20|g=family_only|c=none",
                "coarse_geometry":"long_call|h=20|g=coarse_near|c=none",
                "fine_geometry":"long_call|h=20|g=fine_other|c=none",
            },
        },
    ]
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row) + "\n")


def make_store(tmp_path):
    path = tmp_path / "x.jsonl"
    write_rows(path)
    cutoff = datetime(2026,7,10,tzinfo=timezone.utc)
    return (
        HierarchicalExpectancyStore.from_outcome_jsonl(
            path, history_cutoff=cutoff
        ),
        cutoff,
    )


def test_parent_collision_is_scoped_not_rejected(tmp_path):
    store, _ = make_store(tmp_path)
    assert store.fine_parent_collision_count_avoided == 1
    assert len(store.fine_stats) == 3


def test_cutoff_excludes_future(tmp_path):
    store, _ = make_store(tmp_path)
    assert store.included_labeled_rows == 2
    assert store.excluded_labeled_after_cutoff == 1


def test_same_fine_signature_can_have_different_parent_specific_evidence(tmp_path):
    store, cutoff = make_store(tmp_path)
    common = dict(
        candidate_id="c",
        as_of=cutoff,
        family_key="long_call|h=20|g=family_only|c=none",
        fine_key="long_call|h=20|g=fine_boundary|c=none",
    )
    below = store.attach(
        coarse_key="long_call|h=20|g=coarse_below|c=none",
        **common,
    )
    near = store.attach(
        coarse_key="long_call|h=20|g=coarse_near|c=none",
        **common,
    )
    assert below.ranking_features["fine_labeled_support"] == 1
    assert near.ranking_features["fine_labeled_support"] == 1
    assert below.provenance["fine_geometry_parent_scoped"] is True


def test_missing_child_still_shrinks_to_parent(tmp_path):
    store, cutoff = make_store(tmp_path)
    attachment = store.attach(
        candidate_id="c",
        as_of=cutoff,
        family_key="long_call|h=20|g=family_only|c=none",
        coarse_key="long_call|h=20|g=unseen_coarse|c=none",
        fine_key="long_call|h=20|g=unseen_fine|c=none",
    )
    assert attachment.ranking_features["coarse_labeled_support"] == 0
    assert attachment.ranking_features["fine_labeled_support"] == 0
    assert attachment.ranking_features["hierarchical_probability_positive"] == 0.5
    assert attachment.provenance["candidate_removed_for_sparse_history"] is False


def test_store_remains_cutoff_bound(tmp_path):
    store, _ = make_store(tmp_path)
    try:
        store.attach(
            candidate_id="c",
            as_of=datetime(2026,7,11,tzinfo=timezone.utc),
            family_key="long_call|h=20|g=family_only|c=none",
            coarse_key="x",
            fine_key="y",
        )
    except ValueError:
        pass
    else:
        raise AssertionError("cutoff mismatch must fail")
