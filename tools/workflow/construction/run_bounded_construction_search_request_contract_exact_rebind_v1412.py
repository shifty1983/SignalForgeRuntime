
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.412"

V1411_REL = Path(
    "artifacts/current_run/06_opportunity_exact_join_binding_reconciliation_v1411/"
    "opportunity_exact_join_binding_reconciliation_result_v1411.json"
)
V1410_RESULT_REL = Path(
    "artifacts/current_run/06_bounded_forecast_opportunity_construction_search_request_contract_v1410/"
    "bounded_forecast_opportunity_construction_search_request_contract_binding_v1410.json"
)
V1410_CONTRACT_REL = Path(
    "artifacts/current_run/06_bounded_forecast_opportunity_construction_search_request_contract_v1410/"
    "bounded_forecast_opportunity_construction_search_request_contract_v1410.json"
)
V1409_REL = Path(
    "artifacts/current_run/05_forecast_opportunity_handoff_workflow_closure_v1409/"
    "forecast_opportunity_handoff_workflow_closure_v1409.json"
)
V1398_REL = Path(
    "artifacts/current_run/04_forecast_2026_08_27_physical_output_sidecar_validation_v1398/"
    "forecast_2026_08_27_physical_output_sidecar_validation_v1398.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "06_bounded_construction_search_request_contract_exact_rebind_v1412"
)

DECISION_DATE = "2026-08-27"
EXPECTED_SYMBOLS = 193
EXPECTED_HORIZONS = [5, 10, 20, 40, 60]
EXPECTED_HORIZON_ROWS = 965
EXPECTED_REQUESTS = 193
HARD_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0

EXPECTED_OPPORTUNITY_BINDING = {
    "symbol_path": "symbol",
    "decision_date_path": "decision_date",
    "horizon_path": "horizon_days",
}

