
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any

VERSION = "1.0.421"

V1420_REL = Path(
    "artifacts/current_run/"
    "06_stage05_104940_symbol_subset_attribution_v1420/"
    "stage05_104940_symbol_subset_attribution_result_v1420.json"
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
    "06_bind_full_v1120_contract_universe_to_193_requests_v1421"
)

DECISION_DATE = "2026-08-27"
EXPECTED_ROWS = 168416
EXPECTED_SYMBOLS = 193
EXPECTED_REQUESTS = 193
OLD_STAGE04_SYMBOLS = 36
OLD_STAGE04_CONTRACTS = 104940
OLD_EXCLUDED_SYMBOLS = 157
OLD_EXCLUDED_CONTRACTS = 63476

FIELD_CANDIDATES = {
    "symbol": ("symbol", "underlying_symbol"),
    "decision_date": ("decision_date", "observation_date", "quote_date"),
    "expiration": ("expiration", "expiration_date"),
    "right": ("right", "option_type"),
    "strike": ("strike",),
}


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


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def snapshot(path: Path) -> dict[str, Any]:
    return {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "size_bytes": path.stat().st_size,
        "mtime_ns": path.stat().st_mtime_ns,
    }


def normalize_symbol(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip().upper()
    return value or None


def normalize_date(value: Any) -> str | None:
    if value is None:
        return None

    text = str(value).strip()

    if len(text) >= 10:
        candidate = text[:10]
        try:
            return date.fromisoformat(candidate).isoformat()
        except Exception:
            pass

    return None


def normalize_right(value: Any) -> str | None:
    if value is None:
        return None

    text = str(value).strip().lower()

    if text in {"c", "call", "calls"}:
        return "call"
    if text in {"p", "put", "puts"}:
        return "put"

    return None


def normalize_strike(value: Any) -> float | None:
    try:
        strike = float(value)
    except Exception:
        return None
    return strike if strike > 0 else None


def first_nonnull(
    row: dict[str, Any],
    fields: tuple[str, ...],
) -> tuple[Any, str | None]:
    for field in fields:
        if field not in row:
            continue

        value = row.get(field)

        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue

        return value, field

    return None, None


def read_request_envelopes(path: Path) -> dict[str, dict[str, Any]]:
    by_symbol = {}

    with path.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line_number, line in enumerate(fh, 1):
            raw = line.strip()
            if not raw:
                continue

            row = json.loads(raw)

            if not isinstance(row, dict):
                raise RuntimeError(
                    f"non-object request row at {path}:{line_number}"
                )

            identity = row.get("identity") or {}
            symbol = normalize_symbol(identity.get("symbol"))
            decision_date = normalize_date(identity.get("decision_date"))
            request_id = row.get("request_id")

            if symbol is None:
                raise RuntimeError(
                    f"request symbol missing at line {line_number}"
                )

            if decision_date != DECISION_DATE:
                raise RuntimeError(
                    f"request date mismatch for {symbol}: {decision_date}"
                )

            if not isinstance(request_id, str) or not request_id:
                raise RuntimeError(
                    f"request_id missing for {symbol}"
                )

            if symbol in by_symbol:
                raise RuntimeError(
                    f"duplicate request symbol: {symbol}"
                )

            by_symbol[symbol] = {
                "request_id": request_id,
                "line_number": line_number,
            }

    return by_symbol


def median_int(values: list[int]) -> int | None:
    if not values:
        return None
    values = sorted(values)
    return values[len(values) // 2]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1420_path = repo / V1420_REL
    v1413_path = repo / V1413_REL
    chain_path = repo / CHAIN_REL

    for label, path in (
        ("v1420 attribution", v1420_path),
        ("v1413 request materialization", v1413_path),
        ("v1120 current option chain", chain_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1420 = read_json(v1420_path)
    v1413 = read_json(v1413_path)

    blockers = []

    if v1420.get("is_ready") is not True:
        blockers.append("v1420_not_ready")

    if v1420.get("decision") != (
        "STAGE05_104940_COUNT_EXACTLY_ATTRIBUTED_TO_36_SYMBOL_STAGE04_SUBSET"
    ):
        blockers.append("v1420_decision_mismatch")

    if v1420.get("stage04_36_symbol_subset_identity_proven") is not True:
        blockers.append("v1420_stage04_subset_identity_not_proven")

    if v1420.get("104940_is_stage04_symbol_subset_population") is not True:
        blockers.append("v1420_104940_not_stage04_subset")

    if v1420.get("reuse_104940_in_new_construction_authorized") is not False:
        blockers.append("v1420_104940_reuse_unexpectedly_authorized")

    if v1420.get("full_v1120_168416_universe_candidate_for_new_binding") is not True:
        blockers.append("v1420_full_v1120_not_binding_candidate")

    if v1420.get("v1120_rows") != EXPECTED_ROWS:
        blockers.append("v1420_v1120_rows_not_168416")

    if v1420.get("v1120_symbols") != EXPECTED_SYMBOLS:
        blockers.append("v1420_v1120_symbols_not_193")

    if v1420.get("v1120_unique_contract_ids") != EXPECTED_ROWS:
        blockers.append("v1420_unique_contracts_not_168416")

    if v1413.get("is_ready") is not True:
        blockers.append("v1413_not_ready")

    if v1413.get("request_count") != EXPECTED_REQUESTS:
        blockers.append("v1413_request_count_not_193")

    if v1413.get("structure_enumeration") is not False:
        blockers.append("v1413_structure_enumeration_not_false")

    if blockers:
        raise RuntimeError(
            "v1421 preflight blocked: " + "; ".join(blockers)
        )

    envelopes_path = Path(v1413["request_envelopes"]).resolve()

    if not envelopes_path.is_file():
        raise RuntimeError(
            f"request envelopes missing: {envelopes_path}"
        )

    chain_before = snapshot(chain_path)
    envelope_before = snapshot(envelopes_path)

    requests = read_request_envelopes(envelopes_path)

    if len(requests) != EXPECTED_REQUESTS:
        raise RuntimeError(
            f"expected 193 request envelopes, got {len(requests)}"
        )

    chain_ids = set()
    duplicate_ids = 0
    invalid_rows = 0
    wrong_date_rows = 0
    total_rows = 0

    symbol_counts = Counter()
    symbol_contract_ids = defaultdict(list)
    symbol_expirations = defaultdict(set)
    symbol_right_counts = defaultdict(Counter)
    symbol_dtes = defaultdict(list)

    field_usage = {
        field_kind: Counter()
        for field_kind in FIELD_CANDIDATES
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
                invalid_rows += 1
                continue

            total_rows += 1

            raw_symbol, symbol_field = first_nonnull(
                row,
                FIELD_CANDIDATES["symbol"],
            )
            raw_decision_date, decision_field = first_nonnull(
                row,
                FIELD_CANDIDATES["decision_date"],
            )
            raw_expiration, expiration_field = first_nonnull(
                row,
                FIELD_CANDIDATES["expiration"],
            )
            raw_right, right_field = first_nonnull(
                row,
                FIELD_CANDIDATES["right"],
            )
            raw_strike, strike_field = first_nonnull(
                row,
                FIELD_CANDIDATES["strike"],
            )

            symbol = normalize_symbol(raw_symbol)
            decision_date = normalize_date(raw_decision_date)
            expiration = normalize_date(raw_expiration)
            right = normalize_right(raw_right)
            strike = normalize_strike(raw_strike)

            if (
                symbol is None
                or decision_date is None
                or expiration is None
                or right is None
                or strike is None
            ):
                invalid_rows += 1
                continue

            if decision_date != DECISION_DATE:
                wrong_date_rows += 1
                continue

            for kind, used in (
                ("symbol", symbol_field),
                ("decision_date", decision_field),
                ("expiration", expiration_field),
                ("right", right_field),
                ("strike", strike_field),
            ):
                if used is not None:
                    field_usage[kind][used] += 1

            cid = (
                f"{symbol}|{expiration}|{right}|"
                f"{strike:.8f}"
            )

            if cid in chain_ids:
                duplicate_ids += 1

            chain_ids.add(cid)
            symbol_counts[symbol] += 1
            symbol_contract_ids[symbol].append(cid)
            symbol_expirations[symbol].add(expiration)
            symbol_right_counts[symbol][right] += 1

            dte = (
                date.fromisoformat(expiration)
                - date.fromisoformat(DECISION_DATE)
            ).days

            symbol_dtes[symbol].append(dte)

    chain_symbols = set(symbol_counts)
    request_symbols = set(requests)

    blockers = []

    if total_rows != EXPECTED_ROWS:
        blockers.append(
            f"v1120_total_rows_not_168416:{total_rows}"
        )

    if invalid_rows != 0:
        blockers.append(
            f"v1120_invalid_contract_rows:{invalid_rows}"
        )

    if wrong_date_rows != 0:
        blockers.append(
            f"v1120_wrong_date_rows:{wrong_date_rows}"
        )

    if duplicate_ids != 0:
        blockers.append(
            f"v1120_duplicate_contract_ids:{duplicate_ids}"
        )

    if len(chain_ids) != EXPECTED_ROWS:
        blockers.append(
            f"v1120_unique_contract_count_not_168416:{len(chain_ids)}"
        )

    if len(chain_symbols) != EXPECTED_SYMBOLS:
        blockers.append(
            f"v1120_symbol_count_not_193:{len(chain_symbols)}"
        )

    if chain_symbols != request_symbols:
        blockers.append(
            "request_chain_symbol_sets_not_equal:"
            f"missing_chain={len(request_symbols - chain_symbols)}:"
            f"extra_chain={len(chain_symbols - request_symbols)}"
        )

    global_dtes = [
        dte
        for values in symbol_dtes.values()
        for dte in values
    ]

    if global_dtes and min(global_dtes) < 0:
        blockers.append(
            f"expired_contracts_present:min_dte={min(global_dtes)}"
        )

    chain_after = snapshot(chain_path)
    envelope_after = snapshot(envelopes_path)

    if chain_before != chain_after:
        blockers.append("v1120_chain_changed_during_v1421")

    if envelope_before != envelope_after:
        blockers.append("request_envelopes_changed_during_v1421")

    ready = not blockers

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    per_symbol_path = (
        out_dir
        / "v1120_contract_universe_by_request_symbol_v1421.jsonl"
    )

    with per_symbol_path.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as out:
        for symbol in sorted(request_symbols):
            ids = sorted(symbol_contract_ids[symbol])
            id_hash = sha256_text("\n".join(ids) + "\n")
            dtes = symbol_dtes[symbol]

            rec = {
                "request_id": requests[symbol]["request_id"],
                "symbol": symbol,
                "decision_date": DECISION_DATE,
                "contract_count": symbol_counts[symbol],
                "contract_id_set_sha256": id_hash,
                "expiration_count": len(symbol_expirations[symbol]),
                "right_counts": dict(
                    sorted(symbol_right_counts[symbol].items())
                ),
                "dte_min": min(dtes) if dtes else None,
                "dte_median": median_int(dtes),
                "dte_max": max(dtes) if dtes else None,
                "source_authority": {
                    "path": str(chain_path.resolve()),
                    "sha256": chain_after["sha256"],
                },
                "contracts_materialized_in_binding": False,
            }

            out.write(
                json.dumps(
                    rec,
                    sort_keys=True,
                    separators=(",", ":"),
                )
                + "\n"
            )

    binding = {
        "artifact_type":
            "signalforge_full_v1120_current_option_contract_universe_binding",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "FULL_V1120_168416_CONTRACT_UNIVERSE_BOUND_TO_193_REQUESTS_ACCEPTED"
            if ready
            else "FULL_V1120_CONTRACT_UNIVERSE_BINDING_BLOCKED"
        ),
        "decision_date": DECISION_DATE,
        "authority": {
            "path": str(chain_path.resolve()),
            "sha256": chain_after["sha256"],
            "row_count": total_rows,
            "unique_contract_count": len(chain_ids),
            "duplicate_contract_id_count": duplicate_ids,
            "invalid_contract_row_count": invalid_rows,
            "symbol_count": len(chain_symbols),
            "request_symbol_coverage_count":
                len(chain_symbols & request_symbols),
            "request_symbol_missing_count":
                len(request_symbols - chain_symbols),
            "request_symbol_extra_count":
                len(chain_symbols - request_symbols),
            "contract_id_semantics":
                'f"{symbol}|{expiration}|{right}|{strike:.8f}"',
            "dte_semantics":
                "(expiration_date - decision_date).days",
            "field_binding_policy":
                "PRODUCER_NATIVE_FIRST_NONNULL_ALIAS",
            "field_usage_counts": {
                kind: dict(sorted(counts.items()))
                for kind, counts in field_usage.items()
            },
            "dte_min":
                min(global_dtes) if global_dtes else None,
            "dte_median":
                median_int(global_dtes),
            "dte_max":
                max(global_dtes) if global_dtes else None,
        },
        "request_binding": {
            "request_count": len(requests),
            "symbol_count": len(request_symbols),
            "one_request_per_symbol": True,
            "all_request_symbols_have_contracts":
                all(symbol_counts[s] > 0 for s in request_symbols),
            "per_symbol_binding_manifest":
                str(per_symbol_path.resolve()),
            "per_symbol_binding_manifest_sha256":
                sha256_file(per_symbol_path),
            "contract_lists_materialized":
                False,
        },
        "retired_old_population": {
            "old_stage04_symbol_count":
                OLD_STAGE04_SYMBOLS,
            "old_stage04_contract_count":
                OLD_STAGE04_CONTRACTS,
            "old_excluded_symbol_count":
                OLD_EXCLUDED_SYMBOLS,
            "old_excluded_contract_count":
                OLD_EXCLUDED_CONTRACTS,
            "104940_is_stage04_symbol_subset_population":
                True,
            "reuse_104940_in_new_construction_authorized":
                False,
        },
        "governance": {
            "strategy_family_eligibility_authority":
                False,
            "strategy_family_selection_authority":
                False,
            "historical_expectancy_primary_live_ranker":
                False,
            "full_cartesian_structure_materialization":
                False,
            "old_stage04_symbol_restriction_authorized":
                False,
            "old_stage05_cartesian_workflow_authorized":
                False,
        },
        "execution_state": {
            "full_option_contract_universe_bound":
                ready,
            "search_dimension_profiled":
                False,
            "search_caps_bound":
                False,
            "structure_enumeration":
                False,
            "candidate_generation":
                False,
            "forecast_conditioned_valuation":
                False,
        },
        "preservation": {
            "v1120_chain_mutation":
                False,
            "request_envelope_mutation":
                False,
            "workflow_mutation":
                False,
        },
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "PROFILE_FULL_V1120_UNIVERSE_AND_BIND_FORECAST_CONDITIONED_SEARCH_DIMENSIONS"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1421_BLOCKERS"
        ),
    }

    binding_path = (
        out_dir
        / "full_v1120_contract_universe_binding_v1421.json"
    )
    write_json(binding_path, binding)

    result = {
        "artifact_type":
            "signalforge_bind_full_v1120_contract_universe_to_193_requests_result",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": binding["decision"],
        "decision_date": DECISION_DATE,
        "contract_rows": total_rows,
        "unique_contract_count": len(chain_ids),
        "duplicate_contract_id_count": duplicate_ids,
        "invalid_contract_row_count": invalid_rows,
        "contract_symbol_count": len(chain_symbols),
        "request_count": len(requests),
        "request_symbol_count": len(request_symbols),
        "request_symbol_coverage_count":
            len(chain_symbols & request_symbols),
        "request_symbol_missing_count":
            len(request_symbols - chain_symbols),
        "request_symbol_extra_count":
            len(chain_symbols - request_symbols),
        "old_104940_population_retired": True,
        "old_stage04_symbol_restriction_authorized": False,
        "full_v1120_contract_universe_bound": ready,
        "per_symbol_binding_rows": len(request_symbols),
        "contract_lists_materialized": False,
        "search_dimension_profiled": False,
        "search_caps_bound": False,
        "structure_enumeration": False,
        "candidate_generation": False,
        "strategy_family_eligibility_authority": False,
        "historical_expectancy_primary_live_ranker": False,
        "full_cartesian_structure_materialization": False,
        "workflow_mutation": False,
        "binding": str(binding_path),
        "binding_sha256": sha256_file(binding_path),
        "per_symbol_binding_manifest": str(per_symbol_path),
        "per_symbol_binding_manifest_sha256":
            sha256_file(per_symbol_path),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": binding["next_gate"],
    }

    result_path = (
        out_dir
        / "bind_full_v1120_contract_universe_to_193_requests_result_v1421.json"
    )
    write_json(result_path, result)

    print(
        "--- Bind full v1120 option-contract universe to 193 requests "
        "v1.0.421 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"decision_date:                    {DECISION_DATE}")
    print(f"contract_rows:                    {total_rows}")
    print(f"unique_contract_count:            {len(chain_ids)}")
    print(f"duplicate_contract_id_count:      {duplicate_ids}")
    print(f"invalid_contract_row_count:       {invalid_rows}")
    print(f"contract_symbol_count:            {len(chain_symbols)}")
    print(f"request_count:                    {len(requests)}")
    print(f"request_symbol_count:             {len(request_symbols)}")
    print(
        f"request_symbol_coverage_count:    "
        f"{len(chain_symbols & request_symbols)}"
    )
    print(
        f"request_symbol_missing_count:     "
        f"{len(request_symbols - chain_symbols)}"
    )
    print(
        f"request_symbol_extra_count:       "
        f"{len(chain_symbols - request_symbols)}"
    )
    print("old_104940_population_retired:    True")
    print("old_stage04_symbol_restriction_authorized:False")
    print(
        f"full_v1120_contract_universe_bound:"
        f"{ready}"
    )
    print(f"per_symbol_binding_rows:          {len(request_symbols)}")
    print("contract_lists_materialized:      False")
    print("search_dimension_profiled:        False")
    print("search_caps_bound:                False")
    print("structure_enumeration:            False")
    print("candidate_generation:             False")
    print("strategy_family_eligibility_authority:False")
    print("historical_expectancy_primary_live_ranker:False")
    print("full_cartesian_structure_materialization:False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"binding:                           {binding_path}")
    print(f"per_symbol_binding_manifest:       {per_symbol_path}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
