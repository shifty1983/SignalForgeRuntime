from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Mapping

VERSION = "1.0.443"

V1442_REL = Path(
    "artifacts/current_run/"
    "06_one_request_current_date_canary_workflow_closure_v1442/"
    "one_request_current_date_canary_workflow_closure_result_v1442.json"
)
V1440_REL = Path(
    "artifacts/current_run/"
    "06_one_request_current_date_bounded_construction_canary_v1440/"
    "one_request_current_date_bounded_construction_canary_result_v1440.json"
)
OPPORTUNITY_REL = Path(
    "artifacts/current_run/"
    "03_opportunity/"
    "signalforge_forecast_native_opportunity_v1519.jsonl"
)

GENERATOR_REL = Path(
    "src/signalforge/engines/construction/bounded_candidate_generator.py"
)
SCHEDULER_REL = Path(
    "src/signalforge/engines/construction/opportunity_search_context.py"
)
ADAPTER_REL = Path(
    "src/signalforge/engines/construction/frozen_v1546_validator_adapter.py"
)
REGISTRY_REL = Path(
    "src/signalforge/engines/construction/search_topology_registry.py"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "06_opportunity_context_bounded_search_scheduler_v1443"
)

EXPECTED_HORIZONS = (5, 10, 20, 40, 60)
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

