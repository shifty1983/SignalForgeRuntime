
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib
import json
import os
import re
import shutil
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.439"

V1437_RESULT_REL = Path(
    "artifacts/current_run/"
    "06_exact_v1546_validator_adapter_synthetic_parity_v1437/"
    "exact_v1546_validator_adapter_synthetic_parity_result_v1437.json"
)
V1437_MANIFEST_REL = Path(
    "artifacts/current_run/"
    "06_exact_v1546_validator_adapter_synthetic_parity_v1437/"
    "exact_v1546_validator_adapter_synthetic_parity_v1437.json"
)
V1435_REL = Path(
    "artifacts/current_run/"
    "06_bounded_candidate_generator_core_workflow_closure_v1435/"
    "bounded_candidate_generator_core_workflow_closure_result_v1435.json"
)

REGISTRY_REL = Path(
    "src/signalforge/engines/construction/search_topology_registry.py"
)
GENERATOR_REL = Path(
    "src/signalforge/engines/construction/bounded_candidate_generator.py"
)
ADAPTER_REL = Path(
    "src/signalforge/engines/construction/frozen_v1546_validator_adapter.py"
)

WORKFLOW_REL = Path("workflow/current")
OUT_REL = Path(
    "artifacts/current_run/"
    "06_diagonal_distinct_strike_frozen_grammar_reconciliation_v1439"
)

REQUIRED_WORKFLOW_FILES = (
    "README.md",
    "DECISIONS.md",
    "signalforge_current_workflow.json",
    "signalforge_current_stage_status.json",
    "signalforge_current_provenance_manifest.json",
    "CURRENT_WORKFLOW.lock.json",
)

RECORD_KEY = "diagonal_distinct_strike_frozen_grammar_reconciliation_v1439"
CLOSURE_DOC_NAME = "DIAGONAL_DISTINCT_STRIKE_FROZEN_GRAMMAR_RECONCILIATION.md"

DECISION = (
    "DIAGONAL_DISTINCT_STRIKE_FROZEN_GRAMMAR_"
    "RECONCILED_DOCUMENTED_COMPLETE_ACCEPTED"
)
NEXT_GATE = "RUN_ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY"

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


def import_module(repo: Path, module_name: str, expected_path: Path):
    src_root = repo / "src"
    src_text = str(src_root)
    if src_text not in sys.path:
        sys.path.insert(0, src_text)

    importlib.invalidate_caches()

    for name in (
        "signalforge.engines.construction.search_topology_registry",
        "signalforge.engines.construction.bounded_candidate_generator",
        "signalforge.engines.construction.frozen_v1546_validator_adapter",
    ):
        sys.modules.pop(name, None)

    module = importlib.import_module(module_name)

    loaded = Path(getattr(module, "__file__", "")).resolve()
    if loaded != expected_path.resolve():
        raise RuntimeError(
            f"module path mismatch for {module_name}: "
            f"{loaded} != {expected_path.resolve()}"
        )

    return module


def append_markdown(path: Path, heading: str, body: str) -> None:
    text = path.read_text(encoding="utf-8-sig")
    marker = f"## {heading}"

    if marker in text:
        raise RuntimeError(
            f"workflow documentation already contains v1439 marker: {path}"
        )

    if text and not text.endswith("\n"):
        text += "\n"

    text += "\n" + marker + "\n\n" + body.strip() + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def stage_snapshot(doc: dict[str, Any]) -> Any:
    return copy.deepcopy(doc.get("stages"))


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


