
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

VERSION = "1.0.437"

V1436_REL = Path(
    "artifacts/current_run/"
    "06_frozen_v1546_validator_surface_reconciliation_v1436/"
    "frozen_v1546_validator_surface_reconciliation_result_v1436.json"
)
V1435_REL = Path(
    "artifacts/current_run/"
    "06_bounded_candidate_generator_core_workflow_closure_v1435/"
    "bounded_candidate_generator_core_workflow_closure_result_v1435.json"
)

GENERATOR_REL = Path(
    "src/signalforge/engines/construction/bounded_candidate_generator.py"
)
REGISTRY_REL = Path(
    "src/signalforge/engines/construction/search_topology_registry.py"
)
ENGINE_REL = Path(
    "src/signalforge/engines/construction/streaming_construction_v1546.py"
)
CONTRACTS_REL = Path(
    "src/signalforge/engines/construction/contracts_v1522.py"
)
ADAPTER_REL = Path(
    "src/signalforge/engines/construction/frozen_v1546_validator_adapter.py"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "06_exact_v1546_validator_adapter_synthetic_parity_v1437"
)

EXPECTED_OPERATORS = (
    "bear_call_credit_spread",
    "bear_put_debit_spread",
    "bull_call_debit_spread",
    "bull_put_credit_spread",
    "call_calendar",
    "long_call",
    "long_put",
    "long_straddle",
    "long_strangle",
    "put_calendar",
    "call_diagonal",
    "iron_butterfly",
    "iron_condor",
    "long_call_butterfly",
    "long_put_butterfly",
    "put_diagonal",
)