SCHEDULER_SOURCE = '"""Opportunity characterization context for bounded Construction scheduling.\n\nOpportunity is non-authoritative here:\n- it cannot add/remove topology operators;\n- it cannot change hard search caps;\n- it cannot supply historical expectancy;\n- it cannot perform final economic ranking.\n\nThe accepted Opportunity bundle is canonicalized into an opaque characterization\nfingerprint. That fingerprint is used only as a deterministic tie-break over\nthe complete already-accepted operator set.\n"""\n\nfrom __future__ import annotations\n\nimport hashlib\nimport json\nimport math\nfrom typing import Any, Mapping, Sequence\n\nCONTEXT_VERSION = "1.0.443"\nEXPECTED_HORIZONS = (5, 10, 20, 40, 60)\n\nBANNED_KEY_FRAGMENTS = (\n    "strategy_family",\n    "eligib",\n    "expectancy",\n    "historical_rank",\n    "historical_score",\n    "live_rank",\n)\n\nJOIN_OR_PROVENANCE_KEYS = {\n    "symbol",\n    "underlying_symbol",\n    "decision_date",\n    "observation_date",\n    "quote_date",\n    "as_of",\n    "horizon",\n    "horizon_days",\n    "source",\n    "source_path",\n    "source_file",\n    "source_sha256",\n    "row_number",\n    "line_number",\n    "artifact",\n    "artifact_path",\n    "artifact_sha256",\n}\n\n\ndef _jsonable(value: Any) -> Any:\n    if value is None or isinstance(value, (str, bool, int)):\n        return value\n\n    if isinstance(value, float):\n        return value if math.isfinite(value) else str(value)\n\n    if isinstance(value, Mapping):\n        return {\n            str(key): _jsonable(child)\n            for key, child in sorted(\n                value.items(),\n                key=lambda item: str(item[0]).lower(),\n            )\n        }\n\n    if isinstance(value, (list, tuple)):\n        return [_jsonable(child) for child in value]\n\n    return str(value)\n\n\ndef _is_excluded_key(key: str) -> bool:\n    low = str(key).lower()\n\n    if low in JOIN_OR_PROVENANCE_KEYS:\n        return True\n\n    return any(\n        fragment in low\n        for fragment in BANNED_KEY_FRAGMENTS\n    )\n\n\ndef _sanitize_mapping(\n    obj: Mapping[str, Any],\n    *,\n    included_paths: list[str],\n    excluded_paths: list[str],\n    prefix: str = "",\n) -> dict[str, Any]:\n    out = {}\n\n    for key, value in sorted(\n        obj.items(),\n        key=lambda item: str(item[0]).lower(),\n    ):\n        key_text = str(key)\n        path = f"{prefix}.{key_text}" if prefix else key_text\n\n        if _is_excluded_key(key_text):\n            excluded_paths.append(path)\n            continue\n\n        if isinstance(value, Mapping):\n            child = _sanitize_mapping(\n                value,\n                included_paths=included_paths,\n                excluded_paths=excluded_paths,\n                prefix=path,\n            )\n            if child:\n                out[key_text] = child\n            continue\n\n        included_paths.append(path)\n        out[key_text] = _jsonable(value)\n\n    return out\n\n\ndef _scalar(\n    row: Mapping[str, Any],\n    names: Sequence[str],\n) -> Any:\n    lowered = {str(name).lower() for name in names}\n\n    for key, value in row.items():\n        if str(key).lower() in lowered:\n            if value is not None and not isinstance(\n                value,\n                (dict, list, tuple),\n            ):\n                return value\n\n    return None\n\n\ndef build_opportunity_context(\n    rows: Sequence[Mapping[str, Any]],\n) -> dict[str, Any]:\n    if len(rows) != 5:\n        raise ValueError(\n            f"Opportunity bundle row count {len(rows)} != 5"\n        )\n\n    normalized = []\n    symbols = set()\n    decision_dates = set()\n    horizons = set()\n    included_paths: list[str] = []\n    excluded_paths: list[str] = []\n\n    for raw in rows:\n        row = dict(raw)\n\n        symbol = str(\n            _scalar(\n                row,\n                ("symbol", "underlying_symbol"),\n            )\n            or ""\n        ).strip().upper()\n\n        decision_date = str(\n            _scalar(\n                row,\n                (\n                    "decision_date",\n                    "observation_date",\n                    "quote_date",\n                    "as_of",\n                ),\n            )\n            or ""\n        )[:10]\n\n        horizon_raw = _scalar(\n            row,\n            ("horizon_days", "horizon"),\n        )\n\n        try:\n            horizon = int(horizon_raw)\n        except Exception as exc:\n            raise ValueError(\n                f"invalid Opportunity horizon: {horizon_raw}"\n            ) from exc\n\n        symbols.add(symbol)\n        decision_dates.add(decision_date)\n        horizons.add(horizon)\n\n        characterization = _sanitize_mapping(\n            row,\n            included_paths=included_paths,\n            excluded_paths=excluded_paths,\n        )\n\n        normalized.append({\n            "horizon_days": horizon,\n            "characterization": characterization,\n        })\n\n    if "" in symbols or len(symbols) != 1:\n        raise ValueError(\n            f"Opportunity symbol binding invalid: {sorted(symbols)}"\n        )\n\n    if "" in decision_dates or len(decision_dates) != 1:\n        raise ValueError(\n            f"Opportunity date binding invalid: {sorted(decision_dates)}"\n        )\n\n    if tuple(sorted(horizons)) != EXPECTED_HORIZONS:\n        raise ValueError(\n            f"Opportunity horizons mismatch: {sorted(horizons)}"\n        )\n\n    if not included_paths:\n        raise ValueError(\n            "Opportunity bundle has no characterization fields "\n            "after authority/provenance exclusions"\n        )\n\n    normalized.sort(\n        key=lambda row: row["horizon_days"]\n    )\n\n    payload = {\n        "symbol": next(iter(symbols)),\n        "decision_date": next(iter(decision_dates)),\n        "horizons": list(EXPECTED_HORIZONS),\n        "characterization_by_horizon": normalized,\n    }\n\n    canonical = json.dumps(\n        payload,\n        sort_keys=True,\n        separators=(",", ":"),\n        default=str,\n    )\n\n    fingerprint = hashlib.sha256(\n        canonical.encode("utf-8")\n    ).hexdigest()\n\n    return {\n        "context_version": CONTEXT_VERSION,\n        "symbol": payload["symbol"],\n        "decision_date": payload["decision_date"],\n        "horizons": payload["horizons"],\n        "characterization_by_horizon":\n            payload["characterization_by_horizon"],\n        "included_field_paths":\n            sorted(set(included_paths)),\n        "excluded_field_paths":\n            sorted(set(excluded_paths)),\n        "included_field_path_count":\n            len(set(included_paths)),\n        "excluded_field_path_count":\n            len(set(excluded_paths)),\n        "context_fingerprint":\n            fingerprint,\n        "authority":\n            "CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY",\n    }\n\n\ndef operator_schedule_order(\n    accepted_operator_ids: Sequence[str],\n    opportunity_context: Mapping[str, Any] | None,\n) -> tuple[str, ...]:\n    operator_ids = tuple(str(x) for x in accepted_operator_ids)\n\n    if len(operator_ids) != len(set(operator_ids)):\n        raise ValueError("accepted operator IDs contain duplicates")\n\n    if opportunity_context is None:\n        return operator_ids\n\n    fingerprint = str(\n        opportunity_context.get("context_fingerprint")\n        or ""\n    ).strip()\n\n    if not fingerprint:\n        raise ValueError(\n            "Opportunity context fingerprint missing"\n        )\n\n    return tuple(\n        sorted(\n            operator_ids,\n            key=lambda operator_id: (\n                hashlib.sha256(\n                    (\n                        fingerprint\n                        + "|"\n                        + operator_id\n                    ).encode("utf-8")\n                ).hexdigest(),\n                operator_id,\n            ),\n        )\n    )\n\n\ndef validate_context_contract() -> tuple[str, ...]:\n    blockers = []\n\n    if EXPECTED_HORIZONS != (5, 10, 20, 40, 60):\n        blockers.append("opportunity_horizon_contract_changed")\n\n    if not BANNED_KEY_FRAGMENTS:\n        blockers.append("banned_authority_key_contract_empty")\n\n    return tuple(blockers)\n'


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
        "signalforge.engines.construction.opportunity_search_context",
        "signalforge.engines.construction.bounded_candidate_generator",
        "signalforge.engines.construction.frozen_v1546_validator_adapter",
    ):
        sys.modules.pop(name, None)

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


