from __future__ import annotations

import argparse
import dataclasses
import importlib.util
import json
import math
import os
import shutil
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import date
from pathlib import Path
from typing import Any, Mapping

from signalforge.engines.construction.contracts_v1522 import ConstructionPolicy
from signalforge.engines.construction.option_chain_adapter_v1523a import adapt_option_chain
from signalforge.engines.construction.streaming_construction_v1546 import (
    ENGINE_ID,
    ENGINE_VERSION,
    StreamingRuleCompliantConstructionEngine,
)

VERSION = "1.0.69"

STAGE04_TO_CONSTRUCTION_FAMILIES = {
    "long_call": ("long_call",),
    "long_put": ("long_put",),
    "bull_call_debit_spread": ("bull_call_debit_spread",),
    "bear_put_debit_spread": ("bear_put_debit_spread",),
    "call_credit_spread": ("bear_call_credit_spread",),
    "put_credit_spread": ("bull_put_credit_spread",),
    "iron_condor": ("iron_condor",),
    "iron_butterfly": ("iron_butterfly",),
    "calendar_spread": ("call_calendar", "put_calendar"),
    "diagonal_spread": ("call_diagonal", "put_diagonal"),
}


def construction_families_for_stage04_strategy(strategy: str) -> tuple[str, ...]:
    value = STAGE04_TO_CONSTRUCTION_FAMILIES.get(strategy)
    if value is None:
        return ()
    return tuple(value)

DAY = "2026-08-27"
WORKERS = 10
IRON_CONDOR_TARGET = 50_000
HARD_FREE_GIB = 70.0

CANDIDATE_REL = Path(
    "artifacts/current_run/04_strategy_family_eligibility/"
    "signalforge_feature_native_strategy_candidate_basis_v1.jsonl"
)
OUT_REL = Path("artifacts/current_run/05_construction/preflight")
STAGE04_RUNNER_REL = Path(
    "tools/workflow/eligibility/"
    "run_stage04_feature_native_eligibility_v1065.py"
)
OPTION_ROOT_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/"
    "options_data/thetadata_option_normalized_authority_v1576"
)

STREAMS = ("at_time_quote", "greeks_eod", "open_interest")


def read_jsonl(path: Path):
    with path.open("r", encoding="utf-8-sig") as fh:
        for line_no, line in enumerate(fh, 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"non-object JSONL row at {path}:{line_no}")
            yield obj


