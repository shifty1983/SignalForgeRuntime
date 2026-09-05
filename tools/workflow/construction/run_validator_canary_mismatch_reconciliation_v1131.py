from __future__ import annotations

import argparse
import dataclasses
import itertools
import json
import math
import shutil
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

VERSION = "1.0.131"
DAY = "2026-08-27"

REQ_ROWS_REL = Path(
    "artifacts/current_run/04_construction_search_request_shadow_v1125/"
    "signalforge_structure_search_request_rows_v1125.jsonl"
)
CHAIN_ROWS_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
REGISTRY_REL = Path(
    "artifacts/current_run/04_registry_reconciled_bounded_topology_v1129/"
    "construction_registry_contract_v1129.json"
)
TOPOLOGY_DETAIL_REL = Path(
    "artifacts/current_run/04_registry_reconciled_bounded_topology_v1129/"
    "registry_reconciled_topology_request_detail_v1129.jsonl"
)
V130_SELECTION_REL = Path(
    "artifacts/current_run/04_validator_bound_candidate_canary_v1130/"
    "validator_bound_candidate_canary_selection_v1130.json"
)
V130_SUMMARY_REL = Path(
    "artifacts/current_run/04_validator_bound_candidate_canary_v1130/"
    "validator_bound_candidate_canary_summary_v1130.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_validator_canary_mismatch_reconciliation_v1131"
)

EXPECTED_FAMILIES = 20
MAX_CAPTURE = 20
DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

DIAGONAL_GENERATORS = {
    "different_strike_short_near_long_far_call": "call",
    "different_strike_short_near_long_far_put": "put",
}

CROSS_EXPIRY_GENERATORS = {
    "same_strike_short_near_long_far_call",
    "same_strike_short_near_long_far_put",
    "different_strike_short_near_long_far_call",
    "different_strike_short_near_long_far_put",
}


def read_json(path: Path) -> dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"expected JSON object: {path}")
    return obj


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            if isinstance(obj, dict):
                rows.append(obj)
    return rows


def finite(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def normalized_token(v: Any) -> str | None:
    if v is None:
        return None
    raw = getattr(v, "value", v)
    s = str(raw).strip().lower()
    if "." in s:
        s = s.rsplit(".", 1)[-1]
    return s


def structure_to_dict(obj: Any) -> dict[str, Any]:
    if dataclasses.is_dataclass(obj):
        return dataclasses.asdict(obj)
    return {k: v for k, v in vars(obj).items() if not k.startswith("_")}


def load_engine(repo: Path):
    src = repo / "src"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))

    from signalforge.engines.construction.streaming_construction_v1546 import (
        StreamingRuleCompliantConstructionEngine,
        ENGINE_ID,
        ENGINE_VERSION,
    )
    from signalforge.engines.construction.contracts_v1522 import ConstructionPolicy
    from signalforge.engines.construction.option_chain_adapter_v1523a import (
        adapt_option_chain,
        ADAPTER_ID,
    )

    return (
        StreamingRuleCompliantConstructionEngine,
        ConstructionPolicy,
        adapt_option_chain,
        ENGINE_ID,
        ENGINE_VERSION,
        ADAPTER_ID,
    )


def bounded_rows_for_expirations(
    symbol_rows: list[dict[str, Any]],
    expirations: list[str],
    spot: float,
    move: float,
) -> list[dict[str, Any]]:
    width = max(0.01, move)
    lo = spot * max(0.0, 1.0 - width)
    hi = spot * (1.0 + width)

    by_exp = defaultdict(list)
    for r in symbol_rows:
        exp = str(r.get("expiration") or "")
        if exp in expirations:
            by_exp[exp].append(r)

    out = []
    seen = set()

    for exp in expirations:
        rows = by_exp.get(exp, [])
        if not rows:
            return []

        for r in rows:
            strike = finite(r.get("strike"))
            if strike is None:
                continue
            if lo <= strike <= hi:
                cid = r.get("contract_id")
                if cid not in seen:
                    out.append(r)
                    seen.add(cid)

        for right in ("call", "put"):
            rr = [
                r for r in rows
                if normalized_token(r.get("right")) == right
                and finite(r.get("strike")) is not None
            ]
            rr.sort(key=lambda r: (abs(float(r["strike"]) - spot), float(r["strike"])))
            if rr:
                cid = rr[0].get("contract_id")
                if cid not in seen:
                    out.append(rr[0])
                    seen.add(cid)

    return out


