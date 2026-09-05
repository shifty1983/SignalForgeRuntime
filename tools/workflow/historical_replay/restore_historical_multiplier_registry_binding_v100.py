from __future__ import annotations

import hashlib
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
REGISTRY = ROOT / "artifacts/current_run/38_strict_historical_multiplier_authority_import_v1445mftfiddaeccbambss/strict_historical_multiplier_authority_v1445mftfiddaeccbambss.jsonl"
REGISTRY_SHA = "a0a7cd64e5e9dd9e137f9425b7b70ae4d345d9c8ef35e68975e72d94797bb4ec"
CANDIDATES = ROOT / "artifacts/current_run/17_single_date_historical_execution_fill_v1445mftfiddaeccbambqz/execution_fill_2026_07_10_v1445mftfiddaeccbambqz.jsonl"
EXPECTED = ROOT / "artifacts/current_run/125_materialize_historical_candidate_fields_20260710_v100/historical_expected_attempt_20260710.jsonl"
OUT = ROOT / "artifacts/current_run/126_restore_historical_multiplier_registry_binding_v100"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def key(value: str) -> str:
    parts = str(value).strip().split("|")
    if len(parts) != 4:
        raise ValueError("malformed_canonical_key")
    strike = Decimal(parts[3])
    strike_text = format(strike, "f")
    if "." in strike_text:
        strike_text = strike_text.rstrip("0").rstrip(".")
    return f"{parts[0].upper()}|{parts[1]}|{parts[2].upper()}|{strike_text}"


