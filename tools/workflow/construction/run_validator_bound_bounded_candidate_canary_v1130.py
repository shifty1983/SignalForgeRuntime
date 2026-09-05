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

VERSION = "1.0.130"
DAY = "2026-08-27"

REQ_ROWS_REL = Path(
    "artifacts/current_run/04_construction_search_request_shadow_v1125/"
    "signalforge_structure_search_request_rows_v1125.jsonl"
)
REQ_SUMMARY_REL = Path(
    "artifacts/current_run/04_construction_search_request_shadow_v1125/"
    "structure_search_request_stage_summary_v1125.json"
)
CHAIN_ROWS_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
CHAIN_SUMMARY_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "current_option_chain_materialization_summary_v1120.json"
)

REGISTRY_REL = Path(
    "artifacts/current_run/04_registry_reconciled_bounded_topology_v1129/"
    "construction_registry_contract_v1129.json"
)
TOPOLOGY_SUMMARY_REL = Path(
    "artifacts/current_run/04_registry_reconciled_bounded_topology_v1129/"
    "registry_reconciled_bounded_topology_summary_v1129.json"
)
TOPOLOGY_DETAIL_REL = Path(
    "artifacts/current_run/04_registry_reconciled_bounded_topology_v1129/"
    "registry_reconciled_topology_request_detail_v1129.jsonl"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_validator_bound_candidate_canary_v1130"
)

EXPECTED_FAMILIES = 20
MAX_CAPTURE_PER_FAMILY = 50
DETERMINISM_PREFIX = 10

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

CROSS_EXPIRY_GENERATORS = {
    "same_strike_short_near_long_far_call",
    "same_strike_short_near_long_far_put",
    "different_strike_short_near_long_far_call",
    "different_strike_short_near_long_far_put",
}

FORBIDDEN_TERMS = (
    "strategy_family",
    "strategy_eligib",
    "family_eligib",
)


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


def forbidden_paths(obj: Any, prefix: str = "") -> list[str]:
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{prefix}.{k}" if prefix else str(k)
            low = str(k).lower()
            if any(t in low for t in FORBIDDEN_TERMS):
                out.append(p)
            out.extend(forbidden_paths(v, p))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.extend(forbidden_paths(v, f"{prefix}[{i}]"))
    return out


def bounded_rows_for_expirations(
    symbol_rows: list[dict[str, Any]],
    expirations: list[str],
    spot: float,
    expected_move: float,
) -> list[dict[str, Any]]:
    width = max(0.01, expected_move)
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
        contracts = by_exp.get(exp, [])
        if not contracts:
            raise RuntimeError(f"selected expiry {exp} has no physical contracts")

        # +/- 1x expected-move strike corridor.
        for r in contracts:
            strike = finite(r.get("strike"))
            if strike is None:
                continue
            if lo <= strike <= hi:
                cid = r.get("contract_id")
                if cid not in seen:
                    out.append(r)
                    seen.add(cid)

        # Exact v1.0.127/v1.0.129 nearest-strike floor:
        # one contract per right per selected expiry.
        for right in ("call", "put"):
            rr = [
                r for r in contracts
                if r.get("right") == right
                and finite(r.get("strike")) is not None
            ]
            rr.sort(
                key=lambda r: (
                    abs(float(r["strike"]) - spot),
                    float(r["strike"]),
                )
            )
            if rr:
                r = rr[0]
                cid = r.get("contract_id")
                if cid not in seen:
                    out.append(r)
                    seen.add(cid)

    return out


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


def structure_to_dict(s: Any) -> dict[str, Any]:
    if dataclasses.is_dataclass(s):
        return dataclasses.asdict(s)
    return {
        k: v
        for k, v in vars(s).items()
        if not k.startswith("_")
    }