def diagonal_topology_count(
    physical_rows: list[dict[str, Any]],
    expirations: list[str],
    right: str,
) -> int:
    if len(expirations) < 2:
        return 0

    by_exp = defaultdict(list)
    for r in physical_rows:
        exp = str(r.get("expiration") or "")
        if exp in expirations and normalized_token(r.get("right")) == right:
            strike = finite(r.get("strike"))
            if strike is not None:
                by_exp[exp].append(float(strike))

    near = sorted(set(by_exp.get(expirations[0], [])))
    far = sorted(set(by_exp.get(expirations[1], [])))

    total = 0
    for nk in near:
        different = sorted(
            (fk for fk in far if fk != nk),
            key=lambda fk: (abs(fk - nk), fk),
        )
        total += min(3, len(different))
    return total


def prior_error_inventory(summary: dict[str, Any]) -> dict[str, Any]:
    exact = Counter()
    categories = Counter()
    examples = defaultdict(list)

    for fam in summary.get("family_results") or []:
        fid = fam.get("family_id")
        for item in fam.get("validation_errors") or []:
            for err in item.get("errors") or []:
                e = str(err)
                exact[e] += 1
                cat = e.split(":", 1)[0]
                categories[cat] += 1
                if len(examples[cat]) < 5:
                    examples[cat].append({"family_id": fid, "error": e})

    return {
        "exact_error_counts": dict(exact),
        "category_counts": dict(categories),
        "examples": dict(examples),
    }


def repaired_validate_structure(
    structure: Any,
    *,
    expected_family: str,
    expected_symbol: str,
    bounded_contract_ids: set[str],
    max_legs: int,
) -> tuple[list[str], list[dict[str, Any]]]:
    """
    External checker only verifies invariants that are independent from how
    contracts_v1522 represents enum-like fields internally.

    The engine's own _validated(...) path remains authoritative for frozen
    Construction semantics.
    """
    errors = []
    snapshots = []

    if getattr(structure, "family_id", None) != expected_family:
        errors.append(f"family_id_mismatch:{getattr(structure, 'family_id', None)}")
    if getattr(structure, "symbol", None) != expected_symbol:
        errors.append(f"symbol_mismatch:{getattr(structure, 'symbol', None)}")
    if not getattr(structure, "candidate_id", None):
        errors.append("missing_candidate_id")

    legs = list(getattr(structure, "legs", ()) or ())
    if not legs:
        errors.append("no_legs")
    if len(legs) > max_legs:
        errors.append(f"too_many_legs:{len(legs)}")

    ids = []
    for leg in legs:
        cid = getattr(leg, "contract_id", None)
        ids.append(cid)

        right_raw = getattr(leg, "option_type", None)
        side_raw = getattr(leg, "side", None)
        qty_raw = getattr(leg, "quantity", None)
        strike_raw = getattr(leg, "strike", None)

        right = normalized_token(right_raw)
        side = normalized_token(side_raw)
        strike = finite(strike_raw)
        qty = finite(qty_raw)

        snapshots.append({
            "contract_id": cid,
            "option_type_raw_repr": repr(right_raw),
            "option_type_raw_type": type(right_raw).__name__,
            "option_type_normalized": right,
            "side_raw_repr": repr(side_raw),
            "side_raw_type": type(side_raw).__name__,
            "side_normalized": side,
            "quantity_raw_repr": repr(qty_raw),
            "quantity_raw_type": type(qty_raw).__name__,
            "strike": strike,
        })

        if not cid:
            errors.append("leg_missing_contract_id")
        elif cid not in bounded_contract_ids:
            errors.append(f"leg_outside_bounded_pool:{cid}")

        if strike is None or strike <= 0:
            errors.append(f"invalid_strike:{strike_raw}")

        if right not in {"call", "put"}:
            errors.append(f"invalid_option_type:{right_raw}")

        # Accept the representation used by the frozen contract model.
        # BUY/SELL and LONG/SHORT are both semantically interpretable side
        # representations; engine validation is authoritative.
        if side not in {"long", "short", "buy", "sell"}:
            errors.append(f"invalid_side:{side_raw}")

        if qty is None or qty <= 0 or abs(qty - round(qty)) > 1e-9:
            errors.append(f"invalid_quantity:{qty_raw}")

    if len(ids) != len(set(ids)):
        errors.append("duplicate_contract_ids_within_structure")

    return errors, snapshots


def family_task_from_v130(selection: dict[str, Any], family_id: str) -> dict[str, Any] | None:
    for t in selection.get("tasks") or []:
        if t.get("family_id") == family_id:
            return dict(t)
    return None