PHYSICAL_FIELDS = (
    "atm_iv_change",
    "skew_25delta_iv_change",
    "atm_term_slope_change",
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def snapshot(path: Path) -> dict[str, Any]:
    return {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "size_bytes": path.stat().st_size,
        "mtime_ns": path.stat().st_mtime_ns,
    }


def disk_check(repo: Path) -> dict[str, Any]:
    usage = shutil.disk_usage(repo)
    free_gib = usage.free / (1024 ** 3)
    post_reserve = free_gib - RESERVE_GIB
    return {
        "disk_free_gib": round(free_gib, 3),
        "hard_floor_gib": HARD_FLOOR_GIB,
        "reserve_gib": RESERVE_GIB,
        "post_reserve_free_gib": round(post_reserve, 3),
        "is_ready": post_reserve >= HARD_FLOOR_GIB,
    }


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line_number, line in enumerate(fh, 1):
            raw = line.strip()
            if not raw:
                continue
            try:
                row = json.loads(raw)
            except Exception as exc:
                raise RuntimeError(
                    f"malformed JSONL at {path}:{line_number}: {exc}"
                )
            if not isinstance(row, dict):
                raise RuntimeError(
                    f"non-object JSONL row at {path}:{line_number}"
                )
            rows.append(row)
    return rows


def get_by_dotted(obj: Any, dotted: str) -> Any:
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def normalize_symbol(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


def normalize_date(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    return value[:10]


def normalize_horizon(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except Exception:
        return None


def derive_surface(
    rows: list[dict[str, Any]],
    binding: dict[str, str],
) -> dict[str, Any]:
    keys = set()
    duplicates = 0
    invalid = 0
    symbols = set()
    horizons = set()
    per_symbol = Counter()
    per_horizon = Counter()
    request_horizons = defaultdict(set)

    for row in rows:
        symbol = normalize_symbol(
            get_by_dotted(row, binding["symbol_path"])
        )
        decision_date = normalize_date(
            get_by_dotted(row, binding["decision_date_path"])
        )
        horizon = normalize_horizon(
            get_by_dotted(row, binding["horizon_path"])
        )

        if symbol is None or decision_date is None or horizon is None:
            invalid += 1
            continue

        if decision_date != DECISION_DATE:
            continue

        key = (symbol, decision_date, horizon)
        if key in keys:
            duplicates += 1
        keys.add(key)

        symbols.add(symbol)
        horizons.add(horizon)
        per_symbol[symbol] += 1
        per_horizon[horizon] += 1
        request_horizons[(symbol, decision_date)].add(horizon)

    incomplete = []
    for (symbol, decision_date), hs in sorted(request_horizons.items()):
        if sorted(hs) != EXPECTED_HORIZONS:
            incomplete.append({
                "symbol": symbol,
                "decision_date": decision_date,
                "horizons": sorted(hs),
            })

    return {
        "keys": keys,
        "unique_key_count": len(keys),
        "duplicate_key_count": duplicates,
        "invalid_row_count": invalid,
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "per_symbol_counts": per_symbol,
        "per_horizon_counts": per_horizon,
        "request_identities": set(request_horizons),
        "request_count": len(request_horizons),
        "incomplete_requests": incomplete,
    }


def validate_surface(label: str, rec: dict[str, Any]) -> list[str]:
    blockers = []

    if rec["unique_key_count"] != EXPECTED_HORIZON_ROWS:
        blockers.append(
            f"{label}_unique_key_count_mismatch:{rec['unique_key_count']}"
        )
    if rec["duplicate_key_count"] != 0:
        blockers.append(
            f"{label}_duplicate_key_count:{rec['duplicate_key_count']}"
        )
    if rec["invalid_row_count"] != 0:
        blockers.append(
            f"{label}_invalid_row_count:{rec['invalid_row_count']}"
        )
    if rec["symbol_count"] != EXPECTED_SYMBOLS:
        blockers.append(
            f"{label}_symbol_count_mismatch:{rec['symbol_count']}"
        )
    if rec["horizons"] != EXPECTED_HORIZONS:
        blockers.append(
            f"{label}_horizons_mismatch:{rec['horizons']}"
        )
    if rec["request_count"] != EXPECTED_REQUESTS:
        blockers.append(
            f"{label}_request_count_mismatch:{rec['request_count']}"
        )
    if rec["incomplete_requests"]:
        blockers.append(
            f"{label}_incomplete_request_count:{len(rec['incomplete_requests'])}"
        )

    expected_per_horizon = Counter({
        h: EXPECTED_SYMBOLS for h in EXPECTED_HORIZONS
    })
    if rec["per_horizon_counts"] != expected_per_horizon:
        blockers.append(
            f"{label}_per_horizon_counts_mismatch:"
            + str(dict(rec["per_horizon_counts"]))
        )

    if set(rec["per_symbol_counts"].values()) != {5}:
        blockers.append(f"{label}_per_symbol_horizon_count_not_5")

    return blockers


def validate_physical(rows: list[dict[str, Any]]) -> dict[str, Any]:
    zero_counts = Counter()
    policy_modes = Counter()
    bad_values = []

    for line_number, row in enumerate(rows, 1):
        decision_date = normalize_date(row.get("decision_date"))
        if decision_date != DECISION_DATE:
            continue

        physical = row.get("physical_forecast")
        if not isinstance(physical, dict):
            bad_values.append({
                "line": line_number,
                "reason": "physical_forecast_not_object",
            })
            continue

        for field in PHYSICAL_FIELDS:
            raw = physical.get(field)
            try:
                value = float(raw)
            except Exception:
                value = math.nan

            if math.isfinite(value) and value == 0.0:
                zero_counts[field] += 1
            else:
                bad_values.append({
                    "line": line_number,
                    "field": field,
                    "value": raw,
                })

        policy = row.get("physical_forecast_policy")
        if isinstance(policy, dict):
            policy_modes[str(policy.get("mode"))] += 1

    return {
        "zero_counts": dict(zero_counts),
        "policy_mode_counts": dict(policy_modes),
        "bad_value_count": len(bad_values),
        "bad_value_samples": bad_values[:20],
    }


def blocked_result(
    repo: Path,
    blockers: list[str],
) -> int:
    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)
    path = (
        out_dir
        / "bounded_construction_search_request_contract_exact_rebind_v1412.json"
    )
    write_json(
        path,
        {
            "artifact_type":
                "signalforge_bounded_construction_search_request_contract_exact_rebind",
            "runtime_version": VERSION,
            "is_ready": False,
            "decision":
                "BOUNDED_CONSTRUCTION_SEARCH_REQUEST_CONTRACT_EXACT_REBIND_BLOCKED",
            "workflow_mutation": False,
            "blocker_count": len(blockers),
            "blockers": blockers,
            "next_gate":
                "RECONCILE_ONLY_REPORTED_V1412_BLOCKERS",
        },
    )

    print(
        "--- Bounded Construction/Search request contract exact rebind "
        "v1.0.412 ---"
    )
    print("is_ready:                         False")
    print(
        "decision:                         "
        "BOUNDED_CONSTRUCTION_SEARCH_REQUEST_CONTRACT_EXACT_REBIND_BLOCKED"
    )
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"evidence:                          {path}")
    return 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    disk = disk_check(repo)

    if not disk["is_ready"]:
        return blocked_result(
            repo,
            [
                "disk_governance_blocked:"
                f"free={disk['disk_free_gib']}:"
                f"post_reserve={disk['post_reserve_free_gib']}:"
                f"hard_floor={disk['hard_floor_gib']}"
            ],
        )

    paths = {
        "v1411": repo / V1411_REL,
        "v1410_result": repo / V1410_RESULT_REL,
        "v1410_contract": repo / V1410_CONTRACT_REL,
        "v1409": repo / V1409_REL,
        "v1398": repo / V1398_REL,
    }

    for label, path in paths.items():
        if not path.is_file():
            return blocked_result(
                repo,
                [f"required_evidence_missing:{label}:{path}"],
            )

    v1411 = read_json(paths["v1411"])
    v1410_result = read_json(paths["v1410_result"])
    v1410_contract = read_json(paths["v1410_contract"])
    v1409 = read_json(paths["v1409"])
    v1398 = read_json(paths["v1398"])

    blockers = []

    if v1411.get("is_ready") is not True:
        blockers.append("v1411_not_ready")
    if v1411.get("decision") != (
        "OPPORTUNITY_EXACT_FORECAST_JOIN_BINDING_RECONCILED_READY"
    ):
        blockers.append("v1411_decision_mismatch")
    if v1411.get("blocker_count") != 0:
        blockers.append("v1411_has_blockers")
    if v1411.get("exact_binding_count") != 1:
        blockers.append("v1411_exact_binding_count_not_1")
    if v1411.get("selected_binding") != EXPECTED_OPPORTUNITY_BINDING:
        blockers.append(
            "v1411_selected_binding_mismatch:"
            + str(v1411.get("selected_binding"))
        )
    if v1411.get("selected_binding_unique_keys") != EXPECTED_HORIZON_ROWS:
        blockers.append("v1411_unique_keys_not_965")
    if v1411.get("selected_binding_duplicate_keys") != 0:
        blockers.append("v1411_duplicate_keys_nonzero")
    if v1411.get("selected_binding_invalid_rows") != 0:
        blockers.append("v1411_invalid_rows_nonzero")
    if v1411.get("selected_binding_forecast_missing_keys") != 0:
        blockers.append("v1411_forecast_missing_keys_nonzero")
    if v1411.get("selected_binding_forecast_extra_keys") != 0:
        blockers.append("v1411_forecast_extra_keys_nonzero")
    if v1411.get("selected_binding_forecast_exact_match") is not True:
        blockers.append("v1411_forecast_exact_match_not_true")
    if v1411.get("request_contract_semantics_changed") is not False:
        blockers.append("v1411_contract_semantics_changed")
    if v1411.get("request_count") != EXPECTED_REQUESTS:
        blockers.append("v1411_request_count_not_193")

    if v1410_result.get("is_ready") is not False:
        blockers.append("v1410_not_blocked_as_expected")
    if v1410_result.get("request_unit") != "SYMBOL_DECISION_DATE":
        blockers.append("v1410_request_unit_mismatch")
    if v1410_result.get("request_count") != EXPECTED_REQUESTS:
        blockers.append("v1410_request_count_not_193")
    if v1410_result.get("required_horizons") != EXPECTED_HORIZONS:
        blockers.append("v1410_required_horizons_mismatch")
    if v1410_result.get("request_materialization") is not False:
        blockers.append("v1410_request_materialization_not_false")
    if v1410_result.get("structure_enumeration") is not False:
        blockers.append("v1410_structure_enumeration_not_false")

    if v1409.get("is_ready") is not True:
        blockers.append("v1409_not_ready")
    if v1409.get("handoff_status") != "COMPLETE_ACCEPTED":
        blockers.append("v1409_handoff_not_complete_accepted")

    if v1398.get("is_ready") is not True:
        blockers.append("v1398_not_ready")
    if v1398.get("matched_join_keys") != EXPECTED_HORIZON_ROWS:
        blockers.append("v1398_join_not_965")
    if v1398.get("missing_join_keys") != 0:
        blockers.append("v1398_missing_keys_nonzero")
    if v1398.get("extra_join_keys") != 0:
        blockers.append("v1398_extra_keys_nonzero")

    input_authorities = v1410_contract.get("input_authorities") or {}
    field_bindings = v1410_contract.get("field_bindings") or {}
    request_schema = copy.deepcopy(v1410_contract.get("request_schema"))

    forecast_path_raw = input_authorities.get("forecast", {}).get("path")
    opportunity_path_raw = input_authorities.get("opportunity", {}).get("path")
    physical_path_raw = (
        input_authorities.get("physical_forecast_sidecar", {}).get("path")
    )

    forecast_binding = field_bindings.get("forecast")
    physical_binding = field_bindings.get("physical_forecast_sidecar")

    if not forecast_path_raw:
        blockers.append("v1410_forecast_path_missing")
    if not opportunity_path_raw:
        blockers.append("v1410_opportunity_path_missing")
    if not physical_path_raw:
        blockers.append("v1410_physical_path_missing")
    if not isinstance(forecast_binding, dict):
        blockers.append("v1410_forecast_binding_missing")
    if not isinstance(physical_binding, dict):
        blockers.append("v1410_physical_binding_missing")
    if not isinstance(request_schema, dict):
        blockers.append("v1410_request_schema_missing")

    if blockers:
        return blocked_result(repo, blockers)

    forecast_path = Path(forecast_path_raw).resolve()
    opportunity_path = Path(opportunity_path_raw).resolve()
    physical_path = Path(physical_path_raw).resolve()

    for label, path in (
        ("forecast", forecast_path),
        ("opportunity", opportunity_path),
        ("physical", physical_path),
    ):
        if not path.is_file():
            blockers.append(f"{label}_authority_missing:{path}")

    if blockers:
        return blocked_result(repo, blockers)

    before = {
        "forecast": snapshot(forecast_path),
        "opportunity": snapshot(opportunity_path),
        "physical": snapshot(physical_path),
    }

    forecast_rows = load_jsonl(forecast_path)
    opportunity_rows = load_jsonl(opportunity_path)
    physical_rows = load_jsonl(physical_path)

    forecast = derive_surface(forecast_rows, forecast_binding)
    opportunity = derive_surface(
        opportunity_rows,
        EXPECTED_OPPORTUNITY_BINDING,
    )
    physical = derive_surface(physical_rows, physical_binding)

    blockers.extend(validate_surface("forecast", forecast))
    blockers.extend(validate_surface("opportunity", opportunity))
    blockers.extend(validate_surface("physical", physical))

    if forecast["keys"] != opportunity["keys"]:
        blockers.append(
            "forecast_opportunity_keysets_not_equal:"
            f"missing_opp={len(forecast['keys'] - opportunity['keys'])}:"
            f"extra_opp={len(opportunity['keys'] - forecast['keys'])}"
        )

    if forecast["keys"] != physical["keys"]:
        blockers.append(
            "forecast_physical_keysets_not_equal:"
            f"missing_physical={len(forecast['keys'] - physical['keys'])}:"
            f"extra_physical={len(physical['keys'] - forecast['keys'])}"
        )

    if forecast["request_identities"] != opportunity["request_identities"]:
        blockers.append("forecast_opportunity_request_identities_not_equal")
    if forecast["request_identities"] != physical["request_identities"]:
        blockers.append("forecast_physical_request_identities_not_equal")

    physical_check = validate_physical(physical_rows)
    expected_zero_counts = {
        field: EXPECTED_HORIZON_ROWS
        for field in PHYSICAL_FIELDS
    }

    if physical_check["zero_counts"] != expected_zero_counts:
        blockers.append(
            "physical_zero_counts_mismatch:"
            + str(physical_check["zero_counts"])
        )
    if physical_check["bad_value_count"] != 0:
        blockers.append(
            f"physical_bad_value_count:{physical_check['bad_value_count']}"
        )
    if physical_check["policy_mode_counts"] != {
        "ZERO_CHANGE_FALLBACK": EXPECTED_HORIZON_ROWS
    }:
        blockers.append(
            "physical_policy_mode_counts_mismatch:"
            + str(physical_check["policy_mode_counts"])
        )

    after = {
        "forecast": snapshot(forecast_path),
        "opportunity": snapshot(opportunity_path),
        "physical": snapshot(physical_path),
    }

    for key in before:
        if before[key] != after[key]:
            blockers.append(f"{key}_changed_during_v1412")

    ready = not blockers

    contract = {
        "artifact_type":
            "signalforge_bounded_forecast_opportunity_construction_search_request_contract",
        "runtime_version": VERSION,
        "status": "BOUND_ACCEPTED" if ready else "BLOCKED",
        "decision": (
            "BOUNDED_FORECAST_OPPORTUNITY_CONSTRUCTION_SEARCH_REQUEST_CONTRACT_EXACTLY_REBOUND_ACCEPTED"
            if ready
            else "BOUNDED_CONSTRUCTION_SEARCH_REQUEST_CONTRACT_EXACT_REBIND_BLOCKED"
        ),
        "decision_date": DECISION_DATE,
        "reconciliation": {
            "supersedes_blocked_v1410_binding_attempt": True,
            "v1410_failure_class":
                "GENERIC_OPPORTUNITY_FIELD_BINDER_AMBIGUITY",
            "v1411_exact_opportunity_binding":
                EXPECTED_OPPORTUNITY_BINDING,
            "request_contract_semantics_changed": False,
            "request_cardinality_changed": False,
        },
        "search_request_cardinality": {
            "unit": "SYMBOL_DECISION_DATE",
            "request_count": EXPECTED_REQUESTS,
            "horizon_rows_per_request": 5,
            "total_horizon_rows": EXPECTED_HORIZON_ROWS,
            "required_horizons_days": EXPECTED_HORIZONS,
            "full_horizon_bundle_required": True,
        },
        "input_authorities": {
            "forecast": after["forecast"],
            "opportunity": after["opportunity"],
            "physical_forecast_sidecar": after["physical"],
        },
        "input_roles": {
            "forecast": "QUANTITATIVE_AUTHORITY",
            "opportunity": "CHARACTERIZATION_CONTEXT",
            "physical_forecast_sidecar": "PHYSICAL_FORECAST_SURFACE",
        },
        "field_bindings": {
            "forecast": forecast_binding,
            "opportunity": EXPECTED_OPPORTUNITY_BINDING,
            "physical_forecast_sidecar": physical_binding,
        },
        "join_validation": {
            "forecast_keys": forecast["unique_key_count"],
            "opportunity_keys": opportunity["unique_key_count"],
            "physical_keys": physical["unique_key_count"],
            "all_three_horizon_keysets_equal":
                forecast["keys"] == opportunity["keys"] == physical["keys"],
            "request_identity_count": len(forecast["request_identities"]),
            "all_three_request_identity_sets_equal":
                forecast["request_identities"]
                == opportunity["request_identities"]
                == physical["request_identities"],
            "incomplete_request_count": 0,
        },
        "physical_forecast_validation": {
            "mode": "SEPARATE_ADDITIVE_SURFACE",
            "zero_change_fallback": True,
            "zero_counts": physical_check["zero_counts"],
            "policy_mode_counts": physical_check["policy_mode_counts"],
        },
        "request_schema": request_schema,
        "governance": {
            "strategy_family_eligibility_authority": False,
            "strategy_family_selection_authority": False,
            "historical_expectancy_primary_live_ranker": False,
            "historical_expectancy_positive_negative_filter": False,
            "full_cartesian_structure_materialization": False,
            "candidate_generation":
                "LAZY_OR_STREAMING_BOUNDED_GENERATION",
            "hard_search_caps_status":
                "MUST_BE_DECLARED_AND_ACCEPTED_BEFORE_CANDIDATE_EXECUTION",
            "option_contract_universe_binding_status":
                "SEPARATE_REQUIRED_GATE_BEFORE_CANDIDATE_ENUMERATION",
        },
        "execution_state": {
            "contract_binding": ready,
            "request_materialization": False,
            "option_contract_universe_binding": False,
            "structure_enumeration": False,
            "candidate_generation": False,
            "forecast_conditioned_valuation": False,
        },
        "preservation": {
            "forecast_mutation": False,
            "opportunity_mutation": False,
            "physical_sidecar_mutation": False,
            "workflow_mutation": False,
        },
        "disk_governance": disk,
        "evidence": {
            "v1411": {
                "path": str(paths["v1411"].resolve()),
                "sha256": sha256_file(paths["v1411"]),
            },
            "v1410_blocked_contract": {
                "path": str(paths["v1410_contract"].resolve()),
                "sha256": sha256_file(paths["v1410_contract"]),
            },
            "v1409_handoff_closure": {
                "path": str(paths["v1409"].resolve()),
                "sha256": sha256_file(paths["v1409"]),
            },
        },
        "next_gate": (
            "MATERIALIZE_193_FORECAST_OPPORTUNITY_CONSTRUCTION_SEARCH_REQUEST_ENVELOPES"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1412_BLOCKERS"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    contract_path = (
        out_dir
        / "bounded_forecast_opportunity_construction_search_request_contract_v1412.json"
    )
    write_json(contract_path, contract)

    result = {
        "artifact_type":
            "signalforge_bounded_construction_search_request_contract_exact_rebind",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": contract["decision"],
        "v1410_failure_class":
            "GENERIC_OPPORTUNITY_FIELD_BINDER_AMBIGUITY",
        "opportunity_binding": EXPECTED_OPPORTUNITY_BINDING,
        "forecast_horizon_rows": forecast["unique_key_count"],
        "opportunity_horizon_rows": opportunity["unique_key_count"],
        "physical_horizon_rows": physical["unique_key_count"],
        "all_horizon_keysets_equal":
            forecast["keys"] == opportunity["keys"] == physical["keys"],
        "symbol_count": forecast["symbol_count"],
        "request_count": forecast["request_count"],
        "horizons_per_request": 5,
        "required_horizons": EXPECTED_HORIZONS,
        "incomplete_request_count": max(
            len(forecast["incomplete_requests"]),
            len(opportunity["incomplete_requests"]),
            len(physical["incomplete_requests"]),
        ),
        "request_unit": "SYMBOL_DECISION_DATE",
        "request_contract_semantics_changed": False,
        "strategy_family_eligibility_authority": False,
        "strategy_family_selection_authority": False,
        "historical_expectancy_primary_live_ranker": False,
        "full_cartesian_structure_materialization": False,
        "hard_search_caps_status":
            "MUST_BE_DECLARED_AND_ACCEPTED_BEFORE_CANDIDATE_EXECUTION",
        "option_contract_universe_binding_status":
            "SEPARATE_REQUIRED_GATE_BEFORE_CANDIDATE_ENUMERATION",
        "request_materialization": False,
        "structure_enumeration": False,
        "forecast_mutation": False,
        "opportunity_mutation": False,
        "physical_sidecar_mutation": False,
        "workflow_mutation": False,
        "disk_free_gib": disk["disk_free_gib"],
        "post_reserve_free_gib": disk["post_reserve_free_gib"],
        "contract": str(contract_path),
        "contract_sha256": sha256_file(contract_path),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": contract["next_gate"],
    }

    result_path = (
        out_dir
        / "bounded_construction_search_request_contract_exact_rebind_v1412.json"
    )
    write_json(result_path, result)

    print(
        "--- Bounded Construction/Search request contract exact rebind "
        "v1.0.412 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(
        f"v1410_failure_class:              "
        f"{result['v1410_failure_class']}"
    )
    print(f"opportunity_binding:              {EXPECTED_OPPORTUNITY_BINDING}")
    print(f"forecast_horizon_rows:            {forecast['unique_key_count']}")
    print(f"opportunity_horizon_rows:         {opportunity['unique_key_count']}")
    print(f"physical_horizon_rows:            {physical['unique_key_count']}")
    print(
        "all_horizon_keysets_equal:        "
        f"{result['all_horizon_keysets_equal']}"
    )
    print(f"symbol_count:                     {forecast['symbol_count']}")
    print(f"request_count:                    {forecast['request_count']}")
    print("horizons_per_request:             5")
    print(f"required_horizons:                {EXPECTED_HORIZONS}")
    print(
        f"incomplete_request_count:         "
        f"{result['incomplete_request_count']}"
    )
    print("request_unit:                     SYMBOL_DECISION_DATE")
    print("request_contract_semantics_changed:False")
    print("strategy_family_eligibility_authority:False")
    print("strategy_family_selection_authority:False")
    print("historical_expectancy_primary_live_ranker:False")
    print("full_cartesian_structure_materialization:False")
    print(
        "hard_search_caps_status:          "
        "MUST_BE_DECLARED_AND_ACCEPTED_BEFORE_CANDIDATE_EXECUTION"
    )
    print(
        "option_contract_universe_binding_status:"
        "SEPARATE_REQUIRED_GATE_BEFORE_CANDIDATE_ENUMERATION"
    )
    print("request_materialization:          False")
    print("structure_enumeration:            False")
    print("forecast_mutation:                False")
    print("opportunity_mutation:             False")
    print("physical_sidecar_mutation:        False")
    print("workflow_mutation:                False")
    print(f"disk_free_gib:                    {disk['disk_free_gib']}")
    print(f"post_reserve_free_gib:            {disk['post_reserve_free_gib']}")
    print(f"blocker_count:                     {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"contract:                          {contract_path}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
