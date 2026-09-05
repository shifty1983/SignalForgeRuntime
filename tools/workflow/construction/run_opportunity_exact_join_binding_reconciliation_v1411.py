
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
from collections import Counter
from pathlib import Path
from typing import Any

VERSION = "1.0.411"

V1410_RESULT_REL = Path(
    "artifacts/current_run/"
    "06_bounded_forecast_opportunity_construction_search_request_contract_v1410/"
    "bounded_forecast_opportunity_construction_search_request_contract_binding_v1410.json"
)
V1410_CONTRACT_REL = Path(
    "artifacts/current_run/"
    "06_bounded_forecast_opportunity_construction_search_request_contract_v1410/"
    "bounded_forecast_opportunity_construction_search_request_contract_v1410.json"
)
V1408_REL = Path(
    "artifacts/current_run/"
    "05_closed_forecast_existing_opportunity_handoff_revalidation_v1408/"
    "closed_forecast_existing_opportunity_handoff_revalidation_result_v1408.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "06_opportunity_exact_join_binding_reconciliation_v1411"
)

EXPECTED_DATE = "2026-08-27"
EXPECTED_ROWS = 965
EXPECTED_SYMBOLS = 193
EXPECTED_HORIZONS = [5, 10, 20, 40, 60]

SYMBOL_LEAVES = {"symbol", "ticker", "underlying"}
DATE_LEAVES = {"decision_date", "date", "as_of_date"}
HORIZON_LEAVES = {"horizon_days", "horizon", "forecast_horizon"}

MAX_PATH_DEPTH = 10
MAX_VALID_CANDIDATES_PER_KIND = 20
MAX_COMBINATIONS = 8000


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


def get_by_dotted(obj: Any, dotted: str) -> Any:
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict):
            return None
        if part not in cur:
            return None
        cur = cur[part]
    return cur


def leaf_name(dotted: str) -> str:
    return dotted.split(".")[-1]


def collect_named_paths(
    obj: Any,
    wanted: set[str],
    prefix: tuple[str, ...] = (),
    depth: int = 0,
) -> set[str]:
    out: set[str] = set()

    if depth > MAX_PATH_DEPTH:
        return out

    if isinstance(obj, dict):
        for key, value in obj.items():
            path = prefix + (key,)

            if key in wanted:
                out.add(".".join(path))

            if isinstance(value, dict):
                out |= collect_named_paths(
                    value,
                    wanted,
                    path,
                    depth + 1,
                )

    return out


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []

    with path.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line_number, line in enumerate(fh, 1):
            raw = line.strip()
            if not raw:
                continue

            row = json.loads(raw)

            if not isinstance(row, dict):
                raise RuntimeError(
                    f"non-object JSONL row at {path}:{line_number}"
                )

            rows.append(row)

    return rows


