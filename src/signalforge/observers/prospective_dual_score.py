from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

CONTRACT_FILENAME = "signalforge_prospective_dual_score_logging_contract_v1_0_0.json"
EXPECTED_CONTRACT_SHA256 = "0c76db7955389f456cd0488ea0c4b34bc0e9d1f42f71f7a623cbdf49bd4009c2"
OBSERVER_CONTRACT_VERSION = "1.0.0"
PROSPECTIVE_START = date(2026, 5, 1)
MODEL_WEIGHT = 0.75
EXPECTANCY_WEIGHT = 0.25
CORE_EXPECTANCY_SHA256 = "184e1f1c459b7e360234fa1ee77a0359e2f10181d2d4b45e59b27b946d302ad0"
CORE_SELECTION_SHA256 = "d3f907c10288a10cb52e66f2864789ca8c9ba7c792a202b8a7e1fbcfef82bb07"

STRUCTURE_ID_ALIASES = ("structure_id", "leg_selection_id", "strategy_candidate_id", "candidate_id")
DATE_ALIASES = ("decision_date", "as_of_date", "signal_date")
SYMBOL_ALIASES = ("symbol", "underlying", "underlying_symbol", "ticker")
STRATEGY_ALIASES = ("strategy", "strategy_name", "strategy_family")
MODEL_PROBABILITY_ALIASES = (
    "predicted_probability", "predicted_positive_probability",
    "locked_predicted_positive_probability", "model_probability",
)
HISTORICAL_PROBABILITY_ALIASES = (
    "historical_positive_probability", "historical_win_probability", "historical_win_rate",
)
HISTORICAL_MEAN_ALIASES = (
    "historical_mean_return", "historical_average_return", "historical_avg_return",
)
SAMPLE_COUNT_ALIASES = ("expectancy_sample_count", "historical_sample_count", "sample_count")
MODEL_RANK_ALIASES = ("locked_model_probability_rank", "model_probability_rank")
EXPECTANCY_RANK_ALIASES = ("refreshed_expectancy_rank", "expectancy_rank")
SELECTION_RANK_ALIASES = ("selection_rank", "rank", "winner_rank")
SELECTED_FLAG_ALIASES = ("is_selected_winner", "selected", "is_selected")


@dataclass(frozen=True)
class ProspectiveDualScoreObserverResult:
    rows: tuple[dict[str, Any], ...]
    summary: dict[str, Any]
    rows_path: Path
    summary_path: Path


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_rows_sha256(rows: Sequence[Mapping[str, Any]]) -> str:
    digest = hashlib.sha256()
    for row in rows:
        digest.update(json.dumps(dict(row), sort_keys=True, separators=(",", ":"), default=str).encode())
        digest.update(b"\n")
    return digest.hexdigest()


def _value(row: Mapping[str, Any], aliases: Sequence[str]) -> Any:
    for alias in aliases:
        value = row.get(alias)
        if value not in (None, ""):
            return value
    return None


def _text(row: Mapping[str, Any], aliases: Sequence[str]) -> str:
    value = _value(row, aliases)
    return "" if value is None else str(value).strip()


def _float(row: Mapping[str, Any], aliases: Sequence[str]) -> float | None:
    value = _value(row, aliases)
    if value in (None, ""):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _integer(row: Mapping[str, Any], aliases: Sequence[str]) -> int | None:
    value = _value(row, aliases)
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _boolean(row: Mapping[str, Any], aliases: Sequence[str]) -> bool | None:
    value = _value(row, aliases)
    if value in (None, ""):
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "y"):
        return True
    if text in ("0", "false", "no", "n"):
        return False
    return None


def _parse_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    if not text:
        raise ValueError("Observer row is missing decision_date.")
    return date.fromisoformat(text[:10])


def _load_locked_contract() -> dict[str, Any]:
    path = Path(__file__).with_name(CONTRACT_FILENAME)
    if not path.is_file():
        raise FileNotFoundError(f"Prospective observer contract missing: {path}")
    actual = _sha256_file(path)
    if actual != EXPECTED_CONTRACT_SHA256:
        raise ValueError(f"Prospective observer contract changed: expected={EXPECTED_CONTRACT_SHA256} actual={actual}")
    payload = json.loads(path.read_text(encoding="utf-8-sig", errors="replace"))
    if (
        payload.get("contract_state") != "locked"
        or payload.get("decision_authority", {}).get("name") != "locked_F_selector"
        or payload.get("decision_authority", {}).get("shadow_score_may_change_trade") is not False
        or payload.get("shadow_observer", {}).get("variant") != "rank_blend_h25"
    ):
        raise ValueError("Prospective observer contract is not the locked nontrading contract.")
    return payload