def jsonl_rows(path: Path):
    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="strict",
    ) as fh:
        for line_number, line in enumerate(fh, 1):
            text = line.strip()

            if not text:
                continue

            obj = json.loads(text)

            if not isinstance(obj, dict):
                raise RuntimeError(
                    f"non-object JSONL row {path}:{line_number}"
                )

            yield obj


def first_scalar(
    obj: Any,
    names: tuple[str, ...],
) -> Any:
    lowered = {name.lower() for name in names}

    if isinstance(obj, Mapping):
        for key, value in obj.items():
            if str(key).lower() in lowered:
                if (
                    value is not None
                    and not isinstance(value, (dict, list, tuple))
                ):
                    return value

        for value in obj.values():
            found = first_scalar(value, names)

            if found is not None:
                return found

    elif isinstance(obj, (list, tuple)):
        for value in obj:
            found = first_scalar(value, names)

            if found is not None:
                return found

    return None


def resolve_path(repo: Path, value: Any) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise RuntimeError(
            f"expected concrete path string, got {value!r}"
        )

    raw = Path(value)
    path = raw if raw.is_absolute() else repo / raw

    if not path.is_file():
        raise RuntimeError(
            f"referenced source missing: {path}"
        )

    return path.resolve()


def rows_for_symbol(
    path: Path,
    symbol: str,
) -> list[dict[str, Any]]:
    rows = []

    for row in jsonl_rows(path):
        row_symbol = str(
            first_scalar(
                row,
                ("symbol", "underlying_symbol"),
            )
            or ""
        ).strip().upper()

        if row_symbol == symbol:
            rows.append(row)

    return rows


def forecast_bundle(
    path: Path,
    symbol: str,
    decision_date: str,
) -> list[dict[str, Any]]:
    by_horizon = {}

    for row in jsonl_rows(path):
        row_symbol = str(
            first_scalar(
                row,
                ("symbol", "underlying_symbol"),
            )
            or ""
        ).strip().upper()

        row_date = str(
            first_scalar(
                row,
                (
                    "decision_date",
                    "observation_date",
                    "quote_date",
                    "as_of",
                ),
            )
            or ""
        )[:10]

        if row_symbol != symbol or row_date != decision_date:
            continue

        horizon_raw = first_scalar(
            row,
            ("horizon_days", "horizon"),
        )

        try:
            horizon = int(horizon_raw)
        except Exception:
            continue

        if horizon not in EXPECTED_HORIZONS:
            continue

        if horizon in by_horizon:
            raise RuntimeError(
                f"duplicate Forecast row {symbol} h={horizon}"
            )

        by_horizon[horizon] = row

    if tuple(sorted(by_horizon)) != EXPECTED_HORIZONS:
        raise RuntimeError(
            f"Forecast horizons mismatch: {sorted(by_horizon)}"
        )

    return [
        by_horizon[h]
        for h in EXPECTED_HORIZONS
    ]


def opportunity_population(
    path: Path,
) -> dict[str, list[dict[str, Any]]]:
    by_symbol = {}
    seen = set()
    row_count = 0

    for row in jsonl_rows(path):
        row_count += 1

        symbol = str(
            first_scalar(
                row,
                ("symbol", "underlying_symbol"),
            )
            or ""
        ).strip().upper()

        decision_date = str(
            first_scalar(
                row,
                (
                    "decision_date",
                    "observation_date",
                    "quote_date",
                    "as_of",
                ),
            )
            or ""
        )[:10]

        horizon = int(
            first_scalar(
                row,
                ("horizon_days", "horizon"),
            )
        )

        key = (
            symbol,
            decision_date,
            horizon,
        )

        if key in seen:
            raise RuntimeError(
                f"duplicate Opportunity key: {key}"
            )

        seen.add(key)
        by_symbol.setdefault(
            symbol,
            [],
        ).append(row)

    if row_count != 965:
        raise RuntimeError(
            f"Opportunity row count {row_count} != 965"
        )

    if len(by_symbol) != 193:
        raise RuntimeError(
            f"Opportunity symbol count {len(by_symbol)} != 193"
        )

    for symbol, rows in by_symbol.items():
        horizons = tuple(sorted(
            int(
                first_scalar(
                    row,
                    ("horizon_days", "horizon"),
                )
            )
            for row in rows
        ))

        if horizons != EXPECTED_HORIZONS:
            raise RuntimeError(
                f"Opportunity horizons mismatch for {symbol}: {horizons}"
            )

    return by_symbol