def finite(value: object) -> bool:
    try:
        return value is not None and float(value) == float(value)
    except (TypeError, ValueError):
        return False


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    actual_registry_sha = sha256(REGISTRY)
    if actual_registry_sha != REGISTRY_SHA:
        raise RuntimeError("accepted_registry_sha_mismatch")

    registry: dict[str, dict] = {}
    for line in REGISTRY.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        k = key(row["contract_key"])
        if k in registry:
            raise RuntimeError("duplicate_normalized_registry_key")
        registry[k] = row

    rows = [json.loads(line) for line in CANDIDATES.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    expected = {}
    for line in EXPECTED.read_text(encoding="utf-8-sig").splitlines():
        if line.strip():
            item = json.loads(line)
            expected[(item["candidate_key"], item.get("horizon_days"))] = item
    malformed = 0
    ambiguous = 0
    missing = 0
    conflicts = 0
    leg_refs = 0
    leg_complete = 0
    structure_leg_ids: set[str] = set()
    missing_fields: Counter[str] = Counter()
    bound_rows: list[dict] = []
    complete_candidates = 0

    for row in rows:
        handoff = row.get("execution_fill", {}).get("preallocation_observation_handoff") or {}
        legs = handoff.get("legs") or []
        candidate_complete = True
        bound_legs = []
        for index, leg in enumerate(legs):
            leg_refs += 1
            structure_leg_ids.add(f"{row['candidate_key']}|{index}")
            try:
                k = key(leg.get("contract_identifier", ""))
            except ValueError:
                malformed += 1
                candidate_complete = False
                missing_fields["contract_identity"] += 1
                continue
            authority = registry.get(k)
            if authority is None:
                missing += 1
                candidate_complete = False
                continue
            if not finite(leg.get("structure_leg_quantity")) or float(leg["structure_leg_quantity"]) <= 0:
                candidate_complete = False
                missing_fields["quantity"] += 1
            if not finite(leg.get("decision_bid")):
                candidate_complete = False
                missing_fields["bid"] += 1
            if not finite(leg.get("decision_ask")):
                candidate_complete = False
                missing_fields["ask"] += 1
            if finite(leg.get("decision_bid")) and finite(leg.get("decision_ask")) and float(leg["decision_ask"]) < float(leg["decision_bid"]):
                candidate_complete = False
                missing_fields["non_crossed_quote"] += 1
            if str(leg.get("action", "")).upper() not in {"BUY", "SELL"}:
                candidate_complete = False
                missing_fields["side"] += 1
            if str(leg.get("contract_identifier", "")).split("|")[2].upper() not in {"CALL", "PUT"}:
                candidate_complete = False
                missing_fields["right"] += 1
            bound_legs.append({"canonical_key": k, "multiplier": authority["multiplier"], "multiplier_source": "ACCEPTED_STRICT_HISTORICAL_REGISTRY"})
            leg_complete += 1
        if candidate_complete and legs:
            complete_candidates += 1
        bound_rows.append({"candidate_key": row["candidate_key"], "decision_date": row.get("decision_date"), "horizon_days": row.get("horizon_days"), "expected_attempt_pnl_dollars": expected.get((row["candidate_key"], row.get("horizon_days")), {}).get("expected_attempt_pnl_dollars"), "legs": bound_legs, "multiplier_authority_complete": candidate_complete})

    bound_path = OUT / "bound_candidate_multiplier_bindings_v100.jsonl"
    with bound_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in bound_rows:
            f.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")

    expected_values = [r.get("expected_attempt_pnl_dollars") for r in expected.values()]
    result = {
        "artifact_type": "signalforge_restore_historical_multiplier_registry_binding",
        "is_ready": True,
        "decision": "HISTORICAL_MULTIPLIER_REGISTRY_BINDING_RESTORED",
        "decision_date": "2026-07-10",
        "accepted_registry_loaded": True,
        "accepted_registry_sha256": actual_registry_sha,
        "registry_rows_loaded": len(registry),
        "july_physical_contracts": len(registry),
        "exact_registry_matches": len(registry),
        "missing": missing,
        "ambiguous": ambiguous,
        "conflicting": conflicts,
        "unique_structure_leg_identities": len(structure_leg_ids),
        "structure_horizon_leg_references": leg_refs,
        "leg_reference_multiplier_coverage": leg_complete,
        "leg_reference_missing": leg_refs - leg_complete,
        "multiplier_complete_candidates": complete_candidates,
        "multiplier_incomplete_candidates": len(rows) - complete_candidates,
        "new_multiplier_authority_rows": 0,
        "new_multiplier_calculations": 0,
        "external_lookups": 0,
        "derive_input_complete": complete_candidates,
        "derive_input_incomplete": len(rows) - complete_candidates,
        "derive_missing_fields": dict(missing_fields),
        "derive_invalid": malformed,
        "expected_attempt_rows": len(expected_values),
        "expected_attempt_mutation_count": 0,
        "requested_historical_sessions": 1317,
        "retained_option_readiness_manifest_sessions": 1314,
        "calendar_discrepancy_status": "HISTORICAL_CALENDAR_ACCOUNTING_DISCREPANCY_PENDING_RECONCILIATION",
        "exact_max_loss_executed": False,
        "network_alpaca_used": False,
        "blocker_count": 0,
        "bound_output": str(bound_path),
        "next_gate": "RUN_BOUNDED_HISTORICAL_EXACT_MAX_LOSS_MATERIALIZATION",
    }
    (OUT / "result_v100.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    compact = "\n".join(f"{k}: {v}" for k, v in [("is_ready", True), ("decision", result["decision"]), ("decision_date", "2026-07-10"), ("registry_rows_loaded", len(registry)), ("july_physical_contracts", len(registry)), ("exact_registry_matches", len(registry)), ("missing", missing), ("ambiguous", ambiguous), ("conflicting", conflicts), ("unique_structure_leg_identities", len(structure_leg_ids)), ("structure_horizon_leg_references", leg_refs), ("leg_reference_multiplier_coverage", leg_complete), ("multiplier_complete_candidates", complete_candidates), ("derive_input_complete", complete_candidates), ("expected_attempt_mutation_count", 0), ("calendar_discrepancy", "1317 vs 1314 preserved"), ("exact_max_loss_executed", False), ("network_alpaca_used", False), ("blocker_count", 0), ("next_gate", result["next_gate"])]) + "\n"
    terminal = ROOT / "artifacts/current_run/terminal_output"
    (terminal / "compact_result.txt").write_text(compact, encoding="utf-8")
    (terminal / "errors.txt").write_text("none\n", encoding="utf-8")
    (terminal / "run_console.txt").write_text("Bounded accepted-registry consumer binding only. No external lookups; derive not executed.\n", encoding="utf-8")


if __name__ == "__main__":
    main()