def preflight_v1437(result: dict[str, Any], manifest: dict[str, Any]) -> list[str]:
    blockers = []

    expected = {
        "is_ready": False,
        "decision":
            "EXACT_V1546_VALIDATOR_ADAPTER_INSTALLED_SYNTHETIC_PARITY_BLOCKED",
        "exact_validator_adapter_installed": True,
        "synthetic_candidate_count": 512,
        "synthetic_valid_count": 496,
        "synthetic_invalid_count": 16,
        "validation_exception_count": 0,
        "operator_full_parity_count": 14,
        "all_16_operators_full_frozen_parity": False,
        "live_current_universe_used": False,
        "live_candidate_generation": False,
        "workflow_mutation": False,
    }

    for key, expected_value in expected.items():
        if result.get(key) != expected_value:
            blockers.append(
                f"v1437_{key}_mismatch:"
                f"{result.get(key)}!={expected_value}"
            )

    synthetic = manifest.get("synthetic_parity") or {}
    by_invalid = synthetic.get("by_operator_invalid") or {}

    nonzero_invalid = {
        k: v
        for k, v in by_invalid.items()
        if v
    }

    expected_invalid = {
        "call_diagonal": 8,
        "put_diagonal": 8,
    }

    if nonzero_invalid != expected_invalid:
        blockers.append(
            f"v1437_invalid_distribution_mismatch:"
            f"{nonzero_invalid}!={expected_invalid}"
        )

    if (
        synthetic.get("reason_counts", {})
        .get("candidate_not_emitted_by_frozen_family_grammar")
        != 16
    ):
        blockers.append(
            "v1437_frozen_grammar_reason_count_not_16"
        )

    samples = synthetic.get("mismatch_samples") or {}

    for op in ("call_diagonal", "put_diagonal"):
        op_samples = samples.get(op) or []
        if not op_samples:
            blockers.append(f"v1437_{op}_samples_missing")
            continue

        for sample in op_samples:
            legs = sample.get("legs") or []
            if len(legs) != 2:
                blockers.append(
                    f"v1437_{op}_sample_leg_count_not_2"
                )
                continue
            if float(legs[0]["strike"]) != float(legs[1]["strike"]):
                blockers.append(
                    f"v1437_{op}_sample_not_same_strike"
                )

    return blockers


def patch_registry(text: str) -> str:
    # The registry is Python source generated through pprint, so dictionary
    # literals use Python quoting (normally single quotes). Match the semantic
    # assignment independent of quote style rather than assuming JSON syntax.
    pattern = re.compile(
        r"""(?P<q1>['"])strike_relation(?P=q1)\s*:\s*"""
        r"""(?P<q2>['"])TWO_DISTINCT_OR_EQUAL_STRIKES_ALLOWED_BY_OPERATOR(?P=q2)"""
    )

    matches = list(pattern.finditer(text))

    if len(matches) != 2:
        observed_distinct_required = len(
            re.findall(
                r"""['"]strike_relation['"]\s*:\s*"""
                r"""['"]TWO_DISTINCT_STRIKES_REQUIRED['"]""",
                text,
            )
        )
        raise RuntimeError(
            "registry diagonal strike-relation semantic anchor count "
            f"{len(matches)} != 2; already_distinct_required="
            f"{observed_distinct_required}"
        )

    def repl(match):
        return (
            f"{match.group('q1')}strike_relation{match.group('q1')}: "
            f"{match.group('q2')}TWO_DISTINCT_STRIKES_REQUIRED{match.group('q2')}"
        )

    text = pattern.sub(repl, text)

    version_replacements = 0

    for prior in (
        'REGISTRY_VERSION = "1.0.432"',
        "REGISTRY_VERSION = '1.0.432'",
    ):
        if prior in text:
            quote = '"' if '"' in prior else "'"
            text = text.replace(
                prior,
                f"REGISTRY_VERSION = {quote}1.0.439{quote}",
                1,
            )
            version_replacements += 1
            break

    # Version marker is provenance metadata only; the semantic two-match patch
    # above is the required source mutation. Do not fail if the marker already
    # differs due an earlier accepted regeneration.
    text = text.replace(
        "Generated and validated by v1.0.432.",
        "Generated and reconciled through v1.0.439.",
        1,
    )
    text = text.replace(
        "Generated and reconciled through v1.0.439.",
        "Generated and reconciled through v1.0.439.",
        1,
    )

    return text


def patch_generator(text: str) -> str:
    old_ranked = "\n".join([
        "            ranked = sorted(",
        "                back,",
        "                key=lambda c: (",
        "                    abs(",
        '                        float(c["strike"])',
        '                        - float(front_contract["strike"])',
        "                    ),",
        '                    c["strike"],',
        '                    c["contract_id"],',
        "                ),",
        "            )",
        "",
    ])

    new_ranked = "\n".join([
        "            ranked = sorted(",
        "                (",
        "                    c",
        "                    for c in back",
        '                    if float(c["strike"])',
        '                    != float(front_contract["strike"])',
        "                ),",
        "                key=lambda c: (",
        "                    abs(",
        '                        float(c["strike"])',
        '                        - float(front_contract["strike"])',
        "                    ),",
        '                    c["strike"],',
        '                    c["contract_id"],',
        "                ),",
        "            )",
        "",
    ])

    old_validator = "\n".join([
        '    elif operator_id in {"call_diagonal", "put_diagonal"}:',
        "        if not (",
        "            dtes[0] < dtes[1]",
        '            and legs[0]["side"] == "short"',
        '            and legs[1]["side"] == "long"',
        "        ):",
        '            blockers.append("diagonal_grammar")',
        "",
    ])

    new_validator = "\n".join([
        '    elif operator_id in {"call_diagonal", "put_diagonal"}:',
        "        if not (",
        "            dtes[0] < dtes[1]",
        "            and strikes[0] != strikes[1]",
        '            and legs[0]["side"] == "short"',
        '            and legs[1]["side"] == "long"',
        "        ):",
        '            blockers.append("diagonal_grammar")',
        "",
    ])

    if text.count(old_ranked) != 1:
        raise RuntimeError(
            "generator diagonal iterator anchor count "
            f"{text.count(old_ranked)} != 1"
        )

    if text.count(old_validator) != 1:
        raise RuntimeError(
            "generator diagonal validator anchor count "
            f"{text.count(old_validator)} != 1"
        )

    text = text.replace(old_ranked, new_ranked, 1)
    text = text.replace(old_validator, new_validator, 1)
    text = text.replace(
        'GENERATOR_VERSION = "1.0.434"',
        'GENERATOR_VERSION = "1.0.439"',
        1,
    )
    return text


