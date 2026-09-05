
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any

VERSION = "1.0.422"

V1421_REL = Path(
    "artifacts/current_run/"
    "06_bind_full_v1120_contract_universe_to_193_requests_v1421/"
    "bind_full_v1120_contract_universe_to_193_requests_result_v1421.json"
)
V1421_BINDING_REL = Path(
    "artifacts/current_run/"
    "06_bind_full_v1120_contract_universe_to_193_requests_v1421/"
    "full_v1120_contract_universe_binding_v1421.json"
)
V1413_REL = Path(
    "artifacts/current_run/"
    "06_materialize_193_construction_search_request_envelopes_v1413/"
    "materialize_193_construction_search_request_envelopes_result_v1413.json"
)
CHAIN_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "06_profile_full_v1120_and_bind_search_dimensions_v1422"
)

DECISION_DATE = "2026-08-27"
EXPECTED_ROWS = 168416
EXPECTED_SYMBOLS = 193
EXPECTED_REQUESTS = 193
HORIZONS = [5, 10, 20, 40, 60]

STRUCTURAL_ALIASES = {
    "symbol": ("symbol", "underlying_symbol"),
    "decision_date": ("decision_date", "observation_date", "quote_date"),
    "expiration": ("expiration", "expiration_date"),
    "right": ("right", "option_type"),
    "strike": ("strike",),
}

SPOT_ALIASES = (
    "underlying_price",
    "underlying_last",
    "underlying_close",
    "underlying_mark",
    "underlying_mid",
    "spot",
    "spot_price",
    "stock_price",
)

CAPABILITY_ALIASES = {
    "bid": ("bid", "bid_price"),
    "ask": ("ask", "ask_price"),
    "mid": ("mid", "mark", "mid_price", "mark_price"),
    "iv": ("iv", "implied_volatility", "implied_vol"),
    "delta": ("delta",),
    "gamma": ("gamma",),
    "theta": ("theta",),
    "vega": ("vega",),
    "open_interest": ("open_interest", "oi"),
    "volume": ("volume",),
}

FORECAST_FIELDS = (
    "probability_up",
    "expected_return",
    "expected_absolute_move",
    "realized_volatility",
    "implied_volatility_change",
    "skew_forecast",
    "term_structure_forecast",
    "upside_tail",
    "downside_tail",
    "drawdown_before_upside",
)

PHYSICAL_FIELDS = (
    "atm_iv_change",
    "skew_25delta_iv_change",
    "atm_term_slope_change",
)

MAX_SCALAR_DEPTH = 10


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


def get_dotted(obj: Any, dotted: str) -> Any:
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def collect_scalar_paths(
    obj: Any,
    prefix: tuple[str, ...] = (),
    depth: int = 0,
) -> dict[str, Any]:
    out = {}

    if depth > MAX_SCALAR_DEPTH:
        return out

    if not isinstance(obj, dict):
        return out

    for key, value in obj.items():
        path = prefix + (str(key),)

        if isinstance(value, dict):
            out.update(
                collect_scalar_paths(
                    value,
                    path,
                    depth + 1,
                )
            )
        elif not isinstance(value, (list, tuple)):
            out[".".join(path)] = value

    return out


def leaf(path: str) -> str:
    return path.split(".")[-1].lower()


