
from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Mapping

VERSION = "1.0.443"

DECISION_DATE = "2026-08-27"
EXPECTED_ROW_COUNT = 965
EXPECTED_SYMBOL_COUNT = 193
EXPECTED_REQUEST_COUNT = 193
EXPECTED_HORIZONS = (5, 10, 20, 40, 60)

HARD_FREE_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0

V1442_REL = Path(
    "artifacts/current_run/"
    "06_one_request_current_date_canary_workflow_closure_v1442/"
    "one_request_current_date_canary_workflow_closure_result_v1442.json"
)
OPPORTUNITY_REL = Path(
    "artifacts/current_run/03_opportunity/"
    "signalforge_forecast_native_opportunity_v1519.jsonl"
)
ENVELOPES_REL = Path(
    "artifacts/current_run/"
    "06_materialize_193_construction_search_request_envelopes_v1413/"
    "construction_search_request_envelopes_2026_08_27_v1413.jsonl"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "06_opportunity_characterization_scheduling_contract_reconciliation_v1443"
)

IDENTITY_LEAVES = {
    "symbol",
    "underlying_symbol",
    "decision_date",
    "observation_date",
    "quote_date",
    "as_of",
    "horizon",
    "horizon_days",
}

FORBIDDEN_AUTHORITY_TERMS = (
    "strategy_family",
    "family_eligib",
    "eligibility",
    "eligible_family",
    "allowed_family",
    "selected_strategy",
    "strategy_rank",
    "strategy_score",
    "primary_strategy",
)

METADATA_TERMS = (
    "artifact",
    "version",
    "schema",
    "source",
    "provenance",
    "status",
    "hash",
    "sha256",
    "path",
    "file",
    "model_id",
    "run_id",
    "created",
    "updated",
    "timestamp",
)

EXPECTANCY_TERMS = (
    "expectancy",
    "historical_expectancy",
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def jsonl_rows(path: Path) -> list[dict[str, Any]]:
    rows = []

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="strict",
    ) as fh:
        for line_number, line in enumerate(fh, 1):
            text = line.strip()
            if not text:
                continue

            try:
                obj = json.loads(text)
            except Exception as exc:
                raise RuntimeError(
                    f"invalid JSONL at {path}:{line_number}: {exc}"
                ) from exc

            if not isinstance(obj, dict):
                raise RuntimeError(
                    f"non-object JSONL row at {path}:{line_number}"
                )

            rows.append(obj)

    return rows


def first_scalar(
    obj: Any,
    keys: tuple[str, ...],
) -> Any:
    lowered = {key.lower() for key in keys}

    if isinstance(obj, Mapping):
        for key, value in obj.items():
            if str(key).lower() in lowered:
                if value is not None and not isinstance(
                    value,
                    (dict, list, tuple),
                ):
                    return value

        for value in obj.values():
            found = first_scalar(value, keys)
            if found is not None:
                return found

    elif isinstance(obj, (list, tuple)):
        for value in obj:
            found = first_scalar(value, keys)
            if found is not None:
                return found

    return None


def row_symbol(row: Mapping[str, Any]) -> str:
    value = first_scalar(
        row,
        ("symbol", "underlying_symbol"),
    )
    return str(value or "").strip().upper()


def row_decision_date(row: Mapping[str, Any]) -> str:
    value = first_scalar(
        row,
        (
            "decision_date",
            "observation_date",
            "quote_date",
            "as_of",
        ),
    )
    return str(value or "")[:10]


def row_horizon(row: Mapping[str, Any]) -> int | None:
    value = first_scalar(
        row,
        ("horizon_days", "horizon"),
    )

    try:
        return int(value)
    except Exception:
        return None


