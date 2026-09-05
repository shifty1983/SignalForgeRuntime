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
from datetime import date, datetime
from pathlib import Path
from typing import Any, Mapping

from signalforge.engines.construction.contracts_v1522 import ConstructionPolicy
from signalforge.engines.construction.option_chain_adapter_v1523a import adapt_option_chain
from signalforge.engines.construction.streaming_construction_v1546 import (
    ENGINE_ID,
    ENGINE_VERSION,
    StreamingRuleCompliantConstructionEngine,
)

VERSION = "1.0.70"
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

# Stage 04 uses strategy-level IDs while the Construction registry uses
# side-specific grammar IDs for credit, calendar, and diagonal structures.
# This is a pure contract binding, not an eligibility expansion.
#
# Historical strategy semantics define calendar_spread and diagonal_spread as
# call_or_put / both-sides-until-candidate-right structures, so both registered
# grammars must be enumerated for those generic Stage 04 strategies.
STRATEGY_TO_CONSTRUCTION_FAMILIES = {
    "bear_put_debit_spread": ("bear_put_debit_spread",),
    "bull_call_debit_spread": ("bull_call_debit_spread",),
    "calendar_spread": ("call_calendar", "put_calendar"),
    "call_credit_spread": ("bear_call_credit_spread",),
    "diagonal_spread": ("call_diagonal", "put_diagonal"),
    "iron_butterfly": ("iron_butterfly",),
    "iron_condor": ("iron_condor",),
    "long_call": ("long_call",),
    "long_put": ("long_put",),
    "put_credit_spread": ("bull_put_credit_spread",),
}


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
    import hashlib
    import importlib.util
    import sys
    import types
    from pathlib import Path

    repo = Path(repo).resolve()
    required = ("read_zst_date_rows", "canonical_chain_rows")
    this_file = Path(__file__).resolve()

    for import_root in (repo, repo / "src"):
        import_root_text = str(import_root)
        if import_root.exists() and import_root_text not in sys.path:
            sys.path.insert(0, import_root_text)

    # Stage 05 consumes Stage 04 output, but it must not assume that the newest
    # accepted Stage 04 runner physically owns every chain-reader helper.
    # Resolve each helper by capability, preferring Stage 04/current-chain
    # workflow modules and falling back only when necessary.
    roots = [
        repo / "tools" / "workflow",
        repo / "src" / "signalforge",
    ]

    paths = []
    seen = set()
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*.py"):
            try:
                resolved = path.resolve()
            except OSError:
                continue
            if resolved == this_file or resolved in seen:
                continue
            seen.add(resolved)
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if not any(name in text for name in required):
                continue

            low = str(path).lower().replace("\\\\", "/")
            name_low = path.name.lower()

            score = 0
            if "stage04" in name_low or "stage_04" in name_low:
                score += 10000
            if "/workflow/" in low:
                score += 2000
            if "current" in name_low or "chain" in name_low:
                score += 1000
            if "producer" in name_low:
                score += 500
            if "archive" in low or "deprecated" in low or "legacy" in low:
                score -= 5000

            # Prefer later explicit vNNNN suffixes among equally suitable files.
            digits = "".join(ch if ch.isdigit() else " " for ch in path.stem).split()
            numeric_tail = int(digits[-1]) if digits else 0
            score += min(numeric_tail, 999)

            paths.append((score, str(path).lower(), path))

    paths.sort(key=lambda item: (-item[0], item[1]))

    resolved_helpers = {}
    helper_sources = {}
    import_failures = []

    def load_module(path):
        token = hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:16]
        module_name = f"_signalforge_stage04_capability_{token}"
        if module_name in sys.modules:
            return sys.modules[module_name]
        spec = importlib.util.spec_from_file_location(module_name, path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"unable to build import spec for {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        return module

    # First pass: prefer a single module that owns both capabilities.
    for score, _, path in paths:
        try:
            module = load_module(path)
        except BaseException as exc:
            import_failures.append(f"{path}: {type(exc).__name__}: {exc}")
            continue
        if all(callable(getattr(module, name, None)) for name in required):
            for name in required:
                resolved_helpers[name] = getattr(module, name)
                helper_sources[name] = str(path)
            break

    # Second pass: allow the two stable reader capabilities to live in separate
    # producer-chain modules. Function globals remain attached to their native
    # modules, so combining them in a namespace does not rewrite their behavior.
    if len(resolved_helpers) != len(required):
        for score, _, path in paths:
            if len(resolved_helpers) == len(required):
                break
            try:
                module = load_module(path)
            except BaseException as exc:
                marker = f"{path}: {type(exc).__name__}: {exc}"
                if marker not in import_failures:
                    import_failures.append(marker)
                continue
            for name in required:
                if name in resolved_helpers:
                    continue
                value = getattr(module, name, None)
                if callable(value):
                    resolved_helpers[name] = value
                    helper_sources[name] = str(path)

    missing = [name for name in required if name not in resolved_helpers]
    if missing:
        candidate_sample = [str(path) for _, _, path in paths[:12]]
        failure_sample = import_failures[:8]
        raise RuntimeError(
            "Stage 04/current-chain capability binding failed; "
            f"missing={','.join(missing)}; "
            f"candidate_sample={candidate_sample}; "
            f"import_failure_sample={failure_sample}"
        )

    namespace = types.SimpleNamespace()
    for name in required:
        setattr(namespace, name, resolved_helpers[name])
    namespace.__signalforge_helper_sources__ = helper_sources
    return namespace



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

    unknown_stage04 = sorted(
        set(strategies) - set(STRATEGY_TO_CONSTRUCTION_FAMILIES)
    )
    if unknown_stage04:
        raise RuntimeError(
            f"{symbol}: Stage 04 strategy ids lack an explicit Construction binding: "
            f"{unknown_stage04}"
        )

    bound_families = sorted({
        family_id
        for strategy in strategies
        for family_id in STRATEGY_TO_CONSTRUCTION_FAMILIES[strategy]
    })
    unknown_registry = sorted(set(bound_families) - set(registered))
    if unknown_registry:
        raise RuntimeError(
            f"{symbol}: bound Construction family ids absent from installed registry: "
            f"{unknown_registry}"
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
        allowed_family_ids=frozenset(bound_families),
        max_legs=4,
        require_positive_strike=True,
        require_unique_contracts=True,
    )

    # Bind each registered grammar back to exactly one Stage-04 strategy row.
    # Generic calendar/diagonal strategies intentionally bind to both right-
    # specific Construction grammars; the original strategy id is preserved.
    candidate_by_family: dict[str, dict[str, Any]] = {}
    stage04_strategy_by_family: dict[str, str] = {}
    for row in candidate_rows:
        stage04_strategy = str(row["strategy"])
        for family_id in STRATEGY_TO_CONSTRUCTION_FAMILIES[stage04_strategy]:
            if family_id in candidate_by_family:
                raise RuntimeError(
                    f"{symbol}: duplicate Construction binding for {family_id}"
                )
            opportunity = dict(row)
            opportunity["stage04_strategy_id"] = stage04_strategy
            opportunity["construction_family_id"] = family_id
            opportunity["construction_binding_policy"] = (
                "explicit_stage04_to_registry_v1"
            )
            candidate_by_family[family_id] = opportunity
            stage04_strategy_by_family[family_id] = stage04_strategy

    family_counts: dict[str, int] = {}
    stage04_strategy_counts: Counter[str] = Counter()
    family_sample_bytes: dict[str, float] = {}
    ic_shards: list[dict[str, Any]] = []
    as_of = datetime.fromisoformat(DAY)

    for family_id in engine.family_execution_order(
        allowed_family_ids=bound_families
    ):
        opportunity = candidate_by_family[family_id]
        stage04_strategy = stage04_strategy_by_family[family_id]

        if family_id == "iron_condor":
            plan = engine.iron_condor_shard_plan(
                symbol=symbol,
                contracts=contracts,
                policy=policy,
                target_candidates=IRON_CONDOR_TARGET,
            )
            count = sum(int(x.get("candidate_count") or 0) for x in plan)
            family_counts[family_id] = count
            stage04_strategy_counts[stage04_strategy] += count
            ic_shards = [
                {
                    "shard_index": int(x["shard_index"]),
                    "candidate_count": int(x["candidate_count"]),
                    "anchor_count": len(x.get("anchors") or ()),
                }
                for x in plan
            ]

            sample_lengths: list[int] = []
            if plan:
                for structure in engine.iter_iron_condor_shard(
                    as_of=as_of,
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
            family_sample_bytes[family_id] = (
                sum(sample_lengths) / len(sample_lengths)
                if sample_lengths
                else 0.0
            )
            continue

        count = 0
        sample_lengths: list[int] = []
        for structure in engine.iter_family_candidates(
            as_of=as_of,
            symbol=symbol,
            contracts=contracts,
            opportunity=opportunity,
            policy=policy,
            family_id=family_id,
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
        family_counts[family_id] = count
        stage04_strategy_counts[stage04_strategy] += count
        family_sample_bytes[family_id] = (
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
        "construction_family_bindings": {
            s: list(STRATEGY_TO_CONSTRUCTION_FAMILIES[s])
            for s in strategies
        },
        "bound_construction_families": bound_families,
        "registered_family_order": registered,
        "chain_stats": chain_stats,
        "adapter_summary": dataclasses.asdict(adapter_summary),
        "construction_policy": dataclasses.asdict(policy),
        "family_candidate_counts": family_counts,
        "stage04_strategy_candidate_counts": dict(stage04_strategy_counts),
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

    unknown_stage04 = sorted(
        set(candidate_strategies) - set(STRATEGY_TO_CONSTRUCTION_FAMILIES)
    )
    if unknown_stage04:
        raise RuntimeError(
            "Stage 04 strategies lack explicit Construction bindings: "
            + ",".join(unknown_stage04)
        )

    bound_construction_families = sorted({
        family_id
        for strategy in candidate_strategies
        for family_id in STRATEGY_TO_CONSTRUCTION_FAMILIES[strategy]
    })
    unknown_registry = sorted(
        set(bound_construction_families) - set(registered)
    )
    if unknown_registry:
        raise RuntimeError(
            "Bound Construction family ids absent from registry: "
            + ",".join(unknown_registry)
        )

    print("--- run Stage 05 Construction cardinality preflight v1.0.70 ---")
    print(f"decision date:          {DAY}")
    print(f"Stage 04 candidate rows:{len(rows)}")
    print(f"candidate symbols:      {len(by_symbol)}")
    print(f"candidate strategies:   {len(candidate_strategies)}")
    print(f"bound registry families:{len(bound_construction_families)}")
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
    stage04_strategy_counts = Counter()
    estimated_bytes = 0.0
    total_ic_shards = 0
    adapter_contracts = 0
    for result in symbol_results.values():
        family_counts.update(result["family_candidate_counts"])
        stage04_strategy_counts.update(result["stage04_strategy_candidate_counts"])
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
        "strategy_to_construction_family_bindings": {
            s: list(STRATEGY_TO_CONSTRUCTION_FAMILIES[s])
            for s in candidate_strategies
        },
        "bound_construction_family_count": len(bound_construction_families),
        "bound_construction_families": bound_construction_families,
        "construction_engine_id": ENGINE_ID,
        "construction_engine_version": ENGINE_VERSION,
        "registered_family_order": registered,
        "adapted_option_contract_count": adapter_contracts,
        "construction_family_candidate_counts": dict(sorted(family_counts.items())),
        "family_candidate_counts": dict(sorted(family_counts.items())),
        "stage04_strategy_candidate_counts": dict(sorted(stage04_strategy_counts.items())),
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
