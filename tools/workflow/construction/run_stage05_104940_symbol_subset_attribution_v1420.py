
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

VERSION = "1.0.420"

V1419_REL = Path(
    "artifacts/current_run/"
    "06_stage05_adapter_contracts_producer_trace_v1419/"
    "stage05_adapter_contracts_producer_trace_result_v1419.json"
)
V1413_REL = Path(
    "artifacts/current_run/"
    "06_materialize_193_construction_search_request_envelopes_v1413/"
    "materialize_193_construction_search_request_envelopes_result_v1413.json"
)
RUNNER_REL = Path(
    "tools/workflow/construction/"
    "run_stage05_construction_preflight_v1073.py"
)
CHAIN_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
SYMBOL_RESULTS_REL = Path(
    "artifacts/current_run/05_construction/preflight/symbols"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "06_stage05_104940_symbol_subset_attribution_v1420"
)

EXPECTED_CHAIN_ROWS = 168416
EXPECTED_CHAIN_SYMBOLS = 193
EXPECTED_STAGE04_ROWS = 360
EXPECTED_STAGE04_SYMBOLS = 36
EXPECTED_STAGE05_ADAPTED = 104940
EXPECTED_NON_STAGE04_SYMBOLS = 157
DECISION_DATE = "2026-08-27"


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


def parse_path_constant(source: Path, name: str) -> Path | None:
    text = source.read_text(encoding="utf-8-sig", errors="strict")
    tree = ast.parse(text, filename=str(source))

    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue

        targets = [
            t.id
            for t in node.targets
            if isinstance(t, ast.Name)
        ]

        if name not in targets:
            continue

        value = node.value

        if (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Name)
            and value.func.id == "Path"
            and value.args
            and isinstance(value.args[0], ast.Constant)
            and isinstance(value.args[0].value, str)
        ):
            return Path(value.args[0].value)

        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            return Path(value.value)

    return None


def read_jsonl(path: Path) -> list[dict[str, Any]]:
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


def norm_symbol(value: Any) -> str | None:
    if not isinstance(value, str):
        return None

    value = value.strip().upper()
    return value or None


def norm_right(value: Any) -> str | None:
    if value is None:
        return None

    text = str(value).strip().lower()

    if text in {"c", "call", "calls"}:
        return "call"
    if text in {"p", "put", "puts"}:
        return "put"

    return None


def norm_date(value: Any) -> str | None:
    if value is None:
        return None

    text = str(value).strip()

    if len(text) >= 10:
        return text[:10]

    return None


def norm_strike(value: Any) -> float | None:
    try:
        strike = float(value)
    except Exception:
        return None

    return strike if strike > 0 else None


def canonical_contract_id(row: dict[str, Any]) -> str | None:
    symbol = norm_symbol(
        row.get("symbol")
        or row.get("underlying_symbol")
    )
    expiration = norm_date(
        row.get("expiration")
        or row.get("expiration_date")
    )
    right = norm_right(
        row.get("right")
        or row.get("option_type")
        or row.get("option_right")
    )
    strike = norm_strike(row.get("strike"))

    if None in (symbol, expiration, right, strike):
        return None

    return (
        f"{symbol}|{expiration}|{right}|"
        f"{strike:.8f}"
    )


def read_request_symbols(path: Path) -> set[str]:
    symbols = set()

    with path.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line in fh:
            raw = line.strip()

            if not raw:
                continue

            row = json.loads(raw)
            identity = row.get("identity") or {}
            symbol = norm_symbol(identity.get("symbol"))

            if symbol:
                symbols.add(symbol)

    return symbols