def flatten_scalars(
    obj: Any,
    prefix: str = "",
) -> dict[str, Any]:
    out = {}

    if isinstance(obj, Mapping):
        for key, value in obj.items():
            path = f"{prefix}.{key}" if prefix else str(key)

            if isinstance(value, Mapping):
                out.update(
                    flatten_scalars(
                        value,
                        path,
                    )
                )
            elif isinstance(value, (list, tuple)):
                # Lists are retained as a metadata descriptor, not scheduler
                # scalar inputs, because list order/membership can encode
                # hidden eligibility or strategy-selection behavior.
                out[path] = {
                    "__list_descriptor__": True,
                    "length": len(value),
                }
            else:
                out[path] = value

    return out


def value_kind(value: Any) -> str:
    if value is None:
        return "null"

    if isinstance(value, bool):
        return "bool"

    if isinstance(value, (int, float)) and not isinstance(
        value,
        bool,
    ):
        try:
            if math.isfinite(float(value)):
                return "numeric"
        except Exception:
            pass
        return "nonfinite_numeric"

    if isinstance(value, str):
        return "string"

    if isinstance(value, Mapping) and value.get(
        "__list_descriptor__"
    ):
        return "list_descriptor"

    return type(value).__name__


def classify_field(path: str) -> str:
    low = path.lower()
    leaf = low.split(".")[-1]

    if leaf in IDENTITY_LEAVES:
        return "IDENTITY_BINDING"

    if any(term in low for term in EXPECTANCY_TERMS):
        return "HISTORICAL_EXPECTANCY_FORBIDDEN_FOR_SCHEDULING"

    if any(term in low for term in FORBIDDEN_AUTHORITY_TERMS):
        return "LEGACY_STRATEGY_AUTHORITY_FORBIDDEN_FOR_SCHEDULING"

    if any(term in low for term in METADATA_TERMS):
        return "METADATA_NOT_SCHEDULING_INPUT"

    return "CHARACTERIZATION_CONTEXT_CANDIDATE"