def atomic_json(path: Path, obj: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    os.replace(tmp, path)


def load_stage04_helpers(repo):
    import importlib.util as _importlib_util
    import json as _json
    import os as _os
    import types as _types
    from pathlib import Path as _Path

    _repo = _Path(repo).resolve()
    _v1120_path = (
        _repo
        / "tools"
        / "workflow"
        / "construction"
        / "run_exact_current_option_chain_materialization_v1120.py"
    )

    if not _v1120_path.is_file():
        raise RuntimeError(
            f"accepted v1120 current-chain producer missing: {_v1120_path}"
        )

    _spec = _importlib_util.spec_from_file_location(
        "sf_stage05_v1120_compat_v1073",
        _v1120_path,
    )
    if _spec is None or _spec.loader is None:
        raise RuntimeError(
            f"could not load accepted v1120 producer: {_v1120_path}"
        )

    _v1120 = _importlib_util.module_from_spec(_spec)
    _spec.loader.exec_module(_v1120)

    if not hasattr(_v1120, "read_zst_date_rows"):
        raise RuntimeError(
            "accepted v1120 producer lacks read_zst_date_rows"
        )

    _shard_root = _Path(
        _os.environ.get(
            "SF_STAGE05_ACCEPTED_CHAIN_SHARD_ROOT",
            str(
                _repo
                / "artifacts"
                / "current_run"
                / "05_stage05_accepted_chain_shards_v1072"
            ),
        )
    )

    _manifest_path = (
        _shard_root
        / "accepted_chain_shard_manifest_v1072.json"
    )
    if not _manifest_path.is_file():
        raise RuntimeError(
            f"Stage 05 accepted-chain shard manifest missing: "
            f"{_manifest_path}"
        )

    _manifest = _json.loads(
        _manifest_path.read_text(encoding="utf-8")
    )
    _known_symbols = frozenset(
        str(x).upper()
        for x in _manifest.get("symbols", [])
    )

    if len(_known_symbols) != 193:
        raise RuntimeError(
            "Stage 05 accepted-chain shard manifest symbol count is not 193"
        )

    _required_chain_stat_keys = ()
    _cache = {}

    def _explicit_observation_dates(rows):
        _dates = set()

        if not isinstance(rows, (list, tuple)):
            return _dates

        for _row in rows[:64]:
            if not isinstance(_row, dict):
                continue

            for _key in (
                "decision_date",
                "quote_date",
                "observation_date",
                "trade_date",
            ):
                _value = _row.get(_key)
                if _value not in (None, ""):
                    _text = str(_value)
                    if len(_text) >= 10:
                        _dates.add(_text[:10])

        return _dates

    def _stat_value(
        key,
        symbol,
        quote_rows,
        greek_rows,
        oi_rows,
        merged_rows,
    ):
        _low = str(key).lower()

        if _low in ("symbol", "underlying_symbol", "ticker"):
            return symbol

        if "decision" in _low and "date" in _low:
            return "2026-08-27"

        if "quote" in _low and (
            "row" in _low or "count" in _low
        ):
            return len(quote_rows)

        if "greek" in _low and (
            "row" in _low or "count" in _low
        ):
            return len(greek_rows)

        if (
            "open_interest" in _low
            or _low.startswith("oi")
            or "_oi" in _low
        ) and (
            "row" in _low or "count" in _low
        ):
            return len(oi_rows)

        if any(
            token in _low
            for token in (
                "merged",
                "canonical",
                "chain",
                "contract",
                "output",
            )
        ) and (
            "row" in _low
            or "count" in _low
            or "contract" in _low
        ):
            return len(merged_rows)

        if any(
            token in _low
            for token in ("missing", "duplicate", "error")
        ) and (
            "row" in _low or "count" in _low
        ):
            return 0

        raise RuntimeError(
            "Stage 05 v1073 has no evidence-bound value for "
            f"required chain_stats key={key!r}"
        )

    def canonical_chain_rows(
        symbol,
        quote_rows,
        greek_rows,
        oi_rows,
    ):
        _symbol = str(symbol).strip().upper()

        if _symbol not in _known_symbols:
            raise RuntimeError(
                f"Stage 05 requested unknown accepted-chain symbol: "
                f"{_symbol}"
            )

        _dates = set()
        _dates.update(_explicit_observation_dates(quote_rows))
        _dates.update(_explicit_observation_dates(greek_rows))
        _dates.update(_explicit_observation_dates(oi_rows))

        if _dates and _dates != {"2026-08-27"}:
            raise RuntimeError(
                "Stage 05 raw inputs contain an unexpected observation "
                f"date for {_symbol}: {sorted(_dates)}"
            )

        if _symbol not in _cache:
            _path = (
                _shard_root
                / f"symbol={_symbol}"
                / "accepted_chain_20260827.jsonl"
            )
            if not _path.is_file():
                raise RuntimeError(
                    f"accepted Stage 05 chain shard missing for "
                    f"{_symbol}: {_path}"
                )

            _rows = []
            with _path.open(
                "r",
                encoding="utf-8-sig",
                errors="strict",
            ) as _fh:
                for _line in _fh:
                    _s = _line.strip()
                    if not _s:
                        continue

                    _row = _json.loads(_s)
                    if isinstance(_row, dict):
                        _rows.append(_row)

            if not _rows:
                raise RuntimeError(
                    f"accepted Stage 05 chain shard empty for {_symbol}"
                )

            _cache[_symbol] = _rows

        _merged = list(_cache[_symbol])

        _stats = {
            "symbol": _symbol,
            "decision_date": "2026-08-27",
            "quote_row_count": len(quote_rows),
            "greek_row_count": len(greek_rows),
            "open_interest_row_count": len(oi_rows),
            "merged_row_count": len(_merged),
            "canonical_row_count": len(_merged),
            "chain_row_count": len(_merged),
            "contract_count": len(_merged),
            "accepted_chain_consumer": True,
            "accepted_chain_source": "v1120_current_chain_artifact",
        }

        for _key in _required_chain_stat_keys:
            if _key not in _stats:
                _stats[_key] = _stat_value(
                    _key,
                    _symbol,
                    quote_rows,
                    greek_rows,
                    oi_rows,
                    _merged,
                )

        return _merged, _stats

    return _types.SimpleNamespace(
        read_zst_date_rows=_v1120.read_zst_date_rows,
        canonical_chain_rows=canonical_chain_rows,
    )


def canonical_stream_paths(option_root: Path, symbol: str) -> dict[str, Path]:
    normalized = option_root / "normalized"
    paths = {
        stream: normalized / stream / f"symbol={symbol}" / "year=2026" / "q=3.ndjson.zst"
        for stream in STREAMS
    }
    missing = [str(p) for p in paths.values() if not p.is_file()]
    if missing:
        raise RuntimeError(
            f"missing normalized current Q3 stream(s) for {symbol}: {missing}"
        )
    return paths


def construction_payload_from_stage04_chain(
    chain_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    asof = date.fromisoformat(DAY)

    for row in chain_rows:
        expiry = str(
            row.get("expiration")
            or row.get("expiration_date")
            or ""
        )[:10]
        if not expiry:
            continue

        try:
            dte = (date.fromisoformat(expiry) - asof).days
        except Exception:
            dte = None

        option_type = (
            row.get("option_type")
            or row.get("right")
            or row.get("option_right")
        )

        out.append(
            {
                "symbol": row.get("symbol") or row.get("underlying_symbol"),
                "expiration": expiry,
                "strike": row.get("strike"),
                "option_type": option_type,
                "contract_id": row.get("contract_id"),
                "quote_date": DAY,
                "bid": row.get("bid"),
                "ask": row.get("ask"),
                "delta": row.get("delta"),
                "implied_volatility": (
                    row.get("implied_volatility")
                    if row.get("implied_volatility") is not None
                    else row.get("implied_vol")
                ),
                "open_interest": row.get("open_interest"),
                "volume": row.get("volume"),
                "dte": dte,
            }
        )
    return out


def jsonable_structure(value: Any) -> dict[str, Any]:
    if dataclasses.is_dataclass(value):
        return dataclasses.asdict(value)
    if isinstance(value, Mapping):
        return dict(value)
    raise TypeError(type(value).__name__)


def worker(
    repo_text: str,
    symbol: str,
    candidate_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    repo = Path(repo_text)
    stage04 = load_stage04_helpers(repo)
    option_root = repo / OPTION_ROOT_REL

    paths = canonical_stream_paths(option_root, symbol)
    quote_rows = stage04.read_zst_date_rows(paths["at_time_quote"], DAY)
    greek_rows = stage04.read_zst_date_rows(paths["greeks_eod"], DAY)
    oi_rows = stage04.read_zst_date_rows(paths["open_interest"], DAY)

    merged, chain_stats = stage04.canonical_chain_rows(
        symbol,
        quote_rows,
        greek_rows,
        oi_rows,
    )
    payload = construction_payload_from_stage04_chain(merged)
    contracts, adapter_summary = adapt_option_chain(
        payload,
        expected_symbol=symbol,
        expected_quote_date=DAY,
        fail_on_rejected_row=True,
    )

    if adapter_summary.output_contract_count <= 0:
        raise RuntimeError(f"{symbol}: Construction adapter produced zero contracts")
    if adapter_summary.rejected_row_count != 0:
        raise RuntimeError(
            f"{symbol}: Construction adapter rejected rows unexpectedly"
        )
    for name in (
        "filter_logic_used",
        "liquidity_filter_used",
        "dte_filter_used",
        "opportunity_filter_used",
        "expectancy_filter_used",
    ):
        if getattr(adapter_summary, name):
            raise RuntimeError(f"{symbol}: adapter unexpectedly enabled {name}")

    engine = StreamingRuleCompliantConstructionEngine()
    registered = tuple(engine.family_execution_order())

    strategies = sorted({str(r.get("strategy") or "").strip() for r in candidate_rows})
    strategies = [s for s in strategies if s]

    unmapped = sorted(
        s for s in strategies
        if not construction_families_for_stage04_strategy(s)
    )
    if unmapped:
        raise RuntimeError(
            f"{symbol}: Stage 04 strategy ids have no Construction binding: {unmapped}"
        )

    engine_families = sorted({
        family_id
        for strategy in strategies
        for family_id in construction_families_for_stage04_strategy(strategy)
    })
    unknown = sorted(set(engine_families) - set(registered))
    if unknown:
        raise RuntimeError(
            f"{symbol}: bound Construction family ids absent from registry: {unknown}"
        )

    # The current feature-native candidate basis contains only bounded-risk
    # strategy grammars. Refuse to invent naked-risk authorization.
    false_defined = [
        r.get("strategy_candidate_basis_id")
        for r in candidate_rows
        if r.get("defined_risk") is False
    ]
    if false_defined:
        raise RuntimeError(
            f"{symbol}: candidate basis requests explicitly unbounded-risk rows: "
            f"{false_defined[:10]}"
        )

    policy = ConstructionPolicy(
        allow_unbounded_risk=False,
        allowed_family_ids=frozenset(engine_families),
        max_legs=4,
        require_positive_strike=True,
        require_unique_contracts=True,
    )

    candidate_by_strategy = {str(r["strategy"]): r for r in candidate_rows}
    source_strategy_by_engine_family: dict[str, str] = {}
    candidate_by_engine_family: dict[str, dict[str, Any]] = {}

    for source_strategy, source_row in candidate_by_strategy.items():
        for family_id in construction_families_for_stage04_strategy(source_strategy):
            if family_id in candidate_by_engine_family:
                raise RuntimeError(
                    f"{symbol}: duplicate Construction family binding for {family_id}"
                )
            source_strategy_by_engine_family[family_id] = source_strategy
            candidate_by_engine_family[family_id] = source_row

    family_counts: dict[str, int] = {}
    family_sample_bytes: dict[str, float] = {}
    ic_shards: list[dict[str, Any]] = []

    for strategy in engine.family_execution_order(
        allowed_family_ids=engine_families
    ):
        opportunity = candidate_by_engine_family[strategy]

        if strategy == "iron_condor":
            plan = engine.iron_condor_shard_plan(
                symbol=symbol,
                contracts=contracts,
                policy=policy,
                target_candidates=IRON_CONDOR_TARGET,
            )
            count = sum(int(x.get("candidate_count") or 0) for x in plan)
            family_counts[strategy] = count
            ic_shards = [
                {
                    "shard_index": int(x["shard_index"]),
                    "candidate_count": int(x["candidate_count"]),
                    "anchor_count": len(x.get("anchors") or ()),
                }
                for x in plan
            ]

            # Serialize only a bounded sample to estimate physical output bytes.
            sample_lengths: list[int] = []
            if plan:
                for structure in engine.iter_iron_condor_shard(
                    as_of=DAY,
                    symbol=symbol,
                    contracts=contracts,
                    opportunity=opportunity,
                    policy=policy,
                    shard=plan[0],
                ):
                    sample_lengths.append(
                        len(
                            json.dumps(
                                jsonable_structure(structure),
                                sort_keys=True,
                                default=str,
                                separators=(",", ":"),
                            ).encode("utf-8")
                        )
                        + 1
                    )
                    if len(sample_lengths) >= 100:
                        break
            family_sample_bytes[strategy] = (
                sum(sample_lengths) / len(sample_lengths)
                if sample_lengths
                else 0.0
            )
            continue

        count = 0
        sample_lengths: list[int] = []
        for structure in engine.iter_family_candidates(
            as_of=DAY,
            symbol=symbol,
            contracts=contracts,
            opportunity=opportunity,
            policy=policy,
            family_id=strategy,
        ):
            count += 1
            if len(sample_lengths) < 100:
                sample_lengths.append(
                    len(
                        json.dumps(
                            jsonable_structure(structure),
                            sort_keys=True,
                            default=str,
                            separators=(",", ":"),
                        ).encode("utf-8")
                    )
                    + 1
                )
        family_counts[strategy] = count
        family_sample_bytes[strategy] = (
            sum(sample_lengths) / len(sample_lengths)
            if sample_lengths
            else 0.0
        )

    estimated_bytes = 0.0
    for family_id, count in family_counts.items():
        estimated_bytes += count * family_sample_bytes.get(family_id, 0.0)

    return {
        "symbol": symbol,
        "stage04_candidate_rows": len(candidate_rows),
        "stage04_strategies": strategies,
        "construction_family_ids": engine_families,
        "stage04_to_construction_bindings": {
            s: list(construction_families_for_stage04_strategy(s))
            for s in strategies
        },
        "construction_family_to_stage04_strategy": source_strategy_by_engine_family,
        "registered_family_order": registered,
        "chain_stats": chain_stats,
        "adapter_summary": dataclasses.asdict(adapter_summary),
        "construction_policy": dataclasses.asdict(policy),
        "family_candidate_counts": family_counts,
        "family_sample_serialized_bytes": family_sample_bytes,
        "iron_condor_shards": ic_shards,
        "iron_condor_shard_count": len(ic_shards),
        "estimated_serialized_bytes": estimated_bytes,
        "total_candidate_count": sum(family_counts.values()),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, type=Path)
    ap.add_argument("--workers", type=int, default=WORKERS)
    args = ap.parse_args()

    repo = args.repo.resolve()
    candidate_path = repo / CANDIDATE_REL
    out = repo / OUT_REL
    out.mkdir(parents=True, exist_ok=True)

    if not candidate_path.is_file():
        raise RuntimeError(f"Stage 04 candidate basis missing: {candidate_path}")

    rows = list(read_jsonl(candidate_path))
    if len(rows) != 360:
        raise RuntimeError(f"expected 360 Stage 04 candidate rows, found {len(rows)}")

    bad_dates = sorted({
        str(r.get("decision_date") or "")[:10]
        for r in rows
        if str(r.get("decision_date") or "")[:10] != DAY
    })
    if bad_dates:
        raise RuntimeError(f"candidate basis contains non-current dates: {bad_dates}")

    duplicate_keys = Counter(
        (
            str(r.get("symbol") or ""),
            str(r.get("strategy") or ""),
        )
        for r in rows
    )
    duplicates = [k for k, n in duplicate_keys.items() if n != 1]
    if duplicates:
        raise RuntimeError(
            f"candidate basis symbol/strategy cardinality not one each: {duplicates[:20]}"
        )

    by_symbol: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_symbol[str(row["symbol"]).upper()].append(row)

    if len(by_symbol) != 36:
        raise RuntimeError(
            f"expected 36 Stage 04 candidate symbols, found {len(by_symbol)}"
        )

    engine = StreamingRuleCompliantConstructionEngine()
    registered = tuple(engine.family_execution_order())
    candidate_strategies = sorted({str(r["strategy"]) for r in rows})

    unmapped = sorted(
        s for s in candidate_strategies
        if not construction_families_for_stage04_strategy(s)
    )
    if unmapped:
        raise RuntimeError(
            "Stage 04 candidate strategies have no Construction binding: "
            + ",".join(unmapped)
        )

    construction_family_ids = sorted({
        family_id
        for strategy in candidate_strategies
        for family_id in construction_families_for_stage04_strategy(strategy)
    })
    unknown = sorted(set(construction_family_ids) - set(registered))
    if unknown:
        raise RuntimeError(
            "Bound Construction family ids absent from registry: "
            + ",".join(unknown)
        )

    print("--- run Stage 05 Construction cardinality preflight v1.0.73 ---")
    print(f"decision date:          {DAY}")
    print(f"Stage 04 candidate rows:{len(rows)}")
    print(f"candidate symbols:      {len(by_symbol)}")
    print(f"candidate strategies:   {len(candidate_strategies)}")
    print(f"bound Construction ids: {len(construction_family_ids)}")
    print("binding expansions:     calendar_spread->call_calendar+put_calendar; diagonal_spread->call_diagonal+put_diagonal")
    print("binding aliases:        call_credit_spread->bear_call_credit_spread; put_credit_spread->bull_put_credit_spread")
    print(f"Construction engine:    {ENGINE_ID} / {ENGINE_VERSION}")
    print(f"registered families:    {len(registered)}")
    print(f"local workers:          {args.workers}")
    print(f"iron-condor shard target:{IRON_CONDOR_TARGET:,}")
    print("Construction filtering: none beyond frozen family grammar/policy")
    print("fill/execution model:    NOT USED")
    print("tracker mutation:        none")

    jobs = [
        (str(repo), symbol, by_symbol[symbol])
        for symbol in sorted(by_symbol)
    ]

    symbol_results: dict[str, dict[str, Any]] = {}
    with ProcessPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {
            pool.submit(worker, *job): job[1]
            for job in jobs
        }
        done = 0
        for future in as_completed(futures):
            symbol = futures[future]
            result = future.result()
            symbol_results[symbol] = result
            atomic_json(out / "symbols" / f"{symbol}.json", result)
            done += 1
            if done % 5 == 0 or done == len(jobs):
                print(f"Construction preflight symbols: {done}/{len(jobs)}")

    family_counts = Counter()
    estimated_bytes = 0.0
    total_ic_shards = 0
    adapter_contracts = 0
    for result in symbol_results.values():
        family_counts.update(result["family_candidate_counts"])
        estimated_bytes += float(result["estimated_serialized_bytes"])
        total_ic_shards += int(result["iron_condor_shard_count"])
        adapter_contracts += int(
            result["adapter_summary"]["output_contract_count"]
        )

    total_candidates = sum(family_counts.values())
    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    estimated_gib = estimated_bytes / (1024 ** 3)
    post_estimated_gib = free_gib - estimated_gib

    blockers: list[str] = []
    if total_candidates <= 0:
        blockers.append("construction_candidate_count_zero")
    if free_gib < HARD_FREE_GIB:
        blockers.append("free_disk_below_hard_floor")
    if estimated_bytes > 0 and post_estimated_gib < HARD_FREE_GIB:
        blockers.append("estimated_output_would_cross_hard_disk_floor")

    summary = {
        "artifact_type": "signalforge_current_construction_cardinality_preflight",
        "runtime_version": VERSION,
        "is_ready_for_full_construction": not blockers,
        "decision": (
            "CONSTRUCTION_PREFLIGHT_READY"
            if not blockers
            else "CONSTRUCTION_PREFLIGHT_BLOCKED"
        ),
        "decision_date": DAY,
        "stage04_candidate_row_count": len(rows),
        "candidate_symbol_count": len(by_symbol),
        "candidate_strategy_count": len(candidate_strategies),
        "candidate_strategies": candidate_strategies,
        "construction_family_id_count": len(construction_family_ids),
        "construction_family_ids": construction_family_ids,
        "stage04_to_construction_bindings": {
            s: list(construction_families_for_stage04_strategy(s))
            for s in candidate_strategies
        },
        "binding_policy": {
            "credit_spreads": "semantic_one_to_one_alias",
            "calendar_spread": "expand_to_call_calendar_and_put_calendar",
            "diagonal_spread": "expand_to_call_diagonal_and_put_diagonal",
            "stage04_strategy_preserved_in_context": True,
            "construction_registry_modified": False,
        },
        "construction_engine_id": ENGINE_ID,
        "construction_engine_version": ENGINE_VERSION,
        "registered_family_order": registered,
        "adapted_option_contract_count": adapter_contracts,
        "family_candidate_counts": dict(sorted(family_counts.items())),
        "total_rule_compliant_structure_count": total_candidates,
        "iron_condor_shard_target": IRON_CONDOR_TARGET,
        "iron_condor_shard_count": total_ic_shards,
        "estimated_serialized_output_bytes": int(estimated_bytes),
        "estimated_serialized_output_gib": estimated_gib,
        "free_disk_gib": free_gib,
        "hard_free_disk_floor_gib": HARD_FREE_GIB,
        "estimated_post_output_free_gib": post_estimated_gib,
        "construction_policy": {
            "allow_unbounded_risk": False,
            "max_legs": 4,
            "require_positive_strike": True,
            "require_unique_contracts": True,
            "allowed_family_ids_source": "per-symbol Stage 04 candidate strategy ids",
        },
        "option_chain_adapter_contract": {
            "filter_logic_used": False,
            "liquidity_filter_used": False,
            "dte_filter_used": False,
            "opportunity_filter_used": False,
            "expectancy_filter_used": False,
        },
        "execution_fill_model_used": False,
        "historical_construction_rows_reused": False,
        "historical_construction_checkpoints_reused": False,
        "tracker_mutation": "none",
        "source_mutation": "none",
        "blockers": blockers,
        "next_action": (
            "RUN_FULL_STREAMING_STAGE_05_CONSTRUCTION"
            if not blockers
            else "REVIEW_CONSTRUCTION_PREFLIGHT_BLOCKERS"
        ),
    }
    atomic_json(out / "construction_preflight_summary.json", summary)

    print("\n--- Stage 05 Construction preflight compact ---")
    print(f"is_ready:                 {summary['is_ready_for_full_construction']}")
    print(f"decision:                 {summary['decision']}")
    print(f"adapted option contracts: {adapter_contracts:,}")
    print(f"rule-compliant structures:{total_candidates:,}")
    print(f"iron-condor shards:       {total_ic_shards:,}")
    print(f"estimated output GiB:     {estimated_gib:.3f}")
    print(f"free disk GiB:            {free_gib:.3f}")
    print(f"post-output free GiB:     {post_estimated_gib:.3f}")
    print(f"hard floor GiB:           {HARD_FREE_GIB:.1f}")
    print("fill/execution model used:False")
    print(f"summary:                  {out / 'construction_preflight_summary.json'}")
    print(f"next action:              {summary['next_action']}")

    if blockers:
        raise RuntimeError(
            "Stage 05 Construction preflight blocked: " + "; ".join(blockers)
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
