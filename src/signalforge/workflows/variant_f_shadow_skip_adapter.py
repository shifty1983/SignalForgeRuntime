from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

SCHEMA_VERSION = "1.0.0"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def normalize_strategy(value: Any) -> str:
    return str(value or "").strip().lower()


def _stable_id(prefix: str, *parts: Any) -> str:
    payload = "\x1f".join(str(part or "") for part in parts).encode("utf-8")
    return f"{prefix}-{hashlib.sha256(payload).hexdigest()[:32]}"


@dataclass(frozen=True)
class ShadowDecision:
    candidate_decision: str
    candidate_skip_reason: str | None
    runtime_integrity_state: str
    normalized_strategy: str


class VariantFShadowSkipAdapter:
    """Pure, isolated decision/logger adapter for the locked Variant F shadow rule.

    The adapter never creates orders and never selects a successor candidate.  A
    malformed input fails closed for the shadow candidate while leaving the native
    control untouched.
    """

    def __init__(
        self,
        *,
        paper_validation_candidate_id: str,
        candidate_definition_sha256: str,
        excluded_strategies: Iterable[str],
    ) -> None:
        candidate_id = str(paper_validation_candidate_id or "").strip()
        definition_hash = str(candidate_definition_sha256 or "").strip().lower()
        excluded = frozenset(normalize_strategy(value) for value in excluded_strategies if normalize_strategy(value))
        if not candidate_id:
            raise ValueError("paper_validation_candidate_id is required")
        if len(definition_hash) != 64 or any(ch not in "0123456789abcdef" for ch in definition_hash):
            raise ValueError("candidate_definition_sha256 must be a lowercase SHA-256 hex digest")
        if not excluded:
            raise ValueError("excluded_strategies cannot be empty")
        self.paper_validation_candidate_id = candidate_id
        self.candidate_definition_sha256 = definition_hash
        self.excluded_strategies = excluded

    @classmethod
    def from_runtime_contract(cls, contract: Mapping[str, Any]) -> "VariantFShadowSkipAdapter":
        decision_function = contract.get("decision_function") if isinstance(contract.get("decision_function"), Mapping) else {}
        return cls(
            paper_validation_candidate_id=str(contract.get("paper_validation_candidate_id") or ""),
            candidate_definition_sha256=str(contract.get("candidate_definition_sha256") or ""),
            excluded_strategies=decision_function.get("normalized_excluded_strategies") or [],
        )

    def decide(self, *, native_winner_candidate_key: Any, native_winner_strategy: Any) -> ShadowDecision:
        candidate_key = str(native_winner_candidate_key or "").strip()
        strategy = normalize_strategy(native_winner_strategy)
        if not candidate_key or not strategy:
            return ShadowDecision(
                candidate_decision="retain",
                candidate_skip_reason=None,
                runtime_integrity_state="fail_closed",
                normalized_strategy=strategy,
            )
        if strategy in self.excluded_strategies:
            return ShadowDecision(
                candidate_decision="skip",
                candidate_skip_reason="persistent_negative_strategy",
                runtime_integrity_state="pass",
                normalized_strategy=strategy,
            )
        return ShadowDecision(
            candidate_decision="retain",
            candidate_skip_reason=None,
            runtime_integrity_state="pass",
            normalized_strategy=strategy,
        )

    def build_decision_event(
        self,
        *,
        decision_date: str | date,
        symbol: Any,
        native_winner_candidate_key: Any,
        native_winner_strategy: Any,
        control_order_created: bool,
        source_decision_artifact_id: str | None = None,
        source_decision_artifact_sha256: str | None = None,
        recorded_at_utc: str | None = None,
        offline_expected_decision: str | None = None,
    ) -> dict[str, Any]:
        decision_date_text = decision_date.isoformat() if isinstance(decision_date, date) else str(decision_date)
        symbol_text = str(symbol or "").strip()
        candidate_key = str(native_winner_candidate_key or "").strip()
        strategy_text = str(native_winner_strategy or "").strip()
        result = self.decide(
            native_winner_candidate_key=candidate_key,
            native_winner_strategy=strategy_text,
        )
        parity = offline_expected_decision is None or result.candidate_decision == str(offline_expected_decision)
        integrity_state = result.runtime_integrity_state if parity else "fail_closed"
        return {
            "schema_version": SCHEMA_VERSION,
            "event_id": _stable_id(
                "vf-shadow-decision",
                self.paper_validation_candidate_id,
                decision_date_text,
                symbol_text,
                candidate_key,
            ),
            "recorded_at_utc": recorded_at_utc or utc_now_iso(),
            "paper_validation_candidate_id": self.paper_validation_candidate_id,
            "candidate_definition_sha256": self.candidate_definition_sha256,
            "decision_date": decision_date_text,
            "symbol": symbol_text,
            "native_winner_candidate_key": candidate_key,
            "native_winner_strategy": strategy_text,
            "strategy_identity_available_before_decision": bool(strategy_text),
            "candidate_decision": result.candidate_decision,
            "candidate_skip_reason": result.candidate_skip_reason,
            "successor_replacement_attempted": False,
            "control_order_created": bool(control_order_created),
            "candidate_order_created": False,
            "runtime_candidate_decision_parity": bool(parity),
            "runtime_integrity_state": integrity_state,
            "source_decision_artifact_id": source_decision_artifact_id,
            "source_decision_artifact_sha256": source_decision_artifact_sha256,
        }

    def build_counterfactual_outcome_event(
        self,
        *,
        decision_event: Mapping[str, Any],
        observed_outcome_state: str,
        net_executable_adjusted_return: float | None,
        net_pnl_per_contract_dollars: float | None,
        outcome_matured_at_utc: str | None = None,
        outcome_source_artifact_id: str | None = None,
        outcome_source_artifact_sha256: str | None = None,
        recorded_at_utc: str | None = None,
    ) -> dict[str, Any]:
        state = str(observed_outcome_state or "pending").strip().lower()
        if state not in {"complete", "explicit_incomplete", "pending"}:
            state = "pending"
        if state != "complete":
            net_executable_adjusted_return = None
            net_pnl_per_contract_dollars = None
        integrity = "pass"
        if state == "complete" and (
            net_executable_adjusted_return is None or net_pnl_per_contract_dollars is None
        ):
            integrity = "fail_closed"
        return {
            "schema_version": SCHEMA_VERSION,
            "event_id": _stable_id("vf-shadow-outcome", decision_event.get("event_id"), state),
            "recorded_at_utc": recorded_at_utc or utc_now_iso(),
            "paper_validation_candidate_id": self.paper_validation_candidate_id,
            "candidate_definition_sha256": self.candidate_definition_sha256,
            "decision_event_id": str(decision_event.get("event_id") or ""),
            "decision_date": str(decision_event.get("decision_date") or ""),
            "symbol": str(decision_event.get("symbol") or ""),
            "native_winner_candidate_key": str(decision_event.get("native_winner_candidate_key") or ""),
            "native_winner_strategy": str(decision_event.get("native_winner_strategy") or ""),
            "candidate_decision": str(decision_event.get("candidate_decision") or "retain"),
            "observed_outcome_state": state,
            "outcome_matured_at_utc": outcome_matured_at_utc,
            "net_executable_adjusted_return": net_executable_adjusted_return,
            "net_pnl_per_contract_dollars": net_pnl_per_contract_dollars,
            "outcome_source_artifact_id": outcome_source_artifact_id,
            "outcome_source_artifact_sha256": outcome_source_artifact_sha256,
            "counterfactual_control_outcome_tracked": True,
            "outcome_integrity_state": integrity,
        }

    def build_initial_validation_state(self, *, as_of_utc: str | None = None) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "paper_validation_candidate_id": self.paper_validation_candidate_id,
            "candidate_definition_sha256": self.candidate_definition_sha256,
            "as_of_utc": as_of_utc or utc_now_iso(),
            "shadow_trading_day_count": 0,
            "native_control_decision_count": 0,
            "candidate_retain_decision_count": 0,
            "candidate_skip_decision_count": 0,
            "matured_skipped_control_outcome_count": 0,
            "pending_skipped_control_outcome_count": 0,
            "offline_runtime_parity_fraction": 1.0,
            "strategy_identity_coverage": 1.0,
            "successor_replacement_attempt_count": 0,
            "candidate_order_created_count": 0,
            "minimum_days_gate_passed": False,
            "minimum_matured_outcomes_gate_passed": False,
            "implementation_integrity_gates_passed": True,
            "outcome_validation_status": "not_ready",
            "candidate_state": "locked_not_started",
            "paper_control_replaced": False,
        }


class AtomicJsonlLogger:
    """Small append-only JSONL logger with an atomic batch writer for fixtures."""

    @staticmethod
    def append(path: Path, record: Mapping[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(dict(record), sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line)
            handle.flush()
            os.fsync(handle.fileno())

    @staticmethod
    def write_batch_atomic(path: Path, records: Iterable[Mapping[str, Any]]) -> int:
        path.parent.mkdir(parents=True, exist_ok=True)
        count = 0
        fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                for record in records:
                    handle.write(json.dumps(dict(record), sort_keys=True, separators=(",", ":"), allow_nan=False))
                    handle.write("\n")
                    count += 1
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, path)
        finally:
            try:
                Path(temp_name).unlink(missing_ok=True)
            except OSError:
                pass
        return count


def decision_as_dict(result: ShadowDecision) -> dict[str, Any]:
    return asdict(result)