def summarize_field(
    path: str,
    values: list[Any],
) -> dict[str, Any]:
    kinds = Counter(
        value_kind(value)
        for value in values
    )

    nonnull = [
        value
        for value in values
        if value is not None
    ]

    summary = {
        "path": path,
        "classification":
            classify_field(path),
        "row_count":
            len(values),
        "nonnull_count":
            len(nonnull),
        "coverage_fraction":
            (
                len(nonnull) / len(values)
                if values
                else 0.0
            ),
        "kind_counts":
            dict(sorted(kinds.items())),
    }

    numeric = []

    for value in nonnull:
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            try:
                number = float(value)
            except Exception:
                continue
            if math.isfinite(number):
                numeric.append(number)

    if numeric:
        ordered = sorted(numeric)
        n = len(ordered)

        summary["numeric_summary"] = {
            "count": n,
            "min": ordered[0],
            "median": (
                ordered[n // 2]
                if n % 2
                else (
                    ordered[n // 2 - 1]
                    + ordered[n // 2]
                ) / 2.0
            ),
            "max": ordered[-1],
        }

    simple_values = []

    for value in nonnull:
        if isinstance(
            value,
            (str, int, float, bool),
        ):
            simple_values.append(
                json.dumps(
                    value,
                    sort_keys=True,
                    default=str,
                )
            )

    if simple_values:
        unique = sorted(set(simple_values))
        summary["unique_value_count"] = len(unique)
        summary["sample_values"] = unique[:12]

    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    free_gib = (
        shutil.disk_usage(repo).free
        / (1024 ** 3)
    )
    post_reserve_free_gib = (
        free_gib
        - RESERVE_GIB
    )

    if post_reserve_free_gib < HARD_FREE_FLOOR_GIB:
        raise RuntimeError(
            "disk governance blocked: "
            f"free_gib={free_gib:.3f}, "
            f"reserve_gib={RESERVE_GIB:.3f}, "
            f"post_reserve_free_gib={post_reserve_free_gib:.3f}, "
            f"hard_floor_gib={HARD_FREE_FLOOR_GIB:.3f}"
        )

    v1442_path = repo / V1442_REL
    opportunity_path = repo / OPPORTUNITY_REL
    envelopes_path = repo / ENVELOPES_REL

    for label, path in (
        ("v1442 canary workflow closure", v1442_path),
        ("accepted Opportunity v1.5.19", opportunity_path),
        ("accepted v1413 request envelopes", envelopes_path),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    v1442 = read_json(v1442_path)

    blockers = []

    expected_v1442 = {
        "is_ready": True,
        "decision":
            "ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY_"
            "DOCUMENTED_COMPLETE_ACCEPTED",
        "one_request_current_date_canary_status":
            "COMPLETE_ACCEPTED",
        "construction_search_rebuild_overall_status":
            "ACTIVE_UPDATE",
        "selected_symbol":
            "MCHI",
        "candidate_count":
            512,
        "operator_coverage_count":
            16,
        "frozen_valid_count":
            512,
        "frozen_invalid_count":
            0,
        "opportunity_consumed_by_generator":
            False,
        "opportunity_adapter_pending":
            True,
        "live_193_request_generation_authorized":
            False,
        "forecast_conditioned_valuation_authorized":
            False,
        "construction_layer_close_authorized":
            False,
        "execution_fill_advance_authorized":
            False,
    }

    for key, expected in expected_v1442.items():
        if v1442.get(key) != expected:
            blockers.append(
                f"v1442_{key}_mismatch:"
                f"{v1442.get(key)}!={expected}"
            )

    if blockers:
        raise RuntimeError(
            "v1443 preflight blocked: "
            + "; ".join(blockers)
        )

    opportunity_rows = jsonl_rows(
        opportunity_path
    )
    envelope_rows = jsonl_rows(
        envelopes_path
    )

    if len(opportunity_rows) != EXPECTED_ROW_COUNT:
        blockers.append(
            f"opportunity_row_count:"
            f"{len(opportunity_rows)}!={EXPECTED_ROW_COUNT}"
        )

    if len(envelope_rows) != EXPECTED_REQUEST_COUNT:
        blockers.append(
            f"request_envelope_count:"
            f"{len(envelope_rows)}!={EXPECTED_REQUEST_COUNT}"
        )

    by_request = defaultdict(list)
    opportunity_symbols = set()

    for idx, row in enumerate(opportunity_rows):
        symbol = row_symbol(row)
        decision = row_decision_date(row)
        horizon = row_horizon(row)

        if not symbol:
            blockers.append(
                f"opportunity_row_{idx}_symbol_missing"
            )
            continue

        if decision != DECISION_DATE:
            blockers.append(
                f"opportunity_row_{idx}_decision_date:"
                f"{decision}!={DECISION_DATE}"
            )

        if horizon not in EXPECTED_HORIZONS:
            blockers.append(
                f"opportunity_row_{idx}_horizon_invalid:{horizon}"
            )

        opportunity_symbols.add(symbol)
        by_request[(symbol, decision)].append(
            horizon
        )

    if len(opportunity_symbols) != EXPECTED_SYMBOL_COUNT:
        blockers.append(
            f"opportunity_symbol_count:"
            f"{len(opportunity_symbols)}!={EXPECTED_SYMBOL_COUNT}"
        )

    exact_bundle_count = 0
    bad_bundles = {}

    for key, horizons in sorted(by_request.items()):
        normalized = tuple(sorted(horizons))

        if normalized == EXPECTED_HORIZONS:
            exact_bundle_count += 1
        else:
            bad_bundles[str(key)] = normalized

    if exact_bundle_count != EXPECTED_REQUEST_COUNT:
        blockers.append(
            f"exact_five_horizon_bundle_count:"
            f"{exact_bundle_count}!={EXPECTED_REQUEST_COUNT}"
        )

    envelope_keys = set()

    for idx, row in enumerate(envelope_rows):
        symbol = row_symbol(row)
        decision = row_decision_date(row)

        if not symbol:
            blockers.append(
                f"envelope_row_{idx}_symbol_missing"
            )
            continue

        if decision != DECISION_DATE:
            blockers.append(
                f"envelope_row_{idx}_decision_date:"
                f"{decision}!={DECISION_DATE}"
            )

        envelope_keys.add(
            (symbol, decision)
        )

    opportunity_keys = set(
        by_request
    )

    missing_from_opportunity = sorted(
        envelope_keys
        - opportunity_keys
    )
    extra_in_opportunity = sorted(
        opportunity_keys
        - envelope_keys
    )

    if missing_from_opportunity:
        blockers.append(
            "request_keys_missing_from_opportunity:"
            + ",".join(
                f"{s}|{d}"
                for s, d in missing_from_opportunity
            )
        )

    if extra_in_opportunity:
        blockers.append(
            "opportunity_keys_not_in_requests:"
            + ",".join(
                f"{s}|{d}"
                for s, d in extra_in_opportunity
            )
        )

    flattened_rows = [
        flatten_scalars(row)
        for row in opportunity_rows
    ]

    all_paths = sorted({
        path
        for row in flattened_rows
        for path in row
    })

    field_values = {
        path: [
            row.get(path)
            for row in flattened_rows
        ]
        for path in all_paths
    }

    field_summaries = [
        summarize_field(
            path,
            field_values[path],
        )
        for path in all_paths
    ]

    classification_counts = Counter(
        summary["classification"]
        for summary in field_summaries
    )

    context_candidates = [
        summary
        for summary in field_summaries
        if summary["classification"]
        == "CHARACTERIZATION_CONTEXT_CANDIDATE"
    ]

    numeric_context_candidates = [
        summary
        for summary in context_candidates
        if summary.get(
            "numeric_summary"
        )
    ]

    categorical_context_candidates = [
        summary
        for summary in context_candidates
        if (
            "numeric_summary" not in summary
            and summary.get(
                "unique_value_count",
                10**9,
            ) <= 64
            and summary["coverage_fraction"] > 0
        )
    ]

    legacy_forbidden = [
        summary
        for summary in field_summaries
        if summary["classification"]
        == "LEGACY_STRATEGY_AUTHORITY_FORBIDDEN_FOR_SCHEDULING"
    ]

    expectancy_forbidden = [
        summary
        for summary in field_summaries
        if summary["classification"]
        == "HISTORICAL_EXPECTANCY_FORBIDDEN_FOR_SCHEDULING"
    ]

    # Presence of legacy fields is not a blocker. The contract explicitly
    # excludes them from scheduling authority.
    ready = not blockers

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    schema_path = (
        out_dir
        / "opportunity_characterization_field_inventory_v1443.json"
    )

    write_json(
        schema_path,
        {
            "artifact_type":
                "signalforge_opportunity_characterization_field_inventory",
            "runtime_version":
                VERSION,
            "source": {
                "path":
                    str(opportunity_path.resolve()),
                "sha256":
                    sha256_file(opportunity_path),
                "row_count":
                    len(opportunity_rows),
            },
            "classification_counts":
                dict(sorted(classification_counts.items())),
            "fields":
                field_summaries,
        },
    )

    contract = {
        "artifact_type":
            "signalforge_opportunity_characterization_scheduling_input_contract",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "OPPORTUNITY_CHARACTERIZATION_SCHEDULING_INPUT_CONTRACT_"
            "RECONCILED_ACCEPTED"
            if ready
            else "OPPORTUNITY_CHARACTERIZATION_SCHEDULING_INPUT_CONTRACT_BLOCKED"
        ),
        "binding": {
            "decision_date":
                DECISION_DATE,
            "opportunity_row_count":
                len(opportunity_rows),
            "opportunity_symbol_count":
                len(opportunity_symbols),
            "request_count":
                len(envelope_keys),
            "exact_five_horizon_bundle_count":
                exact_bundle_count,
            "horizons":
                list(EXPECTED_HORIZONS),
            "missing_request_key_count":
                len(missing_from_opportunity),
            "extra_opportunity_key_count":
                len(extra_in_opportunity),
        },
        "field_contract": {
            "scalar_field_count":
                len(field_summaries),
            "classification_counts":
                dict(sorted(classification_counts.items())),
            "numeric_characterization_context_paths":
                [
                    summary["path"]
                    for summary in numeric_context_candidates
                ],
            "categorical_characterization_context_paths":
                [
                    summary["path"]
                    for summary in categorical_context_candidates
                ],
            "legacy_strategy_authority_paths_forbidden":
                [
                    summary["path"]
                    for summary in legacy_forbidden
                ],
            "historical_expectancy_paths_forbidden":
                [
                    summary["path"]
                    for summary in expectancy_forbidden
                ],
            "field_inventory":
                str(schema_path.resolve()),
            "field_inventory_sha256":
                sha256_file(schema_path),
        },
        "scheduler_authority": {
            "opportunity_role":
                "CHARACTERIZATION_CONTEXT_ONLY",
            "may_reorder_operator_scheduling":
                True,
            "may_reorder_strike_or_expiry_search_priority":
                True,
            "may_eliminate_topology_operator":
                False,
            "may_change_hard_numeric_caps":
                False,
            "may_change_bounded_risk_policy":
                False,
            "may_override_forecast_quantitative_authority":
                False,
            "may_be_final_live_ranker":
                False,
            "may_use_strategy_family_eligibility":
                False,
            "may_use_historical_expectancy":
                False,
            "coverage_first_round_robin_preserved":
                True,
        },
        "implementation_boundary": {
            "source_mutation":
                False,
            "workflow_mutation":
                False,
            "candidate_generation":
                False,
            "live_193_request_generation":
                False,
            "forecast_conditioned_valuation":
                False,
            "execution_fill_advance":
                False,
            "next_canary_symbol":
                "MCHI",
            "next_gate":
                "INSTALL_OPPORTUNITY_CONTEXT_SCHEDULING_ADAPTER_AND_RUN_MCHI_ABLATION",
        },
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
    }

    contract_path = (
        out_dir
        / "opportunity_characterization_scheduling_input_contract_v1443.json"
    )

    write_json(
        contract_path,
        contract,
    )

    result = {
        "artifact_type":
            "signalforge_opportunity_characterization_scheduling_contract_reconciliation_result",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            contract["decision"],
        "opportunity_row_count":
            len(opportunity_rows),
        "opportunity_symbol_count":
            len(opportunity_symbols),
        "request_count":
            len(envelope_keys),
        "exact_five_horizon_bundle_count":
            exact_bundle_count,
        "scalar_field_count":
            len(field_summaries),
        "numeric_characterization_context_field_count":
            len(numeric_context_candidates),
        "categorical_characterization_context_field_count":
            len(categorical_context_candidates),
        "legacy_strategy_authority_field_count":
            len(legacy_forbidden),
        "historical_expectancy_field_count":
            len(expectancy_forbidden),
        "opportunity_role":
            "CHARACTERIZATION_CONTEXT_ONLY",
        "may_reorder_operator_scheduling":
            True,
        "may_eliminate_topology_operator":
            False,
        "may_change_hard_numeric_caps":
            False,
        "coverage_first_round_robin_preserved":
            True,
        "strategy_family_eligibility_authority":
            False,
        "historical_expectancy_scheduler_input":
            False,
        "source_mutation":
            False,
        "workflow_mutation":
            False,
        "candidate_generation":
            False,
        "live_193_request_generation":
            False,
        "forecast_conditioned_valuation":
            False,
        "execution_fill_advance":
            False,
        "field_inventory":
            str(schema_path.resolve()),
        "contract":
            str(contract_path.resolve()),
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate":
            contract["implementation_boundary"]["next_gate"],
    }

    result_path = (
        out_dir
        / "opportunity_characterization_scheduling_contract_reconciliation_result_v1443.json"
    )

    write_json(
        result_path,
        result,
    )

    print(
        "--- Opportunity characterization scheduling-contract reconciliation "
        "v1.0.443 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(
        f"opportunity_row_count:            "
        f"{len(opportunity_rows)}"
    )
    print(
        f"opportunity_symbol_count:         "
        f"{len(opportunity_symbols)}"
    )
    print(
        f"request_count:                    "
        f"{len(envelope_keys)}"
    )
    print(
        f"exact_five_horizon_bundle_count:  "
        f"{exact_bundle_count}"
    )
    print(
        f"horizons:                         "
        f"{EXPECTED_HORIZONS}"
    )
    print(
        f"scalar_field_count:               "
        f"{len(field_summaries)}"
    )
    print(
        "numeric_characterization_context_field_count:"
        f"{len(numeric_context_candidates)}"
    )
    print(
        "categorical_characterization_context_field_count:"
        f"{len(categorical_context_candidates)}"
    )
    print(
        "legacy_strategy_authority_field_count:"
        f"{len(legacy_forbidden)}"
    )
    print(
        "historical_expectancy_field_count:"
        f"{len(expectancy_forbidden)}"
    )
    print(
        "opportunity_role:                 "
        "CHARACTERIZATION_CONTEXT_ONLY"
    )
    print(
        "may_reorder_operator_scheduling:  True"
    )
    print(
        "may_reorder_strike_or_expiry_search_priority:True"
    )
    print(
        "may_eliminate_topology_operator:  False"
    )
    print(
        "may_change_hard_numeric_caps:     False"
    )
    print(
        "may_override_forecast_quantitative_authority:False"
    )
    print(
        "coverage_first_round_robin_preserved:True"
    )
    print(
        "strategy_family_eligibility_authority:False"
    )
    print(
        "historical_expectancy_scheduler_input:False"
    )
    print("source_mutation:                  False")
    print("workflow_mutation:                False")
    print("candidate_generation:             False")
    print("live_193_request_generation:      False")
    print("forecast_conditioned_valuation:   False")
    print("execution_fill_advance:           False")
    print(
        f"free_gib:                         "
        f"{free_gib:.3f}"
    )
    print(
        f"post_reserve_free_gib:            "
        f"{post_reserve_free_gib:.3f}"
    )
    print(
        f"blocker_count:                     "
        f"{len(blockers)}"
    )

    if numeric_context_candidates:
        print()
        print("--- numeric characterization context candidates ---")
        for summary in numeric_context_candidates:
            print(
                f"{summary['path']}: "
                f"coverage={summary['coverage_fraction']:.6f} "
                f"summary={summary.get('numeric_summary')}"
            )

    if categorical_context_candidates:
        print()
        print("--- categorical characterization context candidates ---")
        for summary in categorical_context_candidates:
            print(
                f"{summary['path']}: "
                f"coverage={summary['coverage_fraction']:.6f} "
                f"unique={summary.get('unique_value_count')} "
                f"samples={summary.get('sample_values')}"
            )

    if legacy_forbidden:
        print()
        print("--- legacy strategy-authority fields explicitly forbidden ---")
        for summary in legacy_forbidden:
            print(summary["path"])

    if expectancy_forbidden:
        print()
        print("--- historical expectancy fields explicitly forbidden ---")
        for summary in expectancy_forbidden:
            print(summary["path"])

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(
        f"field_inventory:                   "
        f"{schema_path}"
    )
    print(
        f"contract:                          "
        f"{contract_path}"
    )
    print(
        f"next_gate:                         "
        f"{result['next_gate']}"
    )
    print(
        f"evidence:                          "
        f"{result_path}"
    )

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