def make_record(
    repo: Path,
    pre_registry_sha: str,
    pre_generator_sha: str,
    post_registry_sha: str,
    post_generator_sha: str,
    parity: dict[str, Any],
) -> dict[str, Any]:
    return {
        "runtime_version": VERSION,
        "decision": DECISION,
        "status": "COMPLETE_ACCEPTED",
        "construction_search_rebuild_overall_status": "ACTIVE_UPDATE",
        "decision_date": "2026-08-27",
        "reconciliation": {
            "scope": "CALL_AND_PUT_DIAGONAL_STRIKE_RELATION_ONLY",
            "prior_semantic_claim":
                "TWO_DISTINCT_OR_EQUAL_STRIKES_ALLOWED_BY_OPERATOR",
            "corrected_semantic_claim":
                "TWO_DISTINCT_STRIKES_REQUIRED",
            "frozen_grammar_authority":
                "StreamingRuleCompliantConstructionEngine.iter_family_candidates",
            "frozen_input_validator":
                "StreamingRuleCompliantConstructionEngine._validated",
            "v1437_total_mismatch_count": 16,
            "v1437_call_diagonal_mismatch_count": 8,
            "v1437_put_diagonal_mismatch_count": 8,
            "v1437_non_diagonal_mismatch_count": 0,
        },
        "source_authorities": {
            "topology_registry": {
                "path": str((repo / REGISTRY_REL).resolve()),
                "sha256_before": pre_registry_sha,
                "sha256_after": post_registry_sha,
            },
            "bounded_candidate_generator": {
                "path": str((repo / GENERATOR_REL).resolve()),
                "sha256_before": pre_generator_sha,
                "sha256_after": post_generator_sha,
            },
            "frozen_validator_adapter": {
                "path": str((repo / ADAPTER_REL).resolve()),
                "sha256": sha256_file(repo / ADAPTER_REL),
                "mutated": False,
            },
        },
        "synthetic_frozen_parity": parity,
        "governance": {
            "strategy_family_eligibility_authority": False,
            "historical_expectancy_search_input": False,
            "old_stage04_strategy_mapping_used": False,
            "full_cartesian_materialization": False,
            "live_current_universe_used": False,
            "live_candidate_generation": False,
            "forecast_conditioned_valuation_started": False,
            "execution_fill_advance_authorized": False,
        },
        "stage_model": {
            "granular_04_stage_model": True,
            "existing_stage_records_mutated": False,
            "existing_stage_statuses_preserved": True,
        },
        "advance_control": {
            "frozen_v1546_validator_binding": True,
            "validator_binding_status": "COMPLETE_ACCEPTED",
            "one_request_current_date_canary_authorized": True,
            "live_193_request_generation_authorized": False,
            "construction_layer_close_authorized": False,
            "execution_fill_advance_authorized": False,
            "next_gate": NEXT_GATE,
        },
    }