def patch_generator(text: str) -> str:
    old_import = "\n".join([
        "from .search_topology_registry import (",
        "    MAX_CANDIDATES_GLOBAL,",
        "    MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST,",
        "    MAX_CANDIDATES_PER_REQUEST,",
        "    operator_ids,",
        "    operator_record,",
        ")",
        "",
    ])

    new_import = old_import + (
        "from .opportunity_search_context "
        "import operator_schedule_order\n"
    )

    if text.count(old_import) != 1:
        raise RuntimeError(
            "generator registry import anchor count "
            f"{text.count(old_import)} != 1"
        )

    old_signature = "\n".join([
        "def generate_bounded_candidates(",
        "    *,",
        "    request_id: str,",
        "    symbol: str,",
        "    decision_date: str,",
        "    raw_contracts: Sequence[Mapping[str, Any]],",
        "    forecast_bundle: Sequence[Mapping[str, Any]],",
        "    budget: GenerationBudget | None = None,",
        ") -> Iterator[dict[str, Any]]:",
        "",
    ])

    new_signature = "\n".join([
        "def generate_bounded_candidates(",
        "    *,",
        "    request_id: str,",
        "    symbol: str,",
        "    decision_date: str,",
        "    raw_contracts: Sequence[Mapping[str, Any]],",
        "    forecast_bundle: Sequence[Mapping[str, Any]],",
        "    opportunity_context: Mapping[str, Any] | None = None,",
        "    budget: GenerationBudget | None = None,",
        ") -> Iterator[dict[str, Any]]:",
        "",
    ])

    if text.count(old_signature) != 1:
        raise RuntimeError(
            "generator signature anchor count "
            f"{text.count(old_signature)} != 1"
        )

    old_schedule = "\n".join([
        "    for operator_id in operator_ids():",
        "        active.append(",
        "            (",
        "                operator_id,",
        "                operator_iterator(",
        "                    operator_id,",
        "                    pools,",
        "                ),",
        "            )",
        "        )",
        "",
    ])

    new_schedule = "\n".join([
        "    accepted_operator_ids = tuple(operator_ids())",
        "    scheduled_operator_ids = operator_schedule_order(",
        "        accepted_operator_ids,",
        "        opportunity_context,",
        "    )",
        "",
        "    if (",
        "        len(scheduled_operator_ids) != len(accepted_operator_ids)",
        "        or set(scheduled_operator_ids) != set(accepted_operator_ids)",
        "    ):",
        "        raise ValueError(",
        '            "Opportunity scheduler changed accepted operator membership"',
        "        )",
        "",
        "    for operator_id in scheduled_operator_ids:",
        "        active.append(",
        "            (",
        "                operator_id,",
        "                operator_iterator(",
        "                    operator_id,",
        "                    pools,",
        "                ),",
        "            )",
        "        )",
        "",
    ])

    if text.count(old_schedule) != 1:
        raise RuntimeError(
            "generator schedule anchor count "
            f"{text.count(old_schedule)} != 1"
        )

    text = text.replace(
        old_import,
        new_import,
        1,
    )
    text = text.replace(
        old_signature,
        new_signature,
        1,
    )
    text = text.replace(
        old_schedule,
        new_schedule,
        1,
    )

    for old_version in (
        'GENERATOR_VERSION = "1.0.439"',
        'GENERATOR_VERSION = "1.0.438"',
        'GENERATOR_VERSION = "1.0.434"',
    ):
        if old_version in text:
            text = text.replace(
                old_version,
                'GENERATOR_VERSION = "1.0.443"',
                1,
            )
            break

    return text


