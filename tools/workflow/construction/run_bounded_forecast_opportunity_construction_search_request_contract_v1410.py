
from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.410"

V1409_REL = Path(
    "artifacts/current_run/"
    "05_forecast_opportunity_handoff_workflow_closure_v1409/"
    "forecast_opportunity_handoff_workflow_closure_v1409.json"
)

V1408_REL = Path(
    "artifacts/current_run/"
    "05_closed_forecast_existing_opportunity_handoff_revalidation_v1408/"
    "closed_forecast_existing_opportunity_handoff_revalidation_result_v1408.json"
)

V1398_REL = Path(
    "artifacts/current_run/"
    "04_forecast_2026_08_27_physical_output_sidecar_validation_v1398/"
    "forecast_2026_08_27_physical_output_sidecar_validation_v1398.json"
)

OPPORTUNITY_REL = Path(
    "artifacts/current_run/03_opportunity/"
    "signalforge_forecast_native_opportunity_v1519.jsonl"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "06_bounded_forecast_opportunity_construction_search_request_contract_v1410"
)

DECISION_DATE = "2026-08-27"
EXPECTED_SYMBOLS = 193
EXPECTED_HORIZONS = [5, 10, 20, 40, 60]
EXPECTED_HORIZON_ROWS = EXPECTED_SYMBOLS * len(EXPECTED_HORIZONS)
EXPECTED_REQUEST_COUNT = EXPECTED_SYMBOLS

HARD_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0

PHYSICAL_FIELDS = (
    "atm_iv_change",
    "skew_25delta_iv_change",
    "atm_term_slope_change",
)

FORBIDDEN_LIVE_AUTHORITIES = (
    "strategy_family_eligibility",
    "strategy_family_selection",
    "historical_expectancy_primary_ranker",
    "historical_expectancy_positive_negative_filter",
    "full_cartesian_structure_materialization",
)

FORECAST_ROLE = "QUANTITATIVE_AUTHORITY"
OPPORTUNITY_ROLE = "CHARACTERIZATION_CONTEXT"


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
    post_reserve_gib = free_gib - RESERVE_GIB
    return {
        "disk_free_gib": round(free_gib, 3),
        "hard_floor_gib": HARD_FLOOR_GIB,
        "reserve_gib": RESERVE_GIB,
        "post_reserve_free_gib": round(post_reserve_gib, 3),
        "is_ready": post_reserve_gib >= HARD_FLOOR_GIB,
    }


def get_nested(row: dict[str, Any], dotted: str) -> Any:
    cur: Any = row
    for part in dotted.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def bind_field(
    row: dict[str, Any],
    candidates: tuple[str, ...],
    expected: str,
) -> str | None:
    hits = []

    def walk(obj: Any, prefix: tuple[str, ...] = ()):
        if isinstance(obj, dict):
            for key, value in obj.items():
                path = prefix + (key,)
                if key in candidates:
                    if expected == "str" and isinstance(value, str):
                        hits.append(".".join(path))
                    elif expected == "int":
                        try:
                            int(value)
                            hits.append(".".join(path))
                        except Exception:
                            pass
                if isinstance(value, dict) and len(prefix) < 2:
                    walk(value, path)

    walk(row)

    unique = sorted(set(hits))
    return unique[0] if len(unique) == 1 else None