def validate_structure(
    structure: Any,
    *,
    expected_family: str,
    expected_symbol: str,
    expected_as_of_date: str,
    pool_contract_ids: set[str],
    max_legs: int,
) -> list[str]:
    errors = []

    if getattr(structure, "family_id", None) != expected_family:
        errors.append(
            f"family_id_mismatch:{getattr(structure, 'family_id', None)}"
        )
    if getattr(structure, "symbol", None) != expected_symbol:
        errors.append(
            f"symbol_mismatch:{getattr(structure, 'symbol', None)}"
        )

    as_of = getattr(structure, "as_of", None)
    if as_of is None or str(as_of)[:10] != expected_as_of_date:
        errors.append(f"as_of_mismatch:{as_of}")

    candidate_id = getattr(structure, "candidate_id", None)
    if not candidate_id:
        errors.append("missing_candidate_id")

    legs = list(getattr(structure, "legs", ()) or ())
    if not legs:
        errors.append("no_legs")
    if len(legs) > max_legs:
        errors.append(f"too_many_legs:{len(legs)}")

    leg_ids = []
    for leg in legs:
        cid = getattr(leg, "contract_id", None)
        leg_ids.append(cid)
        if not cid:
            errors.append("leg_missing_contract_id")
        elif cid not in pool_contract_ids:
            errors.append(f"leg_outside_bounded_pool:{cid}")

        strike = finite(getattr(leg, "strike", None))
        if strike is None or strike <= 0:
            errors.append(f"nonpositive_or_invalid_strike:{strike}")

        right = getattr(leg, "option_type", None)
        if right not in {"call", "put"}:
            errors.append(f"invalid_option_type:{right}")

        side = getattr(leg, "side", None)
        if side not in {"long", "short"}:
            errors.append(f"invalid_side:{side}")

        qty = getattr(leg, "quantity", None)
        if not isinstance(qty, int) or qty <= 0:
            errors.append(f"invalid_quantity:{qty}")

    if len(leg_ids) != len(set(leg_ids)):
        errors.append("duplicate_contract_ids_within_structure")

    return errors


