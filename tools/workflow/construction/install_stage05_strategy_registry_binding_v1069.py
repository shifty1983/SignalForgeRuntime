from __future__ import annotations

import argparse
from pathlib import Path

SOURCE_NAME = "run_stage05_construction_preflight_v1068.py"
OUTPUT_NAME = "run_stage05_construction_preflight_v1069.py"

BINDING_BLOCK = r"""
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
"""


def replace_exact(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise RuntimeError(
            f"{label}: expected exactly one source anchor, found {count}"
        )
    return text.replace(old, new, 1)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, type=Path)
    args = ap.parse_args()

    repo = args.repo.resolve()
    root = repo / "tools" / "workflow" / "construction"
    src = root / SOURCE_NAME
    dst = root / OUTPUT_NAME

    if not src.is_file():
        raise RuntimeError(f"installed v1.0.68 preflight missing: {src}")

    text = src.read_text(encoding="utf-8")

    text = replace_exact(
        text,
        'VERSION = "1.0.68"\n',
        'VERSION = "1.0.69"\n' + BINDING_BLOCK + "\n",
        "version/binding insertion",
    )

    old_worker = """    strategies = sorted({str(r.get("strategy") or "").strip() for r in candidate_rows})
    strategies = [s for s in strategies if s]
    unknown = sorted(set(strategies) - set(registered))
    if unknown:
        raise RuntimeError(
            f"{symbol}: Stage 04 strategy ids absent from Construction registry: {unknown}"
        )
"""
    new_worker = """    strategies = sorted({str(r.get("strategy") or "").strip() for r in candidate_rows})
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
"""
    text = replace_exact(text, old_worker, new_worker, "worker registry binding")

    old_policy = """    policy = ConstructionPolicy(
        allow_unbounded_risk=False,
        allowed_family_ids=frozenset(strategies),
        max_legs=4,
        require_positive_strike=True,
        require_unique_contracts=True,
    )

    # One current Stage-04 row per symbol/strategy is expected. Preserve the
    # row itself as the opportunity snapshot/context. Construction performs no
    # Opportunity gating.
    candidate_by_strategy = {str(r["strategy"]): r for r in candidate_rows}

    family_counts: dict[str, int] = {}
"""
    new_policy = """    policy = ConstructionPolicy(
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
"""
    text = replace_exact(text, old_policy, new_policy, "policy/context expansion")

    old_loop = """    for strategy in engine.family_execution_order(
        allowed_family_ids=strategies
    ):
        opportunity = candidate_by_strategy[strategy]
"""
    new_loop = """    for strategy in engine.family_execution_order(
        allowed_family_ids=engine_families
    ):
        opportunity = candidate_by_engine_family[strategy]
"""
    text = replace_exact(text, old_loop, new_loop, "engine family loop")

    old_result = """        "stage04_strategies": strategies,
        "registered_family_order": registered,
"""
    new_result = """        "stage04_strategies": strategies,
        "construction_family_ids": engine_families,
        "stage04_to_construction_bindings": {
            s: list(construction_families_for_stage04_strategy(s))
            for s in strategies
        },
        "construction_family_to_stage04_strategy": source_strategy_by_engine_family,
        "registered_family_order": registered,
"""
    text = replace_exact(text, old_result, new_result, "worker result provenance")

    old_main = """    registered = tuple(engine.family_execution_order())
    candidate_strategies = sorted({str(r["strategy"]) for r in rows})
    unknown = sorted(set(candidate_strategies) - set(registered))
    if unknown:
        raise RuntimeError(
            "Stage 04 candidate strategies absent from Construction registry: "
            + ",".join(unknown)
        )
"""
    new_main = """    registered = tuple(engine.family_execution_order())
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
"""
    text = replace_exact(text, old_main, new_main, "main registry binding")

    text = text.replace(
        "Stage 05 Construction cardinality preflight v1.0.68",
        "Stage 05 Construction cardinality preflight v1.0.69",
    )

    old_print = """    print(f"candidate strategies:   {len(candidate_strategies)}")
    print(f"Construction engine:    {ENGINE_ID} / {ENGINE_VERSION}")
    print(f"registered families:    {len(registered)}")
"""
    new_print = """    print(f"candidate strategies:   {len(candidate_strategies)}")
    print(f"bound Construction ids: {len(construction_family_ids)}")
    print("binding expansions:     calendar_spread->call_calendar+put_calendar; diagonal_spread->call_diagonal+put_diagonal")
    print("binding aliases:        call_credit_spread->bear_call_credit_spread; put_credit_spread->bull_put_credit_spread")
    print(f"Construction engine:    {ENGINE_ID} / {ENGINE_VERSION}")
    print(f"registered families:    {len(registered)}")
"""
    text = replace_exact(text, old_print, new_print, "preflight compact binding")

    old_summary = """        "candidate_strategy_count": len(candidate_strategies),
        "candidate_strategies": candidate_strategies,
        "construction_engine_id": ENGINE_ID,
"""
    new_summary = """        "candidate_strategy_count": len(candidate_strategies),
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
"""
    text = replace_exact(text, old_summary, new_summary, "summary binding provenance")

    dst.write_text(text, encoding="utf-8", newline="\n")

    installed = dst.read_text(encoding="utf-8")
    checks = (
        'VERSION = "1.0.69"' in installed,
        '"call_credit_spread": ("bear_call_credit_spread",)' in installed,
        '"put_credit_spread": ("bull_put_credit_spread",)' in installed,
        '"calendar_spread": ("call_calendar", "put_calendar")' in installed,
        '"diagonal_spread": ("call_diagonal", "put_diagonal")' in installed,
        "construction_family_ids" in installed,
    )
    if not all(checks):
        raise RuntimeError("v1.0.69 installed-source verification failed")

    print("--- install Stage 05 strategy-registry binding repair v1.0.69 ---")
    print(f"source runner:        {src}")
    print(f"repaired runner:      {dst}")
    print("call credit binding:  bear_call_credit_spread")
    print("put credit binding:   bull_put_credit_spread")
    print("calendar binding:     call_calendar + put_calendar")
    print("diagonal binding:     call_diagonal + put_diagonal")
    print("registry mutation:    none")
    print("Stage 04 mutation:    none")
    print("tracker mutation:     none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