def scan_jsonl(
    path: Path,
    *,
    mode: str,
) -> dict[str, Any]:
    rows = 0
    malformed = 0
    first_row = None
    binding = None
    keys = {}
    duplicate_keys = 0
    symbols = set()
    horizons = set()
    per_symbol_horizons = defaultdict(set)
    per_symbol_rows = Counter()

    with path.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line_number, line in enumerate(fh, 1):
            raw = line.strip()
            if not raw:
                continue

            try:
                row = json.loads(raw)
            except Exception:
                malformed += 1
                continue

            if not isinstance(row, dict):
                malformed += 1
                continue

            rows += 1

            if first_row is None:
                first_row = row

            if binding is None:
                binding = {
                    "symbol_path": bind_field(
                        row,
                        ("symbol", "ticker", "underlying"),
                        "str",
                    ),
                    "decision_date_path": bind_field(
                        row,
                        ("decision_date", "date", "as_of_date"),
                        "str",
                    ),
                    "horizon_path": bind_field(
                        row,
                        ("horizon_days", "horizon", "forecast_horizon"),
                        "int",
                    ),
                }

                if not all(binding.values()):
                    binding = None

            if binding is None:
                continue

            symbol = get_nested(row, binding["symbol_path"])
            decision_date = get_nested(
                row,
                binding["decision_date_path"],
            )
            horizon = get_nested(row, binding["horizon_path"])

            if not isinstance(symbol, str) or not symbol:
                continue
            if not isinstance(decision_date, str):
                continue

            decision_date = decision_date[:10]
            if decision_date != DECISION_DATE:
                continue

            try:
                horizon = int(horizon)
            except Exception:
                continue

            key = (symbol, decision_date, horizon)

            if key in keys:
                duplicate_keys += 1
            else:
                keys[key] = {
                    "line_number": line_number,
                }

            symbols.add(symbol)
            horizons.add(horizon)
            per_symbol_horizons[symbol].add(horizon)
            per_symbol_rows[symbol] += 1

    complete_symbols = sorted(
        symbol
        for symbol, hs in per_symbol_horizons.items()
        if sorted(hs) == EXPECTED_HORIZONS
    )
    incomplete_symbols = sorted(
        symbol
        for symbol, hs in per_symbol_horizons.items()
        if sorted(hs) != EXPECTED_HORIZONS
    )

    return {
        "mode": mode,
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "size_bytes": path.stat().st_size,
        "all_rows": rows,
        "malformed_rows": malformed,
        "binding": binding,
        "current_date_unique_key_count": len(keys),
        "duplicate_key_count": duplicate_keys,
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "complete_symbol_count": len(complete_symbols),
        "incomplete_symbol_count": len(incomplete_symbols),
        "incomplete_symbols": incomplete_symbols[:50],
        "per_symbol_row_count_values": sorted(set(per_symbol_rows.values())),
        "keys": keys,
        "sample_row": first_row,
    }


def validate_physical_sidecar(path: Path) -> dict[str, Any]:
    scan = scan_jsonl(path, mode="physical_sidecar")

    zero_counts = Counter()
    bad_values = []
    policy_modes = Counter()

    with path.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line_number, line in enumerate(fh, 1):
            raw = line.strip()
            if not raw:
                continue

            row = json.loads(raw)
            if not isinstance(row, dict):
                continue

            decision_date = str(row.get("decision_date", ""))[:10]
            if decision_date != DECISION_DATE:
                continue

            physical = row.get("physical_forecast")
            if isinstance(physical, dict):
                for field in PHYSICAL_FIELDS:
                    value = physical.get(field)
                    try:
                        numeric = float(value)
                    except Exception:
                        numeric = math.nan

                    if math.isfinite(numeric) and numeric == 0.0:
                        zero_counts[field] += 1
                    else:
                        bad_values.append({
                            "line": line_number,
                            "field": field,
                            "value": value,
                        })

            policy = row.get("physical_forecast_policy")
            if isinstance(policy, dict):
                policy_modes[str(policy.get("mode"))] += 1

    scan["physical_zero_counts"] = dict(zero_counts)
    scan["physical_bad_value_count"] = len(bad_values)
    scan["physical_bad_value_samples"] = bad_values[:20]
    scan["policy_mode_counts"] = dict(policy_modes)
    return scan