def choose_diagonal_task(
    *,
    family_id: str,
    generator_id: str,
    topology_rows: list[dict[str, Any]],
    request_by_id: dict[str, dict[str, Any]],
    chain_by_symbol: dict[str, list[dict[str, Any]]],
) -> tuple[dict[str, Any], int]:
    right = DIAGONAL_GENERATORS[generator_id]
    options = []

    for row in topology_rows:
        symbol = str(row["symbol"]).upper()
        spot = finite(row.get("spot"))
        move = finite(row.get("expected_absolute_move"))
        expirations = [
            str(x["expiration"])
            for x in (row.get("cross_expiries") or [])
        ]
        if spot is None or move is None or len(expirations) < 2:
            continue

        physical = bounded_rows_for_expirations(
            chain_by_symbol[symbol], expirations, spot, move
        )
        corrected = diagonal_topology_count(physical, expirations, right)
        if corrected <= 0:
            continue

        options.append((
            corrected,
            len(physical),
            int(row["horizon_days"]),
            symbol,
            str(row["request_id"]),
            row,
        ))

    if not options:
        raise RuntimeError(
            f"no positive corrected different-strike topology for {family_id}"
        )

    options.sort(key=lambda x: (x[0], x[1], x[2], x[3], x[4]))
    corrected, _, _, _, _, row = options[0]

    return {
        "family_id": family_id,
        "generator_id": generator_id,
        "predicted_topology_count": corrected,
        "predicted_pool_count": int(row["cross_expiry_contract_pool_count"]),
        "request_id": str(row["request_id"]),
        "symbol": str(row["symbol"]),
        "horizon_days": int(row["horizon_days"]),
        "request_detail": row,
        "selection_reason": "smallest positive corrected different-strike topology",
    }, corrected


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "requests": repo / REQ_ROWS_REL,
        "chain": repo / CHAIN_ROWS_REL,
        "registry": repo / REGISTRY_REL,
        "topology": repo / TOPOLOGY_DETAIL_REL,
        "v130_selection": repo / V130_SELECTION_REL,
        "v130_summary": repo / V130_SUMMARY_REL,
    }
    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    registry = read_json(required["registry"])
    families = registry.get("families") or []
    if len(families) != EXPECTED_FAMILIES:
        raise RuntimeError(f"registry family count {len(families)} != {EXPECTED_FAMILIES}")

    selection130 = read_json(required["v130_selection"])
    summary130 = read_json(required["v130_summary"])
    prior_errors = prior_error_inventory(summary130)

    requests = read_jsonl(required["requests"])
    request_by_id = {str(r["request_id"]): r for r in requests}

    chain = read_jsonl(required["chain"])
    chain_by_symbol = defaultdict(list)
    for row in chain:
        sym = str(row.get("symbol") or row.get("underlying_symbol") or "").upper()
        if sym:
            chain_by_symbol[sym].append(row)

    topology_rows = read_jsonl(required["topology"])
    topology_by_request = {str(r["request_id"]): r for r in topology_rows}

    (
        Engine,
        ConstructionPolicy,
        adapt_option_chain,
        ENGINE_ID,
        ENGINE_VERSION,
        ADAPTER_ID,
    ) = load_engine(repo)

    engine = Engine()
    policy = ConstructionPolicy(
        allow_unbounded_risk=True,
        allowed_family_ids=None,
        max_legs=4,
        require_positive_strike=True,
        require_unique_contracts=True,
    )

    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    post_reserve = free_gib - DISK_RESERVE_GIB
    if post_reserve < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    print("--- validator canary mismatch reconciliation v1.0.131 ---", flush=True)
    print(f"decision date:               {DAY}", flush=True)
    print(f"engine:                      {ENGINE_ID} / {ENGINE_VERSION}", flush=True)
    print(f"adapter:                     {ADAPTER_ID}", flush=True)
    print(f"registry families:           {len(families)}", flush=True)
    print("scope:                       v1.0.130 checker + diagonal topology only", flush=True)
    print("Strategy Family Eligibility: NOT USED", flush=True)
    print("full materialization:        NOT RUN", flush=True)
    print()

    print("--- v1.0.130 external-checker error inventory ---", flush=True)
    print(f"category counts:             {prior_errors['category_counts']}", flush=True)
    for cat, examples in prior_errors["examples"].items():
        for ex in examples[:3]:
            print(f"  {cat}: {ex}", flush=True)
    print()

    # Build corrected task list.
    tasks = []
    diagonal_reconciliation = {}

    for fam in families:
        fid = fam["family_id"]
        gid = fam["generator_id"]

        if gid in DIAGONAL_GENERATORS:
            task, corrected = choose_diagonal_task(
                family_id=fid,
                generator_id=gid,
                topology_rows=topology_rows,
                request_by_id=request_by_id,
                chain_by_symbol=chain_by_symbol,
            )
            old = family_task_from_v130(selection130, fid)
            diagonal_reconciliation[fid] = {
                "old_v130_task": old,
                "corrected_task": {
                    k: v for k, v in task.items() if k != "request_detail"
                },
                "corrected_different_strike_topology_count": corrected,
            }
            tasks.append(task)
        else:
            old = family_task_from_v130(selection130, fid)
            if old is None:
                raise RuntimeError(f"missing v1.0.130 selection task for {fid}")

            detail = topology_by_request.get(str(old["request_id"]))
            if detail is None:
                raise RuntimeError(f"topology row missing for {fid}:{old['request_id']}")

            tasks.append({
                **old,
                "request_detail": detail,
                "selection_reason": "reuse v1.0.130 smallest positive topology",
            })

    blockers = []
    results = []
    captured_rows = []
    global_ids = set()
    observed_side_tokens = Counter()
    observed_side_types = Counter()
    observed_right_tokens = Counter()
    observed_right_types = Counter()

    as_of = datetime.fromisoformat(DAY + "T16:00:00")

    for idx, task in enumerate(tasks, 1):
        fid = task["family_id"]
        gid = task["generator_id"]
        detail = task["request_detail"]
        request_id = str(task["request_id"])
        req = request_by_id[request_id]

        symbol = str(detail["symbol"]).upper()
        spot = finite(detail.get("spot"))
        move = finite(detail.get("expected_absolute_move"))
        if spot is None or move is None:
            blockers.append(f"{fid}:missing_spot_or_move")
            continue

        if gid in CROSS_EXPIRY_GENERATORS:
            expirations = [
                str(x["expiration"])
                for x in (detail.get("cross_expiries") or [])
            ]
        else:
            expirations = [
                str((detail.get("single_expiry") or {}).get("expiration") or "")
            ]
        expirations = [x for x in expirations if x]

        physical = bounded_rows_for_expirations(
            chain_by_symbol[symbol], expirations, spot, move
        )
        if not physical:
            blockers.append(f"{fid}:empty_bounded_pool")
            continue

        contracts, adapter_summary = adapt_option_chain(
            physical,
            expected_symbol=symbol,
            expected_quote_date=DAY,
            fail_on_rejected_row=True,
        )
        if adapter_summary.rejected_row_count != 0:
            blockers.append(f"{fid}:adapter_rejected_rows")
            continue

        structures = list(
            itertools.islice(
                engine.iter_family_candidates(
                    as_of=as_of,
                    symbol=symbol,
                    contracts=contracts,
                    opportunity=req.get("opportunity"),
                    policy=policy,
                    family_id=fid,
                ),
                MAX_CAPTURE,
            )
        )

        if not structures:
            blockers.append(
                f"{fid}:corrected_topology_positive_but_engine_emitted_zero:"
                f"predicted={task['predicted_topology_count']}"
            )
            continue

        pool_ids = {c.contract_id for c in contracts}
        family_errors = []
        leg_snapshots = []

        for s in structures:
            errs, snaps = repaired_validate_structure(
                s,
                expected_family=fid,
                expected_symbol=symbol,
                bounded_contract_ids=pool_ids,
                max_legs=policy.max_legs,
            )
            family_errors.extend(errs)
            leg_snapshots.extend(snaps)

            cid = getattr(s, "candidate_id", None)
            if cid in global_ids:
                family_errors.append("duplicate_candidate_id_across_canary")
            global_ids.add(cid)

            captured_rows.append({
                "family_id": fid,
                "generator_id": gid,
                "request_id": request_id,
                "selection_reason": task["selection_reason"],
                "predicted_topology_count": task["predicted_topology_count"],
                "bounded_pool_count": len(contracts),
                "structure": structure_to_dict(s),
            })

        for snap in leg_snapshots:
            observed_side_tokens[snap["side_normalized"]] += 1
            observed_side_types[snap["side_raw_type"]] += 1
            observed_right_tokens[snap["option_type_normalized"]] += 1
            observed_right_types[snap["option_type_raw_type"]] += 1

        if family_errors:
            blockers.append(
                f"{fid}:repaired_external_validation_errors:"
                + ",".join(sorted(set(family_errors)))
            )

        results.append({
            "family_id": fid,
            "generator_id": gid,
            "request_id": request_id,
            "symbol": symbol,
            "horizon_days": int(detail["horizon_days"]),
            "selection_reason": task["selection_reason"],
            "predicted_topology_count": task["predicted_topology_count"],
            "bounded_pool_count": len(contracts),
            "engine_candidate_count_captured": len(structures),
            "adapter_rejected_rows": adapter_summary.rejected_row_count,
            "external_validation_error_count": len(family_errors),
            "external_validation_errors": sorted(set(family_errors)),
            "leg_representation_examples": leg_snapshots[:8],
        })

        print(
            f"[RECON {idx:2}/{len(tasks)}] "
            f"{fid:<24} req={request_id:<22} "
            f"pool={len(contracts):>3} "
            f"pred={task['predicted_topology_count']:>3} "
            f"engine={len(structures):>2} "
            f"errors={len(family_errors)}",
            flush=True,
        )

    tested = {r["family_id"] for r in results}
    missing = [f["family_id"] for f in families if f["family_id"] not in tested]
    if missing:
        blockers.append("families_not_reconciled:" + ",".join(missing))

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    rows_path = out_dir / "validator_canary_reconciled_rows_v1131.jsonl"
    with rows_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in captured_rows:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    decision = (
        "VALIDATOR_CANARY_MISMATCHES_RECONCILED"
        if not blockers
        else "VALIDATOR_CANARY_MISMATCH_RECONCILIATION_BLOCKED"
    )
    next_gate = (
        "DESIGN_FORECAST_DISTRIBUTION_CANDIDATE_SCORING"
        if not blockers
        else "RESOLVE_REMAINING_CANARY_MISMATCHES"
    )

    summary = {
        "artifact_type": "signalforge_validator_canary_mismatch_reconciliation",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "engine_id": ENGINE_ID,
        "engine_version": ENGINE_VERSION,
        "adapter_id": ADAPTER_ID,
        "prior_v130_error_inventory": prior_errors,
        "diagonal_reconciliation": diagonal_reconciliation,
        "observed_leg_side_tokens": dict(observed_side_tokens),
        "observed_leg_side_types": dict(observed_side_types),
        "observed_option_type_tokens": dict(observed_right_tokens),
        "observed_option_type_types": dict(observed_right_types),
        "family_results": results,
        "registry_family_count": len(families),
        "reconciled_family_count": len(tested),
        "captured_structure_count": len(captured_rows),
        "unique_candidate_id_count": len(global_ids),
        "is_ready": not blockers,
        "decision": decision,
        "warnings": [],
        "warning_count": 0,
        "blockers": blockers,
        "blocker_count": len(blockers),
        "policy": {
            "engine_internal_validation_remains_authoritative": True,
            "external_checker_representation_normalized": True,
            "diagonal_topology_requires_different_strikes": True,
            "strategy_family_eligibility_used": False,
            "execution_filter_applied": False,
            "historical_expectancy_filter_applied": False,
            "full_candidate_materialization_run": False,
        },
        "next_gate": next_gate,
        "rows": str(rows_path),
    }

    summary_path = out_dir / "validator_canary_mismatch_reconciliation_summary_v1131.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print()
    print("--- observed leg representation ---", flush=True)
    print(f"side tokens:                  {dict(observed_side_tokens)}", flush=True)
    print(f"side types:                   {dict(observed_side_types)}", flush=True)
    print(f"option-type tokens:           {dict(observed_right_tokens)}", flush=True)
    print(f"option-type types:            {dict(observed_right_types)}", flush=True)
    print()
    print("--- diagonal reconciliation ---", flush=True)
    for fid, rec in diagonal_reconciliation.items():
        print(f"{fid}: {rec}", flush=True)
    print()
    print("--- compact result ---", flush=True)
    print(f"is_ready:                     {not blockers}", flush=True)
    print(f"decision:                     {decision}", flush=True)
    print(f"families reconciled:          {len(tested)}/{len(families)}", flush=True)
    print(f"captured structures:          {len(captured_rows)}", flush=True)
    print(f"unique candidate IDs:         {len(global_ids)}", flush=True)
    print(f"blocker_count:                 {len(blockers)}", flush=True)
    for b in blockers:
        print(f"  BLOCKER: {b}", flush=True)
    print(f"next_gate:                     {next_gate}", flush=True)
    print(f"rows:                          {rows_path}", flush=True)
    print(f"summary:                       {summary_path}", flush=True)

    if blockers:
        raise RuntimeError(
            "Validator canary mismatch reconciliation blocked: "
            + ",".join(blockers)
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