def closure_doc(record: dict[str, Any]) -> str:
    p = record["synthetic_frozen_parity"]
    return (
        "# Diagonal Distinct-Strike Frozen-Grammar Reconciliation\n\n"
        "Status: **COMPLETE_ACCEPTED**\n\n"
        f"Decision: `{DECISION}`\n\n"
        "Overall Construction/Search remains **ACTIVE_UPDATE**.\n\n"
        "## Proven mismatch\n\n"
        "v1437 produced 496/512 frozen parity. The only 16 mismatches were "
        "8 call diagonals and 8 put diagonals. Every sampled failure used the "
        "same strike in the front and back expiry. The other 14 operators had "
        "100% frozen parity.\n\n"
        "## Corrected diagonal contract\n\n"
        "Prior: `TWO_DISTINCT_OR_EQUAL_STRIKES_ALLOWED_BY_OPERATOR`\n\n"
        "Correct: `TWO_DISTINCT_STRIKES_REQUIRED`\n\n"
        "A diagonal requires the same option right, front DTE < back DTE, "
        "different front/back strikes, short front, and long back. Calendars "
        "remain same-strike multi-time structures.\n\n"
        "## Post-reconciliation frozen parity\n\n"
        f"- candidates: **{p['candidate_count']}**\n"
        f"- valid: **{p['valid_count']}**\n"
        f"- invalid: **{p['invalid_count']}**\n"
        f"- operator full parity: **{p['operator_full_parity_count']} / 16**\n"
        f"- equal-strike diagonals generated: "
        f"**{p['generated_equal_strike_diagonal_count']}**\n\n"
        "Both frozen `_validated()` and frozen `iter_family_candidates()` were "
        "invoked for every synthetic candidate.\n\n"
        "## Governance\n\n"
        "This supersedes only the prior prospective diagonal strike-relation "
        "claim. Historical v1432/v1433/v1435 evidence remains preserved. "
        "All granular `04a...04k` records and statuses remain unchanged.\n\n"
        "No live current-date universe or 193-request generation was used.\n\n"
        "## Next gate\n\n"
        f"`{NEXT_GATE}`\n"
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1437_result_path = repo / V1437_RESULT_REL
    v1437_manifest_path = repo / V1437_MANIFEST_REL
    v1435_path = repo / V1435_REL
    registry_path = repo / REGISTRY_REL
    generator_path = repo / GENERATOR_REL
    adapter_path = repo / ADAPTER_REL
    workflow = repo / WORKFLOW_REL
    out_dir = repo / OUT_REL

    for label, path in (
        ("v1437 result", v1437_result_path),
        ("v1437 manifest", v1437_manifest_path),
        ("v1435 generator closure", v1435_path),
        ("topology registry", registry_path),
        ("bounded generator", generator_path),
        ("frozen validator adapter", adapter_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    workflow_paths = {
        name: workflow / name
        for name in REQUIRED_WORKFLOW_FILES
    }

    for name, path in workflow_paths.items():
        if not path.is_file():
            raise RuntimeError(
                f"workflow authority missing: {name}: {path}"
            )

    v1437_result = read_json(v1437_result_path)
    v1437_manifest = read_json(v1437_manifest_path)
    v1435 = read_json(v1435_path)

    blockers = preflight_v1437(
        v1437_result,
        v1437_manifest,
    )

    if v1435.get("is_ready") is not True:
        blockers.append("v1435_not_ready")

    if v1435.get("decision") != (
        "FORECAST_CONDITIONED_BOUNDED_CANDIDATE_GENERATOR_CORE_"
        "DOCUMENTED_COMPLETE_ACCEPTED"
    ):
        blockers.append("v1435_decision_mismatch")

    if v1435.get(
        "live_candidate_generation_authorized"
    ) is not False:
        blockers.append("v1435_live_generation_authorized")

    if blockers:
        raise RuntimeError(
            "v1439 preflight blocked: "
            + "; ".join(blockers)
        )

    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    original_registry = registry_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )
    original_generator = generator_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    pre_registry_sha = sha256_file(registry_path)
    pre_generator_sha = sha256_file(generator_path)

    patched_registry = patch_registry(original_registry)
    patched_generator = patch_generator(original_generator)

    compile(patched_registry, str(registry_path), "exec")
    compile(patched_generator, str(generator_path), "exec")

    source_backup = out_dir / "source_pre_v1439_backup"
    if source_backup.exists():
        shutil.rmtree(source_backup)
    source_backup.mkdir(parents=True)

    (source_backup / registry_path.name).write_text(
        original_registry,
        encoding="utf-8",
        newline="\n",
    )
    (source_backup / generator_path.name).write_text(
        original_generator,
        encoding="utf-8",
        newline="\n",
    )

    workflow_backup = out_dir / "workflow_current_pre_v1439_backup"
    workflow_staging = out_dir / "workflow_current_staging"

    if workflow_backup.exists():
        shutil.rmtree(workflow_backup)
    if workflow_staging.exists():
        shutil.rmtree(workflow_staging)

    source_changed = False

    try:
        tmp_registry = registry_path.with_suffix(
            registry_path.suffix + ".v1439.tmp"
        )
        tmp_generator = generator_path.with_suffix(
            generator_path.suffix + ".v1439.tmp"
        )

        tmp_registry.write_text(
            patched_registry,
            encoding="utf-8",
            newline="\n",
        )
        tmp_generator.write_text(
            patched_generator,
            encoding="utf-8",
            newline="\n",
        )

        os.replace(tmp_registry, registry_path)
        os.replace(tmp_generator, generator_path)
        source_changed = True

        registry = import_module(
            repo,
            "signalforge.engines.construction.search_topology_registry",
            registry_path,
        )
        generator = import_module(
            repo,
            "signalforge.engines.construction.bounded_candidate_generator",
            generator_path,
        )
        adapter = import_module(
            repo,
            "signalforge.engines.construction.frozen_v1546_validator_adapter",
            adapter_path,
        )

        rv = tuple(registry.validate_registry())
        gv = tuple(generator.validate_core_contract())
        av = tuple(adapter.validate_adapter_contract())

        if rv or gv or av:
            raise RuntimeError(
                "post-patch core self-validation blocked: "
                f"registry={rv}; generator={gv}; adapter={av}"
            )

        for op in ("call_diagonal", "put_diagonal"):
            if (
                registry.operator_record(op).get("strike_relation")
                != "TWO_DISTINCT_STRIKES_REQUIRED"
            ):
                raise RuntimeError(
                    f"{op} registry relation not corrected"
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
                f"post-patch synthetic candidate count "
                f"{len(candidates)} != 512"
            )

        results = []
        exceptions = []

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
                exceptions.append({
                    "index": idx,
                    "operator_id":
                        candidate.get("operator_id"),
                    "candidate_key":
                        candidate.get("candidate_key"),
                    "exception_type":
                        type(exc).__name__,
                    "exception":
                        str(exc),
                })

        valid_count = sum(
            row["is_valid"]
            for row in results
        )
        invalid_count = sum(
            not row["is_valid"]
            for row in results
        )
        input_calls = sum(
            row["input_validator_invoked"]
            for row in results
        )
        frozen_calls = sum(
            row["frozen_generator_invoked"]
            for row in results
        )

        by_total = Counter(
            c["operator_id"]
            for c in candidates
        )
        by_valid = Counter(
            row["operator_id"]
            for row in results
            if row["is_valid"]
        )
        by_invalid = Counter(
            row["operator_id"]
            for row in results
            if not row["is_valid"]
        )

        operator_full_parity_count = sum(
            by_valid.get(op, 0) == by_total.get(op, 0)
            and by_invalid.get(op, 0) == 0
            for op in EXPECTED_OPERATORS
        )

        equal_strike_diagonal_count = 0

        for candidate in candidates:
            if candidate["operator_id"] not in {
                "call_diagonal",
                "put_diagonal",
            }:
                continue

            legs = candidate["legs"]

            if float(legs[0]["strike"]) == float(legs[1]["strike"]):
                equal_strike_diagonal_count += 1

        parity_blockers = []

        if exceptions:
            parity_blockers.append(
                f"validation_exception_count:{len(exceptions)}"
            )
        if len(results) != 512:
            parity_blockers.append(
                f"validation_result_count:{len(results)}!=512"
            )
        if valid_count != 512:
            parity_blockers.append(
                f"valid_count:{valid_count}!=512"
            )
        if invalid_count != 0:
            parity_blockers.append(
                f"invalid_count:{invalid_count}!=0"
            )
        if input_calls != 512:
            parity_blockers.append(
                f"input_validator_calls:{input_calls}!=512"
            )
        if frozen_calls != 512:
            parity_blockers.append(
                f"frozen_generator_calls:{frozen_calls}!=512"
            )
        if operator_full_parity_count != 16:
            parity_blockers.append(
                f"operator_full_parity_count:"
                f"{operator_full_parity_count}!=16"
            )
        if equal_strike_diagonal_count != 0:
            parity_blockers.append(
                f"equal_strike_diagonal_count:"
                f"{equal_strike_diagonal_count}!=0"
            )

        detail_path = (
            out_dir
            / "post_reconciliation_frozen_validation_rows_v1438.jsonl"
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

        if parity_blockers:
            raise RuntimeError(
                "v1439 post-reconciliation frozen parity blocked: "
                + "; ".join(parity_blockers)
            )

        post_registry_sha = sha256_file(registry_path)
        post_generator_sha = sha256_file(generator_path)

        parity = {
            "candidate_count": 512,
            "valid_count": valid_count,
            "invalid_count": invalid_count,
            "parity_fraction": valid_count / 512,
            "validation_exception_count": len(exceptions),
            "input_validator_invoked_count": input_calls,
            "frozen_generator_invoked_count": frozen_calls,
            "operator_full_parity_count":
                operator_full_parity_count,
            "all_16_operators_full_frozen_parity":
                operator_full_parity_count == 16,
            "generated_equal_strike_diagonal_count":
                equal_strike_diagonal_count,
            "by_operator_valid":
                dict(sorted(by_valid.items())),
            "by_operator_invalid":
                dict(sorted(by_invalid.items())),
        }

        record = make_record(
            repo,
            pre_registry_sha,
            pre_generator_sha,
            post_registry_sha,
            post_generator_sha,
            parity,
        )

        live_status = read_json(
            workflow_paths[
                "signalforge_current_stage_status.json"
            ]
        )

        if RECORD_KEY in live_status:
            raise RuntimeError(
                "v1439 reconciliation already present in live stage status"
            )

        original_stages = stage_snapshot(live_status)

        closure_live = workflow / CLOSURE_DOC_NAME

        if closure_live.exists():
            raise RuntimeError(
                f"v1439 closure doc already exists: {closure_live}"
            )

        for name in (
            "signalforge_current_workflow.json",
            "signalforge_current_stage_status.json",
            "signalforge_current_provenance_manifest.json",
            "CURRENT_WORKFLOW.lock.json",
        ):
            if RECORD_KEY in workflow_paths[name].read_text(
                encoding="utf-8-sig",
                errors="ignore",
            ):
                raise RuntimeError(
                    f"partial v1439 marker already present in {name}"
                )

        workflow_backup.mkdir(parents=True)
        workflow_staging.mkdir(parents=True)

        for name, path in workflow_paths.items():
            shutil.copy2(
                path,
                workflow_backup / name,
            )
            shutil.copy2(
                path,
                workflow_staging / name,
            )

        append_markdown(
            workflow_staging / "README.md",
            "Diagonal distinct-strike frozen-grammar reconciliation — v1.0.438",
            (
                f"`{DECISION}`\n\n"
                "v1437 isolated 16/512 frozen-grammar mismatches to same-strike "
                "call/put diagonals. The prospective topology registry and bounded "
                "generator now require distinct front/back strikes for diagonals. "
                "Calendars remain same-strike multi-time structures.\n\n"
                "Post-reconciliation frozen parity is 512/512 across all 16 "
                "operators. No live current-date universe was used.\n\n"
                f"Next gate: `{NEXT_GATE}`"
            ),
        )

        append_markdown(
            workflow_staging / "DECISIONS.md",
            "v1438 — diagonal strike relation reconciled to frozen grammar",
            (
                "- v1437 proved exactly 16 failures: 8 call diagonals and 8 put "
                "diagonals; every sampled failure was same-strike front/back.\n"
                "- Supersede only the prior diagonal strike relation "
                "`TWO_DISTINCT_OR_EQUAL_STRIKES_ALLOWED_BY_OPERATOR` with "
                "`TWO_DISTINCT_STRIKES_REQUIRED`.\n"
                "- Preserve calendars as same-strike multi-time structures.\n"
                "- Update only the prospective topology registry and bounded "
                "candidate generator; frozen v1.5.46 sources and adapter remain "
                "unchanged.\n"
                "- Require 512/512 synthetic frozen parity after reconciliation.\n"
                "- Preserve all granular 04-stage records/statuses unchanged.\n"
                "- Authorize only one current-date request canary next; the "
                "193-request run remains unauthorized."
            ),
        )

        (workflow_staging / CLOSURE_DOC_NAME).write_text(
            closure_doc(record),
            encoding="utf-8",
            newline="\n",
        )

        for name in (
            "signalforge_current_workflow.json",
            "signalforge_current_stage_status.json",
            "signalforge_current_provenance_manifest.json",
        ):
            obj = read_json(workflow_paths[name])
            old_stages = copy.deepcopy(obj.get("stages"))
            obj[RECORD_KEY] = copy.deepcopy(record)

            if obj.get("stages") != old_stages:
                raise RuntimeError(
                    f"stages mutated while staging v1438: {name}"
                )

            write_json(
                workflow_staging / name,
                obj,
            )

        lock_obj = read_json(
            workflow_paths["CURRENT_WORKFLOW.lock.json"]
        )

        hashes = {}

        for name in (
            "README.md",
            "DECISIONS.md",
            "signalforge_current_workflow.json",
            "signalforge_current_stage_status.json",
            "signalforge_current_provenance_manifest.json",
            CLOSURE_DOC_NAME,
        ):
            hashes[name] = sha256_file(
                workflow_staging / name
            )

        lock_record = copy.deepcopy(record)
        lock_record["workflow_authority_sha256"] = hashes
        lock_record["promoted_utc"] = (
            datetime.now(timezone.utc).isoformat()
        )

        lock_obj[RECORD_KEY] = lock_record

        write_json(
            workflow_staging / "CURRENT_WORKFLOW.lock.json",
            lock_obj,
        )

        staged_status = read_json(
            workflow_staging
            / "signalforge_current_stage_status.json"
        )

        if stage_snapshot(staged_status) != original_stages:
            raise RuntimeError(
                "staged v1439 changed live stages[]"
            )

        if (
            staged_status[RECORD_KEY]
            ["advance_control"]
            ["live_193_request_generation_authorized"]
            is not False
        ):
            raise RuntimeError(
                "staged v1439 unexpectedly authorizes 193-request run"
            )

        promotion_order = (
            "README.md",
            "DECISIONS.md",
            "signalforge_current_workflow.json",
            "signalforge_current_stage_status.json",
            "signalforge_current_provenance_manifest.json",
            CLOSURE_DOC_NAME,
            "CURRENT_WORKFLOW.lock.json",
        )

        for name in promotion_order:
            src = workflow_staging / name
            dst = workflow / name
            tmp = workflow / (name + ".v1439.tmp")
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)

        final_status = read_json(
            workflow
            / "signalforge_current_stage_status.json"
        )

        if stage_snapshot(final_status) != original_stages:
            raise RuntimeError(
                "live v1439 promotion changed stages[]"
            )

        result = {
            "artifact_type":
                "signalforge_diagonal_distinct_strike_frozen_grammar_reconciliation_result",
            "runtime_version": VERSION,
            "is_ready": True,
            "decision": DECISION,
            "reconciliation_status": "COMPLETE_ACCEPTED",
            "construction_search_rebuild_overall_status":
                "ACTIVE_UPDATE",
            "v1437_candidate_count": 512,
            "v1437_valid_count": 496,
            "v1437_invalid_count": 16,
            "v1437_call_diagonal_invalid_count": 8,
            "v1437_put_diagonal_invalid_count": 8,
            "v1437_non_diagonal_invalid_count": 0,
            "prior_diagonal_strike_relation":
                "TWO_DISTINCT_OR_EQUAL_STRIKES_ALLOWED_BY_OPERATOR",
            "corrected_diagonal_strike_relation":
                "TWO_DISTINCT_STRIKES_REQUIRED",
            "post_reconciliation_candidate_count": 512,
            "post_reconciliation_valid_count": valid_count,
            "post_reconciliation_invalid_count": invalid_count,
            "post_reconciliation_parity_fraction":
                valid_count / 512,
            "post_reconciliation_validation_exception_count":
                len(exceptions),
            "post_reconciliation_input_validator_invoked_count":
                input_calls,
            "post_reconciliation_frozen_generator_invoked_count":
                frozen_calls,
            "post_reconciliation_operator_full_parity_count":
                operator_full_parity_count,
            "all_16_operators_full_frozen_parity":
                operator_full_parity_count == 16,
            "generated_equal_strike_diagonal_count":
                equal_strike_diagonal_count,
            "topology_registry_sha256_before":
                pre_registry_sha,
            "topology_registry_sha256_after":
                post_registry_sha,
            "bounded_generator_sha256_before":
                pre_generator_sha,
            "bounded_generator_sha256_after":
                post_generator_sha,
            "frozen_validator_adapter_mutated": False,
            "live_current_universe_used": False,
            "live_candidate_generation": False,
            "workflow_mutation": True,
            "existing_stage_records_mutated": False,
            "existing_stage_statuses_preserved": True,
            "frozen_v1546_validator_binding": True,
            "validator_binding_status": "COMPLETE_ACCEPTED",
            "one_request_current_date_canary_authorized": True,
            "live_193_request_generation_authorized": False,
            "construction_layer_close_authorized": False,
            "execution_fill_advance_authorized": False,
            "closure_document":
                str((workflow / CLOSURE_DOC_NAME).resolve()),
            "blocker_count": 0,
            "blockers": [],
            "next_gate": NEXT_GATE,
        }

        result_path = (
            out_dir
            / "diagonal_distinct_strike_frozen_grammar_reconciliation_result_v1438.json"
        )
        write_json(result_path, result)

        print(
            "--- Diagonal distinct-strike frozen-grammar reconciliation "
            "v1.0.439 ---"
        )
        print("is_ready:                         True")
        print(f"decision:                         {DECISION}")
        print("reconciliation_status:            COMPLETE_ACCEPTED")
        print(
            "construction_search_rebuild_overall_status:"
            "ACTIVE_UPDATE"
        )
        print("v1437_candidate_count:            512")
        print("v1437_valid_count:                496")
        print("v1437_invalid_count:              16")
        print("v1437_call_diagonal_invalid_count:8")
        print("v1437_put_diagonal_invalid_count: 8")
        print("v1437_non_diagonal_invalid_count: 0")
        print(
            "prior_diagonal_strike_relation:  "
            "TWO_DISTINCT_OR_EQUAL_STRIKES_ALLOWED_BY_OPERATOR"
        )
        print(
            "corrected_diagonal_strike_relation:"
            "TWO_DISTINCT_STRIKES_REQUIRED"
        )
        print("post_reconciliation_candidate_count:512")
        print(
            f"post_reconciliation_valid_count:  "
            f"{valid_count}"
        )
        print(
            f"post_reconciliation_invalid_count:"
            f"{invalid_count}"
        )
        print(
            f"post_reconciliation_parity_fraction:"
            f"{valid_count / 512:.6f}"
        )
        print(
            "post_reconciliation_validation_exception_count:"
            f"{len(exceptions)}"
        )
        print(
            "post_reconciliation_input_validator_invoked_count:"
            f"{input_calls}"
        )
        print(
            "post_reconciliation_frozen_generator_invoked_count:"
            f"{frozen_calls}"
        )
        print(
            "post_reconciliation_operator_full_parity_count:"
            f"{operator_full_parity_count}"
        )
        print(
            "all_16_operators_full_frozen_parity:"
            f"{operator_full_parity_count == 16}"
        )
        print(
            "generated_equal_strike_diagonal_count:"
            f"{equal_strike_diagonal_count}"
        )
        print("frozen_validator_adapter_mutated: False")
        print("live_current_universe_used:       False")
        print("live_candidate_generation:        False")
        print("workflow_mutation:                True")
        print("existing_stage_records_mutated:   False")
        print("existing_stage_statuses_preserved:True")
        print("frozen_v1546_validator_binding:   True")
        print("validator_binding_status:         COMPLETE_ACCEPTED")
        print("one_request_current_date_canary_authorized:True")
        print("live_193_request_generation_authorized:False")
        print("construction_layer_close_authorized:False")
        print("execution_fill_advance_authorized:False")
        print("blocker_count:                     0")

        print()
        print("--- post-reconciliation frozen parity by operator ---")
        for op in EXPECTED_OPERATORS:
            total = by_total.get(op, 0)
            valid = by_valid.get(op, 0)
            invalid = by_invalid.get(op, 0)
            print(
                f"{op}: total={total} valid={valid} invalid={invalid} "
                f"parity={(valid / total if total else 0.0):.6f}"
            )

        print(
            f"closure_document:                 "
            f"{workflow / CLOSURE_DOC_NAME}"
        )
        print(f"next_gate:                         {NEXT_GATE}")
        print(f"evidence:                          {result_path}")

        return 0

    except Exception:
        if source_changed:
            tmp_registry = registry_path.with_suffix(
                registry_path.suffix + ".v1439.rollback.tmp"
            )
            tmp_generator = generator_path.with_suffix(
                generator_path.suffix + ".v1439.rollback.tmp"
            )

            tmp_registry.write_text(
                original_registry,
                encoding="utf-8",
                newline="\n",
            )
            tmp_generator.write_text(
                original_generator,
                encoding="utf-8",
                newline="\n",
            )

            os.replace(tmp_registry, registry_path)
            os.replace(tmp_generator, generator_path)

        if workflow_backup.is_dir():
            for name in REQUIRED_WORKFLOW_FILES:
                backup = workflow_backup / name
                if backup.is_file():
                    tmp = workflow / (name + ".v1439.rollback.tmp")
                    shutil.copy2(backup, tmp)
                    os.replace(tmp, workflow / name)

            closure_live = workflow / CLOSURE_DOC_NAME
            if closure_live.exists():
                closure_live.unlink()

        raise


if __name__ == "__main__":
    raise SystemExit(main())