def schema_descriptor() -> dict[str, Any]:
    return {
        "contract_name":
            "signalforge_bounded_construction_search_request",
        "contract_version":
            "1.0",
        "request_cardinality":
            "ONE_REQUEST_PER_SYMBOL_DECISION_DATE",
        "request_count_for_2026_08_27":
            EXPECTED_REQUEST_COUNT,
        "identity": {
            "symbol":
                "string",
            "decision_date":
                "YYYY-MM-DD",
        },
        "horizon_bundle": {
            "required_horizons_days":
                EXPECTED_HORIZONS,
            "required_horizon_count_per_request":
                len(EXPECTED_HORIZONS),
            "ordering":
                "ASCENDING_HORIZON_DAYS",
            "each_horizon_requires": [
                "forecast_reference",
                "opportunity_reference",
                "physical_forecast_reference",
            ],
        },
        "forecast_input": {
            "role":
                FORECAST_ROLE,
            "authority":
                "closed_frozen_v1.4.8_current_forecast",
            "physical_surface":
                "separate_additive_sidecar",
            "descriptor_semantics_preserved": [
                "forecast.implied_volatility_change",
                "forecast.skew_forecast",
                "forecast.term_structure_forecast",
            ],
            "physical_fields": list(PHYSICAL_FIELDS),
        },
        "opportunity_input": {
            "role":
                OPPORTUNITY_ROLE,
            "authority":
                "existing_forecast_native_opportunity_v1.5.19",
            "may_contextualize_search":
                True,
            "may_gate_strategy_family":
                False,
            "may_select_strategy":
                False,
            "may_construct_structure":
                False,
        },
        "construction_search_policy": {
            "search_type":
                "BOUNDED_FORECAST_CONDITIONED_SEARCH",
            "full_cartesian_materialization":
                False,
            "strategy_family_eligibility_prefilter":
                False,
            "historical_expectancy_primary_live_ranker":
                False,
            "historical_expectancy_positive_negative_filter":
                False,
            "historical_expectancy_allowed_roles": [
                "calibration",
                "validation",
                "priors",
                "shrinkage",
                "historical_evidence",
                "residual_diagnostics",
            ],
            "repricing":
                "INTERNAL_TO_CONSTRUCTION_SEARCH",
            "candidate_generation":
                "LAZY_OR_STREAMING_BOUNDED_GENERATION",
            "hard_search_caps":
                "MUST_BE_DECLARED_AND_ACCEPTED_BEFORE_EXECUTION",
            "option_contract_universe_binding":
                "SEPARATE_REQUIRED_GATE_BEFORE_CANDIDATE_ENUMERATION",
        },
        "downstream_contract": {
            "construction_output":
                "BOUNDED_RULE_COMPLIANT_STRUCTURE_CANDIDATES",
            "next":
                "FORECAST_CONDITIONED_VALUATION",
            "execution_fill_after_theoretical_valuation":
                True,
        },
        "prohibited_live_authorities": list(
            FORBIDDEN_LIVE_AUTHORITIES
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    disk = disk_check(repo)

    if not disk["is_ready"]:
        raise RuntimeError(
            "disk governance blocked v1410: "
            f"free={disk['disk_free_gib']} GiB, "
            f"post_reserve={disk['post_reserve_free_gib']} GiB, "
            f"hard_floor={HARD_FLOOR_GIB} GiB"
        )

    v1409_path = repo / V1409_REL
    v1408_path = repo / V1408_REL
    v1398_path = repo / V1398_REL
    opportunity_path = repo / OPPORTUNITY_REL

    for label, path in (
        ("v1409 handoff closure", v1409_path),
        ("v1408 handoff acceptance", v1408_path),
        ("v1398 physical sidecar validation", v1398_path),
        ("Opportunity authority", opportunity_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1409 = read_json(v1409_path)
    v1408 = read_json(v1408_path)
    v1398 = read_json(v1398_path)

    blockers = []

    if v1409.get("is_ready") is not True:
        blockers.append("v1409_not_ready")
    if v1409.get("decision") != (
        "FORECAST_TO_OPPORTUNITY_HANDOFF_DOCUMENTED_COMPLETE_ACCEPTED"
    ):
        blockers.append("v1409_decision_mismatch")
    if v1409.get("handoff_status") != "COMPLETE_ACCEPTED":
        blockers.append("v1409_handoff_not_complete_accepted")
    if v1409.get("blocker_count") != 0:
        blockers.append("v1409_has_blockers")

    if v1408.get("is_ready") is not True:
        blockers.append("v1408_not_ready")
    if v1408.get("decision") != (
        "CLOSED_FORECAST_EXISTING_OPPORTUNITY_HANDOFF_COMPATIBLE_REUSE_ACCEPTED"
    ):
        blockers.append("v1408_decision_mismatch")
    if v1408.get("opportunity_rebuild_required") is not False:
        blockers.append("v1408_opportunity_rebuild_required_not_false")

    for key in (
        "strategy_family_eligibility_authority",
        "strategy_family_selection_authority",
        "construction_authority",
    ):
        if v1408.get(key) is not False:
            blockers.append(f"v1408_{key}_not_false")

    if v1398.get("is_ready") is not True:
        blockers.append("v1398_not_ready")
    if v1398.get("matched_join_keys") != EXPECTED_HORIZON_ROWS:
        blockers.append("v1398_join_keys_not_965")
    if v1398.get("missing_join_keys") != 0:
        blockers.append("v1398_missing_keys_nonzero")
    if v1398.get("extra_join_keys") != 0:
        blockers.append("v1398_extra_keys_nonzero")

    forecast_path = Path(v1398["source_forecast"]).resolve()
    physical_sidecar_path = Path(v1398["physical_sidecar"]).resolve()

    for label, path in (
        ("closed Forecast authority", forecast_path),
        ("closed physical Forecast sidecar", physical_sidecar_path),
    ):
        if not path.is_file():
            blockers.append(f"{label}_missing:{path}")

    if blockers:
        raise RuntimeError(
            "v1410 preflight blocked: " + "; ".join(blockers)
        )

    forecast_before = snapshot(forecast_path)
    physical_before = snapshot(physical_sidecar_path)
    opportunity_before = snapshot(opportunity_path)

    forecast = scan_jsonl(
        forecast_path,
        mode="forecast",
    )
    opportunity = scan_jsonl(
        opportunity_path,
        mode="opportunity",
    )
    physical = validate_physical_sidecar(
        physical_sidecar_path,
    )

    blockers = []

    for label, rec in (
        ("forecast", forecast),
        ("opportunity", opportunity),
        ("physical_sidecar", physical),
    ):
        if rec["binding"] is None:
            blockers.append(f"{label}_join_binding_failed")
        if rec["malformed_rows"] != 0:
            blockers.append(
                f"{label}_malformed_rows:{rec['malformed_rows']}"
            )
        if rec["current_date_unique_key_count"] != EXPECTED_HORIZON_ROWS:
            blockers.append(
                f"{label}_unique_key_count_mismatch:"
                f"{rec['current_date_unique_key_count']}"
            )
        if rec["duplicate_key_count"] != 0:
            blockers.append(
                f"{label}_duplicate_key_count:"
                f"{rec['duplicate_key_count']}"
            )
        if rec["symbol_count"] != EXPECTED_SYMBOLS:
            blockers.append(
                f"{label}_symbol_count_mismatch:{rec['symbol_count']}"
            )
        if rec["horizons"] != EXPECTED_HORIZONS:
            blockers.append(
                f"{label}_horizon_mismatch:{rec['horizons']}"
            )
        if rec["complete_symbol_count"] != EXPECTED_SYMBOLS:
            blockers.append(
                f"{label}_complete_symbol_count_mismatch:"
                f"{rec['complete_symbol_count']}"
            )
        if rec["incomplete_symbol_count"] != 0:
            blockers.append(
                f"{label}_incomplete_symbol_count:"
                f"{rec['incomplete_symbol_count']}"
            )

    forecast_keys = set(forecast["keys"])
    opportunity_keys = set(opportunity["keys"])
    physical_keys = set(physical["keys"])

    if forecast_keys != opportunity_keys:
        blockers.append(
            "forecast_opportunity_keysets_not_equal:"
            f"missing_opp={len(forecast_keys - opportunity_keys)}:"
            f"extra_opp={len(opportunity_keys - forecast_keys)}"
        )

    if forecast_keys != physical_keys:
        blockers.append(
            "forecast_physical_keysets_not_equal:"
            f"missing_physical={len(forecast_keys - physical_keys)}:"
            f"extra_physical={len(physical_keys - forecast_keys)}"
        )

    expected_zero_counts = {
        field: EXPECTED_HORIZON_ROWS
        for field in PHYSICAL_FIELDS
    }

    if physical["physical_zero_counts"] != expected_zero_counts:
        blockers.append(
            "physical_zero_counts_mismatch:"
            + str(physical["physical_zero_counts"])
        )

    if physical["physical_bad_value_count"] != 0:
        blockers.append(
            f"physical_bad_values:{physical['physical_bad_value_count']}"
        )

    if physical["policy_mode_counts"] != {
        "ZERO_CHANGE_FALLBACK": EXPECTED_HORIZON_ROWS
    }:
        blockers.append(
            "physical_policy_mode_counts_mismatch:"
            + str(physical["policy_mode_counts"])
        )

    # Collapse the 965 horizon keys into 193 symbol/date request identities.
    request_identities = defaultdict(set)

    for symbol, decision_date, horizon in sorted(forecast_keys):
        request_identities[(symbol, decision_date)].add(horizon)

    incomplete_request_identities = sorted(
        (
            symbol,
            decision_date,
            sorted(horizons),
        )
        for (symbol, decision_date), horizons
        in request_identities.items()
        if sorted(horizons) != EXPECTED_HORIZONS
    )

    if len(request_identities) != EXPECTED_REQUEST_COUNT:
        blockers.append(
            f"request_identity_count_mismatch:{len(request_identities)}"
        )

    if incomplete_request_identities:
        blockers.append(
            "incomplete_request_horizon_bundles:"
            + str(incomplete_request_identities[:20])
        )

    # Preserve all inputs.
    forecast_after = snapshot(forecast_path)
    physical_after = snapshot(physical_sidecar_path)
    opportunity_after = snapshot(opportunity_path)

    if forecast_before != forecast_after:
        blockers.append("forecast_changed_during_v1410")
    if physical_before != physical_after:
        blockers.append("physical_sidecar_changed_during_v1410")
    if opportunity_before != opportunity_after:
        blockers.append("opportunity_changed_during_v1410")

    ready = not blockers

    contract = {
        "artifact_type":
            "signalforge_bounded_forecast_opportunity_construction_search_request_contract",
        "runtime_version":
            VERSION,
        "status":
            "BOUND_ACCEPTED" if ready else "BLOCKED",
        "decision_date":
            DECISION_DATE,
        "search_request_cardinality": {
            "unit":
                "SYMBOL_DECISION_DATE",
            "request_count":
                len(request_identities),
            "horizon_rows_per_request":
                len(EXPECTED_HORIZONS),
            "total_horizon_rows":
                EXPECTED_HORIZON_ROWS,
            "required_horizons_days":
                EXPECTED_HORIZONS,
            "rationale":
                "Construction/Search consumes the full forward path for a symbol "
                "as one bounded request rather than treating each horizon as an "
                "independent construction search.",
        },
        "input_authorities": {
            "forecast": forecast_before,
            "physical_forecast_sidecar": physical_before,
            "opportunity": opportunity_before,
        },
        "input_roles": {
            "forecast":
                FORECAST_ROLE,
            "physical_forecast_sidecar":
                "PHYSICAL_FORECAST_SURFACE",
            "opportunity":
                OPPORTUNITY_ROLE,
        },
        "join_contract": {
            "horizon_key":
                ["symbol", "decision_date", "horizon_days"],
            "forecast_key_count":
                len(forecast_keys),
            "opportunity_key_count":
                len(opportunity_keys),
            "physical_key_count":
                len(physical_keys),
            "all_three_keysets_exactly_equal":
                forecast_keys == opportunity_keys == physical_keys,
            "request_identity_key":
                ["symbol", "decision_date"],
            "request_identity_count":
                len(request_identities),
            "full_horizon_bundle_per_request":
                not incomplete_request_identities,
        },
        "field_bindings": {
            "forecast":
                forecast["binding"],
            "opportunity":
                opportunity["binding"],
            "physical_forecast_sidecar":
                physical["binding"],
        },
        "request_schema":
            schema_descriptor(),
        "governance": {
            "strategy_family_eligibility_authority":
                False,
            "strategy_family_selection_authority":
                False,
            "historical_expectancy_primary_live_ranker":
                False,
            "historical_expectancy_positive_negative_filter":
                False,
            "full_cartesian_structure_materialization":
                False,
            "forecast_mutation":
                False,
            "opportunity_mutation":
                False,
            "physical_forecast_sidecar_mutation":
                False,
            "workflow_mutation":
                False,
        },
        "execution_policy": {
            "contract_binding_only":
                True,
            "request_materialization":
                False,
            "option_contract_universe_binding":
                False,
            "structure_enumeration":
                False,
            "candidate_generation":
                False,
            "forecast_conditioned_valuation":
                False,
        },
        "disk_governance":
            disk,
        "next_gate":
            "MATERIALIZE_193_FORECAST_OPPORTUNITY_CONSTRUCTION_SEARCH_REQUEST_ENVELOPES",
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    contract_path = (
        out_dir
        / "bounded_forecast_opportunity_construction_search_request_contract_v1410.json"
    )
    write_json(contract_path, contract)

    result = {
        "artifact_type":
            "signalforge_bounded_forecast_opportunity_construction_search_request_contract_binding",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "BOUNDED_FORECAST_OPPORTUNITY_CONSTRUCTION_SEARCH_REQUEST_CONTRACT_BOUND_ACCEPTED"
            if ready
            else "BOUNDED_CONSTRUCTION_SEARCH_REQUEST_CONTRACT_BINDING_BLOCKED"
        ),
        "decision_date":
            DECISION_DATE,
        "forecast_horizon_rows":
            forecast["current_date_unique_key_count"],
        "opportunity_horizon_rows":
            opportunity["current_date_unique_key_count"],
        "physical_horizon_rows":
            physical["current_date_unique_key_count"],
        "all_horizon_keysets_equal":
            forecast_keys == opportunity_keys == physical_keys,
        "symbol_count":
            len(request_identities),
        "request_count":
            len(request_identities),
        "horizons_per_request":
            len(EXPECTED_HORIZONS),
        "required_horizons":
            EXPECTED_HORIZONS,
        "incomplete_request_count":
            len(incomplete_request_identities),
        "request_unit":
            "SYMBOL_DECISION_DATE",
        "forecast_role":
            FORECAST_ROLE,
        "opportunity_role":
            OPPORTUNITY_ROLE,
        "physical_forecast_mode":
            "SEPARATE_ADDITIVE_SURFACE",
        "strategy_family_eligibility_authority":
            False,
        "historical_expectancy_primary_live_ranker":
            False,
        "full_cartesian_structure_materialization":
            False,
        "hard_search_caps_status":
            "MUST_BE_DECLARED_AND_ACCEPTED_BEFORE_EXECUTION",
        "option_contract_universe_binding_status":
            "SEPARATE_REQUIRED_GATE_BEFORE_CANDIDATE_ENUMERATION",
        "request_materialization":
            False,
        "structure_enumeration":
            False,
        "forecast_mutation":
            False,
        "opportunity_mutation":
            False,
        "physical_sidecar_mutation":
            False,
        "workflow_mutation":
            False,
        "disk_free_gib":
            disk["disk_free_gib"],
        "post_reserve_free_gib":
            disk["post_reserve_free_gib"],
        "contract":
            str(contract_path),
        "contract_sha256":
            sha256_file(contract_path),
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "MATERIALIZE_193_FORECAST_OPPORTUNITY_CONSTRUCTION_SEARCH_REQUEST_ENVELOPES"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1410_BLOCKERS"
        ),
    }

    result_path = (
        out_dir
        / "bounded_forecast_opportunity_construction_search_request_contract_binding_v1410.json"
    )
    write_json(result_path, result)

    print(
        "--- Bounded Forecast + Opportunity -> Construction/Search "
        "request contract v1.0.410 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"decision_date:                    {DECISION_DATE}")
    print(f"forecast_horizon_rows:            {result['forecast_horizon_rows']}")
    print(f"opportunity_horizon_rows:         {result['opportunity_horizon_rows']}")
    print(f"physical_horizon_rows:            {result['physical_horizon_rows']}")
    print(f"all_horizon_keysets_equal:        {result['all_horizon_keysets_equal']}")
    print(f"symbol_count:                     {result['symbol_count']}")
    print(f"request_count:                    {result['request_count']}")
    print(f"horizons_per_request:             {result['horizons_per_request']}")
    print(f"required_horizons:                {result['required_horizons']}")
    print(f"incomplete_request_count:         {result['incomplete_request_count']}")
    print(f"request_unit:                     {result['request_unit']}")
    print(f"forecast_role:                    {FORECAST_ROLE}")
    print(f"opportunity_role:                 {OPPORTUNITY_ROLE}")
    print("physical_forecast_mode:           SEPARATE_ADDITIVE_SURFACE")
    print("strategy_family_eligibility_authority:False")
    print("historical_expectancy_primary_live_ranker:False")
    print("full_cartesian_structure_materialization:False")
    print(
        "hard_search_caps_status:          "
        "MUST_BE_DECLARED_AND_ACCEPTED_BEFORE_EXECUTION"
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
