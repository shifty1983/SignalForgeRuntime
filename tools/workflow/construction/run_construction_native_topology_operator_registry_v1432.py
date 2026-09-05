
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
import pprint
from pathlib import Path
from typing import Any

VERSION = "1.0.432"

V1427_REL = Path(
    "artifacts/current_run/"
    "06_construction_search_hard_cap_policy_workflow_closure_v1427/"
    "construction_search_hard_cap_policy_workflow_closure_result_v1427.json"
)
V1426_POLICY_REL = Path(
    "artifacts/current_run/"
    "06_prespecified_hard_search_cap_policy_v1426/"
    "prespecified_forecast_conditioned_hard_search_cap_policy_v1426.json"
)

ENGINE_REL = Path(
    "src/signalforge/engines/construction/streaming_construction_v1546.py"
)
CORE_REGISTRY_REL = Path(
    "src/signalforge/engines/construction/search_topology_registry.py"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "06_construction_native_topology_operator_registry_v1432"
)

PER_OPERATOR_REQUEST_CAP = 64
PER_REQUEST_CAP = 512
GLOBAL_CAP = 98816

UNBOUNDED_PATTERNS = (
    "naked_call",
    "naked_put",
    "short_call",
    "short_put",
    "short_straddle",
    "short_strangle",
    "ratio_spread",
    "ratio_call",
    "ratio_put",
)

