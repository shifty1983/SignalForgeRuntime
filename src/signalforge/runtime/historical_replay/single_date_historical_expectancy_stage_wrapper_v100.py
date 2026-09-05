"""Thin historical replay wrapper for the accepted Expectancy evidence plane."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .single_date_historical_expectancy_adapter_v100 import build_annotations


def run_single_date_historical_expectancy(
    *, decision_date: str, pareto_path: Path, outcome_path: Path,
    mapping_path: Path, output_path: Path,
    accepted_terminal_snapshot_path: Path | None = None,
) -> dict[str, Any]:
    """Attach pre-decision supporting evidence; never filter or rank candidates."""
    rows, diagnostics = build_annotations(
        decision_date=decision_date,
        pareto_path=pareto_path,
        outcome_path=outcome_path,
        mapping_path=mapping_path,
        accepted_terminal_snapshot_path=accepted_terminal_snapshot_path,
    )
    for row in rows:
        evidence = row.get("historical_expectancy_evidence", {})
        if evidence.get("supporting_evidence_only") is not True:
            raise ValueError("historical expectancy must remain supporting evidence")
        if evidence.get("live_selection_authority") is not False:
            raise ValueError("historical expectancy cannot be live selection authority")
    from .single_date_historical_expectancy_adapter_v100 import write_rows, serialized_sha256
    write_rows(output_path, rows)
    return {
        "decision_date": decision_date,
        "output_path": str(output_path),
        "output_sha256": serialized_sha256(rows),
        "annotation_row_count": len(rows),
        "diagnostics": diagnostics,
        "future_leakage_count": int(diagnostics.get("future_complete_excluded", 0)),
        "filter_applied": False,
        "ranking_applied": False,
        "supporting_evidence_only": True,
    }