def _normalize_candidates(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for source in rows:
        structure_id = _text(source, STRUCTURE_ID_ALIASES)
        symbol = _text(source, SYMBOL_ALIASES)
        decision_date = _parse_date(_value(source, DATE_ALIASES))
        if not structure_id or not symbol:
            raise ValueError("Observer candidate is missing structure_id or symbol.")
        normalized.append({
            "structure_id": structure_id,
            "symbol": symbol,
            "strategy": _text(source, STRATEGY_ALIASES),
            "decision_date": decision_date,
            "predicted_probability": _float(source, MODEL_PROBABILITY_ALIASES),
            "historical_positive_probability": _float(source, HISTORICAL_PROBABILITY_ALIASES),
            "historical_mean_return": _float(source, HISTORICAL_MEAN_ALIASES),
            "expectancy_sample_count": _integer(source, SAMPLE_COUNT_ALIASES) or 0,
            "locked_model_probability_rank": _integer(source, MODEL_RANK_ALIASES),
            "refreshed_expectancy_rank": _integer(source, EXPECTANCY_RANK_ALIASES),
        })
    return normalized


def _selection_identity(rows: Sequence[Mapping[str, Any]]) -> dict[tuple[str, date], str]:
    grouped: dict[tuple[str, date], list[dict[str, Any]]] = {}
    for source in rows:
        structure_id = _text(source, STRUCTURE_ID_ALIASES)
        symbol = _text(source, SYMBOL_ALIASES)
        if not structure_id or not symbol:
            continue
        decision_date = _parse_date(_value(source, DATE_ALIASES))
        grouped.setdefault((symbol, decision_date), []).append({
            "structure_id": structure_id,
            "selected_flag": _boolean(source, SELECTED_FLAG_ALIASES),
            "selection_rank": _integer(source, SELECTION_RANK_ALIASES),
        })
    result: dict[tuple[str, date], str] = {}
    for key, candidates in grouped.items():
        flagged = [row for row in candidates if row["selected_flag"] is True]
        rank_one = [row for row in candidates if row["selection_rank"] == 1]
        selected = flagged if len(flagged) == 1 else rank_one if len(rank_one) == 1 else candidates if len(candidates) == 1 else []
        if len(selected) != 1:
            raise ValueError(f"Locked selection does not resolve to one winner for {key}: {len(candidates)} rows")
        result[key] = selected[0]["structure_id"]
    return result


def _rank_candidates(rows: list[dict[str, Any]]) -> None:
    count = len(rows)
    explicit_model = [row["locked_model_probability_rank"] for row in rows]
    if not (
        all(rank is not None and 1 <= rank <= count for rank in explicit_model)
        and len(set(explicit_model)) == count
    ):
        ordered = sorted(rows, key=lambda row: (
            -(row["predicted_probability"] if row["predicted_probability"] is not None else float("-inf")),
            row["structure_id"],
        ))
        for rank, row in enumerate(ordered, start=1):
            row["locked_model_probability_rank"] = rank

    explicit_expectancy = [row["refreshed_expectancy_rank"] for row in rows]
    if not all(rank is not None and 1 <= rank <= count for rank in explicit_expectancy):
        ordered = sorted(rows, key=lambda row: (
            -(row["historical_positive_probability"] if row["historical_positive_probability"] is not None else float("-inf")),
            -(row["historical_mean_return"] if row["historical_mean_return"] is not None else float("-inf")),
            -row["expectancy_sample_count"],
            -(row["predicted_probability"] if row["predicted_probability"] is not None else float("-inf")),
            row["structure_id"],
        ))
        for rank, row in enumerate(ordered, start=1):
            row["refreshed_expectancy_rank"] = rank


def build_prospective_dual_score_rows(
    *,
    candidate_rows: Sequence[Mapping[str, Any]],
    locked_selection_rows: Sequence[Mapping[str, Any]],
    observation_timestamp_utc: str,
    enforce_prospective_boundary: bool = True,
) -> tuple[dict[str, Any], ...]:
    _load_locked_contract()
    normalized = _normalize_candidates(candidate_rows)
    locked = _selection_identity(locked_selection_rows)
    groups: dict[tuple[str, date], list[dict[str, Any]]] = {}
    for row in normalized:
        groups.setdefault((row["symbol"], row["decision_date"]), []).append(row)
    if set(groups) != set(locked):
        raise ValueError("Observer candidate/locked-selection group parity failed.")

    candidate_hash = _canonical_rows_sha256(candidate_rows)
    selection_hash = _canonical_rows_sha256(locked_selection_rows)
    output: list[dict[str, Any]] = []
    for key in sorted(groups, key=lambda value: (value[1], value[0])):
        symbol, decision_date = key
        if enforce_prospective_boundary and decision_date < PROSPECTIVE_START:
            raise ValueError(f"Observer input is not prospective: {decision_date}")
        rows = groups[key]
        _rank_candidates(rows)
        count = len(rows)
        for row in rows:
            model_rank = int(row["locked_model_probability_rank"])
            expectancy_rank = int(row["refreshed_expectancy_rank"])
            model_percentile = 1.0 if count == 1 else 1.0 - (model_rank - 1) / (count - 1)
            no_prior = row["historical_positive_probability"] is None
            expectancy_percentile = model_percentile if no_prior else 1.0 if count == 1 else 1.0 - (expectancy_rank - 1) / (count - 1)
            row["model_rank_percentile"] = model_percentile
            row["expectancy_rank_percentile"] = expectancy_percentile
            row["no_prior_sample_fallback_used"] = no_prior
            row["shadow_score"] = MODEL_WEIGHT * model_percentile + EXPECTANCY_WEIGHT * expectancy_percentile

        shadow = sorted(rows, key=lambda row: (
            -row["shadow_score"],
            -(row["historical_positive_probability"] if row["historical_positive_probability"] is not None else float("-inf")),
            -(row["historical_mean_return"] if row["historical_mean_return"] is not None else float("-inf")),
            -row["expectancy_sample_count"],
            -(row["predicted_probability"] if row["predicted_probability"] is not None else float("-inf")),
            row["structure_id"],
        ))[0]
        baseline_id = locked[key]
        baseline_matches = [row for row in rows if row["structure_id"] == baseline_id]
        if len(baseline_matches) != 1:
            raise ValueError(f"Locked winner is not in candidate group {key}: {baseline_id}")
        baseline = baseline_matches[0]
        output.append({
            "observer_contract_version": OBSERVER_CONTRACT_VERSION,
            "observation_timestamp_utc": observation_timestamp_utc,
            "decision_date": decision_date.isoformat(),
            "symbol": symbol,
            "eligible_candidate_count": count,
            "locked_baseline_structure_id": baseline_id,
            "shadow_structure_id": shadow["structure_id"],
            "selection_changed": int(baseline_id != shadow["structure_id"]),
            "locked_baseline_predicted_probability": baseline["predicted_probability"],
            "shadow_predicted_probability": shadow["predicted_probability"],
            "locked_baseline_model_rank_percentile": baseline["model_rank_percentile"],
            "shadow_model_rank_percentile": shadow["model_rank_percentile"],
            "locked_baseline_expectancy_rank_percentile": baseline["expectancy_rank_percentile"],
            "shadow_expectancy_rank_percentile": shadow["expectancy_rank_percentile"],
            "shadow_score": shadow["shadow_score"],
            "historical_positive_probability": shadow["historical_positive_probability"],
            "historical_mean_return": shadow["historical_mean_return"],
            "expectancy_sample_count": shadow["expectancy_sample_count"],
            "no_prior_sample_fallback_used": int(shadow["no_prior_sample_fallback_used"]),
            "candidate_input_sha256": candidate_hash,
            "locked_selection_input_sha256": selection_hash,
            "core_expectancy_sha256": CORE_EXPECTANCY_SHA256,
            "core_selection_sha256": CORE_SELECTION_SHA256,
            "trade_authority": "locked_F_selector",
            "shadow_nontrading": True,
        })
    return tuple(output)


def write_prospective_dual_score_observer(
    *,
    candidate_rows: Sequence[Mapping[str, Any]],
    locked_selection_rows: Sequence[Mapping[str, Any]],
    output_dir: str | Path,
    observation_timestamp_utc: str | None = None,
) -> ProspectiveDualScoreObserverResult:
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    rows_path = output / "signalforge_prospective_dual_score_observer_rows.jsonl"
    summary_path = output / "signalforge_prospective_dual_score_observer_summary.json"
    if rows_path.exists() or summary_path.exists():
        raise FileExistsError(f"Observer output is append-only; existing output under {output}")
    timestamp = observation_timestamp_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = build_prospective_dual_score_rows(
        candidate_rows=candidate_rows,
        locked_selection_rows=locked_selection_rows,
        observation_timestamp_utc=timestamp,
        enforce_prospective_boundary=True,
    )
    rows_path.write_text("".join(json.dumps(row, sort_keys=True, separators=(",", ":"), default=str) + "\n" for row in rows), encoding="utf-8")
    summary = {
        "adapter_type": "prospective_dual_score_observer_v1",
        "artifact_type": "signalforge_prospective_dual_score_observer",
        "is_ready": True,
        "blocker_count": 0,
        "blockers": [],
        "warning_count": 0,
        "warnings": [],
        "observer_contract_version": OBSERVER_CONTRACT_VERSION,
        "trade_authority": "locked_F_selector",
        "shadow_variant": "rank_blend_h25",
        "shadow_nontrading": True,
        "row_count": len(rows),
        "changed_group_count": sum(int(row["selection_changed"]) for row in rows),
        "minimum_decision_date": min((row["decision_date"] for row in rows), default=None),
        "maximum_decision_date": max((row["decision_date"] for row in rows), default=None),
        "paths": {"rows_path": str(rows_path), "summary_path": str(summary_path)},
        "hashes": {"rows_sha256": _sha256_file(rows_path), "contract_sha256": EXPECTED_CONTRACT_SHA256},
        "authorization": {
            "observer_rows_ready": True,
            "trade_decision_changed": False,
            "outcome_interpretation_authorized": False,
            "selection_refresh_authorized": False,
        },
    }
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True, default=str), encoding="utf-8")
    return ProspectiveDualScoreObserverResult(rows=rows, summary=summary, rows_path=rows_path, summary_path=summary_path)