EXTERNAL_UNDERLYING_PATTERNS = (
    "covered_call",
    "protective_put",
    "collar",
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


def load_engine_module(repo: Path, path: Path):
    """Import through the real package namespace so relative imports resolve."""
    src_root = repo / "src"
    src_text = str(src_root)

    if src_text not in sys.path:
        sys.path.insert(0, src_text)

    expected = (
        src_root
        / "signalforge"
        / "engines"
        / "construction"
        / "streaming_construction_v1546.py"
    ).resolve()

    if path.resolve() != expected:
        raise RuntimeError(
            "v1429 engine path/package binding mismatch: "
            f"path={path.resolve()} expected={expected}"
        )

    module_name = (
        "signalforge.engines.construction."
        "streaming_construction_v1546"
    )

    import importlib
    importlib.invalidate_caches()

    try:
        module = importlib.import_module(module_name)
    except Exception as exc:
        raise RuntimeError(
            "package-native Construction engine import failed: "
            f"{module_name}: {type(exc).__name__}: {exc}"
        ) from exc

    loaded_file = Path(getattr(module, "__file__", "")).resolve()

    if loaded_file != expected:
        raise RuntimeError(
            "package-native engine import resolved unexpected source: "
            f"{loaded_file} != {expected}"
        )

    return module


def source_occurrences(text: str, token: str) -> list[int]:
    out = []
    pattern = re.compile(re.escape(token))

    for line_number, line in enumerate(text.splitlines(), 1):
        if pattern.search(line):
            out.append(line_number)

    return out


def construction_package_occurrences(
    repo: Path,
    token: str,
) -> list[dict[str, Any]]:
    """Diagnostic literal provenance across the Construction package.

    Runtime membership from family_execution_order() remains authoritative.
    Literal occurrence is useful provenance, but absence is NOT a blocker
    because families may be supplied through imported constants/registries.
    """
    root = (
        repo
        / "src"
        / "signalforge"
        / "engines"
        / "construction"
    )

    out: list[dict[str, Any]] = []

    if not root.is_dir():
        return out

    pattern = re.compile(re.escape(token))

    for path in sorted(root.rglob("*.py")):
        try:
            text = path.read_text(
                encoding="utf-8-sig",
                errors="strict",
            )
        except Exception:
            continue

        lines = []

        for line_number, line in enumerate(
            text.splitlines(),
            1,
        ):
            if pattern.search(line):
                lines.append(line_number)

        if lines:
            out.append({
                "path": str(path.resolve()),
                "relative_path": str(
                    path.resolve().relative_to(repo)
                ),
                "line_numbers": lines,
            })

    return out


def classify(operator_id: str) -> dict[str, Any] | None:
    op = operator_id.strip().lower()

    common = {
        "operator_id": op,
        "source_family_id": op,
        "operator_role": "CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR",
        "candidate_cap_per_request": PER_OPERATOR_REQUEST_CAP,
        "search_priority_is_final_live_ranking": False,
        "historical_expectancy_used": False,
        "strategy_family_eligibility_used": False,
    }

    if op == "long_call":
        return {
            **common,
            "topology_class": "SINGLE_LEG_DIRECTIONAL",
            "leg_count": 1,
            "rights": ["call"],
            "time_semantics": "SINGLE_EXPIRY",
            "expiry_relation": "ONE_EXPIRY",
            "strike_relation": "ONE_STRIKE",
            "position_sides": ["long"],
            "bounded_risk": True,
        }

    if op == "long_put":
        return {
            **common,
            "topology_class": "SINGLE_LEG_DIRECTIONAL",
            "leg_count": 1,
            "rights": ["put"],
            "time_semantics": "SINGLE_EXPIRY",
            "expiry_relation": "ONE_EXPIRY",
            "strike_relation": "ONE_STRIKE",
            "position_sides": ["long"],
            "bounded_risk": True,
        }

    vertical_exact = {
        "bull_call_debit_spread": ("call", ["long", "short"], "LOWER_LONG_HIGHER_SHORT"),
        "bear_call_credit_spread": ("call", ["short", "long"], "LOWER_SHORT_HIGHER_LONG"),
        "bear_put_debit_spread": ("put", ["short", "long"], "LOWER_SHORT_HIGHER_LONG"),
        "bull_put_credit_spread": ("put", ["long", "short"], "LOWER_LONG_HIGHER_SHORT"),
        "call_debit_spread": ("call", ["long", "short"], "ORDERED_BY_OPERATOR_DIRECTION"),
        "call_credit_spread": ("call", ["short", "long"], "ORDERED_BY_OPERATOR_DIRECTION"),
        "put_debit_spread": ("put", ["long", "short"], "ORDERED_BY_OPERATOR_DIRECTION"),
        "put_credit_spread": ("put", ["short", "long"], "ORDERED_BY_OPERATOR_DIRECTION"),
    }

    if op in vertical_exact or "vertical" in op:
        if op in vertical_exact:
            right, sides, strike_relation = vertical_exact[op]
        else:
            right = "call" if "call" in op else "put" if "put" in op else "same_right"
            sides = ["long", "short"]
            strike_relation = "TWO_ORDERED_DISTINCT_STRIKES"

        return {
            **common,
            "topology_class": "VERTICAL_SPREAD",
            "leg_count": 2,
            "rights": [right],
            "time_semantics": "SINGLE_EXPIRY",
            "expiry_relation": "SAME_EXPIRY",
            "strike_relation": strike_relation,
            "position_sides": sides,
            "bounded_risk": True,
        }

    if "calendar" in op:
        right = "call" if "call" in op else "put" if "put" in op else "same_right"
        return {
            **common,
            "topology_class": "CALENDAR_SPREAD",
            "leg_count": 2,
            "rights": [right],
            "time_semantics": "MULTI_TIME",
            "expiry_relation": "FRONT_DTE_LT_BACK_DTE",
            "strike_relation": "SAME_STRIKE",
            "position_sides": ["short_front", "long_back"],
            "bounded_risk": True,
        }

    if "diagonal" in op:
        right = "call" if "call" in op else "put" if "put" in op else "same_right"
        return {
            **common,
            "topology_class": "DIAGONAL_SPREAD",
            "leg_count": 2,
            "rights": [right],
            "time_semantics": "MULTI_TIME",
            "expiry_relation": "FRONT_DTE_LT_BACK_DTE",
            "strike_relation": "TWO_DISTINCT_OR_EQUAL_STRIKES_ALLOWED_BY_OPERATOR",
            "position_sides": ["short_front", "long_back"],
            "bounded_risk": True,
        }

    if "iron_condor" in op:
        return {
            **common,
            "topology_class": "IRON_CONDOR",
            "leg_count": 4,
            "rights": ["put", "call"],
            "time_semantics": "SINGLE_EXPIRY",
            "expiry_relation": "SAME_EXPIRY",
            "strike_relation":
                "PUT_LONG_LT_PUT_SHORT_LT_CALL_SHORT_LT_CALL_LONG",
            "position_sides": ["long_put", "short_put", "short_call", "long_call"],
            "bounded_risk": True,
        }

    if "iron_butterfly" in op:
        return {
            **common,
            "topology_class": "IRON_BUTTERFLY",
            "leg_count": 4,
            "rights": ["put", "call"],
            "time_semantics": "SINGLE_EXPIRY",
            "expiry_relation": "SAME_EXPIRY",
            "strike_relation":
                "PUT_LONG_LT_SHARED_SHORT_CENTER_LT_CALL_LONG",
            "position_sides": ["long_put", "short_put", "short_call", "long_call"],
            "bounded_risk": True,
        }

    if "butterfly" in op:
        right = "call" if "call" in op else "put" if "put" in op else "same_right"
        return {
            **common,
            "topology_class": "BUTTERFLY",
            "leg_count": 3,
            "rights": [right],
            "time_semantics": "SINGLE_EXPIRY",
            "expiry_relation": "SAME_EXPIRY",
            "strike_relation": "LOWER_LT_CENTER_LT_UPPER",
            "position_sides": ["outer", "center_x2", "outer"],
            "bounded_risk": True,
        }

    if "condor" in op:
        right = "call" if "call" in op else "put" if "put" in op else "same_right"
        return {
            **common,
            "topology_class": "CONDOR",
            "leg_count": 4,
            "rights": [right],
            "time_semantics": "SINGLE_EXPIRY",
            "expiry_relation": "SAME_EXPIRY",
            "strike_relation": "FOUR_ORDERED_DISTINCT_STRIKES",
            "position_sides": ["outer", "inner", "inner", "outer"],
            "bounded_risk": True,
        }

    if "straddle" in op:
        is_short = op.startswith("short_")
        return {
            **common,
            "topology_class": "STRADDLE",
            "leg_count": 2,
            "rights": ["put", "call"],
            "time_semantics": "SINGLE_EXPIRY",
            "expiry_relation": "SAME_EXPIRY",
            "strike_relation": "SAME_STRIKE",
            "position_sides": ["short", "short"] if is_short else ["long", "long"],
            "bounded_risk": not is_short,
        }

    if "strangle" in op:
        is_short = op.startswith("short_")
        return {
            **common,
            "topology_class": "STRANGLE",
            "leg_count": 2,
            "rights": ["put", "call"],
            "time_semantics": "SINGLE_EXPIRY",
            "expiry_relation": "SAME_EXPIRY",
            "strike_relation": "PUT_STRIKE_LT_CALL_STRIKE",
            "position_sides": ["short", "short"] if is_short else ["long", "long"],
            "bounded_risk": not is_short,
        }

    if "box" in op:
        return {
            **common,
            "topology_class": "BOX_SPREAD",
            "leg_count": 4,
            "rights": ["put", "call"],
            "time_semantics": "SINGLE_EXPIRY",
            "expiry_relation": "SAME_EXPIRY",
            "strike_relation": "TWO_SHARED_ORDERED_STRIKES_ACROSS_CALL_AND_PUT",
            "position_sides": ["mixed"],
            "bounded_risk": True,
        }

    return None


def render_core_module(
    operators: list[dict[str, Any]],
    exclusions: list[dict[str, Any]],
    engine_sha: str,
    policy_sha: str,
) -> str:
    # This is Python source, not JSON. Use Python literals so booleans/null
    # render as True/False/None rather than JSON true/false/null.
    ops_literal = pprint.pformat(
        operators,
        width=100,
        sort_dicts=True,
    )
    exclusions_literal = pprint.pformat(
        exclusions,
        width=100,
        sort_dicts=True,
    )

    return f"""\
\"\"\"SignalForge Construction-native topology operator registry.

Generated and validated by v1.0.432.

This registry is prospective core authority for the replacement bounded
Construction/Search path. It does not implement Strategy Family Eligibility
and does not generate candidates by itself.
\"\"\"

from __future__ import annotations

from typing import Any

REGISTRY_VERSION = "{VERSION}"
SOURCE_ENGINE_SHA256 = "{engine_sha}"
HARD_CAP_POLICY_SHA256 = "{policy_sha}"

MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST = {PER_OPERATOR_REQUEST_CAP}
MAX_CANDIDATES_PER_REQUEST = {PER_REQUEST_CAP}
MAX_CANDIDATES_GLOBAL = {GLOBAL_CAP}

OPERATORS: tuple[dict[str, Any], ...] = tuple({ops_literal})
EXCLUDED_SOURCE_FAMILIES: tuple[dict[str, Any], ...] = tuple({exclusions_literal})

OPERATOR_IDS: tuple[str, ...] = tuple(
    str(record["operator_id"])
    for record in OPERATORS
)

BY_OPERATOR_ID: dict[str, dict[str, Any]] = {{
    str(record["operator_id"]): record
    for record in OPERATORS
}}


def operator_ids() -> tuple[str, ...]:
    return OPERATOR_IDS


def operator_record(operator_id: str) -> dict[str, Any]:
    try:
        return BY_OPERATOR_ID[operator_id]
    except KeyError as exc:
        raise KeyError(
            f"unknown Construction/Search topology operator: {{operator_id}}"
        ) from exc


def validate_registry() -> tuple[str, ...]:
    blockers: list[str] = []

    if len(OPERATOR_IDS) != len(set(OPERATOR_IDS)):
        blockers.append("duplicate_operator_ids")

    for record in OPERATORS:
        operator_id = str(record.get("operator_id") or "")
        if not operator_id:
            blockers.append("blank_operator_id")
            continue

        if record.get("operator_role") != "CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR":
            blockers.append(f"{{operator_id}}:wrong_operator_role")

        if record.get("candidate_cap_per_request") != MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST:
            blockers.append(f"{{operator_id}}:wrong_operator_cap")

        if record.get("strategy_family_eligibility_used") is not False:
            blockers.append(f"{{operator_id}}:strategy_family_eligibility_not_false")

        if record.get("historical_expectancy_used") is not False:
            blockers.append(f"{{operator_id}}:historical_expectancy_not_false")

        if record.get("bounded_risk") is not True:
            blockers.append(f"{{operator_id}}:not_bounded_risk")

        if record.get("time_semantics") == "MULTI_TIME":
            if record.get("expiry_relation") != "FRONT_DTE_LT_BACK_DTE":
                blockers.append(f"{{operator_id}}:invalid_multi_time_expiry_relation")

    return tuple(blockers)
"""


def import_core_module(path: Path):
    spec = importlib.util.spec_from_file_location(
        "_signalforge_search_topology_registry_v1432",
        path,
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot import generated registry: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    v1427_path = repo / V1427_REL
    policy_path = repo / V1426_POLICY_REL
    engine_path = repo / ENGINE_REL
    core_path = repo / CORE_REGISTRY_REL

    for label, path in (
        ("v1427 cap workflow closure", v1427_path),
        ("v1426 hard-cap policy", policy_path),
        ("v1.5.46 streaming Construction engine", engine_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1427 = read_json(v1427_path)
    policy = read_json(policy_path)

    blockers = []

    if v1427.get("is_ready") is not True:
        blockers.append("v1427_not_ready")
    if v1427.get("decision") != (
        "CONSTRUCTION_SEARCH_HARD_CAP_POLICY_DOCUMENTED_COMPLETE_ACCEPTED"
    ):
        blockers.append("v1427_decision_mismatch")
    if v1427.get("hard_cap_policy_status") != "COMPLETE_ACCEPTED":
        blockers.append("v1427_cap_policy_not_complete_accepted")
    if v1427.get("construction_search_rebuild_overall_status") != "ACTIVE_UPDATE":
        blockers.append("v1427_rebuild_not_active_update")
    if v1427.get("topology_operator_registry_bound") is not False:
        blockers.append("v1427_topology_registry_already_bound")
    if v1427.get("structure_enumeration_authorized") is not False:
        blockers.append("v1427_structure_enumeration_authorized")
    if v1427.get("candidate_generation_authorized") is not False:
        blockers.append("v1427_candidate_generation_authorized")

    hard_caps = policy.get("hard_caps") or {}
    if hard_caps.get("max_candidates_per_operator_per_request") != PER_OPERATOR_REQUEST_CAP:
        blockers.append("v1426_operator_request_cap_not_64")
    if hard_caps.get("max_candidates_per_request") != PER_REQUEST_CAP:
        blockers.append("v1426_request_cap_not_512")
    if hard_caps.get("max_candidates_global") != GLOBAL_CAP:
        blockers.append("v1426_global_cap_not_98816")

    if blockers:
        raise RuntimeError(
            "v1432 preflight blocked: " + "; ".join(blockers)
        )

    engine_sha = sha256_file(engine_path)
    policy_sha = sha256_file(policy_path)

    module = load_engine_module(repo, engine_path)

    engine_cls = getattr(
        module,
        "StreamingRuleCompliantConstructionEngine",
        None,
    )
    if engine_cls is None:
        raise RuntimeError(
            "StreamingRuleCompliantConstructionEngine missing from v1.5.46 source"
        )

    engine = engine_cls()
    family_order = tuple(engine.family_execution_order())

    if not family_order:
        raise RuntimeError(
            "Construction engine family_execution_order is empty"
        )

    if len(family_order) != len(set(family_order)):
        raise RuntimeError(
            "Construction engine family_execution_order contains duplicates"
        )

    engine_text = engine_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    operators = []
    exclusions = []
    unknown = []

    for raw_family in family_order:
        family_id = str(raw_family).strip()

        if not family_id:
            unknown.append("<blank>")
            continue

        low = family_id.lower()
        classification = classify(low)

        if classification is None:
            if any(pattern in low for pattern in UNBOUNDED_PATTERNS):
                exclusions.append({
                    "source_family_id": family_id,
                    "reason": "UNBOUNDED_RISK_NOT_AUTHORIZED",
                    "source_occurrence_lines":
                        source_occurrences(engine_text, family_id),
                })
                continue

            if any(pattern in low for pattern in EXTERNAL_UNDERLYING_PATTERNS):
                exclusions.append({
                    "source_family_id": family_id,
                    "reason":
                        "REQUIRES_UNDERLYING_POSITION_STATE_NOT_OPTION_ONLY_CONSTRUCTION_OPERATOR",
                    "source_occurrence_lines":
                        source_occurrences(engine_text, family_id),
                })
                continue

            unknown.append(family_id)
            continue

        if classification.get("bounded_risk") is not True:
            exclusions.append({
                "source_family_id": family_id,
                "reason": "UNBOUNDED_RISK_NOT_AUTHORIZED",
                "classified_topology":
                    classification.get("topology_class"),
                "source_occurrence_lines":
                    source_occurrences(engine_text, family_id),
            })
            continue

        classification["source_family_id"] = family_id
        classification["operator_id"] = family_id

        engine_occurrences = source_occurrences(
            engine_text,
            family_id,
        )
        package_occurrences = construction_package_occurrences(
            repo,
            family_id,
        )

        classification["source_occurrence_lines"] = (
            engine_occurrences
        )
        classification[
            "construction_package_occurrences"
        ] = package_occurrences
        classification[
            "literal_presence_in_streaming_engine_source"
        ] = bool(engine_occurrences)
        classification[
            "literal_presence_in_construction_package"
        ] = bool(package_occurrences)
        classification[
            "runtime_family_membership_authority"
        ] = (
            "StreamingRuleCompliantConstructionEngine."
            "family_execution_order()"
        )
        classification[
            "runtime_family_execution_order_index"
        ] = family_order.index(raw_family)
        classification["source_family_registered"] = True
        classification[
            "runtime_membership_verified"
        ] = True

        operators.append(classification)

    if unknown:
        blockers.append(
            "unclassified_registered_construction_families:"
            + ",".join(sorted(unknown))
        )

    if not operators:
        blockers.append("no_bounded_construction_operators_classified")

    for record in operators:
        op = str(record["operator_id"]).lower()
        if "calendar" in op or "diagonal" in op:
            if record["time_semantics"] != "MULTI_TIME":
                blockers.append(
                    f"{op}:calendar_diagonal_not_multi_time"
                )
            if record["expiry_relation"] != "FRONT_DTE_LT_BACK_DTE":
                blockers.append(
                    f"{op}:calendar_diagonal_expiry_relation_wrong"
                )

    if any(
        record.get("strategy_family_eligibility_used") is not False
        for record in operators
    ):
        blockers.append("strategy_family_eligibility_present_in_operator_registry")

    if any(
        record.get("historical_expectancy_used") is not False
        for record in operators
    ):
        blockers.append("historical_expectancy_present_in_operator_registry")

    operator_count = len(operators)
    aggregate_operator_ceiling = (
        operator_count * PER_OPERATOR_REQUEST_CAP
    )

    scheduling = {
        "operator_count": operator_count,
        "per_operator_request_ceiling":
            PER_OPERATOR_REQUEST_CAP,
        "aggregate_operator_ceiling_before_request_cap":
            aggregate_operator_ceiling,
        "per_request_global_ceiling":
            PER_REQUEST_CAP,
        "operator_ceiling_is_reservation":
            False,
        "request_budget_enforcement":
            "ROUND_ROBIN_COVERAGE_FIRST_THEN_PRIORITY",
        "coverage_seed":
            "EACH_OPERATOR_GETS_FIRST_VALID_CANDIDATE_BEFORE_ANY_OPERATOR_GETS_SECOND_WHEN_AVAILABLE",
        "operator_starvation_by_static_strategy_priority_authorized":
            False,
        "historical_expectancy_scheduler_input":
            False,
        "strategy_family_eligibility_scheduler_input":
            False,
    }

    if operator_count > PER_REQUEST_CAP:
        blockers.append(
            f"operator_count_exceeds_request_candidate_cap:{operator_count}>{PER_REQUEST_CAP}"
        )

    source_mutation = False
    core_preexisting_identical = False
    prior_malformed_v1430_repaired = False
    prior_core_sha256 = None

    if not blockers:
        rendered = render_core_module(
            operators,
            exclusions,
            engine_sha,
            policy_sha,
        )

        prior_malformed_v1430_repaired = False

        prior_core_sha256 = None

        if core_path.exists():
            prior_core_sha256 = sha256_file(core_path)
            existing = core_path.read_text(
                encoding="utf-8-sig",
                errors="strict",
            )

            if existing == rendered:
                core_preexisting_identical = True
            else:
                # v1430 wrote the registry before import-validation and used
                # JSON literals inside Python source. Repair only that known
                # partial artifact; do not overwrite arbitrary preexisting code.
                malformed_signature = (
                    'REGISTRY_VERSION = "1.0.430"' in existing
                    and '"bounded_risk": true' in existing
                    and "Generated and validated by v1.0.430." in existing
                    and "def validate_registry()" in existing
                    and "OPERATORS:" in existing
                )

                if not malformed_signature:
                    raise RuntimeError(
                        "prospective topology registry already exists with "
                        "non-v1430 content; refusing overwrite: "
                        f"{core_path}"
                    )

                tmp = core_path.with_suffix(
                    core_path.suffix + ".v1431.repair.tmp"
                )
                tmp.write_text(
                    rendered,
                    encoding="utf-8",
                    newline="\n",
                )
                os.replace(tmp, core_path)
                source_mutation = True
                prior_malformed_v1430_repaired = True
        else:
            core_path.parent.mkdir(
                parents=True,
                exist_ok=True,
            )
            tmp = core_path.with_suffix(
                core_path.suffix + ".v1431.tmp"
            )
            tmp.write_text(
                rendered,
                encoding="utf-8",
                newline="\n",
            )
            os.replace(tmp, core_path)
            source_mutation = True
            prior_malformed_v1430_repaired = False

        generated_module = import_core_module(
            core_path
        )
        validation = tuple(
            generated_module.validate_registry()
        )

        if validation:
            blockers.extend(
                "generated_core_registry:" + item
                for item in validation
            )

        if tuple(
            generated_module.operator_ids()
        ) != tuple(
            record["operator_id"]
            for record in operators
        ):
            blockers.append(
                "generated_core_registry_operator_order_mismatch"
            )

    ready = not blockers

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    registry = {
        "artifact_type":
            "signalforge_construction_native_topology_operator_registry",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR_REGISTRY_INSTALLED_VALIDATED_ACCEPTED"
            if ready
            else "CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR_REGISTRY_BLOCKED"
        ),
        "source_engine": {
            "path": str(engine_path.resolve()),
            "sha256": engine_sha,
            "engine_family_execution_order":
                list(family_order),
            "family_membership_authority":
                "RUNTIME_FAMILY_EXECUTION_ORDER",
            "literal_source_presence_required":
                False,
            "runtime_membership_verified_count":
                len(family_order),
            "streaming_engine_literal_family_count":
                sum(
                    1
                    for record in operators
                    if record.get(
                        "literal_presence_in_streaming_engine_source"
                    )
                )
                + sum(
                    1
                    for record in exclusions
                    if record.get("source_occurrence_lines")
                ),
            "construction_package_literal_operator_count":
                sum(
                    1
                    for record in operators
                    if record.get(
                        "literal_presence_in_construction_package"
                    )
                ),
        },
        "hard_cap_policy": {
            "path": str(policy_path.resolve()),
            "sha256": policy_sha,
            "max_candidates_per_operator_per_request":
                PER_OPERATOR_REQUEST_CAP,
            "max_candidates_per_request":
                PER_REQUEST_CAP,
            "max_candidates_global":
                GLOBAL_CAP,
        },
        "operator_registry": {
            "operator_count":
                operator_count,
            "operator_ids": [
                record["operator_id"]
                for record in operators
            ],
            "operators":
                operators,
            "excluded_source_families":
                exclusions,
            "unknown_source_families":
                unknown,
            "operator_count_hard_cap":
                None,
            "membership_is_finite_registry_for_this_version":
                True,
        },
        "budget_binding":
            scheduling,
        "governance": {
            "construction_native_operator_authority":
                True if ready else False,
            "strategy_family_eligibility_authority":
                False,
            "strategy_family_selection_authority":
                False,
            "old_stage04_strategy_mapping_used":
                False,
            "historical_expectancy_primary_live_ranker":
                False,
            "historical_expectancy_search_scheduler_input":
                False,
            "full_cartesian_structure_materialization":
                False,
            "lazy_or_streaming_generation_required":
                True,
        },
        "execution_state": {
            "core_registry_installed":
                ready,
            "core_registry_path":
                str(core_path.resolve()),
            "core_registry_sha256":
                sha256_file(core_path)
                if core_path.is_file()
                else None,
            "core_registry_preexisting_identical":
                core_preexisting_identical,
            "prior_malformed_v1430_repaired":
                prior_malformed_v1430_repaired,
            "prior_core_sha256":
                prior_core_sha256,
            "source_mutation":
                source_mutation,
            "workflow_mutation":
                False,
            "structure_enumeration":
                False,
            "candidate_generation":
                False,
            "forecast_conditioned_valuation_started":
                False,
            "execution_fill_advance_authorized":
                False,
        },
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "DOCUMENT_CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR_REGISTRY_COMPLETE_ACCEPTED"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1428_BLOCKERS"
        ),
    }

    registry_path = (
        out_dir
        / "construction_native_topology_operator_registry_v1432.json"
    )
    write_json(
        registry_path,
        registry,
    )

    result = {
        "artifact_type":
            "signalforge_construction_native_topology_operator_registry_result",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            registry["decision"],
        "source_engine_family_count":
            len(family_order),
        "runtime_membership_verified_count":
            len(family_order),
        "streaming_engine_literal_operator_count":
            sum(
                1
                for record in operators
                if record.get(
                    "literal_presence_in_streaming_engine_source"
                )
            ),
        "construction_package_literal_operator_count":
            sum(
                1
                for record in operators
                if record.get(
                    "literal_presence_in_construction_package"
                )
            ),
        "literal_source_presence_required":
            False,
        "bounded_operator_count":
            operator_count,
        "excluded_source_family_count":
            len(exclusions),
        "unknown_source_family_count":
            len(unknown),
        "operator_ids": [
            record["operator_id"]
            for record in operators
        ],
        "multi_time_operator_count":
            sum(
                1
                for record in operators
                if record["time_semantics"] == "MULTI_TIME"
            ),
        "same_time_operator_count":
            sum(
                1
                for record in operators
                if record["time_semantics"] != "MULTI_TIME"
            ),
        "max_candidates_per_operator_per_request":
            PER_OPERATOR_REQUEST_CAP,
        "aggregate_operator_ceiling_before_request_cap":
            aggregate_operator_ceiling,
        "max_candidates_per_request":
            PER_REQUEST_CAP,
        "max_candidates_global":
            GLOBAL_CAP,
        "operator_count_hard_cap":
            None,
        "round_robin_coverage_first_scheduler_bound":
            True if ready else False,
        "old_stage04_strategy_mapping_used":
            False,
        "strategy_family_eligibility_authority":
            False,
        "historical_expectancy_scheduler_input":
            False,
        "core_registry_installed":
            ready,
        "core_registry_path":
            str(core_path.resolve()),
        "prior_malformed_v1430_repaired":
            prior_malformed_v1430_repaired,
        "prior_core_sha256":
            prior_core_sha256,
        "source_mutation":
            source_mutation,
        "workflow_mutation":
            False,
        "structure_enumeration":
            False,
        "candidate_generation":
            False,
        "registry":
            str(registry_path),
        "registry_sha256":
            sha256_file(registry_path),
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate":
            registry["next_gate"],
    }

    result_path = (
        out_dir
        / "construction_native_topology_operator_registry_result_v1432.json"
    )
    write_json(
        result_path,
        result,
    )

    print(
        "--- Construction-native topology operator registry "
        "v1.0.432 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(
        f"source_engine_family_count:       "
        f"{len(family_order)}"
    )
    print(
        f"runtime_membership_verified_count:"
        f"{len(family_order)}"
    )
    print(
        "literal_source_presence_required:False"
    )
    print(
        "streaming_engine_literal_operator_count:"
        f"{sum(1 for record in operators if record.get('literal_presence_in_streaming_engine_source'))}"
    )
    print(
        "construction_package_literal_operator_count:"
        f"{sum(1 for record in operators if record.get('literal_presence_in_construction_package'))}"
    )
    print(
        f"bounded_operator_count:           "
        f"{operator_count}"
    )
    print(
        f"excluded_source_family_count:     "
        f"{len(exclusions)}"
    )
    print(
        f"unknown_source_family_count:      "
        f"{len(unknown)}"
    )
    print(
        f"multi_time_operator_count:        "
        f"{result['multi_time_operator_count']}"
    )
    print(
        f"same_time_operator_count:         "
        f"{result['same_time_operator_count']}"
    )
    print(
        f"max_candidates_per_operator_per_request:"
        f"{PER_OPERATOR_REQUEST_CAP}"
    )
    print(
        "aggregate_operator_ceiling_before_request_cap:"
        f"{aggregate_operator_ceiling}"
    )
    print(
        f"max_candidates_per_request:       "
        f"{PER_REQUEST_CAP}"
    )
    print(
        f"max_candidates_global:            "
        f"{GLOBAL_CAP}"
    )
    print("operator_count_hard_cap:          None")
    print(
        "round_robin_coverage_first_scheduler_bound:"
        f"{ready}"
    )
    print("old_stage04_strategy_mapping_used:False")
    print("strategy_family_eligibility_authority:False")
    print("historical_expectancy_scheduler_input:False")
    print(
        f"core_registry_installed:          "
        f"{ready}"
    )
    print(
        f"core_registry_path:               "
        f"{core_path}"
    )
    print(
        "prior_malformed_v1430_repaired:  "
        f"{prior_malformed_v1430_repaired}"
    )
    print(
        "prior_core_sha256:               "
        f"{prior_core_sha256}"
    )
    print(
        f"source_mutation:                  "
        f"{source_mutation}"
    )
    print("workflow_mutation:                False")
    print("structure_enumeration:            False")
    print("candidate_generation:             False")
    print(
        f"blocker_count:                     "
        f"{len(blockers)}"
    )

    print()
    print("--- accepted Construction-native operators ---")
    for record in operators:
        print(
            f"{record['operator_id']}: "
            f"class={record['topology_class']} "
            f"legs={record['leg_count']} "
            f"rights={record['rights']} "
            f"time={record['time_semantics']} "
            f"expiry={record['expiry_relation']} "
            f"strike={record['strike_relation']} "
            f"cap={record['candidate_cap_per_request']} "
            f"runtime_registered={record['runtime_membership_verified']} "
            f"engine_literal={record['literal_presence_in_streaming_engine_source']} "
            f"package_literal={record['literal_presence_in_construction_package']}"
        )

    if exclusions:
        print()
        print("--- excluded source families ---")
        for record in exclusions:
            print(
                f"{record['source_family_id']}: "
                f"{record['reason']}"
            )

    if unknown:
        print()
        print("--- unclassified source families ---")
        for family_id in sorted(unknown):
            print(family_id)

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"registry:                          {registry_path}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