def collect_numeric_leafs(
    obj: Any,
    prefix: tuple[str, ...] = (),
) -> dict[str, float]:
    out = {}

    if isinstance(obj, dict):
        for key, value in obj.items():
            out.update(
                collect_numeric_leafs(
                    value,
                    prefix + (str(key),),
                )
            )
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        out[".".join(prefix)] = float(obj)

    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1419_path = repo / V1419_REL
    v1413_path = repo / V1413_REL
    runner_path = repo / RUNNER_REL
    chain_path = repo / CHAIN_REL
    symbol_results_dir = repo / SYMBOL_RESULTS_REL

    for label, path in (
        ("v1419 result", v1419_path),
        ("v1413 result", v1413_path),
        ("v1073 runner", runner_path),
        ("v1120 current option chain", chain_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1419 = read_json(v1419_path)
    v1413 = read_json(v1413_path)

    blockers = []

    if v1419.get("is_ready") is not True:
        blockers.append("v1419_not_ready")

    if v1419.get("decision") != (
        "STAGE05_ADAPTER_CONTRACTS_PRODUCER_DATAFLOW_TRACED"
    ):
        blockers.append("v1419_decision_mismatch")

    if v1419.get("accepted_chain_contracts") != EXPECTED_CHAIN_ROWS:
        blockers.append("v1419_accepted_chain_count_not_168416")

    if v1419.get("stage05_adapter_contracts") != EXPECTED_STAGE05_ADAPTED:
        blockers.append("v1419_adapter_contract_count_not_104940")

    if v1419.get("adapter_reproduction_ready") is not True:
        blockers.append("v1419_adapter_reproduction_not_ready")

    if v1413.get("is_ready") is not True:
        blockers.append("v1413_not_ready")

    if v1413.get("request_count") != EXPECTED_CHAIN_SYMBOLS:
        blockers.append("v1413_request_count_not_193")

    envelopes_path = Path(v1413["request_envelopes"]).resolve()

    if not envelopes_path.is_file():
        blockers.append(f"request_envelopes_missing:{envelopes_path}")

    candidate_rel = parse_path_constant(
        runner_path,
        "CANDIDATE_REL",
    )

    if candidate_rel is None:
        blockers.append("v1073_CANDIDATE_REL_not_resolved")
        candidate_path = None
    else:
        candidate_path = (
            candidate_rel
            if candidate_rel.is_absolute()
            else repo / candidate_rel
        ).resolve()

        if not candidate_path.is_file():
            blockers.append(
                f"stage04_candidate_basis_missing:{candidate_path}"
            )

    if blockers:
        raise RuntimeError(
            "v1420 preflight blocked: " + "; ".join(blockers)
        )

    request_symbols = read_request_symbols(
        envelopes_path
    )

    stage04_rows = read_jsonl(
        candidate_path
    )
    chain_rows = read_jsonl(
        chain_path
    )

    stage04_symbols = {
        symbol
        for row in stage04_rows
        if (
            symbol := norm_symbol(
                row.get("symbol")
            )
        )
    }

    chain_by_symbol = Counter()
    chain_contract_ids = set()
    invalid_contract_rows = 0

    for row in chain_rows:
        symbol = norm_symbol(
            row.get("symbol")
            or row.get("underlying_symbol")
        )

        if symbol:
            chain_by_symbol[symbol] += 1

        cid = canonical_contract_id(row)

        if cid is None:
            invalid_contract_rows += 1
        else:
            chain_contract_ids.add(cid)

    chain_symbols = set(
        chain_by_symbol
    )

    stage04_subset_contract_count = sum(
        chain_by_symbol[symbol]
        for symbol in stage04_symbols
    )

    non_stage04_symbols = (
        chain_symbols
        - stage04_symbols
    )

    non_stage04_contract_count = sum(
        chain_by_symbol[symbol]
        for symbol in non_stage04_symbols
    )

    stage04_missing_from_requests = (
        stage04_symbols
        - request_symbols
    )
    request_missing_from_chain = (
        request_symbols
        - chain_symbols
    )
    chain_extra_vs_requests = (
        chain_symbols
        - request_symbols
    )

    stage04_strategy_counts = Counter(
        str(row.get("strategy") or "")
        for row in stage04_rows
    )

    per_symbol_candidate_counts = Counter(
        norm_symbol(row.get("symbol"))
        for row in stage04_rows
        if norm_symbol(row.get("symbol"))
    )

    symbol_result_records = []
    adapter_output_total = 0
    adapter_rejected_total = 0
    adapter_input_total = 0
    output_contracts_by_symbol = {}
    rejected_by_symbol = {}
    result_symbols = set()
    numeric_leaf_sums = Counter()

    if symbol_results_dir.is_dir():
        for path in sorted(
            symbol_results_dir.glob("*.json")
        ):
            obj = read_json(path)

            if not isinstance(obj, dict):
                continue

            symbol = norm_symbol(
                obj.get("symbol")
                or path.stem
            )

            if symbol:
                result_symbols.add(symbol)

            adapter_summary = (
                obj.get("adapter_summary")
                if isinstance(
                    obj.get("adapter_summary"),
                    dict,
                )
                else {}
            )

            output_count = int(
                adapter_summary.get(
                    "output_contract_count",
                    0,
                )
                or 0
            )

            rejected_count = int(
                adapter_summary.get(
                    "rejected_row_count",
                    0,
                )
                or 0
            )

            input_count = None

            for key in (
                "input_row_count",
                "input_contract_count",
                "source_row_count",
                "chain_row_count",
            ):
                value = adapter_summary.get(key)

                if isinstance(value, (int, float)):
                    input_count = int(value)
                    break

            adapter_output_total += output_count
            adapter_rejected_total += rejected_count

            if input_count is not None:
                adapter_input_total += input_count

            if symbol:
                output_contracts_by_symbol[symbol] = (
                    output_count
                )
                rejected_by_symbol[symbol] = (
                    rejected_count
                )

            for key, value in collect_numeric_leafs(
                adapter_summary
            ).items():
                numeric_leaf_sums[key] += value

            symbol_result_records.append({
                "path": str(path.resolve()),
                "sha256": sha256_file(path),
                "symbol": symbol,
                "adapter_summary":
                    adapter_summary,
            })

    per_symbol_output_matches_chain = {}

    for symbol in sorted(stage04_symbols):
        if symbol not in output_contracts_by_symbol:
            per_symbol_output_matches_chain[
                symbol
            ] = None
            continue

        per_symbol_output_matches_chain[
            symbol
        ] = (
            output_contracts_by_symbol[symbol]
            == chain_by_symbol[symbol]
        )

    exact_symbol_result_parity = (
        bool(symbol_result_records)
        and result_symbols == stage04_symbols
        and adapter_output_total
            == stage04_subset_contract_count
        and adapter_rejected_total == 0
        and all(
            value is True
            for value in per_symbol_output_matches_chain.values()
        )
    )

    blockers = []

    if len(stage04_rows) != EXPECTED_STAGE04_ROWS:
        blockers.append(
            f"stage04_candidate_row_count_not_360:{len(stage04_rows)}"
        )

    if len(stage04_symbols) != EXPECTED_STAGE04_SYMBOLS:
        blockers.append(
            f"stage04_symbol_count_not_36:{len(stage04_symbols)}"
        )

    if len(chain_rows) != EXPECTED_CHAIN_ROWS:
        blockers.append(
            f"v1120_row_count_not_168416:{len(chain_rows)}"
        )

    if len(chain_symbols) != EXPECTED_CHAIN_SYMBOLS:
        blockers.append(
            f"v1120_symbol_count_not_193:{len(chain_symbols)}"
        )

    if invalid_contract_rows != 0:
        blockers.append(
            f"v1120_invalid_contract_rows:{invalid_contract_rows}"
        )

    if len(chain_contract_ids) != EXPECTED_CHAIN_ROWS:
        blockers.append(
            "v1120_unique_contract_id_count_not_168416:"
            + str(len(chain_contract_ids))
        )

    if stage04_subset_contract_count != EXPECTED_STAGE05_ADAPTED:
        blockers.append(
            "stage04_36_symbol_chain_count_not_104940:"
            + str(stage04_subset_contract_count)
        )

    if len(non_stage04_symbols) != EXPECTED_NON_STAGE04_SYMBOLS:
        blockers.append(
            f"non_stage04_symbol_count_not_157:{len(non_stage04_symbols)}"
        )

    if (
        non_stage04_contract_count
        != EXPECTED_CHAIN_ROWS
        - EXPECTED_STAGE05_ADAPTED
    ):
        blockers.append(
            "non_stage04_contract_count_not_63476:"
            + str(non_stage04_contract_count)
        )

    if stage04_missing_from_requests:
        blockers.append(
            "stage04_symbols_missing_from_new_requests:"
            + ",".join(
                sorted(stage04_missing_from_requests)
            )
        )

    if request_missing_from_chain:
        blockers.append(
            "new_request_symbols_missing_from_v1120_chain:"
            + ",".join(
                sorted(request_missing_from_chain)
            )
        )

    if chain_extra_vs_requests:
        blockers.append(
            "v1120_chain_symbols_extra_vs_new_requests:"
            + ",".join(
                sorted(chain_extra_vs_requests)
            )
        )

    if symbol_results_dir.is_dir():
        if len(symbol_result_records) != EXPECTED_STAGE04_SYMBOLS:
            blockers.append(
                "stage05_symbol_result_count_not_36:"
                + str(len(symbol_result_records))
            )

        if adapter_output_total != EXPECTED_STAGE05_ADAPTED:
            blockers.append(
                "stage05_symbol_result_adapter_output_total_not_104940:"
                + str(adapter_output_total)
            )

        if adapter_rejected_total != 0:
            blockers.append(
                "stage05_symbol_result_adapter_rejected_total_nonzero:"
                + str(adapter_rejected_total)
            )

        mismatched = [
            symbol
            for symbol, match
            in per_symbol_output_matches_chain.items()
            if match is not True
        ]

        if mismatched:
            blockers.append(
                "stage05_symbol_adapter_output_not_equal_full_chain_shard:"
                + ",".join(mismatched[:50])
            )

    ready = not blockers

    stage04_symbol_subset_identity_proven = (
        ready
        and stage04_subset_contract_count
            == EXPECTED_STAGE05_ADAPTED
        and non_stage04_contract_count
            == EXPECTED_CHAIN_ROWS
            - EXPECTED_STAGE05_ADAPTED
    )

    adapter_contract_level_reduction_proven_false = (
        stage04_symbol_subset_identity_proven
        and (
            exact_symbol_result_parity
            or (
                not symbol_results_dir.is_dir()
            )
        )
    )

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    manifest = {
        "artifact_type":
            "signalforge_stage05_104940_symbol_subset_attribution",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "STAGE05_104940_COUNT_EXACTLY_ATTRIBUTED_TO_36_SYMBOL_STAGE04_SUBSET"
            if ready
            else "STAGE05_104940_SYMBOL_SUBSET_ATTRIBUTION_BLOCKED"
        ),
        "authorities": {
            "v1073_runner": {
                "path":
                    str(runner_path.resolve()),
                "sha256":
                    sha256_file(runner_path),
            },
            "stage04_candidate_basis": {
                "path":
                    str(candidate_path),
                "sha256":
                    sha256_file(candidate_path),
            },
            "v1120_current_option_chain": {
                "path":
                    str(chain_path.resolve()),
                "sha256":
                    sha256_file(chain_path),
            },
            "new_request_envelopes": {
                "path":
                    str(envelopes_path),
                "sha256":
                    sha256_file(envelopes_path),
            },
        },
        "population_attribution": {
            "v1120_rows":
                len(chain_rows),
            "v1120_symbols":
                len(chain_symbols),
            "v1120_unique_contract_ids":
                len(chain_contract_ids),
            "stage04_candidate_rows":
                len(stage04_rows),
            "stage04_candidate_symbols":
                len(stage04_symbols),
            "stage04_strategy_count":
                len([
                    key
                    for key in stage04_strategy_counts
                    if key
                ]),
            "stage04_strategy_counts":
                dict(sorted(stage04_strategy_counts.items())),
            "stage04_candidates_per_symbol_values":
                sorted(set(per_symbol_candidate_counts.values())),
            "chain_contracts_on_stage04_36_symbols":
                stage04_subset_contract_count,
            "chain_contracts_on_other_157_symbols":
                non_stage04_contract_count,
            "stage05_reported_adapter_contracts":
                EXPECTED_STAGE05_ADAPTED,
            "stage04_36_symbol_subset_identity_proven":
                stage04_symbol_subset_identity_proven,
        },
        "new_architecture_coverage": {
            "request_symbol_count":
                len(request_symbols),
            "request_symbols_covered_by_v1120":
                len(request_symbols & chain_symbols),
            "request_symbols_missing_from_v1120":
                sorted(request_missing_from_chain),
            "v1120_symbols_extra_vs_requests":
                sorted(chain_extra_vs_requests),
            "old_stage04_symbols_in_new_requests":
                len(stage04_symbols & request_symbols),
            "old_stage04_excluded_symbols_now_in_new_requests":
                len(
                    (
                        request_symbols
                        - stage04_symbols
                    )
                    & chain_symbols
                ),
        },
        "stage05_symbol_worker_parity": {
            "symbol_result_directory_present":
                symbol_results_dir.is_dir(),
            "symbol_result_count":
                len(symbol_result_records),
            "symbol_result_symbols_match_stage04":
                result_symbols
                == stage04_symbols
                if symbol_result_records
                else None,
            "adapter_output_total":
                adapter_output_total
                if symbol_result_records
                else None,
            "adapter_rejected_total":
                adapter_rejected_total
                if symbol_result_records
                else None,
            "adapter_input_total_when_reported":
                adapter_input_total
                if symbol_result_records
                else None,
            "per_symbol_output_matches_full_v1120_shard":
                per_symbol_output_matches_chain
                if symbol_result_records
                else {},
            "exact_symbol_result_parity":
                exact_symbol_result_parity
                if symbol_result_records
                else None,
            "adapter_summary_numeric_leaf_sums":
                dict(sorted(numeric_leaf_sums.items())),
        },
        "interpretation": {
            "104940_is_contract_quality_reduction":
                False
                if adapter_contract_level_reduction_proven_false
                else None,
            "104940_is_adapter_row_rejection":
                False
                if adapter_contract_level_reduction_proven_false
                else None,
            "104940_is_stage04_symbol_subset_population":
                stage04_symbol_subset_identity_proven,
            "old_stage04_symbol_restriction_carries_strategy_authority":
                True,
            "reuse_104940_in_new_construction_authorized":
                False,
            "full_v1120_168416_universe_candidate_for_new_binding":
                (
                    ready
                    and not request_missing_from_chain
                    and not chain_extra_vs_requests
                ),
            "strategy_family_eligibility_live_authority":
                False,
        },
        "execution_state": {
            "contract_universe_binding_promoted":
                False,
            "search_caps_bound":
                False,
            "structure_enumeration":
                False,
            "candidate_generation":
                False,
            "workflow_mutation":
                False,
        },
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "BIND_FULL_V1120_168416_CONTRACT_UNIVERSE_TO_193_REQUESTS"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1420_BLOCKERS"
        ),
    }

    manifest_path = (
        out_dir
        / "stage05_104940_symbol_subset_attribution_v1420.json"
    )
    write_json(manifest_path, manifest)

    result = {
        "artifact_type":
            "signalforge_stage05_104940_symbol_subset_attribution_result",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            manifest["decision"],
        "v1120_rows":
            len(chain_rows),
        "v1120_symbols":
            len(chain_symbols),
        "v1120_unique_contract_ids":
            len(chain_contract_ids),
        "stage04_candidate_rows":
            len(stage04_rows),
        "stage04_candidate_symbols":
            len(stage04_symbols),
        "stage04_strategy_count":
            len([
                key
                for key in stage04_strategy_counts
                if key
            ]),
        "chain_contracts_on_stage04_symbols":
            stage04_subset_contract_count,
        "chain_contracts_on_non_stage04_symbols":
            non_stage04_contract_count,
        "non_stage04_symbol_count":
            len(non_stage04_symbols),
        "stage05_reported_adapter_contracts":
            EXPECTED_STAGE05_ADAPTED,
        "stage04_36_symbol_subset_identity_proven":
            stage04_symbol_subset_identity_proven,
        "stage05_symbol_result_count":
            len(symbol_result_records),
        "stage05_adapter_output_total":
            (
                adapter_output_total
                if symbol_result_records
                else None
            ),
        "stage05_adapter_rejected_total":
            (
                adapter_rejected_total
                if symbol_result_records
                else None
            ),
        "stage05_adapter_output_equals_full_selected_symbol_shards":
            (
                exact_symbol_result_parity
                if symbol_result_records
                else None
            ),
        "new_request_symbol_count":
            len(request_symbols),
        "new_request_v1120_coverage_count":
            len(request_symbols & chain_symbols),
        "new_request_missing_v1120_symbols":
            len(request_missing_from_chain),
        "v1120_extra_vs_new_request_symbols":
            len(chain_extra_vs_requests),
        "old_stage04_excluded_symbols_now_present":
            len(
                (
                    request_symbols
                    - stage04_symbols
                )
                & chain_symbols
            ),
        "104940_is_contract_quality_reduction":
            False
            if adapter_contract_level_reduction_proven_false
            else None,
        "104940_is_adapter_row_rejection":
            False
            if adapter_contract_level_reduction_proven_false
            else None,
        "104940_is_stage04_symbol_subset_population":
            stage04_symbol_subset_identity_proven,
        "reuse_104940_in_new_construction_authorized":
            False,
        "full_v1120_168416_universe_candidate_for_new_binding":
            (
                ready
                and not request_missing_from_chain
                and not chain_extra_vs_requests
            ),
        "contract_universe_binding_promoted":
            False,
        "search_caps_bound":
            False,
        "structure_enumeration":
            False,
        "candidate_generation":
            False,
        "workflow_mutation":
            False,
        "manifest":
            str(manifest_path),
        "manifest_sha256":
            sha256_file(manifest_path),
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate":
            manifest["next_gate"],
    }

    result_path = (
        out_dir
        / "stage05_104940_symbol_subset_attribution_result_v1420.json"
    )
    write_json(result_path, result)

    print(
        "--- Stage05 104,940 symbol-subset attribution "
        "v1.0.420 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"v1120_rows:                       {len(chain_rows)}")
    print(f"v1120_symbols:                    {len(chain_symbols)}")
    print(
        f"v1120_unique_contract_ids:        "
        f"{len(chain_contract_ids)}"
    )
    print(
        f"stage04_candidate_rows:           "
        f"{len(stage04_rows)}"
    )
    print(
        f"stage04_candidate_symbols:        "
        f"{len(stage04_symbols)}"
    )
    print(
        f"stage04_strategy_count:           "
        f"{result['stage04_strategy_count']}"
    )
    print(
        f"chain_contracts_on_stage04_symbols:"
        f"{stage04_subset_contract_count}"
    )
    print(
        f"chain_contracts_on_non_stage04_symbols:"
        f"{non_stage04_contract_count}"
    )
    print(
        f"non_stage04_symbol_count:         "
        f"{len(non_stage04_symbols)}"
    )
    print(
        f"stage05_reported_adapter_contracts:"
        f"{EXPECTED_STAGE05_ADAPTED}"
    )
    print(
        "stage04_36_symbol_subset_identity_proven:"
        f"{stage04_symbol_subset_identity_proven}"
    )
    print(
        f"stage05_symbol_result_count:      "
        f"{len(symbol_result_records)}"
    )
    print(
        f"stage05_adapter_output_total:     "
        f"{result['stage05_adapter_output_total']}"
    )
    print(
        f"stage05_adapter_rejected_total:   "
        f"{result['stage05_adapter_rejected_total']}"
    )
    print(
        "stage05_adapter_output_equals_full_selected_symbol_shards:"
        f"{result['stage05_adapter_output_equals_full_selected_symbol_shards']}"
    )
    print(
        f"new_request_symbol_count:         "
        f"{len(request_symbols)}"
    )
    print(
        f"new_request_v1120_coverage_count: "
        f"{len(request_symbols & chain_symbols)}"
    )
    print(
        f"new_request_missing_v1120_symbols:"
        f"{len(request_missing_from_chain)}"
    )
    print(
        f"v1120_extra_vs_new_request_symbols:"
        f"{len(chain_extra_vs_requests)}"
    )
    print(
        f"old_stage04_excluded_symbols_now_present:"
        f"{result['old_stage04_excluded_symbols_now_present']}"
    )
    print(
        "104940_is_contract_quality_reduction:"
        f"{result['104940_is_contract_quality_reduction']}"
    )
    print(
        "104940_is_adapter_row_rejection:  "
        f"{result['104940_is_adapter_row_rejection']}"
    )
    print(
        "104940_is_stage04_symbol_subset_population:"
        f"{result['104940_is_stage04_symbol_subset_population']}"
    )
    print(
        "reuse_104940_in_new_construction_authorized:False"
    )
    print(
        "full_v1120_168416_universe_candidate_for_new_binding:"
        f"{result['full_v1120_168416_universe_candidate_for_new_binding']}"
    )
    print("contract_universe_binding_promoted:False")
    print("search_caps_bound:                False")
    print("structure_enumeration:            False")
    print("candidate_generation:             False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    print()
    print("--- Stage04 selected-symbol chain population ---")
    for symbol in sorted(stage04_symbols):
        print(
            f"{symbol}: chain_contracts={chain_by_symbol[symbol]} "
            f"adapter_output={output_contracts_by_symbol.get(symbol)} "
            f"adapter_rejected={rejected_by_symbol.get(symbol)}"
        )

    print()
    print("--- new-request symbols excluded by old Stage04 ---")
    for symbol in sorted(
        request_symbols
        - stage04_symbols
    ):
        print(
            f"{symbol}: chain_contracts={chain_by_symbol[symbol]}"
        )

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"manifest:                          {manifest_path}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