ADAPTER_SOURCE = '"""Exact adapter from bounded Construction candidates to frozen v1.5.46 grammar.\n\nThe frozen surface has two distinct roles:\n1. StreamingRuleCompliantConstructionEngine._validated validates the OptionContract\n   input set and family policy.\n2. iter_family_candidates runs the exact frozen v1.5.22/v1.5.25 family generator.\n\nA prospective candidate is accepted only when:\n- its leg-only OptionContract universe passes _validated,\n- its family is allowed,\n- iter_family_candidates emits an exact canonical leg multiset match.\n\nNo historical expectancy, Strategy Family Eligibility, Opportunity gating,\nExecution filtering, or Portfolio filtering is introduced here.\n"""\n\nfrom __future__ import annotations\n\nfrom dataclasses import asdict, dataclass\nfrom datetime import datetime\nfrom typing import Any, Mapping, Sequence\n\nfrom .contracts_v1522 import ConstructionPolicy, OptionContract\nfrom .streaming_construction_v1546 import (\n    StreamingRuleCompliantConstructionEngine,\n)\n\nADAPTER_VERSION = "1.0.437"\n\n\n@dataclass(frozen=True)\nclass FrozenGrammarValidationResult:\n    is_valid: bool\n    operator_id: str\n    candidate_key: str\n    input_contract_count: int\n    validated_contract_count: int\n    allowed_family_count: int\n    frozen_emitted_count: int\n    exact_signature_match_count: int\n    input_validator_invoked: bool\n    frozen_generator_invoked: bool\n    reason: str | None = None\n\n    def to_dict(self) -> dict[str, Any]:\n        return asdict(self)\n\n\ndef _leg_signature(\n    *,\n    contract_id: str,\n    option_type: str,\n    side: str,\n    quantity: int,\n    expiration: str,\n    strike: float,\n) -> tuple[str, str, str, int, str, float]:\n    return (\n        str(contract_id),\n        str(option_type).lower(),\n        str(side).lower(),\n        int(quantity),\n        str(expiration)[:10],\n        round(float(strike), 8),\n    )\n\n\ndef candidate_signature(\n    candidate: Mapping[str, Any],\n) -> tuple[tuple[str, str, str, int, str, float], ...]:\n    legs = candidate.get("legs") or ()\n\n    return tuple(sorted(\n        _leg_signature(\n            contract_id=str(leg["contract_id"]),\n            option_type=str(\n                leg.get("right")\n                or leg.get("option_type")\n                or ""\n            ),\n            side=str(leg["side"]),\n            quantity=int(leg.get("quantity", 1)),\n            expiration=str(leg["expiration"]),\n            strike=float(leg["strike"]),\n        )\n        for leg in legs\n    ))\n\n\ndef frozen_structure_signature(\n    structure: Any,\n) -> tuple[tuple[str, str, str, int, str, float], ...]:\n    return tuple(sorted(\n        _leg_signature(\n            contract_id=str(leg.contract_id),\n            option_type=str(leg.option_type),\n            side=str(leg.side),\n            quantity=int(leg.quantity),\n            expiration=str(leg.expiration),\n            strike=float(leg.strike),\n        )\n        for leg in structure.legs\n    ))\n\n\ndef candidate_leg_contracts(\n    candidate: Mapping[str, Any],\n) -> tuple[OptionContract, ...]:\n    symbol = str(candidate.get("symbol") or "").strip().upper()\n\n    if not symbol:\n        raise ValueError("candidate symbol missing")\n\n    contracts = []\n\n    for leg in candidate.get("legs") or ():\n        option_type = str(\n            leg.get("right")\n            or leg.get("option_type")\n            or ""\n        ).strip().lower()\n\n        contract = OptionContract(\n            symbol=symbol,\n            expiration=str(leg["expiration"])[:10],\n            strike=float(leg["strike"]),\n            option_type=option_type,\n            contract_id=str(leg["contract_id"]),\n            bid=None,\n            ask=None,\n            delta=None,\n            implied_volatility=None,\n            open_interest=None,\n            volume=None,\n            dte=(\n                int(leg["dte"])\n                if leg.get("dte") is not None\n                else None\n            ),\n            raw={},\n        )\n        contracts.append(contract)\n\n    ids = [c.contract_id for c in contracts]\n\n    if len(ids) != len(set(ids)):\n        raise ValueError(\n            "candidate legs contain duplicate contract IDs"\n        )\n\n    return tuple(contracts)\n\n\ndef policy_for_operator(\n    operator_id: str,\n) -> ConstructionPolicy:\n    return ConstructionPolicy(\n        allow_unbounded_risk=False,\n        allowed_family_ids=frozenset({operator_id}),\n        max_legs=4,\n        require_positive_strike=True,\n        require_unique_contracts=True,\n    )\n\n\ndef validate_candidate_against_frozen_v1546(\n    candidate: Mapping[str, Any],\n    *,\n    engine: StreamingRuleCompliantConstructionEngine | None = None,\n) -> FrozenGrammarValidationResult:\n    operator_id = str(candidate.get("operator_id") or "")\n    candidate_key = str(candidate.get("candidate_key") or "")\n    symbol = str(candidate.get("symbol") or "").strip().upper()\n    decision_date = str(candidate.get("decision_date") or "")[:10]\n\n    if not operator_id:\n        raise ValueError("candidate operator_id missing")\n    if not symbol:\n        raise ValueError("candidate symbol missing")\n    if not decision_date:\n        raise ValueError("candidate decision_date missing")\n\n    contracts = candidate_leg_contracts(candidate)\n    policy = policy_for_operator(operator_id)\n    engine = engine or StreamingRuleCompliantConstructionEngine()\n\n    # Explicitly invoke the exact frozen input-contract validator.\n    normalized_symbol, valid_contracts, allowed = engine._validated(\n        symbol=symbol,\n        contracts=contracts,\n        policy=policy,\n    )\n\n    if normalized_symbol != symbol:\n        return FrozenGrammarValidationResult(\n            is_valid=False,\n            operator_id=operator_id,\n            candidate_key=candidate_key,\n            input_contract_count=len(contracts),\n            validated_contract_count=len(valid_contracts),\n            allowed_family_count=len(allowed),\n            frozen_emitted_count=0,\n            exact_signature_match_count=0,\n            input_validator_invoked=True,\n            frozen_generator_invoked=False,\n            reason="normalized_symbol_mismatch",\n        )\n\n    if operator_id not in allowed:\n        return FrozenGrammarValidationResult(\n            is_valid=False,\n            operator_id=operator_id,\n            candidate_key=candidate_key,\n            input_contract_count=len(contracts),\n            validated_contract_count=len(valid_contracts),\n            allowed_family_count=len(allowed),\n            frozen_emitted_count=0,\n            exact_signature_match_count=0,\n            input_validator_invoked=True,\n            frozen_generator_invoked=False,\n            reason="operator_not_allowed_by_frozen_policy_surface",\n        )\n\n    target_signature = candidate_signature(candidate)\n\n    as_of = datetime.fromisoformat(\n        decision_date + "T00:00:00"\n    )\n\n    emitted = tuple(\n        engine.iter_family_candidates(\n            as_of=as_of,\n            symbol=symbol,\n            contracts=valid_contracts,\n            opportunity={},\n            policy=policy,\n            family_id=operator_id,\n        )\n    )\n\n    matches = [\n        structure\n        for structure in emitted\n        if str(structure.family_id) == operator_id\n        and frozen_structure_signature(structure)\n        == target_signature\n    ]\n\n    return FrozenGrammarValidationResult(\n        is_valid=len(matches) > 0,\n        operator_id=operator_id,\n        candidate_key=candidate_key,\n        input_contract_count=len(contracts),\n        validated_contract_count=len(valid_contracts),\n        allowed_family_count=len(allowed),\n        frozen_emitted_count=len(emitted),\n        exact_signature_match_count=len(matches),\n        input_validator_invoked=True,\n        frozen_generator_invoked=True,\n        reason=None if matches else "candidate_not_emitted_by_frozen_family_grammar",\n    )\n\n\ndef validate_adapter_contract() -> tuple[str, ...]:\n    blockers = []\n\n    engine = StreamingRuleCompliantConstructionEngine()\n\n    if not callable(getattr(engine, "_validated", None)):\n        blockers.append("frozen_input_validator_missing")\n\n    if not callable(\n        getattr(engine, "iter_family_candidates", None)\n    ):\n        blockers.append("frozen_family_generator_missing")\n\n    return tuple(blockers)\n'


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


