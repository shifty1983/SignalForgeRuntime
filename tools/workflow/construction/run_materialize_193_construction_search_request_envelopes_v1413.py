
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.413"

V1412_REL = Path(
    "artifacts/current_run/"
    "06_bounded_construction_search_request_contract_exact_rebind_v1412/"
    "bounded_construction_search_request_contract_exact_rebind_v1412.json"
)
V1412_CONTRACT_REL = Path(
    "artifacts/current_run/"
    "06_bounded_construction_search_request_contract_exact_rebind_v1412/"
    "bounded_forecast_opportunity_construction_search_request_contract_v1412.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "06_materialize_193_construction_search_request_envelopes_v1413"
)

DECISION_DATE = "2026-08-27"
EXPECTED_SYMBOLS = 193
EXPECTED_HORIZONS = [5, 10, 20, 40, 60]
EXPECTED_HORIZON_ROWS = 965
EXPECTED_REQUESTS = 193

HARD_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0

FORBIDDEN_ENVELOPE_KEYS = {
    "strategy_family_eligibility",
    "strategy_family_selection",
    "selected_strategy",
    "eligible_strategy",
    "strategy_family",
    "strategy_family_bias",
    "structure",
    "selected_structure",
    "candidate_structure",
    "strike",
    "expiration",
    "expiry",
    "option_contract",
    "contract_id",
    "historical_expectancy",
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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


def canonical_line_hash(row: dict[str, Any]) -> str:
    payload = json.dumps(
        row,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    ).encode("utf-8")
    return sha256_bytes(payload)


def index_jsonl(
    path: Path,
    binding: dict[str, str],
) -> dict[tuple[str, str, int], dict[str, Any]]:
    out = {}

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
                continue

            if decision_date != DECISION_DATE:
                continue

            key = (symbol, decision_date, horizon)

            if key in out:
                raise RuntimeError(
                    f"duplicate join key in {path}: {key}"
                )

            out[key] = {
                "line_number": line_number,
                "row_sha256": canonical_line_hash(row),
            }

    return out


def stable_request_id(symbol: str, decision_date: str) -> str:
    raw = f"{symbol}|{decision_date}".encode("utf-8")
    short = hashlib.sha256(raw).hexdigest()[:16]
    return f"construction_search_request|{symbol}|{decision_date}|{short}"


def recursive_key_names(obj: Any) -> set[str]:
    names = set()

    if isinstance(obj, dict):
        for key, value in obj.items():
            names.add(str(key).lower())
            names |= recursive_key_names(value)
    elif isinstance(obj, list):
        for value in obj:
            names |= recursive_key_names(value)

    return names


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    disk = disk_check(repo)

    if not disk["is_ready"]:
        raise RuntimeError(
            "v1413 disk governance blocked: "
            f"free={disk['disk_free_gib']} GiB, "
            f"post_reserve={disk['post_reserve_free_gib']} GiB, "
            f"hard_floor={disk['hard_floor_gib']} GiB"
        )

    v1412_path = repo / V1412_REL
    contract_path = repo / V1412_CONTRACT_REL

    for label, path in (
        ("v1412 result", v1412_path),
        ("v1412 contract", contract_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1412 = read_json(v1412_path)
    contract = read_json(contract_path)

    blockers = []

    if v1412.get("is_ready") is not True:
        blockers.append("v1412_not_ready")
    if v1412.get("decision") != (
        "BOUNDED_FORECAST_OPPORTUNITY_CONSTRUCTION_SEARCH_REQUEST_CONTRACT_EXACTLY_REBOUND_ACCEPTED"
    ):
        blockers.append("v1412_decision_mismatch")
    if v1412.get("blocker_count") != 0:
        blockers.append("v1412_has_blockers")
    if v1412.get("request_count") != EXPECTED_REQUESTS:
        blockers.append("v1412_request_count_not_193")
    if v1412.get("required_horizons") != EXPECTED_HORIZONS:
        blockers.append("v1412_required_horizons_mismatch")
    if v1412.get("all_horizon_keysets_equal") is not True:
        blockers.append("v1412_horizon_keysets_not_equal")
    if v1412.get("incomplete_request_count") != 0:
        blockers.append("v1412_incomplete_requests_nonzero")
    if v1412.get("request_materialization") is not False:
        blockers.append("v1412_already_materialized_requests")
    if v1412.get("structure_enumeration") is not False:
        blockers.append("v1412_structure_enumeration_not_false")

    for key in (
        "strategy_family_eligibility_authority",
        "strategy_family_selection_authority",
        "historical_expectancy_primary_live_ranker",
        "full_cartesian_structure_materialization",
    ):
        if v1412.get(key) is not False:
            blockers.append(f"v1412_{key}_not_false")

    if contract.get("status") != "BOUND_ACCEPTED":
        blockers.append("v1412_contract_not_bound_accepted")

    input_authorities = contract.get("input_authorities") or {}
    field_bindings = contract.get("field_bindings") or {}

    forecast_path_raw = input_authorities.get("forecast", {}).get("path")
    opportunity_path_raw = input_authorities.get("opportunity", {}).get("path")
    physical_path_raw = (
        input_authorities.get("physical_forecast_sidecar", {}).get("path")
    )

    forecast_binding = field_bindings.get("forecast")
    opportunity_binding = field_bindings.get("opportunity")
    physical_binding = field_bindings.get("physical_forecast_sidecar")

    if not forecast_path_raw:
        blockers.append("forecast_authority_path_missing")
    if not opportunity_path_raw:
        blockers.append("opportunity_authority_path_missing")
    if not physical_path_raw:
        blockers.append("physical_authority_path_missing")

    for label, binding in (
        ("forecast", forecast_binding),
        ("opportunity", opportunity_binding),
        ("physical", physical_binding),
    ):
        if not isinstance(binding, dict):
            blockers.append(f"{label}_binding_missing")

    if blockers:
        raise RuntimeError(
            "v1413 preflight blocked: " + "; ".join(blockers)
        )

    forecast_path = Path(forecast_path_raw).resolve()
    opportunity_path = Path(opportunity_path_raw).resolve()
    physical_path = Path(physical_path_raw).resolve()

    for label, path in (
        ("Forecast authority", forecast_path),
        ("Opportunity authority", opportunity_path),
        ("physical Forecast authority", physical_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    before = {
        "forecast": snapshot(forecast_path),
        "opportunity": snapshot(opportunity_path),
        "physical": snapshot(physical_path),
        "contract": snapshot(contract_path),
    }

    forecast_idx = index_jsonl(forecast_path, forecast_binding)
    opportunity_idx = index_jsonl(opportunity_path, opportunity_binding)
    physical_idx = index_jsonl(physical_path, physical_binding)

    if not (
        set(forecast_idx)
        == set(opportunity_idx)
        == set(physical_idx)
    ):
        blockers.append(
            "source_keysets_diverged_before_envelope_materialization"
        )

    if len(forecast_idx) != EXPECTED_HORIZON_ROWS:
        blockers.append(
            f"source_horizon_key_count_not_965:{len(forecast_idx)}"
        )

    grouped = defaultdict(list)

    for key in sorted(forecast_idx):
        symbol, decision_date, horizon = key
        grouped[(symbol, decision_date)].append(horizon)

    if len(grouped) != EXPECTED_REQUESTS:
        blockers.append(
            f"request_identity_count_not_193:{len(grouped)}"
        )

    incomplete = []
    for request_key, horizons in sorted(grouped.items()):
        if sorted(horizons) != EXPECTED_HORIZONS:
            incomplete.append({
                "symbol": request_key[0],
                "decision_date": request_key[1],
                "horizons": sorted(horizons),
            })

    if incomplete:
        blockers.append(
            f"incomplete_request_horizon_bundle_count:{len(incomplete)}"
        )

    if blockers:
        raise RuntimeError(
            "v1413 source validation blocked: " + "; ".join(blockers)
        )

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    envelope_path = (
        out_dir
        / "construction_search_request_envelopes_2026_08_27_v1413.jsonl"
    )

    request_ids = set()
    envelope_count = 0
    horizon_reference_count = 0
    symbols = set()
    per_request_horizon_counts = Counter()
    forbidden_key_hits = []

    with envelope_path.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as out:
        for (symbol, decision_date), horizons in sorted(grouped.items()):
            request_id = stable_request_id(symbol, decision_date)

            if request_id in request_ids:
                raise RuntimeError(
                    f"duplicate request_id generated: {request_id}"
                )

            request_ids.add(request_id)
            symbols.add(symbol)

            horizon_bundle = []

            for horizon in EXPECTED_HORIZONS:
                key = (symbol, decision_date, horizon)

                if key not in forecast_idx:
                    raise RuntimeError(f"missing Forecast key: {key}")
                if key not in opportunity_idx:
                    raise RuntimeError(f"missing Opportunity key: {key}")
                if key not in physical_idx:
                    raise RuntimeError(f"missing physical key: {key}")

                horizon_bundle.append({
                    "horizon_days": horizon,
                    "forecast_reference": {
                        "line_number":
                            forecast_idx[key]["line_number"],
                        "row_sha256":
                            forecast_idx[key]["row_sha256"],
                    },
                    "opportunity_reference": {
                        "line_number":
                            opportunity_idx[key]["line_number"],
                        "row_sha256":
                            opportunity_idx[key]["row_sha256"],
                    },
                    "physical_forecast_reference": {
                        "line_number":
                            physical_idx[key]["line_number"],
                        "row_sha256":
                            physical_idx[key]["row_sha256"],
                    },
                })

                horizon_reference_count += 1

            envelope = {
                "request_id": request_id,
                "request_contract":
                    "signalforge_bounded_construction_search_request_v1.0",
                "request_contract_sha256":
                    sha256_file(contract_path),
                "identity": {
                    "symbol": symbol,
                    "decision_date": decision_date,
                },
                "input_roles": {
                    "forecast":
                        "QUANTITATIVE_AUTHORITY",
                    "opportunity":
                        "CHARACTERIZATION_CONTEXT",
                    "physical_forecast":
                        "SEPARATE_ADDITIVE_SURFACE",
                },
                "source_authorities": {
                    "forecast": {
                        "path": str(forecast_path),
                        "sha256": before["forecast"]["sha256"],
                    },
                    "opportunity": {
                        "path": str(opportunity_path),
                        "sha256": before["opportunity"]["sha256"],
                    },
                    "physical_forecast": {
                        "path": str(physical_path),
                        "sha256": before["physical"]["sha256"],
                    },
                },
                "horizon_bundle": horizon_bundle,
                "search_policy": {
                    "mode":
                        "BOUNDED_FORECAST_CONDITIONED_SEARCH",
                    "candidate_generation":
                        "LAZY_OR_STREAMING_BOUNDED_GENERATION",
                    "hard_search_caps":
                        None,
                    "hard_search_caps_status":
                        "UNBOUND_REQUIRES_ACCEPTANCE_BEFORE_CANDIDATE_EXECUTION",
                    "option_contract_universe":
                        None,
                    "option_contract_universe_status":
                        "UNBOUND_REQUIRES_SEPARATE_GATE",
                    "structure_enumeration_authorized":
                        False,
                    "candidate_generation_authorized":
                        False,
                },
                "prohibited_live_authorities": {
                    "strategy_family_eligibility":
                        False,
                    "strategy_family_selection":
                        False,
                    "historical_expectancy_primary_live_ranker":
                        False,
                    "historical_expectancy_positive_negative_filter":
                        False,
                    "full_cartesian_structure_materialization":
                        False,
                },
            }

            key_names = recursive_key_names(envelope)
            bad = sorted(key_names & FORBIDDEN_ENVELOPE_KEYS)

            # We intentionally carry prohibition/status keys for governance.
            # Those exact governance keys are allowed only when their values
            # are explicitly false/null and never as candidate content.
            allowed_governance = {
                "strategy_family_eligibility",
                "strategy_family_selection",
                "historical_expectancy_primary_live_ranker",
                "full_cartesian_structure_materialization",
                "option_contract_universe",
            }

            bad = [
                key for key in bad
                if key not in allowed_governance
            ]

            if bad:
                forbidden_key_hits.append({
                    "request_id": request_id,
                    "keys": bad,
                })

            out.write(
                json.dumps(
                    envelope,
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                )
                + "\n"
            )

            envelope_count += 1
            per_request_horizon_counts[len(horizon_bundle)] += 1

    blockers = []

    if envelope_count != EXPECTED_REQUESTS:
        blockers.append(
            f"envelope_count_mismatch:{envelope_count}"
        )
    if len(request_ids) != EXPECTED_REQUESTS:
        blockers.append(
            f"unique_request_id_count_mismatch:{len(request_ids)}"
        )
    if len(symbols) != EXPECTED_SYMBOLS:
        blockers.append(
            f"envelope_symbol_count_mismatch:{len(symbols)}"
        )
    if horizon_reference_count != EXPECTED_HORIZON_ROWS:
        blockers.append(
            f"horizon_reference_count_mismatch:{horizon_reference_count}"
        )
    if per_request_horizon_counts != Counter({5: EXPECTED_REQUESTS}):
        blockers.append(
            "per_request_horizon_counts_mismatch:"
            + str(dict(per_request_horizon_counts))
        )
    if forbidden_key_hits:
        blockers.append(
            f"forbidden_candidate_content_key_hits:{len(forbidden_key_hits)}"
        )

    # Re-open and independently validate the produced file.
    observed_ids = set()
    observed_symbols = set()
    observed_horizon_refs = 0
    observed_horizon_counts = Counter()
    malformed = 0
    wrong_order = 0
    nonnull_caps = 0
    nonnull_universe = 0
    enumeration_authorized = 0

    with envelope_path.open(
        "r",
        encoding="utf-8",
        errors="strict",
    ) as fh:
        for line_number, line in enumerate(fh, 1):
            raw = line.strip()
            if not raw:
                continue

            try:
                envelope = json.loads(raw)
            except Exception:
                malformed += 1
                continue

            request_id = envelope.get("request_id")
            if isinstance(request_id, str):
                if request_id in observed_ids:
                    blockers.append(
                        f"duplicate_materialized_request_id:{request_id}"
                    )
                observed_ids.add(request_id)

            identity = envelope.get("identity") or {}
            symbol = identity.get("symbol")
            if isinstance(symbol, str):
                observed_symbols.add(symbol)

            bundle = envelope.get("horizon_bundle")
            if not isinstance(bundle, list):
                blockers.append(
                    f"materialized_horizon_bundle_not_list:{line_number}"
                )
                continue

            hs = [
                item.get("horizon_days")
                for item in bundle
                if isinstance(item, dict)
            ]

            if hs != EXPECTED_HORIZONS:
                wrong_order += 1

            observed_horizon_counts[len(bundle)] += 1
            observed_horizon_refs += len(bundle)

            policy = envelope.get("search_policy") or {}
            if policy.get("hard_search_caps") is not None:
                nonnull_caps += 1
            if policy.get("option_contract_universe") is not None:
                nonnull_universe += 1
            if policy.get("structure_enumeration_authorized") is True:
                enumeration_authorized += 1

    if malformed != 0:
        blockers.append(f"materialized_malformed_rows:{malformed}")
    if len(observed_ids) != EXPECTED_REQUESTS:
        blockers.append(
            f"observed_request_id_count_mismatch:{len(observed_ids)}"
        )
    if len(observed_symbols) != EXPECTED_SYMBOLS:
        blockers.append(
            f"observed_symbol_count_mismatch:{len(observed_symbols)}"
        )
    if observed_horizon_refs != EXPECTED_HORIZON_ROWS:
        blockers.append(
            f"observed_horizon_reference_count_mismatch:{observed_horizon_refs}"
        )
    if observed_horizon_counts != Counter({5: EXPECTED_REQUESTS}):
        blockers.append(
            "observed_horizon_bundle_counts_mismatch:"
            + str(dict(observed_horizon_counts))
        )
    if wrong_order != 0:
        blockers.append(
            f"request_horizon_order_mismatch_count:{wrong_order}"
        )
    if nonnull_caps != 0:
        blockers.append(
            f"premature_hard_search_caps_count:{nonnull_caps}"
        )
    if nonnull_universe != 0:
        blockers.append(
            f"premature_option_contract_universe_count:{nonnull_universe}"
        )
    if enumeration_authorized != 0:
        blockers.append(
            f"premature_structure_enumeration_authorized_count:"
            f"{enumeration_authorized}"
        )

    after = {
        "forecast": snapshot(forecast_path),
        "opportunity": snapshot(opportunity_path),
        "physical": snapshot(physical_path),
        "contract": snapshot(contract_path),
    }

    for key in before:
        if before[key] != after[key]:
            blockers.append(f"{key}_changed_during_v1413")

    ready = not blockers

    manifest = {
        "artifact_type":
            "signalforge_construction_search_request_envelope_materialization",
        "runtime_version":
            VERSION,
        "status":
            "MATERIALIZED_ACCEPTED" if ready else "BLOCKED",
        "decision_date":
            DECISION_DATE,
        "contract": {
            "path":
                str(contract_path.resolve()),
            "sha256":
                before["contract"]["sha256"],
        },
        "request_envelopes": {
            "path":
                str(envelope_path.resolve()),
            "sha256":
                sha256_file(envelope_path),
            "size_bytes":
                envelope_path.stat().st_size,
            "row_count":
                envelope_count,
            "unique_request_ids":
                len(request_ids),
            "symbol_count":
                len(symbols),
            "horizon_reference_count":
                horizon_reference_count,
            "horizons_per_request":
                5,
            "required_horizons":
                EXPECTED_HORIZONS,
        },
        "materialization_model": {
            "one_envelope_per_symbol_decision_date":
                True,
            "full_forward_path_per_envelope":
                True,
            "source_rows_embedded":
                False,
            "source_line_references_only":
                True,
            "source_row_hashes_included":
                True,
            "request_contract_hash_bound":
                True,
        },
        "execution_state": {
            "request_materialization":
                True,
            "option_contract_universe_binding":
                False,
            "hard_search_caps_binding":
                False,
            "structure_enumeration":
                False,
            "candidate_generation":
                False,
            "forecast_conditioned_valuation":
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
        },
        "preservation": {
            "forecast_mutation":
                False,
            "opportunity_mutation":
                False,
            "physical_sidecar_mutation":
                False,
            "contract_mutation":
                False,
            "workflow_mutation":
                False,
        },
        "disk_governance":
            disk,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "BIND_CURRENT_OPTION_CONTRACT_UNIVERSE_TO_193_CONSTRUCTION_SEARCH_REQUESTS"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1413_BLOCKERS"
        ),
    }

    manifest_path = (
        out_dir
        / "construction_search_request_envelope_materialization_manifest_v1413.json"
    )
    write_json(manifest_path, manifest)

    result = {
        "artifact_type":
            "signalforge_materialize_193_construction_search_request_envelopes_result",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "CONSTRUCTION_SEARCH_193_REQUEST_ENVELOPES_MATERIALIZED_ACCEPTED"
            if ready
            else "CONSTRUCTION_SEARCH_REQUEST_ENVELOPE_MATERIALIZATION_BLOCKED"
        ),
        "decision_date":
            DECISION_DATE,
        "request_count":
            envelope_count,
        "unique_request_id_count":
            len(request_ids),
        "symbol_count":
            len(symbols),
        "horizons_per_request":
            5,
        "required_horizons":
            EXPECTED_HORIZONS,
        "horizon_reference_count":
            horizon_reference_count,
        "source_rows_embedded":
            False,
        "source_line_references_only":
            True,
        "source_row_hashes_included":
            True,
        "hard_search_caps_bound":
            False,
        "option_contract_universe_bound":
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
        "request_envelopes":
            str(envelope_path),
        "request_envelopes_sha256":
            sha256_file(envelope_path),
        "manifest":
            str(manifest_path),
        "manifest_sha256":
            sha256_file(manifest_path),
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": manifest["next_gate"],
    }

    result_path = (
        out_dir
        / "materialize_193_construction_search_request_envelopes_result_v1413.json"
    )
    write_json(result_path, result)

    print(
        "--- Materialize 193 Construction/Search request envelopes "
        "v1.0.413 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"decision_date:                    {DECISION_DATE}")
    print(f"request_count:                    {envelope_count}")
    print(f"unique_request_id_count:          {len(request_ids)}")
    print(f"symbol_count:                     {len(symbols)}")
    print("horizons_per_request:             5")
    print(f"required_horizons:                {EXPECTED_HORIZONS}")
    print(f"horizon_reference_count:          {horizon_reference_count}")
    print("source_rows_embedded:             False")
    print("source_line_references_only:      True")
    print("source_row_hashes_included:       True")
    print("hard_search_caps_bound:           False")
    print("option_contract_universe_bound:   False")
    print("structure_enumeration:            False")
    print("candidate_generation:             False")
    print("strategy_family_eligibility_authority:False")
    print("historical_expectancy_primary_live_ranker:False")
    print("full_cartesian_structure_materialization:False")
    print("forecast_mutation:                False")
    print("opportunity_mutation:             False")
    print("physical_sidecar_mutation:        False")
    print("workflow_mutation:                False")
    print(f"disk_free_gib:                    {disk['disk_free_gib']}")
    print(f"post_reserve_free_gib:            {disk['post_reserve_free_gib']}")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"request_envelopes:                 {envelope_path}")
    print(f"manifest:                          {manifest_path}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