def norm_symbol(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip().upper()
    return value or None


def norm_date(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if len(text) < 10:
        return None
    candidate = text[:10]
    try:
        return date.fromisoformat(candidate).isoformat()
    except Exception:
        return None


def norm_right(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in {"c", "call", "calls"}:
        return "call"
    if text in {"p", "put", "puts"}:
        return "put"
    return None


def norm_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except Exception:
        return None
    return number if math.isfinite(number) else None


def first_value(
    row: dict[str, Any],
    aliases: tuple[str, ...],
) -> tuple[Any, str | None]:
    for key in aliases:
        if key not in row:
            continue
        value = row.get(key)
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        return value, key
    return None, None


def percentile(values: list[int | float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(float(x) for x in values)
    if len(ordered) == 1:
        return ordered[0]

    pos = (len(ordered) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))

    if lo == hi:
        return ordered[lo]

    weight = pos - lo
    return ordered[lo] * (1.0 - weight) + ordered[hi] * weight


def distribution(values: list[int | float]) -> dict[str, Any]:
    if not values:
        return {
            "count": 0,
            "min": None,
            "p10": None,
            "p25": None,
            "median": None,
            "p75": None,
            "p90": None,
            "max": None,
        }

    return {
        "count": len(values),
        "min": min(values),
        "p10": percentile(values, 0.10),
        "p25": percentile(values, 0.25),
        "median": percentile(values, 0.50),
        "p75": percentile(values, 0.75),
        "p90": percentile(values, 0.90),
        "max": max(values),
    }


def read_envelopes(path: Path) -> tuple[
    dict[str, dict[str, Any]],
    dict[str, Path],
]:
    requests = {}
    sources = {}

    with path.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line_number, line in enumerate(fh, 1):
            raw = line.strip()
            if not raw:
                continue

            row = json.loads(raw)
            identity = row.get("identity") or {}
            symbol = norm_symbol(identity.get("symbol"))
            decision_date = norm_date(identity.get("decision_date"))

            if symbol is None or decision_date != DECISION_DATE:
                raise RuntimeError(
                    f"invalid request identity at line {line_number}"
                )

            bundle = row.get("horizon_bundle")
            if not isinstance(bundle, list):
                raise RuntimeError(
                    f"missing horizon bundle for {symbol}"
                )

            horizons = [
                item.get("horizon_days")
                for item in bundle
                if isinstance(item, dict)
            ]

            if horizons != HORIZONS:
                raise RuntimeError(
                    f"horizon bundle mismatch for {symbol}: {horizons}"
                )

            requests[symbol] = {
                "request_id": row.get("request_id"),
                "horizons": horizons,
            }

            source_authorities = row.get("source_authorities") or {}

            for logical, source_key in (
                ("forecast", "forecast"),
                ("opportunity", "opportunity"),
                ("physical", "physical_forecast"),
            ):
                source = source_authorities.get(source_key) or {}
                raw_path = source.get("path")

                if isinstance(raw_path, str) and raw_path:
                    resolved = Path(raw_path).resolve()

                    if logical in sources and sources[logical] != resolved:
                        raise RuntimeError(
                            f"inconsistent {logical} source across envelopes"
                        )

                    sources[logical] = resolved

    return requests, sources


def build_keyed_rows(
    path: Path,
) -> dict[tuple[str, int], dict[str, Any]]:
    out = {}

    with path.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line_number, line in enumerate(fh, 1):
            raw = line.strip()
            if not raw:
                continue

            row = json.loads(raw)
            if not isinstance(row, dict):
                continue

            symbol = norm_symbol(
                row.get("symbol")
                or row.get("underlying_symbol")
            )
            decision_date = norm_date(
                row.get("decision_date")
                or row.get("observation_date")
                or row.get("quote_date")
            )

            horizon_raw = (
                row.get("horizon_days")
                if "horizon_days" in row
                else row.get("horizon")
            )

            try:
                horizon = int(horizon_raw)
            except Exception:
                continue

            if (
                symbol is None
                or decision_date != DECISION_DATE
                or horizon not in HORIZONS
            ):
                continue

            key = (symbol, horizon)

            if key in out:
                raise RuntimeError(
                    f"duplicate current row key in {path}: {key}"
                )

            out[key] = {
                "row": row,
                "line_number": line_number,
            }

    return out


def find_paths_by_leaf(
    rows: list[dict[str, Any]],
    wanted: tuple[str, ...],
) -> dict[str, list[str]]:
    paths = {
        key: set()
        for key in wanted
    }

    for row in rows[:1000]:
        scalar = collect_scalar_paths(row)

        for path in scalar:
            name = leaf(path)
            if name in paths:
                paths[name].add(path)

    return {
        key: sorted(values)
        for key, values in paths.items()
    }


def choose_preferred_path(
    rows: list[dict[str, Any]],
    aliases: tuple[str, ...],
) -> tuple[str | None, dict[str, Any]]:
    candidate_paths = set()

    for row in rows[:1000]:
        scalar = collect_scalar_paths(row)
        for path in scalar:
            if leaf(path) in aliases:
                candidate_paths.add(path)

    profiles = []

    for path in sorted(candidate_paths):
        nonnull = 0
        numeric = 0

        for row in rows:
            value = get_dotted(row, path)

            if value is not None and not (
                isinstance(value, str)
                and not value.strip()
            ):
                nonnull += 1

            if norm_float(value) is not None:
                numeric += 1

        profiles.append({
            "path": path,
            "nonnull_count": nonnull,
            "numeric_count": numeric,
        })

    profiles.sort(
        key=lambda rec: (
            -rec["numeric_count"],
            -rec["nonnull_count"],
            rec["path"],
        )
    )

    chosen = (
        profiles[0]["path"]
        if profiles and profiles[0]["numeric_count"] > 0
        else None
    )

    return chosen, {
        "candidate_profiles": profiles,
        "selected_path": chosen,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1421_path = repo / V1421_REL
    binding1421_path = repo / V1421_BINDING_REL
    v1413_path = repo / V1413_REL
    chain_path = repo / CHAIN_REL

    for label, path in (
        ("v1421 result", v1421_path),
        ("v1421 binding", binding1421_path),
        ("v1413 result", v1413_path),
        ("v1120 chain", chain_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1421 = read_json(v1421_path)
    binding1421 = read_json(binding1421_path)
    v1413 = read_json(v1413_path)

    blockers = []

    if v1421.get("is_ready") is not True:
        blockers.append("v1421_not_ready")
    if v1421.get("decision") != (
        "FULL_V1120_168416_CONTRACT_UNIVERSE_BOUND_TO_193_REQUESTS_ACCEPTED"
    ):
        blockers.append("v1421_decision_mismatch")
    if v1421.get("contract_rows") != EXPECTED_ROWS:
        blockers.append("v1421_contract_rows_not_168416")
    if v1421.get("unique_contract_count") != EXPECTED_ROWS:
        blockers.append("v1421_unique_contracts_not_168416")
    if v1421.get("contract_symbol_count") != EXPECTED_SYMBOLS:
        blockers.append("v1421_symbol_count_not_193")
    if v1421.get("request_symbol_coverage_count") != EXPECTED_SYMBOLS:
        blockers.append("v1421_request_coverage_not_193")
    if v1421.get("old_104940_population_retired") is not True:
        blockers.append("v1421_old_104940_not_retired")
    if v1421.get("search_caps_bound") is not False:
        blockers.append("v1421_search_caps_already_bound")
    if v1421.get("structure_enumeration") is not False:
        blockers.append("v1421_structure_enumeration_not_false")

    if v1413.get("is_ready") is not True:
        blockers.append("v1413_not_ready")

    envelopes_path = Path(v1413["request_envelopes"]).resolve()

    if not envelopes_path.is_file():
        blockers.append(f"request_envelopes_missing:{envelopes_path}")

    if blockers:
        raise RuntimeError(
            "v1422 preflight blocked: " + "; ".join(blockers)
        )

    chain_before = snapshot(chain_path)
    envelope_before = snapshot(envelopes_path)

    requests, sources = read_envelopes(envelopes_path)

    for logical in ("forecast", "opportunity", "physical"):
        if logical not in sources:
            blockers.append(f"{logical}_source_not_bound_in_envelopes")
        elif not sources[logical].is_file():
            blockers.append(
                f"{logical}_source_missing:{sources[logical]}"
            )

    if len(requests) != EXPECTED_REQUESTS:
        blockers.append(
            f"request_count_not_193:{len(requests)}"
        )

    if blockers:
        raise RuntimeError(
            "v1422 source binding blocked: " + "; ".join(blockers)
        )

    forecast_keyed = build_keyed_rows(sources["forecast"])
    opportunity_keyed = build_keyed_rows(sources["opportunity"])
    physical_keyed = build_keyed_rows(sources["physical"])

    expected_keys = {
        (symbol, horizon)
        for symbol in requests
        for horizon in HORIZONS
    }

    blockers = []

    for label, keyed in (
        ("forecast", forecast_keyed),
        ("opportunity", opportunity_keyed),
        ("physical", physical_keyed),
    ):
        if set(keyed) != expected_keys:
            blockers.append(
                f"{label}_keyset_not_965:"
                f"missing={len(expected_keys - set(keyed))}:"
                f"extra={len(set(keyed) - expected_keys)}"
            )

    if blockers:
        raise RuntimeError(
            "v1422 aligned-source validation blocked: "
            + "; ".join(blockers)
        )

    forecast_rows = [
        rec["row"]
        for rec in forecast_keyed.values()
    ]
    physical_rows = [
        rec["row"]
        for rec in physical_keyed.values()
    ]

    forecast_paths = find_paths_by_leaf(
        forecast_rows,
        FORECAST_FIELDS,
    )
    physical_paths = find_paths_by_leaf(
        physical_rows,
        PHYSICAL_FIELDS,
    )

    missing_forecast_fields = [
        field
        for field, paths in forecast_paths.items()
        if not paths
    ]
    missing_physical_fields = [
        field
        for field, paths in physical_paths.items()
        if not paths
    ]

    # The three descriptor fields are intentionally not physical surface fields.
    required_dimension_forecast = {
        "probability_up",
        "expected_return",
        "expected_absolute_move",
        "upside_tail",
        "downside_tail",
        "drawdown_before_upside",
    }

    missing_required_dimension_fields = sorted(
        field
        for field in required_dimension_forecast
        if not forecast_paths.get(field)
    )

    if missing_required_dimension_fields:
        blockers.append(
            "required_forecast_dimension_fields_missing:"
            + ",".join(missing_required_dimension_fields)
        )

    if missing_physical_fields:
        blockers.append(
            "physical_dimension_fields_missing:"
            + ",".join(missing_physical_fields)
        )

    # Profile the full contract universe.
    chain_rows = []
    sample_rows = []

    by_symbol_count = Counter()
    by_symbol_expirations = defaultdict(set)
    by_symbol_dtes = defaultdict(set)
    by_symbol_rights = defaultdict(Counter)
    by_symbol_expiry_right_strikes = defaultdict(set)
    global_expirations = set()
    global_dtes = []
    right_counts = Counter()
    structural_field_usage = {
        kind: Counter()
        for kind in STRUCTURAL_ALIASES
    }

    with chain_path.open(
        "r",
        encoding="utf-8-sig",
        errors="strict",
    ) as fh:
        for line_number, line in enumerate(fh, 1):
            raw = line.strip()
            if not raw:
                continue

            row = json.loads(raw)
            if not isinstance(row, dict):
                blockers.append(
                    f"nonobject_chain_row:{line_number}"
                )
                continue

            if len(sample_rows) < 1000:
                sample_rows.append(row)

            symbol_raw, symbol_field = first_value(
                row,
                STRUCTURAL_ALIASES["symbol"],
            )
            date_raw, date_field = first_value(
                row,
                STRUCTURAL_ALIASES["decision_date"],
            )
            exp_raw, exp_field = first_value(
                row,
                STRUCTURAL_ALIASES["expiration"],
            )
            right_raw, right_field = first_value(
                row,
                STRUCTURAL_ALIASES["right"],
            )
            strike_raw, strike_field = first_value(
                row,
                STRUCTURAL_ALIASES["strike"],
            )

            symbol = norm_symbol(symbol_raw)
            decision_date = norm_date(date_raw)
            expiration = norm_date(exp_raw)
            right = norm_right(right_raw)
            strike = norm_float(strike_raw)

            if (
                symbol is None
                or decision_date != DECISION_DATE
                or expiration is None
                or right is None
                or strike is None
                or strike <= 0
            ):
                blockers.append(
                    f"invalid_chain_structural_row:{line_number}"
                )
                continue

            for kind, used in (
                ("symbol", symbol_field),
                ("decision_date", date_field),
                ("expiration", exp_field),
                ("right", right_field),
                ("strike", strike_field),
            ):
                if used:
                    structural_field_usage[kind][used] += 1

            dte = (
                date.fromisoformat(expiration)
                - date.fromisoformat(DECISION_DATE)
            ).days

            if dte < 0:
                blockers.append(
                    f"expired_chain_contract:{line_number}:{dte}"
                )
                continue

            by_symbol_count[symbol] += 1
            by_symbol_expirations[symbol].add(expiration)
            by_symbol_dtes[symbol].add(dte)
            by_symbol_rights[symbol][right] += 1
            by_symbol_expiry_right_strikes[
                (symbol, expiration, right)
            ].add(strike)

            global_expirations.add(expiration)
            global_dtes.append(dte)
            right_counts[right] += 1
            chain_rows.append(row)

    if len(chain_rows) != EXPECTED_ROWS:
        blockers.append(
            f"profiled_chain_rows_not_168416:{len(chain_rows)}"
        )

    if set(by_symbol_count) != set(requests):
        blockers.append(
            "profiled_chain_request_symbol_sets_not_equal"
        )

    # Capability/spot path profiles.
    spot_path, spot_profile = choose_preferred_path(
        chain_rows,
        SPOT_ALIASES,
    )

    capability_profiles = {}

    for capability, aliases in CAPABILITY_ALIASES.items():
        selected, profile = choose_preferred_path(
            chain_rows,
            aliases,
        )
        capability_profiles[capability] = profile

    # Horizon-to-expiry availability profile, no caps.
    horizon_profiles = {}

    for horizon in HORIZONS:
        nearest_distances = []
        exact_or_later_distance = []
        bracketing_symbols = 0
        exact_symbols = 0
        later_available = 0
        earlier_available = 0

        for symbol in sorted(requests):
            dtes = sorted(by_symbol_dtes[symbol])

            if not dtes:
                continue

            nearest = min(
                dtes,
                key=lambda d: (abs(d - horizon), d),
            )
            nearest_distances.append(
                abs(nearest - horizon)
            )

            if horizon in dtes:
                exact_symbols += 1

            earlier = [d for d in dtes if d <= horizon]
            later = [d for d in dtes if d >= horizon]

            if earlier:
                earlier_available += 1
            if later:
                later_available += 1
                exact_or_later_distance.append(
                    min(later) - horizon
                )

            if earlier and later:
                bracketing_symbols += 1

        horizon_profiles[str(horizon)] = {
            "symbol_count": EXPECTED_SYMBOLS,
            "exact_dte_symbol_count": exact_symbols,
            "nearest_dte_absolute_distance_distribution":
                distribution(nearest_distances),
            "same_or_later_expiry_symbol_count":
                later_available,
            "same_or_later_distance_distribution":
                distribution(exact_or_later_distance),
            "same_or_earlier_expiry_symbol_count":
                earlier_available,
            "bracketing_expiries_symbol_count":
                bracketing_symbols,
        }

    contracts_per_symbol = list(
        by_symbol_count.values()
    )
    expirations_per_symbol = [
        len(values)
        for values in by_symbol_expirations.values()
    ]
    dtes_per_symbol = [
        len(values)
        for values in by_symbol_dtes.values()
    ]
    strikes_per_expiry_right = [
        len(values)
        for values in by_symbol_expiry_right_strikes.values()
    ]

    # Spot-relative coordinate support.
    spot_numeric_count = (
        spot_profile["candidate_profiles"][0]["numeric_count"]
        if spot_profile["candidate_profiles"]
        else 0
    )
    spot_coverage_fraction = (
        spot_numeric_count / EXPECTED_ROWS
        if EXPECTED_ROWS
        else 0.0
    )

    strike_coordinate_mode = (
        "LOG_MONEYNESS_AND_FORECAST_MOVE_UNITS_AVAILABLE"
        if spot_path is not None and spot_coverage_fraction >= 0.95
        else "RAW_STRIKE_ONLY_PENDING_SPOT_ANCHOR"
    )

    delta_selected = capability_profiles["delta"]["selected_path"]
    delta_numeric = (
        capability_profiles["delta"]["candidate_profiles"][0]["numeric_count"]
        if capability_profiles["delta"]["candidate_profiles"]
        else 0
    )
    delta_coverage_fraction = (
        delta_numeric / EXPECTED_ROWS
        if EXPECTED_ROWS
        else 0.0
    )

    if delta_selected and delta_coverage_fraction >= 0.95:
        delta_coordinate_status = "AVAILABLE"
    elif delta_selected:
        delta_coordinate_status = "PARTIAL"
    else:
        delta_coordinate_status = "UNAVAILABLE"

    chain_after = snapshot(chain_path)
    envelope_after = snapshot(envelopes_path)

    if chain_before != chain_after:
        blockers.append("v1120_chain_changed_during_v1422")
    if envelope_before != envelope_after:
        blockers.append("request_envelopes_changed_during_v1422")

    ready = not blockers

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    profile = {
        "artifact_type":
            "signalforge_full_v1120_search_dimension_profile",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision_date": DECISION_DATE,
        "contract_universe": {
            "path": str(chain_path.resolve()),
            "sha256": chain_after["sha256"],
            "row_count": len(chain_rows),
            "symbol_count": len(by_symbol_count),
            "global_expiration_count": len(global_expirations),
            "right_counts": dict(sorted(right_counts.items())),
            "dte_distribution": distribution(global_dtes),
            "contracts_per_symbol_distribution":
                distribution(contracts_per_symbol),
            "expirations_per_symbol_distribution":
                distribution(expirations_per_symbol),
            "distinct_dtes_per_symbol_distribution":
                distribution(dtes_per_symbol),
            "strikes_per_symbol_expiration_right_distribution":
                distribution(strikes_per_expiry_right),
            "structural_field_usage": {
                kind: dict(sorted(counts.items()))
                for kind, counts in structural_field_usage.items()
            },
        },
        "forecast_horizon_expiry_alignment":
            horizon_profiles,
        "spot_coordinate_profile":
            spot_profile,
        "spot_coverage_fraction":
            spot_coverage_fraction,
        "strike_coordinate_mode":
            strike_coordinate_mode,
        "delta_coordinate_profile":
            capability_profiles["delta"],
        "delta_coverage_fraction":
            delta_coverage_fraction,
        "delta_coordinate_status":
            delta_coordinate_status,
        "capability_profiles":
            capability_profiles,
        "forecast_field_paths":
            forecast_paths,
        "forecast_fields_missing":
            missing_forecast_fields,
        "physical_field_paths":
            physical_paths,
        "physical_fields_missing":
            missing_physical_fields,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
    }

    profile_path = (
        out_dir
        / "full_v1120_search_dimension_profile_v1422.json"
    )
    write_json(profile_path, profile)

    dimension_contract = {
        "artifact_type":
            "signalforge_forecast_conditioned_construction_search_dimension_contract",
        "runtime_version": VERSION,
        "status":
            "BOUND_ACCEPTED" if ready else "BLOCKED",
        "decision": (
            "FULL_V1120_PROFILED_AND_FORECAST_CONDITIONED_SEARCH_DIMENSIONS_BOUND_ACCEPTED"
            if ready
            else "FORECAST_CONDITIONED_SEARCH_DIMENSION_BINDING_BLOCKED"
        ),
        "decision_date":
            DECISION_DATE,
        "request_population": {
            "request_count": EXPECTED_REQUESTS,
            "symbol_count": EXPECTED_SYMBOLS,
            "forecast_horizons_days": HORIZONS,
        },
        "contract_universe": {
            "authority":
                str(chain_path.resolve()),
            "sha256":
                chain_after["sha256"],
            "contract_count":
                len(chain_rows),
            "symbol_count":
                len(by_symbol_count),
            "old_104940_population_authorized":
                False,
        },
        "dimensions": {
            "time_expiry": {
                "status":
                    "BOUND",
                "coordinate":
                    "ACTUAL_AVAILABLE_DTE",
                "forecast_anchors_days":
                    HORIZONS,
                "single_expiry_semantics":
                    "SEARCH_ACTUAL_EXPIRIES_AROUND_FORECAST_HORIZON_ANCHORS",
                "multi_time_semantics":
                    "ORDERED_FRONT_BACK_EXPIRY_PAIRS_WITH_FRONT_DTE_LT_BACK_DTE",
                "calendar_diagonal_multi_time_settlement":
                    True,
                "hard_expiry_count_cap":
                    None,
            },
            "strike": {
                "status":
                    "BOUND",
                "raw_coordinate":
                    "STRIKE_PRICE",
                "spot_path":
                    spot_path,
                "spot_coverage_fraction":
                    spot_coverage_fraction,
                "normalized_coordinate":
                    (
                        "LOG_STRIKE_OVER_SPOT"
                        if spot_path is not None
                        and spot_coverage_fraction >= 0.95
                        else None
                    ),
                "forecast_move_coordinate":
                    (
                        "NORMALIZED_MONEYNESS_DIVIDED_BY_PRODUCER_NATIVE_EXPECTED_ABSOLUTE_MOVE"
                        if spot_path is not None
                        and spot_coverage_fraction >= 0.95
                        else None
                    ),
                "expected_absolute_move_semantics":
                    "PRODUCER_NATIVE_NONNEGATIVE_EXPECTED_MOVE_MAGNITUDE_NOT_E_ABS_RETURN",
                "delta_coordinate_status":
                    delta_coordinate_status,
                "delta_path":
                    delta_selected,
                "hard_strike_count_cap":
                    None,
            },
            "right": {
                "status":
                    "BOUND",
                "values":
                    ["call", "put"],
                "directional_prefilter_authorized":
                    False,
                "both_sides_remain_searchable":
                    True,
            },
            "forecast_conditioning": {
                "status":
                    "BOUND",
                "role":
                    "QUANTITATIVE_AUTHORITY",
                "horizon_bundle":
                    HORIZONS,
                "directional_fields": [
                    "probability_up",
                    "expected_return",
                ],
                "move_fields": [
                    "expected_absolute_move",
                    "upside_tail",
                    "downside_tail",
                    "drawdown_before_upside",
                ],
                "descriptor_volatility_fields": [
                    "realized_volatility",
                    "implied_volatility_change",
                    "skew_forecast",
                    "term_structure_forecast",
                ],
                "physical_volatility_surface_fields":
                    list(PHYSICAL_FIELDS),
                "physical_surface_is_separate_additive_authority":
                    True,
                "descriptor_fields_are_not_repurposed_as_physical_surface":
                    True,
            },
            "opportunity_context": {
                "status":
                    "BOUND",
                "role":
                    "CHARACTERIZATION_CONTEXT",
                "may_condition_search_priority":
                    True,
                "may_gate_strategy_family":
                    False,
                "may_select_strategy":
                    False,
                "may_construct_structure":
                    False,
            },
            "topology_operator": {
                "status":
                    "DEFINED_NOT_ENUMERATED",
                "semantics":
                    "CONSTRUCTION_NATIVE_SEARCH_OPERATORS_NOT_STRATEGY_FAMILY_ELIGIBILITY",
                "all_viable_operator_types_may_compete":
                    True,
                "registry_or_operator_budget_bound":
                    False,
            },
        },
        "search_governance": {
            "candidate_generation_mode":
                "LAZY_OR_STREAMING_BOUNDED_GENERATION",
            "hard_numeric_caps_bound":
                False,
            "structure_enumeration_authorized":
                False,
            "candidate_generation_authorized":
                False,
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
            "repricing":
                "INTERNAL_TO_CONSTRUCTION_SEARCH",
        },
        "evidence": {
            "profile":
                str(profile_path),
            "profile_sha256":
                sha256_file(profile_path),
            "v1421_binding":
                str(binding1421_path.resolve()),
            "v1421_binding_sha256":
                sha256_file(binding1421_path),
        },
        "preservation": {
            "v1120_chain_mutation":
                False,
            "request_envelope_mutation":
                False,
            "forecast_mutation":
                False,
            "opportunity_mutation":
                False,
            "physical_forecast_mutation":
                False,
            "workflow_mutation":
                False,
        },
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "DECLARE_PRESPECIFIED_HARD_SEARCH_CAP_POLICY_FROM_V1422_DISTRIBUTIONS"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1422_BLOCKERS"
        ),
    }

    contract_path = (
        out_dir
        / "forecast_conditioned_search_dimension_contract_v1422.json"
    )
    write_json(contract_path, dimension_contract)

    result = {
        "artifact_type":
            "signalforge_profile_full_v1120_and_bind_search_dimensions_result",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            dimension_contract["decision"],
        "contract_count":
            len(chain_rows),
        "symbol_count":
            len(by_symbol_count),
        "forecast_horizon_count":
            len(HORIZONS),
        "forecast_horizons":
            HORIZONS,
        "global_expiration_count":
            len(global_expirations),
        "right_counts":
            dict(sorted(right_counts.items())),
        "contracts_per_symbol":
            distribution(contracts_per_symbol),
        "expirations_per_symbol":
            distribution(expirations_per_symbol),
        "distinct_dtes_per_symbol":
            distribution(dtes_per_symbol),
        "strikes_per_symbol_expiration_right":
            distribution(strikes_per_expiry_right),
        "dte_distribution":
            distribution(global_dtes),
        "spot_path":
            spot_path,
        "spot_coverage_fraction":
            spot_coverage_fraction,
        "strike_coordinate_mode":
            strike_coordinate_mode,
        "delta_path":
            delta_selected,
        "delta_coverage_fraction":
            delta_coverage_fraction,
        "delta_coordinate_status":
            delta_coordinate_status,
        "required_forecast_dimension_fields_missing":
            missing_required_dimension_fields,
        "physical_dimension_fields_missing":
            missing_physical_fields,
        "time_expiry_dimension_bound":
            ready,
        "strike_dimension_bound":
            ready,
        "right_dimension_bound":
            ready,
        "forecast_conditioning_dimension_bound":
            ready,
        "opportunity_context_dimension_bound":
            ready,
        "topology_operator_dimension_status":
            "DEFINED_NOT_ENUMERATED",
        "hard_numeric_caps_bound":
            False,
        "structure_enumeration":
            False,
        "candidate_generation":
            False,
        "strategy_family_eligibility_authority":
            False,
        "historical_expectancy_primary_live_ranker":
            False,
        "full_cartesian_structure_materialization":
            False,
        "workflow_mutation":
            False,
        "profile":
            str(profile_path),
        "profile_sha256":
            sha256_file(profile_path),
        "dimension_contract":
            str(contract_path),
        "dimension_contract_sha256":
            sha256_file(contract_path),
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate":
            dimension_contract["next_gate"],
    }

    result_path = (
        out_dir
        / "profile_full_v1120_and_bind_search_dimensions_result_v1422.json"
    )
    write_json(result_path, result)

    print(
        "--- Profile full v1120 universe + bind Forecast-conditioned "
        "search dimensions v1.0.422 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"contract_count:                   {len(chain_rows)}")
    print(f"symbol_count:                     {len(by_symbol_count)}")
    print(f"forecast_horizons:                {HORIZONS}")
    print(f"global_expiration_count:          {len(global_expirations)}")
    print(f"right_counts:                     {dict(sorted(right_counts.items()))}")
    print(f"contracts_per_symbol:             {result['contracts_per_symbol']}")
    print(f"expirations_per_symbol:           {result['expirations_per_symbol']}")
    print(f"distinct_dtes_per_symbol:         {result['distinct_dtes_per_symbol']}")
    print(
        "strikes_per_symbol_expiration_right:"
        f"{result['strikes_per_symbol_expiration_right']}"
    )
    print(f"dte_distribution:                 {result['dte_distribution']}")
    print(f"spot_path:                        {spot_path}")
    print(f"spot_coverage_fraction:           {round(spot_coverage_fraction, 6)}")
    print(f"strike_coordinate_mode:           {strike_coordinate_mode}")
    print(f"delta_path:                       {delta_selected}")
    print(f"delta_coverage_fraction:          {round(delta_coverage_fraction, 6)}")
    print(f"delta_coordinate_status:          {delta_coordinate_status}")
    print(
        "required_forecast_dimension_fields_missing:"
        f"{missing_required_dimension_fields}"
    )
    print(
        "physical_dimension_fields_missing:"
        f"{missing_physical_fields}"
    )

    print()
    print("--- Forecast-horizon / actual-expiry profile ---")
    for horizon in HORIZONS:
        rec = horizon_profiles[str(horizon)]
        print(
            f"h{horizon}: exact={rec['exact_dte_symbol_count']} "
            f"later={rec['same_or_later_expiry_symbol_count']} "
            f"earlier={rec['same_or_earlier_expiry_symbol_count']} "
            f"bracket={rec['bracketing_expiries_symbol_count']} "
            f"nearest_abs_distance="
            f"{rec['nearest_dte_absolute_distance_distribution']}"
        )

    print()
    print("--- bound search dimensions ---")
    print("time_expiry_dimension_bound:      True" if ready else "time_expiry_dimension_bound:      False")
    print("strike_dimension_bound:           True" if ready else "strike_dimension_bound:           False")
    print("right_dimension_bound:            True" if ready else "right_dimension_bound:            False")
    print("forecast_conditioning_dimension_bound:True" if ready else "forecast_conditioning_dimension_bound:False")
    print("opportunity_context_dimension_bound:True" if ready else "opportunity_context_dimension_bound:False")
    print("topology_operator_dimension_status:DEFINED_NOT_ENUMERATED")
    print("hard_numeric_caps_bound:          False")
    print("structure_enumeration:            False")
    print("candidate_generation:             False")
    print("strategy_family_eligibility_authority:False")
    print("historical_expectancy_primary_live_ranker:False")
    print("full_cartesian_structure_materialization:False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"profile:                           {profile_path}")
    print(f"dimension_contract:                {contract_path}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