def normalize_date(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    if len(value) < 10:
        return None
    return value[:10]


def normalize_symbol(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value if value else None


def normalize_horizon(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except Exception:
        return None


def profile_candidate(
    rows: list[dict[str, Any]],
    path: str,
    kind: str,
    forecast_symbols: set[str],
) -> dict[str, Any]:
    values = []

    for row in rows:
        raw = get_by_dotted(row, path)

        if kind == "symbol":
            value = normalize_symbol(raw)
        elif kind == "date":
            value = normalize_date(raw)
        elif kind == "horizon":
            value = normalize_horizon(raw)
        else:
            raise ValueError(kind)

        values.append(value)

    nonnull = [v for v in values if v is not None]
    counts = Counter(nonnull)
    unique = sorted(set(nonnull), key=str)

    if kind == "symbol":
        valid = (
            len(nonnull) == EXPECTED_ROWS
            and len(set(nonnull)) == EXPECTED_SYMBOLS
            and set(nonnull) == forecast_symbols
        )
    elif kind == "date":
        valid = (
            len(nonnull) == EXPECTED_ROWS
            and set(nonnull) == {EXPECTED_DATE}
        )
    else:
        horizon_counts = Counter(nonnull)
        valid = (
            len(nonnull) == EXPECTED_ROWS
            and sorted(set(nonnull)) == EXPECTED_HORIZONS
            and all(
                horizon_counts[h] == EXPECTED_SYMBOLS
                for h in EXPECTED_HORIZONS
            )
        )

    return {
        "path": path,
        "kind": kind,
        "valid": valid,
        "nonnull_count": len(nonnull),
        "null_count": len(values) - len(nonnull),
        "unique_count": len(set(nonnull)),
        "unique_values": unique[:250],
        "top_counts": [
            {"value": value, "count": count}
            for value, count in counts.most_common(30)
        ],
    }


def derive_keys(
    rows: list[dict[str, Any]],
    binding: dict[str, str],
) -> tuple[set[tuple[str, str, int]], int, int]:
    keys = set()
    duplicates = 0
    invalid = 0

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

        if (
            symbol is None
            or decision_date is None
            or horizon is None
        ):
            invalid += 1
            continue

        key = (symbol, decision_date, horizon)

        if key in keys:
            duplicates += 1
        keys.add(key)

    return keys, duplicates, invalid


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1410_result_path = repo / V1410_RESULT_REL
    v1410_contract_path = repo / V1410_CONTRACT_REL
    v1408_path = repo / V1408_REL

    for label, path in (
        ("v1410 blocked result", v1410_result_path),
        ("v1410 blocked contract", v1410_contract_path),
        ("v1408 accepted handoff", v1408_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1410_result = read_json(v1410_result_path)
    v1410_contract = read_json(v1410_contract_path)
    v1408 = read_json(v1408_path)

    blockers = []

    if v1410_result.get("is_ready") is not False:
        blockers.append("v1410_not_blocked_as_expected")

    if v1410_result.get("decision") != (
        "BOUNDED_CONSTRUCTION_SEARCH_REQUEST_CONTRACT_BINDING_BLOCKED"
    ):
        blockers.append("v1410_decision_mismatch")

    if v1410_result.get("workflow_mutation") is not False:
        blockers.append("v1410_unexpected_workflow_mutation")

    expected_v1410_blockers = {
        "opportunity_join_binding_failed",
        "opportunity_unique_key_count_mismatch:0",
        "opportunity_symbol_count_mismatch:0",
        "opportunity_horizon_mismatch:[]",
        "opportunity_complete_symbol_count_mismatch:0",
        "forecast_opportunity_keysets_not_equal:missing_opp=965:extra_opp=0",
    }

    actual_v1410_blockers = set(
        v1410_result.get("blockers") or []
    )

    missing_expected = sorted(
        expected_v1410_blockers - actual_v1410_blockers
    )

    if missing_expected:
        blockers.append(
            "v1410_expected_blockers_missing:"
            + ",".join(missing_expected)
        )

    if v1408.get("is_ready") is not True:
        blockers.append("v1408_not_ready")
    if v1408.get("opportunity_rows") != EXPECTED_ROWS:
        blockers.append("v1408_opportunity_rows_not_965")
    if v1408.get("opportunity_symbols") != EXPECTED_SYMBOLS:
        blockers.append("v1408_opportunity_symbols_not_193")
    if v1408.get("opportunity_horizons") != EXPECTED_HORIZONS:
        blockers.append("v1408_opportunity_horizons_mismatch")
    if v1408.get("opportunity_unique_join_keys") != EXPECTED_ROWS:
        blockers.append("v1408_opportunity_unique_keys_not_965")
    if v1408.get("opportunity_duplicate_join_keys") != 0:
        blockers.append("v1408_opportunity_duplicate_keys_nonzero")
    if v1408.get("forecast_join_matched") != EXPECTED_ROWS:
        blockers.append("v1408_forecast_join_not_965")
    if v1408.get("forecast_join_missing") != 0:
        blockers.append("v1408_forecast_join_missing_nonzero")
    if v1408.get("forecast_join_extra") != 0:
        blockers.append("v1408_forecast_join_extra_nonzero")

    input_authorities = v1410_contract.get(
        "input_authorities"
    ) or {}

    forecast_path_raw = (
        input_authorities
        .get("forecast", {})
        .get("path")
    )
    opportunity_path_raw = (
        input_authorities
        .get("opportunity", {})
        .get("path")
    )

    forecast_binding = (
        v1410_contract
        .get("field_bindings", {})
        .get("forecast")
    )

    if not forecast_path_raw:
        blockers.append("v1410_forecast_path_missing")
    if not opportunity_path_raw:
        blockers.append("v1410_opportunity_path_missing")
    if not isinstance(forecast_binding, dict):
        blockers.append("v1410_forecast_binding_missing")

    if blockers:
        raise RuntimeError(
            "v1411 preflight blocked: " + "; ".join(blockers)
        )

    forecast_path = Path(forecast_path_raw).resolve()
    opportunity_path = Path(opportunity_path_raw).resolve()

    for label, path in (
        ("Forecast authority", forecast_path),
        ("Opportunity authority", opportunity_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    forecast_before = snapshot(forecast_path)
    opportunity_before = snapshot(opportunity_path)

    forecast_rows = load_jsonl(forecast_path)
    opportunity_rows = load_jsonl(opportunity_path)

    if len(opportunity_rows) != EXPECTED_ROWS:
        blockers.append(
            f"opportunity_physical_row_count_not_965:{len(opportunity_rows)}"
        )

    forecast_keys, forecast_dupes, forecast_invalid = derive_keys(
        forecast_rows,
        forecast_binding,
    )

    forecast_current_keys = {
        key
        for key in forecast_keys
        if key[1] == EXPECTED_DATE
    }

    if len(forecast_current_keys) != EXPECTED_ROWS:
        blockers.append(
            f"forecast_current_key_count_not_965:{len(forecast_current_keys)}"
        )
    if forecast_dupes != 0:
        blockers.append(
            f"forecast_duplicate_key_count_nonzero:{forecast_dupes}"
        )
    if forecast_invalid != 0:
        blockers.append(
            f"forecast_invalid_binding_rows_nonzero:{forecast_invalid}"
        )

    forecast_symbols = {
        symbol
        for symbol, decision_date, horizon
        in forecast_current_keys
    }

    all_named_paths = {
        "symbol": set(),
        "date": set(),
        "horizon": set(),
    }

    for row in opportunity_rows:
        all_named_paths["symbol"] |= collect_named_paths(
            row,
            SYMBOL_LEAVES,
        )
        all_named_paths["date"] |= collect_named_paths(
            row,
            DATE_LEAVES,
        )
        all_named_paths["horizon"] |= collect_named_paths(
            row,
            HORIZON_LEAVES,
        )

    profiles = {}

    for kind in ("symbol", "date", "horizon"):
        profiles[kind] = [
            profile_candidate(
                opportunity_rows,
                path,
                kind,
                forecast_symbols,
            )
            for path in sorted(all_named_paths[kind])
        ]

    valid_symbol = [
        rec["path"]
        for rec in profiles["symbol"]
        if rec["valid"]
    ]
    valid_date = [
        rec["path"]
        for rec in profiles["date"]
        if rec["valid"]
    ]
    valid_horizon = [
        rec["path"]
        for rec in profiles["horizon"]
        if rec["valid"]
    ]

    for kind, valid in (
        ("symbol", valid_symbol),
        ("date", valid_date),
        ("horizon", valid_horizon),
    ):
        if not valid:
            blockers.append(
                f"no_valid_opportunity_{kind}_candidate"
            )
        if len(valid) > MAX_VALID_CANDIDATES_PER_KIND:
            blockers.append(
                f"too_many_valid_opportunity_{kind}_candidates:{len(valid)}"
            )

    exact_bindings = []
    tested_combinations = 0

    if not blockers:
        total_combos = (
            len(valid_symbol)
            * len(valid_date)
            * len(valid_horizon)
        )

        if total_combos > MAX_COMBINATIONS:
            blockers.append(
                f"candidate_binding_combination_limit_exceeded:{total_combos}"
            )
        else:
            for symbol_path, date_path, horizon_path in itertools.product(
                valid_symbol,
                valid_date,
                valid_horizon,
            ):
                tested_combinations += 1

                binding = {
                    "symbol_path": symbol_path,
                    "decision_date_path": date_path,
                    "horizon_path": horizon_path,
                }

                keys, dupes, invalid = derive_keys(
                    opportunity_rows,
                    binding,
                )

                current_keys = {
                    key
                    for key in keys
                    if key[1] == EXPECTED_DATE
                }

                if (
                    invalid == 0
                    and dupes == 0
                    and len(current_keys) == EXPECTED_ROWS
                    and current_keys == forecast_current_keys
                ):
                    exact_bindings.append({
                        "binding": binding,
                        "key_count": len(current_keys),
                        "duplicate_key_count": dupes,
                        "invalid_row_count": invalid,
                        "forecast_keyset_exact_match": True,
                    })

    if len(exact_bindings) != 1:
        blockers.append(
            f"exact_opportunity_binding_count_not_1:{len(exact_bindings)}"
        )

    selected_binding = (
        exact_bindings[0]["binding"]
        if len(exact_bindings) == 1
        else None
    )

    if selected_binding is not None:
        selected_keys, selected_dupes, selected_invalid = derive_keys(
            opportunity_rows,
            selected_binding,
        )

        selected_current = {
            key
            for key in selected_keys
            if key[1] == EXPECTED_DATE
        }

        per_horizon = Counter(
            horizon
            for symbol, decision_date, horizon
            in selected_current
        )

        per_symbol = Counter(
            symbol
            for symbol, decision_date, horizon
            in selected_current
        )

        if per_horizon != Counter({
            h: EXPECTED_SYMBOLS
            for h in EXPECTED_HORIZONS
        }):
            blockers.append(
                "selected_binding_per_horizon_counts_mismatch:"
                + str(dict(per_horizon))
            )

        if set(per_symbol.values()) != {len(EXPECTED_HORIZONS)}:
            blockers.append(
                "selected_binding_per_symbol_horizon_count_not_5"
            )

        missing = sorted(
            forecast_current_keys - selected_current
        )
        extra = sorted(
            selected_current - forecast_current_keys
        )
    else:
        selected_dupes = None
        selected_invalid = None
        per_horizon = Counter()
        per_symbol = Counter()
        missing = []
        extra = []

    forecast_after = snapshot(forecast_path)
    opportunity_after = snapshot(opportunity_path)

    if forecast_before != forecast_after:
        blockers.append("forecast_changed_during_v1411")
    if opportunity_before != opportunity_after:
        blockers.append("opportunity_changed_during_v1411")

    ready = not blockers

    binding_manifest = {
        "artifact_type":
            "signalforge_opportunity_exact_join_binding_reconciliation",
        "runtime_version":
            VERSION,
        "status":
            "BOUND_EXACT" if ready else "BLOCKED",
        "forecast_authority":
            forecast_after,
        "opportunity_authority":
            opportunity_after,
        "forecast_binding":
            forecast_binding,
        "opportunity_candidate_paths": {
            kind: sorted(paths)
            for kind, paths in all_named_paths.items()
        },
        "opportunity_candidate_profiles":
            profiles,
        "valid_candidate_paths": {
            "symbol": valid_symbol,
            "decision_date": valid_date,
            "horizon": valid_horizon,
        },
        "tested_binding_combinations":
            tested_combinations,
        "exact_binding_count":
            len(exact_bindings),
        "exact_bindings":
            exact_bindings,
        "selected_binding":
            selected_binding,
        "selected_binding_validation": {
            "current_date":
                EXPECTED_DATE,
            "row_count":
                EXPECTED_ROWS if selected_binding else None,
            "symbol_count":
                EXPECTED_SYMBOLS if selected_binding else None,
            "horizons":
                EXPECTED_HORIZONS if selected_binding else None,
            "per_horizon_counts":
                dict(sorted(per_horizon.items())),
            "per_symbol_horizon_count_values":
                sorted(set(per_symbol.values())),
            "duplicate_join_keys":
                selected_dupes,
            "invalid_rows":
                selected_invalid,
            "forecast_missing_keys":
                len(missing),
            "forecast_extra_keys":
                len(extra),
            "forecast_keyset_exact_match":
                (not missing and not extra)
                if selected_binding
                else False,
        },
        "reconciliation": {
            "v1410_failure_class":
                "GENERIC_OPPORTUNITY_FIELD_BINDER_AMBIGUITY",
            "construction_request_contract_semantics_changed":
                False,
            "request_unit_changed":
                False,
            "request_unit":
                "SYMBOL_DECISION_DATE",
            "request_count":
                193,
            "horizon_bundle":
                EXPECTED_HORIZONS,
            "workflow_mutation":
                False,
        },
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = (
        out_dir
        / "opportunity_exact_join_binding_reconciliation_v1411.json"
    )
    write_json(manifest_path, binding_manifest)

    result = {
        "artifact_type":
            "signalforge_opportunity_exact_join_binding_reconciliation_result",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "OPPORTUNITY_EXACT_FORECAST_JOIN_BINDING_RECONCILED_READY"
            if ready
            else "OPPORTUNITY_EXACT_JOIN_BINDING_RECONCILIATION_BLOCKED"
        ),
        "v1410_failure_class":
            "GENERIC_OPPORTUNITY_FIELD_BINDER_AMBIGUITY",
        "opportunity_rows":
            len(opportunity_rows),
        "forecast_current_keys":
            len(forecast_current_keys),
        "candidate_symbol_path_count":
            len(all_named_paths["symbol"]),
        "candidate_date_path_count":
            len(all_named_paths["date"]),
        "candidate_horizon_path_count":
            len(all_named_paths["horizon"]),
        "valid_symbol_path_count":
            len(valid_symbol),
        "valid_date_path_count":
            len(valid_date),
        "valid_horizon_path_count":
            len(valid_horizon),
        "tested_binding_combinations":
            tested_combinations,
        "exact_binding_count":
            len(exact_bindings),
        "selected_binding":
            selected_binding,
        "selected_binding_unique_keys":
            EXPECTED_ROWS if selected_binding else None,
        "selected_binding_duplicate_keys":
            selected_dupes,
        "selected_binding_invalid_rows":
            selected_invalid,
        "selected_binding_forecast_missing_keys":
            len(missing),
        "selected_binding_forecast_extra_keys":
            len(extra),
        "selected_binding_forecast_exact_match":
            (not missing and not extra)
            if selected_binding
            else False,
        "request_contract_semantics_changed":
            False,
        "request_unit":
            "SYMBOL_DECISION_DATE",
        "request_count":
            193,
        "required_horizons":
            EXPECTED_HORIZONS,
        "forecast_mutation":
            False,
        "opportunity_mutation":
            False,
        "workflow_mutation":
            False,
        "binding_manifest":
            str(manifest_path),
        "binding_manifest_sha256":
            sha256_file(manifest_path),
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "REBIND_V1410_CONSTRUCTION_SEARCH_REQUEST_CONTRACT_WITH_EXACT_OPPORTUNITY_PATHS"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1411_BLOCKERS"
        ),
    }

    result_path = (
        out_dir
        / "opportunity_exact_join_binding_reconciliation_result_v1411.json"
    )
    write_json(result_path, result)

    print(
        "--- Opportunity exact Forecast join binding reconciliation "
        "v1.0.411 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(
        f"v1410_failure_class:              "
        f"{result['v1410_failure_class']}"
    )
    print(f"opportunity_rows:                 {len(opportunity_rows)}")
    print(f"forecast_current_keys:            {len(forecast_current_keys)}")
    print(
        f"candidate_symbol_path_count:      "
        f"{len(all_named_paths['symbol'])}"
    )
    print(
        f"candidate_date_path_count:        "
        f"{len(all_named_paths['date'])}"
    )
    print(
        f"candidate_horizon_path_count:     "
        f"{len(all_named_paths['horizon'])}"
    )
    print(f"valid_symbol_path_count:          {len(valid_symbol)}")
    print(f"valid_date_path_count:            {len(valid_date)}")
    print(f"valid_horizon_path_count:         {len(valid_horizon)}")
    print(f"tested_binding_combinations:      {tested_combinations}")
    print(f"exact_binding_count:              {len(exact_bindings)}")
    print(f"selected_binding:                 {selected_binding}")
    print(
        f"selected_binding_unique_keys:     "
        f"{EXPECTED_ROWS if selected_binding else None}"
    )
    print(f"selected_binding_duplicate_keys:  {selected_dupes}")
    print(f"selected_binding_invalid_rows:    {selected_invalid}")
    print(f"forecast_missing_keys:            {len(missing)}")
    print(f"forecast_extra_keys:              {len(extra)}")
    print(
        f"forecast_exact_match:             "
        f"{(not missing and not extra) if selected_binding else False}"
    )
    print("request_contract_semantics_changed:False")
    print("request_unit:                     SYMBOL_DECISION_DATE")
    print("request_count:                    193")
    print(f"required_horizons:                {EXPECTED_HORIZONS}")
    print("forecast_mutation:                False")
    print("opportunity_mutation:             False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    if valid_symbol:
        print()
        print("--- valid symbol candidate paths ---")
        for path in valid_symbol:
            print(f"  {path}")

    if valid_date:
        print()
        print("--- valid decision-date candidate paths ---")
        for path in valid_date:
            print(f"  {path}")

    if valid_horizon:
        print()
        print("--- valid horizon candidate paths ---")
        for path in valid_horizon:
            print(f"  {path}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"binding_manifest:                  {manifest_path}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
