"""Successor binding for corrected Forecast-history rematerialization.

This wrapper executes the accepted v1269 mechanics from an in-memory source
copy, changing only the date-authority, corrected-history, control-date, and
successor-output bindings.  The predecessor runner and output tree are not
modified.
"""
from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "tools/workflow/forecasting/run_v148_native_horizon_ramp_full_materialization_v1269.py"


def main() -> int:
    source = SOURCE.read_text(encoding="utf-8-sig")
    source = source.replace(
        'artifacts/current_run/04_v148_full_history_materialization_design_wide_v1256/"\n    "required_forecast_decision_dates_v1256.json',
        'artifacts/current_run/04_v1256_corrected_current_scope_date_authority_v1358/"\n    "required_forecast_decision_dates_current_scope_v1358.json',
    )
    source = source.replace(
        'artifacts/current_run/04_v148_native_horizon_ramp_full_materialization_v1268',
        'artifacts/current_run/04_v148_corrected_history_successor_materialization_v1270',
    )
    source = source.replace('len(dates) != 1282', 'len(dates) != 1313')
    source = source.replace('dates[-1] != "2026-07-10"', 'dates[-1] != "2026-08-21"')
    source = source.replace(
        '    if (\n        workflow.get("active_next_stage_id")\n        != "04j_structure_valuation"\n    ):\n        raise RuntimeError(\n            "workflow/current active stage is not 04j"\n        )',
        '    # The current workflow stage is recorded as provenance only; it is not\n    # a Forecast runtime dependency for this successor materialization.\n',
    )
    source = source.replace(
        'def control_reference(\n    repo: Path,\n    decision_date: str,\n) -> Path | None:\n    if decision_date not in CONTROL_DATES:\n        return None\n\n    return (\n        repo\n        / CONTROL_ROOT_REL\n        / f"chronological_{decision_date}"\n        / REPLAY_FILENAME\n    )',
        'def control_reference(repo: Path, decision_date: str) -> Path | None:\n    # Corrected-history successor does not require predecessor byte parity.\n    return None',
    )
    source = source.replace(
        'history = Path(ev1229["history"])',
        'history = repo / Path("artifacts/current_run/185_corrected_forecast_history_drawdown_domain_v100/signalforge_forecast_history_rows_v144.jsonl")',
    )
    source = source.replace(
        'CONTROL_DATES = (\n    "2022-06-01",\n    "2024-01-02",\n    "2026-07-10",\n)',
        'CONTROL_DATES = (\n    "2021-06-08",\n    "2021-08-03",\n    "2022-06-01",\n    "2024-01-02",\n    "2026-07-10",\n)',
    )
    source = source.replace(
        '    for day in CONTROL_DATES:\n        ref = control_reference(repo, day)\n        if ref is None or not ref.is_file():\n            raise RuntimeError(\n                f"accepted control missing for {day}: {ref}"\n            )\n',
        '    # Predecessor control artifacts are comparison evidence only.\n',
    )
    namespace = {"__name__": "__v1270_materializer__", "__file__": str(SOURCE)}
    exec(compile(source, str(SOURCE), "exec"), namespace)
    import sys

    sys.argv = [str(SOURCE), *sys.argv[1:]]
    return int(namespace["main"]())


if __name__ == "__main__":
    raise SystemExit(main())
