from pathlib import Path

from signalforge.backtesting.feature_native_held_contract_retention_repair import build_repair_plans


def test_build_repair_plans_excludes_bounded_extension(tmp_path: Path):
    common = tmp_path / "common.csv"
    common.write_text(
        "structure_id,layer_id,layer_type,target_common_complete,nearest_complete_after,nearest_complete_after_days\n"
        "A,L00_execution_feature,execution_feature,False,2024-01-16,1\n"
        "A,L01_raw_or_source_raw,raw_or_source_raw,False,2024-01-25,10\n"
        "B,L01_raw_or_source_raw,raw_or_source_raw,False,2024-01-26,11\n",
        encoding="utf-8",
    )
    layers = tmp_path / "layers.csv"
    layers.write_text(
        "layer_id,layer_type,path\n"
        "L00_execution_feature,execution_feature,execution.jsonl\n"
        "L01_raw_or_source_raw,raw_or_source_raw,raw.jsonl\n",
        encoding="utf-8",
    )
    plans, stats = build_repair_plans(
        strict_manifest={
            "A": {"structure_id": "A", "target_exit_date": "2024-01-15"},
            "B": {"structure_id": "B", "target_exit_date": "2024-01-15"},
        },
        common_date_audit_path=common,
        layer_scan_summary_path=layers,
        maximum_forward_days=10,
    )
    assert plans["A"]["selected_quote_date"] == "2024-01-25"
    assert "B" not in plans
    assert stats["planned_structure_count"] == 1
    assert stats["missing_plan_count"] == 1