def import_module(
    repo: Path,
    module_name: str,
    expected_path: Path,
):
    src_root = repo / "src"
    src_text = str(src_root)

    if src_text not in sys.path:
        sys.path.insert(0, src_text)

    importlib.invalidate_caches()

    if module_name in sys.modules:
        del sys.modules[module_name]

    module = importlib.import_module(module_name)

    loaded = Path(
        getattr(module, "__file__", "")
    ).resolve()

    if loaded != expected_path.resolve():
        raise RuntimeError(
            f"module path mismatch for {module_name}: "
            f"{loaded} != {expected_path.resolve()}"
        )

    return module


def synthetic_fixture():
    decision_date = "2026-08-27"
    symbol = "SYNTH"
    spot = 100.0
    dtes = (4, 8, 22, 50, 70)
    strikes = tuple(float(x) for x in range(80, 122, 2))

    rows = []

    for dte in dtes:
        expiration = (
            date.fromisoformat(decision_date)
            + timedelta(days=dte)
        ).isoformat()

        for right in ("call", "put"):
            for strike in strikes:
                m = (strike - spot) / spot

                if right == "call":
                    delta = max(
                        0.05,
                        min(0.95, 0.50 - 2.2 * m),
                    )
                else:
                    delta = -max(
                        0.05,
                        min(0.95, 0.50 + 2.2 * m),
                    )

                rows.append({
                    "symbol": symbol,
                    "decision_date": decision_date,
                    "expiration": expiration,
                    "right": right,
                    "strike": strike,
                    "underlying_price": spot,
                    "delta": delta,
                })

    forecast = []

    for horizon, move, probability, expected_return in (
        (5, 0.020, 0.52, 0.002),
        (10, 0.030, 0.53, 0.004),
        (20, 0.045, 0.55, 0.007),
        (40, 0.070, 0.56, 0.010),
        (60, 0.090, 0.57, 0.013),
    ):
        forecast.append({
            "symbol": symbol,
            "decision_date": decision_date,
            "horizon_days": horizon,
            "probability_up": probability,
            "expected_return": expected_return,
            "expected_absolute_move": move,
            "upside_tail": move * 1.8,
            "downside_tail": -move * 1.7,
            "drawdown_before_upside": -move * 0.8,
        })

    return decision_date, symbol, rows, forecast


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1436_path = repo / V1436_REL
    v1435_path = repo / V1435_REL
    generator_path = repo / GENERATOR_REL
    registry_path = repo / REGISTRY_REL
    engine_path = repo / ENGINE_REL
    contracts_path = repo / CONTRACTS_REL
    adapter_path = repo / ADAPTER_REL

    for label, path in (
        ("v1436 validator-surface reconciliation", v1436_path),
        ("v1435 generator-core closure", v1435_path),
        ("bounded candidate generator", generator_path),
        ("topology registry", registry_path),
        ("frozen v1.5.46 engine", engine_path),
        ("frozen v1.5.22 contracts", contracts_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1436 = read_json(v1436_path)
    v1435 = read_json(v1435_path)

    blockers = []

    if v1436.get("is_ready") is not True:
        blockers.append("v1436_not_ready")

    if v1436.get("decision") != (
        "FROZEN_V1546_VALIDATOR_SURFACE_ATTRIBUTED_"
        "READY_FOR_EXACT_GENERATOR_BINDING"
    ):
        blockers.append("v1436_decision_mismatch")

    if v1436.get("validator_surface_discovered") is not True:
        blockers.append("v1436_validator_surface_not_discovered")

    if v1436.get(
        "all_16_operators_present_in_runtime_family_order"
    ) is not True:
        blockers.append("v1436_16_operator_runtime_presence_not_proven")

    if v1436.get("exact_validator_adapter_installed") is not False:
        blockers.append("v1436_adapter_already_installed")

    if v1436.get("validator_invocation_executed") is not False:
        blockers.append("v1436_validator_already_invoked")

    if v1436.get("live_current_universe_used") is not False:
        blockers.append("v1436_live_universe_used")

    if v1435.get("is_ready") is not True:
        blockers.append("v1435_not_ready")

    if v1435.get(
        "live_candidate_generation_authorized"
    ) is not False:
        blockers.append("v1435_live_generation_authorized")

    if blockers:
        raise RuntimeError(
            "v1437 preflight blocked: " + "; ".join(blockers)
        )

    generator = import_module(
        repo,
        "signalforge.engines.construction.bounded_candidate_generator",
        generator_path,
    )
    registry = import_module(
        repo,
        "signalforge.engines.construction.search_topology_registry",
        registry_path,
    )

    if tuple(generator.operator_ids()) != EXPECTED_OPERATORS:
        raise RuntimeError(
            "bounded generator operator IDs changed"
        )

    if tuple(registry.operator_ids()) != EXPECTED_OPERATORS:
        raise RuntimeError(
            "topology registry operator IDs changed"
        )

    rendered = ADAPTER_SOURCE

    compile(
        rendered,
        str(adapter_path),
        "exec",
    )

    source_mutation = False
    preexisting_identical = False

    if adapter_path.exists():
        existing = adapter_path.read_text(
            encoding="utf-8-sig",
            errors="strict",
        )

        if existing == rendered:
            preexisting_identical = True
        else:
            raise RuntimeError(
                "frozen v1.5.46 validator adapter already exists with "
                f"different content; refusing overwrite: {adapter_path}"
            )
    else:
        adapter_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )
        tmp = adapter_path.with_suffix(
            adapter_path.suffix + ".v1437.tmp"
        )
        tmp.write_text(
            rendered,
            encoding="utf-8",
            newline="\n",
        )
        os.replace(tmp, adapter_path)
        source_mutation = True

    adapter = import_module(
        repo,
        "signalforge.engines.construction.frozen_v1546_validator_adapter",
        adapter_path,
    )

    adapter_blockers = tuple(
        adapter.validate_adapter_contract()
    )

    if adapter_blockers:
        raise RuntimeError(
            "adapter self-validation blocked: "
            + "; ".join(adapter_blockers)
        )

    decision_date, symbol, rows, forecast = synthetic_fixture()

    candidates = list(
        generator.generate_bounded_candidates(
            request_id="SYNTH|2026-08-27",
            symbol=symbol,
            decision_date=decision_date,
            raw_contracts=rows,
            forecast_bundle=forecast,
            budget=generator.GenerationBudget(
                global_remaining=98816
            ),
        )
    )

    if len(candidates) != 512:
        raise RuntimeError(
            f"synthetic candidate count changed: {len(candidates)} != 512"
        )

    results = []
    validation_exceptions = []

    for idx, candidate in enumerate(candidates):
        try:
            result = (
                adapter.validate_candidate_against_frozen_v1546(
                    candidate
                )
            )
            results.append({
                "index": idx,
                **result.to_dict(),
            })
        except Exception as exc:
            validation_exceptions.append({
                "index": idx,
                "operator_id": candidate.get("operator_id"),
                "candidate_key": candidate.get("candidate_key"),
                "exception_type": type(exc).__name__,
                "exception": str(exc),
            })

    valid_count = sum(
        bool(row["is_valid"])
        for row in results
    )
    invalid_count = sum(
        not bool(row["is_valid"])
        for row in results
    )

    by_operator_total = Counter(
        candidate["operator_id"]
        for candidate in candidates
    )
    by_operator_valid = Counter(
        row["operator_id"]
        for row in results
        if row["is_valid"]
    )
    by_operator_invalid = Counter(
        row["operator_id"]
        for row in results
        if not row["is_valid"]
    )
    reason_counts = Counter(
        row.get("reason") or "VALID"
        for row in results
    )

    input_validator_invoked_count = sum(
        row["input_validator_invoked"]
        for row in results
    )
    frozen_generator_invoked_count = sum(
        row["frozen_generator_invoked"]
        for row in results
    )

    mismatch_samples = defaultdict(list)

    for row in results:
        if row["is_valid"]:
            continue
        if len(mismatch_samples[row["operator_id"]]) < 5:
            candidate = candidates[row["index"]]
            mismatch_samples[row["operator_id"]].append({
                "candidate_key": row["candidate_key"],
                "reason": row["reason"],
                "legs": candidate["legs"],
                "search_context": candidate.get("search_context"),
                "frozen_emitted_count":
                    row["frozen_emitted_count"],
                "exact_signature_match_count":
                    row["exact_signature_match_count"],
            })

    all_operators_full_parity = all(
        by_operator_valid.get(operator_id, 0)
        == by_operator_total.get(operator_id, 0)
        for operator_id in EXPECTED_OPERATORS
    )

    # Adapter installation itself is valid even if semantic parity blocks.
    adapter_installed = (
        adapter_path.is_file()
        and not adapter_blockers
    )

    semantic_blockers = []

    if validation_exceptions:
        semantic_blockers.append(
            f"validator_invocation_exception_count:"
            f"{len(validation_exceptions)}"
        )

    if input_validator_invoked_count != len(results):
        semantic_blockers.append(
            "frozen_input_validator_not_invoked_for_every_result"
        )

    if frozen_generator_invoked_count != len(results):
        semantic_blockers.append(
            "frozen_generator_not_invoked_for_every_result"
        )

    if invalid_count:
        semantic_blockers.append(
            f"synthetic_frozen_grammar_mismatch_count:{invalid_count}"
        )

    if not all_operators_full_parity:
        failed_ops = [
            op
            for op in EXPECTED_OPERATORS
            if by_operator_valid.get(op, 0)
            != by_operator_total.get(op, 0)
        ]
        semantic_blockers.append(
            "operators_without_full_frozen_parity:"
            + ",".join(failed_ops)
        )

    ready = (
        adapter_installed
        and not semantic_blockers
    )

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    detail_path = (
        out_dir
        / "exact_v1546_synthetic_candidate_validation_rows_v1437.jsonl"
    )

    with detail_path.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as fh:
        for row in results:
            fh.write(
                json.dumps(
                    row,
                    sort_keys=True,
                    default=str,
                )
                + "\n"
            )

    manifest = {
        "artifact_type":
            "signalforge_exact_v1546_validator_adapter_synthetic_parity",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "EXACT_V1546_VALIDATOR_ADAPTER_INSTALLED_SYNTHETIC_PARITY_ACCEPTED"
            if ready
            else "EXACT_V1546_VALIDATOR_ADAPTER_INSTALLED_SYNTHETIC_PARITY_BLOCKED"
        ),
        "adapter": {
            "installed":
                adapter_installed,
            "path":
                str(adapter_path.resolve()),
            "sha256":
                sha256_file(adapter_path),
            "source_mutation":
                source_mutation,
            "preexisting_identical":
                preexisting_identical,
            "validation_contract": (
                "candidate leg-only OptionContract universe -> "
                "frozen _validated -> frozen iter_family_candidates -> "
                "exact canonical leg-multiset membership"
            ),
        },
        "frozen_authorities": {
            "engine": {
                "path": str(engine_path.resolve()),
                "sha256": sha256_file(engine_path),
                "version": "1.5.46",
            },
            "contracts": {
                "path": str(contracts_path.resolve()),
                "sha256": sha256_file(contracts_path),
                "version": "1.5.22",
            },
        },
        "synthetic_parity": {
            "executed":
                True,
            "live_current_universe_used":
                False,
            "candidate_count":
                len(candidates),
            "validation_result_count":
                len(results),
            "validation_exception_count":
                len(validation_exceptions),
            "valid_count":
                valid_count,
            "invalid_count":
                invalid_count,
            "parity_fraction":
                (
                    valid_count / len(candidates)
                    if candidates
                    else 0.0
                ),
            "input_validator_invoked_count":
                input_validator_invoked_count,
            "frozen_generator_invoked_count":
                frozen_generator_invoked_count,
            "all_operators_full_parity":
                all_operators_full_parity,
            "by_operator_total":
                dict(sorted(by_operator_total.items())),
            "by_operator_valid":
                dict(sorted(by_operator_valid.items())),
            "by_operator_invalid":
                dict(sorted(by_operator_invalid.items())),
            "reason_counts":
                dict(sorted(reason_counts.items())),
            "mismatch_samples":
                dict(mismatch_samples),
            "validation_exceptions":
                validation_exceptions,
            "detail_jsonl":
                str(detail_path.resolve()),
            "detail_jsonl_sha256":
                sha256_file(detail_path),
        },
        "governance": {
            "strategy_family_eligibility_authority":
                False,
            "historical_expectancy_input":
                False,
            "opportunity_gating":
                False,
            "execution_filtering":
                False,
            "portfolio_filtering":
                False,
            "live_candidate_generation":
                False,
            "workflow_mutation":
                False,
            "full_cartesian_materialization":
                False,
        },
        "blocker_count":
            len(semantic_blockers),
        "blockers":
            semantic_blockers,
        "next_gate": (
            "DOCUMENT_FROZEN_V1546_VALIDATOR_BINDING_COMPLETE_ACCEPTED"
            if ready
            else "RECONCILE_ONLY_SYNTHETIC_FROZEN_GRAMMAR_MISMATCHES"
        ),
    }

    manifest_path = (
        out_dir
        / "exact_v1546_validator_adapter_synthetic_parity_v1437.json"
    )
    write_json(
        manifest_path,
        manifest,
    )

    result = {
        "artifact_type":
            "signalforge_exact_v1546_validator_adapter_synthetic_parity_result",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            manifest["decision"],
        "exact_validator_adapter_installed":
            adapter_installed,
        "adapter_path":
            str(adapter_path.resolve()),
        "source_mutation":
            source_mutation,
        "synthetic_parity_executed":
            True,
        "synthetic_candidate_count":
            len(candidates),
        "synthetic_valid_count":
            valid_count,
        "synthetic_invalid_count":
            invalid_count,
        "synthetic_parity_fraction":
            manifest["synthetic_parity"]["parity_fraction"],
        "validation_exception_count":
            len(validation_exceptions),
        "frozen_input_validator_invoked_count":
            input_validator_invoked_count,
        "frozen_family_generator_invoked_count":
            frozen_generator_invoked_count,
        "operator_full_parity_count":
            sum(
                by_operator_valid.get(op, 0)
                == by_operator_total.get(op, 0)
                for op in EXPECTED_OPERATORS
            ),
        "all_16_operators_full_frozen_parity":
            all_operators_full_parity,
        "live_current_universe_used":
            False,
        "live_candidate_generation":
            False,
        "workflow_mutation":
            False,
        "manifest":
            str(manifest_path),
        "manifest_sha256":
            sha256_file(manifest_path),
        "blocker_count":
            len(semantic_blockers),
        "blockers":
            semantic_blockers,
        "next_gate":
            manifest["next_gate"],
    }

    result_path = (
        out_dir
        / "exact_v1546_validator_adapter_synthetic_parity_result_v1437.json"
    )
    write_json(
        result_path,
        result,
    )

    print(
        "--- Exact frozen v1.5.46 validator adapter + synthetic parity "
        "v1.0.437 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(
        f"exact_validator_adapter_installed:"
        f"{adapter_installed}"
    )
    print(
        f"adapter_path:                     "
        f"{adapter_path}"
    )
    print(
        f"source_mutation:                  "
        f"{source_mutation}"
    )
    print("synthetic_parity_executed:        True")
    print(
        f"synthetic_candidate_count:        "
        f"{len(candidates)}"
    )
    print(
        f"synthetic_valid_count:            "
        f"{valid_count}"
    )
    print(
        f"synthetic_invalid_count:          "
        f"{invalid_count}"
    )
    print(
        f"synthetic_parity_fraction:        "
        f"{manifest['synthetic_parity']['parity_fraction']:.6f}"
    )
    print(
        f"validation_exception_count:       "
        f"{len(validation_exceptions)}"
    )
    print(
        "frozen_input_validator_invoked_count:"
        f"{input_validator_invoked_count}"
    )
    print(
        "frozen_family_generator_invoked_count:"
        f"{frozen_generator_invoked_count}"
    )
    print(
        "operator_full_parity_count:       "
        f"{result['operator_full_parity_count']}"
    )
    print(
        "all_16_operators_full_frozen_parity:"
        f"{all_operators_full_parity}"
    )
    print("live_current_universe_used:       False")
    print("live_candidate_generation:        False")
    print("workflow_mutation:                False")
    print(
        f"blocker_count:                     "
        f"{len(semantic_blockers)}"
    )

    print()
    print("--- frozen parity by operator ---")
    for op in EXPECTED_OPERATORS:
        total = by_operator_total.get(op, 0)
        valid = by_operator_valid.get(op, 0)
        invalid = by_operator_invalid.get(op, 0)
        print(
            f"{op}: total={total} valid={valid} invalid={invalid} "
            f"parity={(valid / total if total else 0.0):.6f}"
        )

    if reason_counts:
        print()
        print("--- validation reason counts ---")
        for reason, count in sorted(reason_counts.items()):
            print(f"{reason}: {count}")

    if mismatch_samples:
        print()
        print("--- frozen grammar mismatch samples ---")
        for op in EXPECTED_OPERATORS:
            samples = mismatch_samples.get(op) or []
            if not samples:
                continue
            print(f"{op}: mismatch_sample_count={len(samples)}")
            for sample in samples:
                print(
                    "  "
                    + json.dumps(
                        sample,
                        sort_keys=True,
                        default=str,
                    )
                )

    for blocker in semantic_blockers:
        print(f"  BLOCKER: {blocker}")

    print(
        f"manifest:                          "
        f"{manifest_path}"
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