def choose_canary_tasks(
    topology_rows: list[dict[str, Any]],
    registry_families: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """
    Pick the smallest positive predicted topology for each family.
    A positive prediction followed by zero engine output is a meaningful
    topology-vs-validator/generator mismatch and blocks the canary.
    """
    tasks = []

    for fam in registry_families:
        fid = fam["family_id"]
        gid = fam["generator_id"]

        options = []
        for row in topology_rows:
            counts = row.get("registry_family_candidate_counts") or {}
            predicted = int(counts.get(fid, 0) or 0)
            if predicted <= 0:
                continue

            pool_count = (
                int(row.get("cross_expiry_contract_pool_count") or 0)
                if gid in CROSS_EXPIRY_GENERATORS
                else int(
                    (row.get("single_expiry") or {}).get(
                        "contract_pool_count", 0
                    )
                )
            )
            options.append((
                predicted,
                pool_count,
                int(row["horizon_days"]),
                str(row["symbol"]),
                str(row["request_id"]),
                row,
            ))

        if not options:
            raise RuntimeError(
                f"no positive topology request available for family={fid}"
            )

        options.sort(key=lambda x: (x[0], x[1], x[2], x[3], x[4]))
        predicted, pool_count, _, _, _, row = options[0]

        tasks.append({
            "family_id": fid,
            "generator_id": gid,
            "predicted_topology_count": predicted,
            "predicted_pool_count": pool_count,
            "request_detail": row,
        })

    return tasks


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    paths = {
        "req_rows": repo / REQ_ROWS_REL,
        "req_summary": repo / REQ_SUMMARY_REL,
        "chain_rows": repo / CHAIN_ROWS_REL,
        "chain_summary": repo / CHAIN_SUMMARY_REL,
        "registry": repo / REGISTRY_REL,
        "topology_summary": repo / TOPOLOGY_SUMMARY_REL,
        "topology_detail": repo / TOPOLOGY_DETAIL_REL,
    }
    for label, p in paths.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    req_summary = read_json(paths["req_summary"])
    chain_summary = read_json(paths["chain_summary"])
    registry_contract = read_json(paths["registry"])
    topology_summary = read_json(paths["topology_summary"])

    if req_summary.get("is_ready") is not True:
        raise RuntimeError("v1.0.125 request surface not ready")
    if chain_summary.get("is_ready") is not True:
        raise RuntimeError("v1.0.120 current chain not ready")
    if topology_summary.get("decision") != "REGISTRY_RECONCILED_BOUNDED_TOPOLOGY_PROVEN":
        raise RuntimeError("v1.0.129 topology not accepted")

    registry_families = registry_contract.get("families") or []
    if len(registry_families) != EXPECTED_FAMILIES:
        raise RuntimeError(
            f"registry family count {len(registry_families)} != {EXPECTED_FAMILIES}"
        )

    (
        Engine,
        ConstructionPolicy,
        adapt_option_chain,
        ENGINE_ID,
        ENGINE_VERSION,
        ADAPTER_ID,
    ) = load_engine(repo)

    engine = Engine()
    live_order = list(
        engine.family_execution_order(
            allowed_family_ids=tuple(
                f["family_id"] for f in registry_families
            )
        )
    )
    contract_order = list(registry_contract.get("execution_order") or [])
    if live_order != contract_order:
        raise RuntimeError(
            "live Construction execution order differs from v1.0.129 registry contract"
        )

    requests = read_jsonl(paths["req_rows"])
    req_by_id = {str(r["request_id"]): r for r in requests}

    chain = read_jsonl(paths["chain_rows"])
    chain_by_symbol = defaultdict(list)
    for r in chain:
        sym = str(r.get("symbol") or r.get("underlying_symbol") or "").upper()
        if sym:
            chain_by_symbol[sym].append(r)

    topology_rows = read_jsonl(paths["topology_detail"])
    tasks = choose_canary_tasks(topology_rows, registry_families)

    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    post_reserve = free_gib - DISK_RESERVE_GIB
    if post_reserve < DISK_FLOOR_GIB:
        raise RuntimeError(
            f"disk safety failed: free={free_gib:.2f} "
            f"reserve={DISK_RESERVE_GIB:.2f} floor={DISK_FLOOR_GIB:.2f}"
        )

    # allow_unbounded_risk=True preserves the full 20-family registry grammar.
    # It is NOT an execution/risk recommendation and does not select a family.
    policy = ConstructionPolicy(
        allow_unbounded_risk=True,
        allowed_family_ids=None,
        max_legs=4,
        require_positive_strike=True,
        require_unique_contracts=True,
    )

    print("--- validator-bound bounded candidate generator canary v1.0.130 ---", flush=True)
    print(f"decision date:               {DAY}", flush=True)
    print(f"Construction engine:         {ENGINE_ID} / {ENGINE_VERSION}", flush=True)
    print(f"option-chain adapter:        {ADAPTER_ID}", flush=True)
    print(f"registry families:           {len(registry_families)}", flush=True)
    print(f"canary family tasks:         {len(tasks)}", flush=True)
    print(f"capture cap/family:          {MAX_CAPTURE_PER_FAMILY}", flush=True)
    print("policy allowed_family_ids:   None (all registry families)", flush=True)
    print("policy allow_unbounded_risk: True (preserve registry grammar)", flush=True)
    print("Strategy Family Eligibility: NOT USED", flush=True)
    print("Execution filtering:         NOT RUN", flush=True)
    print("historical expectancy:       NOT USED", flush=True)
    print("full materialization:        NOT RUN", flush=True)
    print(f"disk free GiB:               {free_gib:.2f}", flush=True)
    print(f"post-reserve GiB:            {post_reserve:.2f}", flush=True)
    print(f"hard floor GiB:              {DISK_FLOOR_GIB:.2f}", flush=True)
    print()

    blockers = []
    warnings = []
    candidate_ids_global = set()
    canary_rows = []
    family_results = []

    as_of = datetime.fromisoformat(DAY + "T16:00:00")

    for i, task in enumerate(tasks, 1):
        fid = task["family_id"]
        gid = task["generator_id"]
        detail = task["request_detail"]
        request_id = str(detail["request_id"])
        req = req_by_id.get(request_id)

        if req is None:
            blockers.append(f"{fid}:request_not_found:{request_id}")
            continue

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
            expected_pool_count = int(
                detail.get("cross_expiry_contract_pool_count") or 0
            )
        else:
            one = detail.get("single_expiry") or {}
            expirations = [str(one.get("expiration") or "")]
            expected_pool_count = int(one.get("contract_pool_count") or 0)

        expirations = [x for x in expirations if x]
        physical_rows = bounded_rows_for_expirations(
            chain_by_symbol[symbol],
            expirations,
            spot,
            move,
        )

        if len(physical_rows) != expected_pool_count:
            blockers.append(
                f"{fid}:bounded_pool_count_mismatch:"
                f"expected={expected_pool_count}:actual={len(physical_rows)}"
            )
            continue

        try:
            contracts, adapter_summary = adapt_option_chain(
                physical_rows,
                expected_symbol=symbol,
                expected_quote_date=DAY,
                fail_on_rejected_row=True,
            )
        except Exception as exc:
            blockers.append(
                f"{fid}:option_chain_adapter_failed:{type(exc).__name__}:{exc}"
            )
            continue

        if adapter_summary.rejected_row_count != 0:
            blockers.append(
                f"{fid}:adapter_rejected_rows:{adapter_summary.rejected_row_count}"
            )
            continue
        if adapter_summary.output_contract_count != len(physical_rows):
            blockers.append(
                f"{fid}:adapter_output_count_mismatch:"
                f"{adapter_summary.output_contract_count}!={len(physical_rows)}"
            )
            continue

        pool_ids = {c.contract_id for c in contracts}

        try:
            gen = engine.iter_family_candidates(
                as_of=as_of,
                symbol=symbol,
                contracts=contracts,
                opportunity=req.get("opportunity"),
                policy=policy,
                family_id=fid,
            )
            captured = list(
                itertools.islice(gen, MAX_CAPTURE_PER_FAMILY + 1)
            )
        except Exception as exc:
            blockers.append(
                f"{fid}:engine_generation_failed:{type(exc).__name__}:{exc}"
            )
            continue

        truncated = len(captured) > MAX_CAPTURE_PER_FAMILY
        if truncated:
            captured = captured[:MAX_CAPTURE_PER_FAMILY]

        if not captured:
            blockers.append(
                f"{fid}:topology_predicted_positive_but_engine_emitted_zero:"
                f"predicted={task['predicted_topology_count']}"
            )
            continue

        validation_errors = []
        local_ids = []
        for s in captured:
            errors = validate_structure(
                s,
                expected_family=fid,
                expected_symbol=symbol,
                expected_as_of_date=DAY,
                pool_contract_ids=pool_ids,
                max_legs=policy.max_legs,
            )
            if errors:
                validation_errors.append({
                    "candidate_id": getattr(s, "candidate_id", None),
                    "errors": errors,
                })

            cid = getattr(s, "candidate_id", None)
            local_ids.append(cid)
            if cid in candidate_ids_global:
                validation_errors.append({
                    "candidate_id": cid,
                    "errors": ["duplicate_candidate_id_across_canary"],
                })
            candidate_ids_global.add(cid)

            row = structure_to_dict(s)
            forbidden = forbidden_paths(row)
            if forbidden:
                validation_errors.append({
                    "candidate_id": cid,
                    "errors": [
                        "forbidden_strategy_family_or_eligibility_key:"
                        + p for p in forbidden
                    ],
                })

            canary_rows.append({
                "family_id": fid,
                "generator_id": gid,
                "request_id": request_id,
                "predicted_topology_count": task["predicted_topology_count"],
                "bounded_pool_count": len(contracts),
                "structure": row,
            })

        if validation_errors:
            blockers.append(
                f"{fid}:generated_structure_validation_errors:"
                f"{len(validation_errors)}"
            )

        # Determinism check: rerun only the first small prefix.
        try:
            rerun = list(
                itertools.islice(
                    engine.iter_family_candidates(
                        as_of=as_of,
                        symbol=symbol,
                        contracts=contracts,
                        opportunity=req.get("opportunity"),
                        policy=policy,
                        family_id=fid,
                    ),
                    min(DETERMINISM_PREFIX, len(captured)),
                )
            )
            rerun_ids = [getattr(x, "candidate_id", None) for x in rerun]
            expected_ids = local_ids[:len(rerun_ids)]
            deterministic = rerun_ids == expected_ids
        except Exception as exc:
            deterministic = False
            rerun_ids = []
            blockers.append(
                f"{fid}:determinism_rerun_failed:{type(exc).__name__}:{exc}"
            )

        if not deterministic:
            blockers.append(f"{fid}:candidate_order_or_ids_not_deterministic")

        family_result = {
            "family_id": fid,
            "generator_id": gid,
            "request_id": request_id,
            "symbol": symbol,
            "horizon_days": int(detail["horizon_days"]),
            "selected_expirations": expirations,
            "predicted_topology_count": task["predicted_topology_count"],
            "bounded_pool_count": len(contracts),
            "adapter_summary": dataclasses.asdict(adapter_summary),
            "captured_candidate_count": len(captured),
            "capture_truncated": truncated,
            "first_candidate_id": local_ids[0] if local_ids else None,
            "determinism_prefix_count": len(rerun_ids),
            "deterministic_prefix": deterministic,
            "validation_error_count": len(validation_errors),
            "validation_errors": validation_errors[:20],
        }
        family_results.append(family_result)

        print(
            f"[CANARY {i:2}/{len(tasks)}] "
            f"{fid:<24} "
            f"req={request_id:<22} "
            f"pool={len(contracts):>3} "
            f"pred={task['predicted_topology_count']:>3} "
            f"captured={len(captured):>2}"
            f"{'+' if truncated else ' '} "
            f"errors={len(validation_errors)}",
            flush=True,
        )

    tested_families = {r["family_id"] for r in family_results}
    missing_tested = [
        f["family_id"] for f in registry_families
        if f["family_id"] not in tested_families
    ]
    if missing_tested:
        blockers.append(
            "families_not_successfully_tested:" + ",".join(missing_tested)
        )

    family_zero_output = [
        r["family_id"] for r in family_results
        if r["captured_candidate_count"] == 0
    ]
    if family_zero_output:
        blockers.append(
            "families_with_zero_engine_output:" + ",".join(family_zero_output)
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    rows_path = out_dir / "validator_bound_candidate_canary_rows_v1130.jsonl"
    with rows_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in canary_rows:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    selection_path = out_dir / "validator_bound_candidate_canary_selection_v1130.json"
    selection_path.write_text(
        json.dumps({
            "artifact_type": "signalforge_validator_bound_candidate_canary_selection",
            "runtime_version": VERSION,
            "decision_date": DAY,
            "selection_rule": (
                "smallest positive v1.0.129 predicted topology per concrete "
                "registry family"
            ),
            "tasks": [
                {
                    "family_id": t["family_id"],
                    "generator_id": t["generator_id"],
                    "predicted_topology_count": t["predicted_topology_count"],
                    "predicted_pool_count": t["predicted_pool_count"],
                    "request_id": t["request_detail"]["request_id"],
                    "symbol": t["request_detail"]["symbol"],
                    "horizon_days": t["request_detail"]["horizon_days"],
                }
                for t in tasks
            ],
            "strategy_family_eligibility_used": False,
        }, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    decision = (
        "VALIDATOR_BOUND_BOUNDED_CANDIDATE_CANARY_PROVEN"
        if not blockers
        else "VALIDATOR_BOUND_BOUNDED_CANDIDATE_CANARY_BLOCKED"
    )
    next_gate = (
        "DESIGN_FORECAST_DISTRIBUTION_CANDIDATE_SCORING"
        if not blockers
        else "RESOLVE_VALIDATOR_BOUND_CANARY_BLOCKERS"
    )

    summary = {
        "artifact_type": "signalforge_validator_bound_bounded_candidate_canary",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "engine_id": ENGINE_ID,
        "engine_version": ENGINE_VERSION,
        "adapter_id": ADAPTER_ID,
        "registry_family_count": len(registry_families),
        "canary_family_task_count": len(tasks),
        "successfully_tested_family_count": len(tested_families),
        "captured_structure_count": len(canary_rows),
        "unique_candidate_id_count": len(candidate_ids_global),
        "family_results": family_results,
        "construction_policy": {
            "allow_unbounded_risk": True,
            "allowed_family_ids": None,
            "max_legs": 4,
            "require_positive_strike": True,
            "require_unique_contracts": True,
        },
        "disk_free_gib": free_gib,
        "disk_reserve_gib": DISK_RESERVE_GIB,
        "post_reserve_free_gib": post_reserve,
        "hard_floor_gib": DISK_FLOOR_GIB,
        "is_ready": not blockers,
        "decision": decision,
        "warnings": warnings,
        "warning_count": len(warnings),
        "blockers": blockers,
        "blocker_count": len(blockers),
        "policy": {
            "current_option_chain_adapter_used": True,
            "streaming_construction_public_api_used": True,
            "engine_internal_validation_invoked": True,
            "frozen_family_generators_used": True,
            "strategy_family_eligibility_used": False,
            "opportunity_gate_used": False,
            "execution_filter_applied": False,
            "historical_expectancy_filter_applied": False,
            "full_current_candidate_materialization_run": False,
            "allow_unbounded_risk_true_means_preserve_registry_grammar_not_trade_approval": True,
        },
        "candidate_materialization_authorized": False,
        "next_gate": next_gate,
        "selection": str(selection_path),
        "rows": str(rows_path),
    }

    summary_path = out_dir / "validator_bound_candidate_canary_summary_v1130.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print()
    print("--- canary family compact ---", flush=True)
    for r in family_results:
        print(
            f"{r['family_id']:<24} "
            f"pool={r['bounded_pool_count']:>3} "
            f"pred={r['predicted_topology_count']:>3} "
            f"captured={r['captured_candidate_count']:>2}"
            f"{'+' if r['capture_truncated'] else ' '} "
            f"deterministic={r['deterministic_prefix']} "
            f"errors={r['validation_error_count']}",
            flush=True,
        )

    print()
    print("--- compact result ---", flush=True)
    print(f"is_ready:                     {not blockers}", flush=True)
    print(f"decision:                     {decision}", flush=True)
    print(f"registry families tested:     {len(tested_families)}/{len(registry_families)}", flush=True)
    print(f"captured structures:          {len(canary_rows)}", flush=True)
    print(f"unique candidate IDs:         {len(candidate_ids_global)}", flush=True)
    print(f"warning_count:                {len(warnings)}", flush=True)
    for w in warnings:
        print(f"  WARNING: {w}", flush=True)
    print(f"blocker_count:                 {len(blockers)}", flush=True)
    for b in blockers:
        print(f"  BLOCKER: {b}", flush=True)
    print("full candidate materialization: False", flush=True)
    print(f"next_gate:                     {next_gate}", flush=True)
    print(f"selection:                     {selection_path}", flush=True)
    print(f"rows:                          {rows_path}", flush=True)
    print(f"summary:                       {summary_path}", flush=True)

    if blockers:
        raise RuntimeError(
            "Validator-bound bounded candidate canary blocked: "
            + ",".join(blockers)
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
