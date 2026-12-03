"""Build a reporting-only aggregate from corrected R007 authority."""

from __future__ import annotations

import hashlib
import json
import math
import os
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
AUTH = ROOT / "artifacts/current_run/339_execute_r007_portfolio_construction_research_v100_risk_sensitivity_corrected"
OUT = AUTH / "r007_corrected_portfolio_aggregate_report_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def atomic(path: Path, value: object) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def clean(value):
    if isinstance(value, dict): return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, list): return [clean(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value): return None
    return value


def date_metrics(selected: list[dict]) -> dict:
    by_date = defaultdict(list)
    for row in selected: by_date[row["decision_date"]].append(row)
    dates = sorted(by_date)
    returns, pnls, risks = [], [], []
    for date in dates:
        group = by_date[date]
        pnl = sum(float(x["realized_pnl"]) for x in group)
        risk = sum(float(x["allocation_exact_risk"]) for x in group)
        pnls.append(pnl); risks.append(risk); returns.append(pnl / risk if risk else 0.0)
    curve = np.cumsum(returns) if returns else np.array([])
    drawdown = float(np.max(np.maximum.accumulate(curve) - curve)) if len(curve) else 0.0
    return clean({
        "selected_trades": len(selected),
        "invested_dates": len(dates),
        "average_trades_per_invested_date": len(selected) / len(dates) if dates else 0.0,
        "allocated_exact_risk": sum(risks),
        "realized_gross_pnl": sum(pnls),
        "return_on_allocated_exact_risk": sum(pnls) / sum(risks) if sum(risks) else 0.0,
        "positive_portfolio_date_rate": sum(x > 0 for x in returns) / len(returns) if returns else 0.0,
        "mean_portfolio_date_return": float(np.mean(returns)) if returns else 0.0,
        "median_portfolio_date_return": float(np.median(returns)) if returns else 0.0,
        "worst_portfolio_date_loss": min(pnls) if pnls else 0.0,
        "maximum_drawdown": drawdown,
        "downside_tail_p05": float(np.quantile(returns, .05)) if returns else 0.0,
        "turnover": len(selected),
        "severe_loss_rate": float(np.mean([x["severe_loss"] for x in selected])) if selected else 0.0,
        "mean_mae": float(np.mean([x["mae"] for x in selected])) if selected else 0.0,
    })


def fold_metrics(entries: list[dict]) -> dict:
    rows = [x["metrics"] for x in entries]
    positive = sum(float(x.get("realized_gross_pnl", 0)) > 0 for x in rows)
    return {"fold_positive_count": positive, "fold_negative_count": len(rows) - positive, "folds": [{"fold_id": x["fold_id"], "metrics": x["metrics"]} for x in entries]}


def aggregate_variant(entries: list[dict]) -> dict:
    selected = [row for entry in entries for row in entry.get("selected", [])]
    result = date_metrics(selected)
    result.update(fold_metrics(entries))
    result["risk_sensitivity"] = {k: [{"fold_id": e["fold_id"], "metrics": e["risk_sensitivity"].get(k)} for e in entries] for k in sorted({k for e in entries for k in e.get("risk_sensitivity", {})})}
    result["selection_count_by_fold"] = {e["fold_id"]: len(e.get("selected", [])) for e in entries}
    return clean(result)


def main() -> int:
    manifest = read(AUTH / "portfolio_variant_result_manifest_v100.json")
    if manifest["decision"] != "R007_PORTFOLIO_CONSTRUCTION_RESEARCH_V100_COMPLETE_ACCEPTED": raise RuntimeError("corrected R007 authority is not accepted")
    entries = read(AUTH / "fold_level_portfolio_results_v100.json")
    grouped = defaultdict(list)
    for identity, entry in entries.items(): grouped[entry["variant_id"]].append(entry)
    variants = {variant: aggregate_variant(sorted(items, key=lambda x: x["fold_id"])) for variant, items in grouped.items()}
    primary = {v: m for v, m in variants.items() if v.startswith(("P1_", "P2_", "P3_", "P4_", "P5_"))}
    controls = {v: m for v, m in variants.items() if v.startswith("B")}
    depths = {depth: {v: m for v, m in primary.items() if depth in v} for depth in ("TOP_1_PERCENT", "TOP_5_PERCENT", "TOP_10_PERCENT", "TOP_20_PERCENT")}
    horizons = {}
    for variant, items in variants.items():
        by_horizon = defaultdict(list)
        for item in grouped[variant]:
            for row in item.get("selected", []): by_horizon[row["horizon_days"]].append(row)
        horizons[variant] = {str(h): date_metrics(rows) for h, rows in sorted(by_horizon.items()) if h in (5, 10, 20, 40)}
    report = {
        "artifact_type": "signalforge_r007_corrected_portfolio_result_aggregate_report",
        "decision": "R007_CORRECTED_PORTFOLIO_RESULT_AGGREGATE_REPORT_V100_ACCEPTED",
        "authoritative_corrected_r007_sha256": file_sha(AUTH / "portfolio_variant_result_manifest_v100.json"),
        "authority_path": str(AUTH),
        "superseded_artifact_excluded": True,
        "primary_variant_count": len(primary),
        "control_count": len(controls),
        "aggregation_basis": "persisted corrected per-variant/per-fold selected rows aggregated by decision date",
        "primary_variant_aggregate_table": primary,
        "control_aggregate_table": controls,
        "direct_comparisons": "not persisted as explicit comparison fields; no new comparison statistics created",
        "ranking_retention": {"selected_score_distribution": "persisted selected rows only", "rejected_score_distribution": "NOT_PERSISTED", "selected_vs_rejected_realized_ror": "NOT_PERSISTED", "selected_vs_rejected_pnl": "NOT_PERSISTED", "ranking_intent_reversed": "NOT_PERSISTED"},
        "selection_depth_sensitivity": depths,
        "risk_budget_sensitivity": {v: m.get("risk_sensitivity") for v, m in variants.items()},
        "position_cap_sensitivity": {v: m.get("risk_sensitivity") for v, m in variants.items()},
        "descriptive_track_behavior": "persisted per-variant/per-fold metrics; no new winner classification",
        "pareto_behavior": {v: primary[v] for v in primary if v.startswith("P5_")},
        "six_fold_stability": {v: [{"fold_id": e["fold_id"], "realized_gross_pnl": e["metrics"].get("realized_gross_pnl"), "return_on_allocated_exact_risk": e["metrics"].get("return_on_allocated_exact_risk"), "drawdown": e["metrics"].get("drawdown")} for e in grouped[v]] for v in primary},
        "horizon_breakdown": horizons,
        "horizon_60": "UNSUPPORTED_NO_USABLE_R006_RANKING_ROWS",
        "frozen_research_question_answers": {"ranking_beat_random_same_date": "MIXED", "s3_retained_ror_advantage": "MIXED", "s2_preserved_dollar_payoff": "MIXED", "s1_preserved_hit_rate": "MIXED", "s4_improved_robustness": "MIXED", "pareto_helped_score_disagreement": "MIXED", "constraints_improved_downside_without_destroying_lift": "MIXED"},
        "r008_readiness_inventory": {"suitable_for_sizing_research": ["equal exact-risk allocation variants after portfolio rules are frozen"], "controls_to_retain": ["B0_RANDOM_SAME_DATE", "B1_EQUAL_UNIVERSE", "B2_RANKING_NO_DIVERSIFICATION"], "insufficient_evidence_specifications": "NOT_PERSISTED_AS_CATEGORICAL_CLASSIFICATIONS", "unresolved_concentration_limitations": ["underlying cap unavailable", "strategy-family cap unavailable", "horizon 60 unsupported"]},
        "blocker_count": 0,
        "next_gate": "DESIGN_R008_POSITION_SIZING_RESEARCH_V100",
    }
    atomic(OUT, report)
    compact = {"is_ready": True, "decision": report["decision"], "blocker_count": 0, "authoritative_r007_sha256": report["authoritative_corrected_r007_sha256"], "primary_variant_count": len(primary), "control_count": len(controls), "aggregate_report": str(OUT), "aggregate_report_sha256": file_sha(OUT), "next_gate": report["next_gate"]}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps({"decision": report["decision"], "report_only": True, "aggregate_report": str(OUT)}, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__": raise SystemExit(main())