def keys(candidates):
    return [
        candidate["candidate_key"]
        for candidate in candidates
    ]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1442_path = repo / V1442_REL
    v1440_path = repo / V1440_REL
    opportunity_path = repo / OPPORTUNITY_REL
    generator_path = repo / GENERATOR_REL
    scheduler_path = repo / SCHEDULER_REL
    adapter_path = repo / ADAPTER_REL
    registry_path = repo / REGISTRY_REL

    for label, path in (
        ("v1442 canary closure", v1442_path),
        ("v1440 canary result", v1440_path),
        ("accepted Opportunity v1519", opportunity_path),
        ("bounded candidate generator", generator_path),
        ("frozen validator adapter", adapter_path),
        ("topology registry", registry_path),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    v1442 = read_json(v1442_path)
    v1440 = read_json(v1440_path)

    required_v1442 = {
        "is_ready": True,
        "decision":
            "ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY_"
            "DOCUMENTED_COMPLETE_ACCEPTED",
        "one_request_current_date_canary_status":
            "COMPLETE_ACCEPTED",
        "construction_search_rebuild_overall_status":
            "ACTIVE_UPDATE",
        "selected_symbol": "MCHI",
        "candidate_count": 512,
        "operator_coverage_count": 16,
        "frozen_valid_count": 512,
        "frozen_invalid_count": 0,
        "opportunity_consumed_by_generator": False,
        "opportunity_adapter_pending": True,
        "live_193_request_generation_authorized": False,
        "forecast_conditioned_valuation_authorized": False,
        "construction_layer_close_authorized": False,
        "execution_fill_advance_authorized": False,
    }

    blockers = []

    for key, expected in required_v1442.items():
        if v1442.get(key) != expected:
            blockers.append(
                f"v1442_{key}_mismatch:"
                f"{v1442.get(key)}!={expected}"
            )

    if v1440.get("is_ready") is not True:
        blockers.append("v1440_not_ready")

    if blockers:
        raise RuntimeError(
            "v1443 preflight blocked: "
            + "; ".join(blockers)
        )

    symbol = "MCHI"
    decision_date = "2026-08-27"

    by_symbol = opportunity_population(
        opportunity_path
    )

    opportunity_rows = by_symbol[symbol]

    universe_path = resolve_path(
        repo,
        (v1440.get("option_universe") or {}).get("path"),
    )
    forecast_path = resolve_path(
        repo,
        (v1440.get("forecast_binding") or {}).get("source_path"),
    )

    contracts = rows_for_symbol(
        universe_path,
        symbol,
    )

    if len(contracts) != 312:
        raise RuntimeError(
            f"MCHI contract count changed: {len(contracts)} != 312"
        )

    forecast_rows = forecast_bundle(
        forecast_path,
        symbol,
        decision_date,
    )

    original_generator = generator_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    patched_generator = patch_generator(
        original_generator
    )

    compile(
        patched_generator,
        str(generator_path),
        "exec",
    )
    compile(
        SCHEDULER_SOURCE,
        str(scheduler_path),
        "exec",
    )

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    backup_dir = (
        out_dir
        / "source_pre_v1443_backup"
    )

    if backup_dir.exists():
        shutil.rmtree(
            backup_dir
        )

    backup_dir.mkdir(
        parents=True
    )

    (backup_dir / generator_path.name).write_text(
        original_generator,
        encoding="utf-8",
        newline="\n",
    )

    scheduler_preexisted = scheduler_path.exists()
    scheduler_preexisting_text = None

    if scheduler_preexisted:
        scheduler_preexisting_text = scheduler_path.read_text(
            encoding="utf-8-sig",
            errors="strict",
        )

    source_mutation = False

    try:
        if scheduler_preexisted:
            if scheduler_preexisting_text != SCHEDULER_SOURCE:
                raise RuntimeError(
                    "Opportunity scheduler already exists with "
                    "different content; refusing overwrite"
                )
        else:
            tmp = scheduler_path.with_suffix(
                scheduler_path.suffix + ".v1443.tmp"
            )
            tmp.write_text(
                SCHEDULER_SOURCE,
                encoding="utf-8",
                newline="\n",
            )
            os.replace(
                tmp,
                scheduler_path,
            )
            source_mutation = True

        if patched_generator != original_generator:
            tmp = generator_path.with_suffix(
                generator_path.suffix + ".v1443.tmp"
            )
            tmp.write_text(
                patched_generator,
                encoding="utf-8",
                newline="\n",
            )
            os.replace(
                tmp,
                generator_path,
            )
            source_mutation = True

        scheduler = import_module(
            repo,
            "signalforge.engines.construction.opportunity_search_context",
            scheduler_path,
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
        registry = import_module(
            repo,
            "signalforge.engines.construction.search_topology_registry",
            registry_path,
        )

        validations = {
            "scheduler":
                tuple(scheduler.validate_context_contract()),
            "generator":
                tuple(generator.validate_core_contract()),
            "adapter":
                tuple(adapter.validate_adapter_contract()),
            "registry":
                tuple(registry.validate_registry()),
        }

        if any(validations.values()):
            raise RuntimeError(
                f"post-install core validation blocked: {validations}"
            )

        context = scheduler.build_opportunity_context(
            opportunity_rows
        )

        if context["symbol"] != symbol:
            raise RuntimeError(
                "Opportunity context symbol mismatch"
            )

        if context["decision_date"] != decision_date:
            raise RuntimeError(
                "Opportunity context date mismatch"
            )

        if tuple(context["horizons"]) != EXPECTED_HORIZONS:
            raise RuntimeError(
                "Opportunity context horizon mismatch"
            )

        if (
            context["authority"]
            != "CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY"
        ):
            raise RuntimeError(
                "Opportunity authority mismatch"
            )

        registry_order = tuple(
            registry.operator_ids()
        )

        opportunity_order = tuple(
            scheduler.operator_schedule_order(
                registry_order,
                context,
            )
        )

        if set(opportunity_order) != set(registry_order):
            raise RuntimeError(
                "Opportunity scheduler changed operator membership"
            )

        baseline = list(
            generator.generate_bounded_candidates(
                request_id=f"{symbol}|{decision_date}",
                symbol=symbol,
                decision_date=decision_date,
                raw_contracts=contracts,
                forecast_bundle=forecast_rows,
                opportunity_context=None,
                budget=generator.GenerationBudget(
                    global_remaining=98816
                ),
            )
        )

        conditioned = list(
            generator.generate_bounded_candidates(
                request_id=f"{symbol}|{decision_date}",
                symbol=symbol,
                decision_date=decision_date,
                raw_contracts=contracts,
                forecast_bundle=forecast_rows,
                opportunity_context=context,
                budget=generator.GenerationBudget(
                    global_remaining=98816
                ),
            )
        )

        replay = list(
            generator.generate_bounded_candidates(
                request_id=f"{symbol}|{decision_date}",
                symbol=symbol,
                decision_date=decision_date,
                raw_contracts=contracts,
                forecast_bundle=forecast_rows,
                opportunity_context=context,
                budget=generator.GenerationBudget(
                    global_remaining=98816
                ),
            )
        )

        test_blockers = []

        if len(baseline) != 512:
            test_blockers.append(
                f"baseline_candidate_count:{len(baseline)}!=512"
            )

        if len(conditioned) != 512:
            test_blockers.append(
                f"conditioned_candidate_count:{len(conditioned)}!=512"
            )

        if keys(conditioned) != keys(replay):
            test_blockers.append(
                "conditioned_deterministic_replay_failed"
            )

        baseline_by_op = Counter(
            c["operator_id"]
            for c in baseline
        )
        conditioned_by_op = Counter(
            c["operator_id"]
            for c in conditioned
        )

        if set(baseline_by_op) != set(EXPECTED_OPERATORS):
            test_blockers.append(
                "baseline_operator_coverage_not_16"
            )

        if set(conditioned_by_op) != set(EXPECTED_OPERATORS):
            test_blockers.append(
                "conditioned_operator_coverage_not_16"
            )

        if set(conditioned_by_op) != set(baseline_by_op):
            test_blockers.append(
                "Opportunity_context_changed_operator_membership"
            )

        if any(
            count > 64
            for count in conditioned_by_op.values()
        ):
            test_blockers.append(
                "conditioned_operator_cap_exceeded"
            )

        duplicate_count = (
            len(keys(conditioned))
            - len(set(keys(conditioned)))
        )

        if duplicate_count:
            test_blockers.append(
                f"conditioned_duplicate_candidate_keys:{duplicate_count}"
            )

        count_delta = {
            op:
                conditioned_by_op.get(op, 0)
                - baseline_by_op.get(op, 0)
            for op in EXPECTED_OPERATORS
        }

        if any(
            abs(delta) > 1
            for delta in count_delta.values()
        ):
            test_blockers.append(
                "Opportunity_tiebreak_changed_operator_count_by_more_than_one"
            )

        baseline_set = set(
            keys(baseline)
        )
        conditioned_set = set(
            keys(conditioned)
        )

        removed = baseline_set - conditioned_set
        added = conditioned_set - baseline_set

        if len(removed) != len(added):
            test_blockers.append(
                "conditioned_candidate_set_delta_not_balanced"
            )

        validation_rows = []
        validation_exceptions = []

        for idx, candidate in enumerate(conditioned):
            try:
                result = (
                    adapter.validate_candidate_against_frozen_v1546(
                        candidate
                    )
                )
                validation_rows.append({
                    "index": idx,
                    **result.to_dict(),
                })
            except Exception as exc:
                validation_exceptions.append({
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
            for row in validation_rows
        )
        invalid_count = sum(
            not row["is_valid"]
            for row in validation_rows
        )

        if validation_exceptions:
            test_blockers.append(
                f"frozen_validation_exception_count:"
                f"{len(validation_exceptions)}"
            )

        if valid_count != 512:
            test_blockers.append(
                f"frozen_valid_count:{valid_count}!=512"
            )

        if invalid_count != 0:
            test_blockers.append(
                f"frozen_invalid_count:{invalid_count}!=0"
            )

        equal_strike_diagonal_count = 0

        for candidate in conditioned:
            if candidate["operator_id"] not in {
                "call_diagonal",
                "put_diagonal",
            }:
                continue

            legs = candidate["legs"]

            if float(legs[0]["strike"]) == float(legs[1]["strike"]):
                equal_strike_diagonal_count += 1

        if equal_strike_diagonal_count:
            test_blockers.append(
                f"equal_strike_diagonal_count:"
                f"{equal_strike_diagonal_count}"
            )

        if any(
            c.get("historical_expectancy_score") is not None
            for c in conditioned
        ):
            test_blockers.append(
                "historical_expectancy_present"
            )

        if any(
            c.get("economic_score") is not None
            for c in conditioned
        ):
            test_blockers.append(
                "economic_score_present_prevaluation"
            )

        if test_blockers:
            raise RuntimeError(
                "v1443 Opportunity-context validation blocked: "
                + "; ".join(test_blockers)
            )

        context_path = (
            out_dir
            / "mchi_opportunity_search_context_v1443.json"
        )
        write_json(
            context_path,
            context,
        )

        candidates_path = (
            out_dir
            / "mchi_opportunity_conditioned_candidates_v1443.jsonl"
        )

        with candidates_path.open(
            "w",
            encoding="utf-8",
            newline="\n",
        ) as fh:
            for candidate in conditioned:
                fh.write(
                    json.dumps(
                        candidate,
                        sort_keys=True,
                        default=str,
                    )
                    + "\n"
                )

        validation_path = (
            out_dir
            / "mchi_opportunity_conditioned_frozen_validation_v1443.jsonl"
        )

        with validation_path.open(
            "w",
            encoding="utf-8",
            newline="\n",
        ) as fh:
            for row in validation_rows:
                fh.write(
                    json.dumps(
                        row,
                        sort_keys=True,
                        default=str,
                    )
                    + "\n"
                )

        result = {
            "artifact_type":
                "signalforge_opportunity_context_bounded_search_scheduler_result",
            "runtime_version":
                VERSION,
            "is_ready":
                True,
            "decision":
                "OPPORTUNITY_CHARACTERIZATION_CONTEXT_BOUND_TO_BOUNDED_SEARCH_SCHEDULING_ACCEPTED",
            "decision_date":
                decision_date,
            "selected_symbol":
                symbol,
            "opportunity_population_row_count":
                965,
            "opportunity_population_symbol_count":
                193,
            "opportunity_horizons":
                list(EXPECTED_HORIZONS),
            "opportunity_role":
                "CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY",
            "opportunity_context_fingerprint":
                context["context_fingerprint"],
            "included_characterization_field_path_count":
                context["included_field_path_count"],
            "excluded_authority_provenance_field_path_count":
                context["excluded_field_path_count"],
            "included_characterization_field_paths":
                context["included_field_paths"],
            "excluded_authority_provenance_field_paths":
                context["excluded_field_paths"],
            "registry_operator_order":
                list(registry_order),
            "opportunity_conditioned_operator_order":
                list(opportunity_order),
            "operator_membership_preserved":
                True,
            "scheduler_role":
                "DETERMINISTIC_TIEBREAK_ONLY",
            "family_gate":
                False,
            "hard_cap_mutation":
                False,
            "baseline_candidate_count":
                len(baseline),
            "conditioned_candidate_count":
                len(conditioned),
            "conditioned_deterministic_replay":
                True,
            "baseline_operator_counts":
                dict(sorted(baseline_by_op.items())),
            "conditioned_operator_counts":
                dict(sorted(conditioned_by_op.items())),
            "per_operator_count_delta":
                count_delta,
            "baseline_conditioned_candidate_set_removed_count":
                len(removed),
            "baseline_conditioned_candidate_set_added_count":
                len(added),
            "conditioned_duplicate_candidate_key_count":
                duplicate_count,
            "conditioned_equal_strike_diagonal_count":
                equal_strike_diagonal_count,
            "frozen_validation_result_count":
                len(validation_rows),
            "frozen_validation_exception_count":
                len(validation_exceptions),
            "frozen_valid_count":
                valid_count,
            "frozen_invalid_count":
                invalid_count,
            "frozen_parity_fraction":
                valid_count / len(conditioned),
            "forecast_role":
                "QUANTITATIVE_SEARCH_AUTHORITY",
            "opportunity_consumed_by_generator":
                True,
            "opportunity_adapter_pending":
                False,
            "strategy_family_eligibility_authority":
                False,
            "historical_expectancy_search_input":
                False,
            "old_stage04_strategy_mapping_used":
                False,
            "full_cartesian_materialization":
                False,
            "live_distinct_request_count_generated":
                1,
            "live_193_request_generation":
                False,
            "forecast_conditioned_valuation_started":
                False,
            "execution_fill_advance":
                False,
            "source_mutation":
                source_mutation,
            "workflow_mutation":
                False,
            "scheduler_core_path":
                str(scheduler_path.resolve()),
            "scheduler_core_sha256":
                sha256_file(scheduler_path),
            "bounded_generator_path":
                str(generator_path.resolve()),
            "bounded_generator_sha256":
                sha256_file(generator_path),
            "opportunity_source_path":
                str(opportunity_path.resolve()),
            "opportunity_source_sha256":
                sha256_file(opportunity_path),
            "context_snapshot":
                str(context_path.resolve()),
            "context_snapshot_sha256":
                sha256_file(context_path),
            "candidates_jsonl":
                str(candidates_path.resolve()),
            "candidates_jsonl_sha256":
                sha256_file(candidates_path),
            "validation_jsonl":
                str(validation_path.resolve()),
            "validation_jsonl_sha256":
                sha256_file(validation_path),
            "blocker_count":
                0,
            "blockers":
                [],
            "next_gate":
                "DOCUMENT_OPPORTUNITY_CHARACTERIZATION_CONTEXT_SCHEDULER_BINDING_COMPLETE_ACCEPTED",
        }

        result_path = (
            out_dir
            / "opportunity_context_bounded_search_scheduler_result_v1443.json"
        )
        write_json(
            result_path,
            result,
        )

        print(
            "--- Opportunity characterization context -> bounded search "
            "scheduler v1.0.443 ---"
        )
        print("is_ready:                         True")
        print(
            "decision:                         "
            "OPPORTUNITY_CHARACTERIZATION_CONTEXT_BOUND_TO_BOUNDED_SEARCH_SCHEDULING_ACCEPTED"
        )
        print(f"decision_date:                    {decision_date}")
        print(f"selected_symbol:                  {symbol}")
        print("opportunity_population_row_count: 965")
        print("opportunity_population_symbol_count:193")
        print(
            f"opportunity_horizons:             "
            f"{EXPECTED_HORIZONS}"
        )
        print(
            "opportunity_role:                 "
            "CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY"
        )
        print(
            f"opportunity_context_fingerprint:  "
            f"{context['context_fingerprint']}"
        )
        print(
            "included_characterization_field_path_count:"
            f"{context['included_field_path_count']}"
        )
        print(
            "excluded_authority_provenance_field_path_count:"
            f"{context['excluded_field_path_count']}"
        )
        print("operator_membership_preserved:   True")
        print(
            f"registry_operator_order:          "
            f"{list(registry_order)}"
        )
        print(
            f"opportunity_conditioned_operator_order:"
            f"{list(opportunity_order)}"
        )
        print(
            "scheduler_role:                   "
            "DETERMINISTIC_TIEBREAK_ONLY"
        )
        print("family_gate:                      False")
        print("hard_cap_mutation:                False")
        print(
            f"baseline_candidate_count:         "
            f"{len(baseline)}"
        )
        print(
            f"conditioned_candidate_count:      "
            f"{len(conditioned)}"
        )
        print("conditioned_deterministic_replay: True")
        print(
            f"conditioned_operator_coverage_count:"
            f"{len(conditioned_by_op)}"
        )
        print(
            f"conditioned_duplicate_candidate_key_count:"
            f"{duplicate_count}"
        )
        print(
            f"conditioned_equal_strike_diagonal_count:"
            f"{equal_strike_diagonal_count}"
        )
        print(
            f"baseline_conditioned_candidate_set_removed_count:"
            f"{len(removed)}"
        )
        print(
            f"baseline_conditioned_candidate_set_added_count:"
            f"{len(added)}"
        )
        print(
            f"frozen_validation_result_count:   "
            f"{len(validation_rows)}"
        )
        print(
            f"frozen_validation_exception_count:"
            f"{len(validation_exceptions)}"
        )
        print(
            f"frozen_valid_count:               "
            f"{valid_count}"
        )
        print(
            f"frozen_invalid_count:             "
            f"{invalid_count}"
        )
        print(
            f"frozen_parity_fraction:           "
            f"{valid_count / len(conditioned):.6f}"
        )

        print()
        print("--- baseline vs Opportunity-conditioned operator counts ---")
        for op in EXPECTED_OPERATORS:
            print(
                f"{op}: baseline={baseline_by_op.get(op, 0)} "
                f"conditioned={conditioned_by_op.get(op, 0)} "
                f"delta={count_delta[op]}"
            )

        print()
        print("--- governance ---")
        print("forecast_role:                    QUANTITATIVE_SEARCH_AUTHORITY")
        print(
            "opportunity_role:                 "
            "CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY"
        )
        print("opportunity_consumed_by_generator:True")
        print("opportunity_adapter_pending:      False")
        print("strategy_family_eligibility_authority:False")
        print("historical_expectancy_search_input:False")
        print("old_stage04_strategy_mapping_used:False")
        print("full_cartesian_materialization:   False")
        print("live_distinct_request_count_generated:1")
        print("live_193_request_generation:      False")
        print("forecast_conditioned_valuation_started:False")
        print("execution_fill_advance:           False")
        print(f"source_mutation:                  {source_mutation}")
        print("workflow_mutation:                False")
        print("blocker_count:                     0")
        print(f"scheduler_core:                   {scheduler_path}")
        print(
            "next_gate:                         "
            "DOCUMENT_OPPORTUNITY_CHARACTERIZATION_CONTEXT_SCHEDULER_BINDING_COMPLETE_ACCEPTED"
        )
        print(f"evidence:                          {result_path}")

        return 0

    except Exception:
        tmp = generator_path.with_suffix(
            generator_path.suffix + ".v1443.rollback.tmp"
        )
        tmp.write_text(
            original_generator,
            encoding="utf-8",
            newline="\n",
        )
        os.replace(
            tmp,
            generator_path,
        )

        if not scheduler_preexisted and scheduler_path.exists():
            scheduler_path.unlink()

        raise


if __name__ == "__main__":
    raise SystemExit(main())
