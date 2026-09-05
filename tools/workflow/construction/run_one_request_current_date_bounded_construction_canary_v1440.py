
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib
import json
import math
import os
import shutil
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping

VERSION = "1.0.440"

DECISION_DATE = "2026-08-27"
EXPECTED_REQUEST_COUNT = 193
EXPECTED_UNIVERSE_COUNT = 168416
EXPECTED_HORIZONS = (5, 10, 20, 40, 60)

HARD_FREE_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0

V1439_RESULT_REL = Path(
    "artifacts/current_run/"
    "06_diagonal_distinct_strike_frozen_grammar_reconciliation_v1439/"
    "diagonal_distinct_strike_frozen_grammar_reconciliation_result_v1438.json"
)
ENVELOPES_REL = Path(
    "artifacts/current_run/"
    "06_materialize_193_construction_search_request_envelopes_v1413/"
    "construction_search_request_envelopes_2026_08_27_v1413.jsonl"
)
V1421_ROOT_REL = Path(
    "artifacts/current_run/"
    "06_bind_full_v1120_contract_universe_to_193_requests_v1421"
)
V1422_ROOT_REL = Path(
    "artifacts/current_run/"
    "06_profile_full_v1120_and_bind_search_dimensions_v1422"
)

GENERATOR_REL = Path(
    "src/signalforge/engines/construction/bounded_candidate_generator.py"
)
ADAPTER_REL = Path(
    "src/signalforge/engines/construction/frozen_v1546_validator_adapter.py"
)
REGISTRY_REL = Path(
    "src/signalforge/engines/construction/search_topology_registry.py"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "06_one_request_current_date_bounded_construction_canary_v1440"
)

MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST = 64
MAX_CANDIDATES_PER_REQUEST = 512
MAX_CANDIDATES_GLOBAL = 98816
MAX_UNIQUE_EXPIRIES_PER_REQUEST = 10
MAX_ORDERED_EXPIRY_PAIRS_PER_REQUEST = 10
MAX_STRIKES_PER_RIGHT_PER_EXPIRY = 24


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

    loaded = Path(
        getattr(module, "__file__", "")
    ).resolve()

    if loaded != expected_path.resolve():
        raise RuntimeError(
            f"module path mismatch for {module_name}: "
            f"{loaded} != {expected_path.resolve()}"
        )

    return module


def jsonl_rows(path: Path) -> Iterator[dict[str, Any]]:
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

            yield obj


def csv_rows(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="strict",
        newline="",
    ) as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            yield dict(row)


def table_rows(path: Path) -> Iterator[dict[str, Any]]:
    suffix = path.suffix.lower()

    if suffix in {".jsonl", ".ndjson"}:
        yield from jsonl_rows(path)
        return

    if suffix == ".csv":
        yield from csv_rows(path)
        return

    raise RuntimeError(
        f"unsupported canary table source: {path}"
    )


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


def numeric_leaf(
    obj: Any,
    leaf_name: str,
) -> float | None:
    target = leaf_name.lower()

    if isinstance(obj, Mapping):
        for key, value in obj.items():
            if str(key).lower() == target:
                try:
                    number = float(value)
                except Exception:
                    number = None

                if (
                    number is not None
                    and math.isfinite(number)
                ):
                    return number

            if isinstance(value, Mapping):
                found = numeric_leaf(
                    value,
                    leaf_name,
                )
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


def row_expiration(row: Mapping[str, Any]) -> str:
    value = first_scalar(
        row,
        ("expiration", "expiration_date"),
    )
    return str(value or "")[:10]


def row_right(row: Mapping[str, Any]) -> str:
    value = first_scalar(
        row,
        ("right", "option_type"),
    )
    text = str(value or "").strip().lower()

    if text in {"c", "call", "calls"}:
        return "call"

    if text in {"p", "put", "puts"}:
        return "put"

    return text


def row_strike(row: Mapping[str, Any]) -> float | None:
    value = first_scalar(
        row,
        ("strike",),
    )
    try:
        number = float(value)
    except Exception:
        return None

    return number if math.isfinite(number) else None


def row_delta(row: Mapping[str, Any]) -> float | None:
    value = first_scalar(
        row,
        ("delta",),
    )
    try:
        number = float(value)
    except Exception:
        return None

    return number if math.isfinite(number) else None


def row_spot(row: Mapping[str, Any]) -> float | None:
    value = first_scalar(
        row,
        (
            "underlying_price",
            "underlying_last",
            "underlying_close",
            "underlying_mark",
            "underlying_mid",
            "spot",
            "spot_price",
            "stock_price",
        ),
    )
    try:
        number = float(value)
    except Exception:
        return None

    return number if math.isfinite(number) else None


def read_envelopes(path: Path) -> list[dict[str, Any]]:
    rows = list(jsonl_rows(path))

    if len(rows) != EXPECTED_REQUEST_COUNT:
        raise RuntimeError(
            f"request envelope count {len(rows)} != {EXPECTED_REQUEST_COUNT}"
        )

    keys = []

    for idx, row in enumerate(rows):
        symbol = row_symbol(row)
        decision = row_decision_date(row)

        if not symbol:
            raise RuntimeError(
                f"request envelope {idx} symbol missing"
            )

        if decision != DECISION_DATE:
            raise RuntimeError(
                f"request envelope {idx} decision_date "
                f"{decision} != {DECISION_DATE}"
            )

        keys.append(
            (symbol, decision)
        )

    if len(keys) != len(set(keys)):
        raise RuntimeError(
            "duplicate symbol/date request envelopes"
        )

    return rows


def collect_existing_paths_from_json(
    repo: Path,
    obj: Any,
) -> list[Path]:
    out = []

    def visit(value: Any):
        if isinstance(value, Mapping):
            for child in value.values():
                visit(child)
        elif isinstance(value, (list, tuple)):
            for child in value:
                visit(child)
        elif isinstance(value, str):
            text = value.strip()

            if not text:
                return

            raw = Path(text)

            candidates = []

            if raw.is_absolute():
                candidates.append(raw)
            else:
                candidates.append(repo / raw)

            # Windows absolute paths parsed on a non-Windows host are not
            # relevant at package-build time; this function executes in repo
            # on Windows where Path.is_absolute() handles them correctly.
            for path in candidates:
                try:
                    if path.is_file():
                        out.append(path.resolve())
                except Exception:
                    pass

    visit(obj)

    deduped = []
    seen = set()

    for path in out:
        key = str(path).lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(path)

    return deduped


def manifest_path_candidates(
    repo: Path,
    root: Path,
) -> list[Path]:
    if not root.is_dir():
        return []

    out = []

    for path in sorted(root.rglob("*.json")):
        try:
            obj = read_json(path)
        except Exception:
            continue

        out.extend(
            collect_existing_paths_from_json(
                repo,
                obj,
            )
        )

    deduped = []
    seen = set()

    for path in out:
        key = str(path).lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(path)

    return deduped


def score_universe_path(path: Path) -> int:
    low = str(path).lower()
    score = 0

    for term, points in (
        ("v1120", 40),
        ("option", 8),
        ("chain", 8),
        ("contract", 6),
        ("accepted", 4),
        ("current", 2),
    ):
        if term in low:
            score += points

    if path.suffix.lower() in {".jsonl", ".ndjson"}:
        score += 8
    elif path.suffix.lower() == ".csv":
        score += 4
    else:
        score -= 100

    for bad in (
        "profile",
        "summary",
        "manifest",
        "result",
        "request",
        "envelope",
        "forecast",
        "opportunity",
    ):
        if bad in low:
            score -= 12

    return score


def validate_universe_source(
    path: Path,
) -> dict[str, Any] | None:
    if path.suffix.lower() not in {
        ".jsonl",
        ".ndjson",
        ".csv",
    }:
        return None

    count = 0
    symbols = set()
    rights = Counter()
    decision_dates = set()
    spot_nonnull = 0
    delta_nonnull = 0
    expiration_nonnull = 0
    strike_nonnull = 0

    try:
        for row in table_rows(path):
            count += 1
            symbol = row_symbol(row)
            if symbol:
                symbols.add(symbol)

            right = row_right(row)
            if right:
                rights[right] += 1

            decision = row_decision_date(row)
            if decision:
                decision_dates.add(decision)

            if row_spot(row) is not None:
                spot_nonnull += 1
            if row_delta(row) is not None:
                delta_nonnull += 1
            if row_expiration(row):
                expiration_nonnull += 1
            if row_strike(row) is not None:
                strike_nonnull += 1

            if count > EXPECTED_UNIVERSE_COUNT:
                return None

    except Exception:
        return None

    if count != EXPECTED_UNIVERSE_COUNT:
        return None

    if len(symbols) != EXPECTED_REQUEST_COUNT:
        return None

    if rights.get("call") != EXPECTED_UNIVERSE_COUNT // 2:
        return None

    if rights.get("put") != EXPECTED_UNIVERSE_COUNT // 2:
        return None

    if DECISION_DATE not in decision_dates:
        return None

    if min(
        spot_nonnull,
        delta_nonnull,
        expiration_nonnull,
        strike_nonnull,
    ) != EXPECTED_UNIVERSE_COUNT:
        return None

    return {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "row_count": count,
        "symbol_count": len(symbols),
        "right_counts": dict(sorted(rights.items())),
        "decision_dates": sorted(decision_dates),
        "spot_nonnull_count": spot_nonnull,
        "delta_nonnull_count": delta_nonnull,
    }


def discover_universe(
    repo: Path,
) -> tuple[Path, dict[str, Any], list[str]]:
    candidates = []

    for root_rel in (
        V1421_ROOT_REL,
        V1422_ROOT_REL,
    ):
        candidates.extend(
            manifest_path_candidates(
                repo,
                repo / root_rel,
            )
        )

    # Narrow fallback: only filenames explicitly carrying v1120.
    artifacts = repo / "artifacts"

    if artifacts.is_dir():
        for path in artifacts.rglob("*v1120*"):
            if path.is_file():
                candidates.append(
                    path.resolve()
                )

    deduped = []
    seen = set()

    for path in candidates:
        key = str(path).lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(path)

    ranked = sorted(
        deduped,
        key=lambda p: (
            -score_universe_path(p),
            len(str(p)),
            str(p).lower(),
        ),
    )

    attempts = []

    for path in ranked:
        if score_universe_path(path) < 0:
            continue

        attempts.append(
            str(path)
        )

        validation = validate_universe_source(
            path
        )

        if validation is not None:
            return path, validation, attempts

    raise RuntimeError(
        "unable to resolve exact full v1120 168,416-contract universe; "
        "attempted=" + "; ".join(attempts[:20])
    )


def universe_symbol_profile(
    path: Path,
) -> dict[str, dict[str, Any]]:
    profile = defaultdict(
        lambda: {
            "contract_count": 0,
            "rights": Counter(),
            "expirations": set(),
        }
    )

    total = 0

    for row in table_rows(path):
        total += 1
        symbol = row_symbol(row)

        if not symbol:
            raise RuntimeError(
                "full universe row missing symbol"
            )

        rec = profile[symbol]
        rec["contract_count"] += 1
        rec["rights"][row_right(row)] += 1
        rec["expirations"].add(
            row_expiration(row)
        )

    if total != EXPECTED_UNIVERSE_COUNT:
        raise RuntimeError(
            f"full universe row count changed: {total}"
        )

    return {
        symbol: {
            "contract_count":
                rec["contract_count"],
            "right_counts":
                dict(sorted(rec["rights"].items())),
            "expiration_count":
                len({
                    x
                    for x in rec["expirations"]
                    if x
                }),
        }
        for symbol, rec in profile.items()
    }


def select_canary_request(
    envelopes: list[dict[str, Any]],
    profile: dict[str, dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    request_by_symbol = {
        row_symbol(envelope): envelope
        for envelope in envelopes
    }

    missing = sorted(
        set(request_by_symbol)
        - set(profile)
    )

    extra = sorted(
        set(profile)
        - set(request_by_symbol)
    )

    if missing or extra:
        raise RuntimeError(
            "request/universe symbol mismatch: "
            f"missing={missing}; extra={extra}"
        )

    counts = [
        profile[symbol]["contract_count"]
        for symbol in sorted(request_by_symbol)
    ]

    median = statistics.median(counts)

    selected_symbol = min(
        request_by_symbol,
        key=lambda symbol: (
            abs(
                profile[symbol]["contract_count"]
                - median
            ),
            symbol,
        ),
    )

    selection = {
        "policy":
            "CLOSEST_TO_MEDIAN_FULL_V1120_CONTRACT_COUNT_THEN_SYMBOL",
        "median_contract_count":
            median,
        "selected_symbol":
            selected_symbol,
        "selected_contract_count":
            profile[selected_symbol]["contract_count"],
        "selected_expiration_count":
            profile[selected_symbol]["expiration_count"],
        "selected_right_counts":
            profile[selected_symbol]["right_counts"],
    }

    return request_by_symbol[selected_symbol], selection


def rows_for_symbol(
    path: Path,
    symbol: str,
) -> list[dict[str, Any]]:
    out = []

    for row in table_rows(path):
        if row_symbol(row) == symbol:
            out.append(row)

    return out


def score_forecast_path(path: Path) -> int:
    low = str(path).lower()
    score = 0

    if path.suffix.lower() in {".jsonl", ".ndjson"}:
        score += 8
    elif path.suffix.lower() == ".csv":
        score += 4
    else:
        return -1000

    for term, points in (
        ("forecast", 25),
        ("current", 6),
        ("v1403", 10),
        ("965", 3),
    ):
        if term in low:
            score += points

    for bad in (
        "opportunity",
        "physical",
        "construction",
        "request",
        "envelope",
        "calibration",
    ):
        if bad in low:
            score -= 15

    return score


def forecast_rows_from_path(
    path: Path,
    symbol: str,
) -> list[dict[str, Any]] | None:
    rows = []

    try:
        for row in table_rows(path):
            if row_symbol(row) != symbol:
                continue

            if row_decision_date(row) != DECISION_DATE:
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

            move = numeric_leaf(
                row,
                "expected_absolute_move",
            )

            if move is None:
                continue

            rows.append(
                (horizon, row)
            )

    except Exception:
        return None

    by_horizon = {}

    for horizon, row in rows:
        if horizon in by_horizon:
            return None
        by_horizon[horizon] = row

    if tuple(sorted(by_horizon)) != EXPECTED_HORIZONS:
        return None

    return [
        by_horizon[horizon]
        for horizon in EXPECTED_HORIZONS
    ]


def discover_forecast(
    repo: Path,
    envelope: dict[str, Any],
    symbol: str,
) -> tuple[Path, list[dict[str, Any]], list[str]]:
    candidates = []

    # First use exact file references already embedded in the accepted request
    # envelope if they are concrete local paths.
    candidates.extend(
        collect_existing_paths_from_json(
            repo,
            envelope,
        )
    )

    # Then use workflow/current provenance and current-run forecast filenames.
    workflow = repo / "workflow" / "current"

    if workflow.is_dir():
        for path in workflow.glob("*.json"):
            try:
                candidates.extend(
                    collect_existing_paths_from_json(
                        repo,
                        read_json(path),
                    )
                )
            except Exception:
                pass

    current_run = repo / "artifacts" / "current_run"

    if current_run.is_dir():
        for pattern in (
            "*forecast*.jsonl",
            "*forecast*.csv",
        ):
            candidates.extend(
                path.resolve()
                for path in current_run.rglob(pattern)
                if path.is_file()
            )

    deduped = []
    seen = set()

    for path in candidates:
        key = str(path).lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(path)

    ranked = sorted(
        deduped,
        key=lambda p: (
            -score_forecast_path(p),
            len(str(p)),
            str(p).lower(),
        ),
    )

    attempts = []

    for path in ranked:
        if score_forecast_path(path) < 0:
            continue

        attempts.append(
            str(path)
        )

        rows = forecast_rows_from_path(
            path,
            symbol,
        )

        if rows is not None:
            return path, rows, attempts

    raise RuntimeError(
        "unable to resolve exact five-row current Forecast bundle "
        f"for {symbol} {DECISION_DATE}; attempted="
        + "; ".join(attempts[:30])
    )


def candidate_key_sequence(
    candidates: list[dict[str, Any]],
) -> list[str]:
    return [
        str(candidate["candidate_key"])
        for candidate in candidates
    ]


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

    v1439_path = repo / V1439_RESULT_REL
    envelopes_path = repo / ENVELOPES_REL
    generator_path = repo / GENERATOR_REL
    adapter_path = repo / ADAPTER_REL
    registry_path = repo / REGISTRY_REL

    for label, path in (
        ("v1439 frozen-grammar closure", v1439_path),
        ("v1413 request envelopes", envelopes_path),
        ("bounded candidate generator", generator_path),
        ("frozen validator adapter", adapter_path),
        ("topology registry", registry_path),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    v1439 = read_json(v1439_path)

    blockers = []

    expected_v1439 = {
        "is_ready": True,
        "decision":
            "DIAGONAL_DISTINCT_STRIKE_FROZEN_GRAMMAR_"
            "RECONCILED_DOCUMENTED_COMPLETE_ACCEPTED",
        "reconciliation_status":
            "COMPLETE_ACCEPTED",
        "construction_search_rebuild_overall_status":
            "ACTIVE_UPDATE",
        "post_reconciliation_candidate_count": 512,
        "post_reconciliation_valid_count": 512,
        "post_reconciliation_invalid_count": 0,
        "all_16_operators_full_frozen_parity": True,
        "generated_equal_strike_diagonal_count": 0,
        "frozen_v1546_validator_binding": True,
        "validator_binding_status": "COMPLETE_ACCEPTED",
        "one_request_current_date_canary_authorized": True,
        "live_193_request_generation_authorized": False,
        "construction_layer_close_authorized": False,
        "execution_fill_advance_authorized": False,
    }

    for key, expected in expected_v1439.items():
        if v1439.get(key) != expected:
            blockers.append(
                f"v1439_{key}_mismatch:"
                f"{v1439.get(key)}!={expected}"
            )

    if blockers:
        raise RuntimeError(
            "v1440 preflight blocked: "
            + "; ".join(blockers)
        )

    envelopes = read_envelopes(
        envelopes_path
    )

    universe_path, universe_validation, universe_attempts = (
        discover_universe(
            repo
        )
    )

    profile = universe_symbol_profile(
        universe_path
    )

    if len(profile) != EXPECTED_REQUEST_COUNT:
        raise RuntimeError(
            f"universe profile symbol count "
            f"{len(profile)} != {EXPECTED_REQUEST_COUNT}"
        )

    envelope, selection = select_canary_request(
        envelopes,
        profile,
    )

    symbol = selection["selected_symbol"]

    contracts = rows_for_symbol(
        universe_path,
        symbol,
    )

    if len(contracts) != selection["selected_contract_count"]:
        raise RuntimeError(
            "selected symbol contract extraction count mismatch"
        )

    forecast_path, forecast_rows, forecast_attempts = (
        discover_forecast(
            repo,
            envelope,
            symbol,
        )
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

    gv = tuple(
        generator.validate_core_contract()
    )
    av = tuple(
        adapter.validate_adapter_contract()
    )
    rv = tuple(
        registry.validate_registry()
    )

    if gv or av or rv:
        raise RuntimeError(
            "prospective/frozen binding self-validation blocked: "
            f"generator={gv}; adapter={av}; registry={rv}"
        )

    pools = generator.build_bounded_contract_pools(
        contracts,
        symbol=symbol,
        decision_date=DECISION_DATE,
        forecast_bundle=forecast_rows,
    )

    budget_1 = generator.GenerationBudget(
        global_remaining=MAX_CANDIDATES_GLOBAL
    )

    candidates_1 = list(
        generator.generate_bounded_candidates(
            request_id=f"{symbol}|{DECISION_DATE}",
            symbol=symbol,
            decision_date=DECISION_DATE,
            raw_contracts=contracts,
            forecast_bundle=forecast_rows,
            budget=budget_1,
        )
    )

    # Exact deterministic replay over the same one request. This is not a
    # second distinct request and does not broaden canary scope.
    budget_2 = generator.GenerationBudget(
        global_remaining=MAX_CANDIDATES_GLOBAL
    )

    candidates_2 = list(
        generator.generate_bounded_candidates(
            request_id=f"{symbol}|{DECISION_DATE}",
            symbol=symbol,
            decision_date=DECISION_DATE,
            raw_contracts=contracts,
            forecast_bundle=forecast_rows,
            budget=budget_2,
        )
    )

    canary_blockers = []

    if not candidates_1:
        canary_blockers.append(
            "live_canary_candidate_count_zero"
        )

    if len(candidates_1) > MAX_CANDIDATES_PER_REQUEST:
        canary_blockers.append(
            f"request_candidate_cap_exceeded:"
            f"{len(candidates_1)}>{MAX_CANDIDATES_PER_REQUEST}"
        )

    if candidate_key_sequence(candidates_1) != candidate_key_sequence(
        candidates_2
    ):
        canary_blockers.append(
            "deterministic_replay_candidate_key_sequence_mismatch"
        )

    by_operator = Counter(
        candidate["operator_id"]
        for candidate in candidates_1
    )

    if any(
        count > MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST
        for count in by_operator.values()
    ):
        canary_blockers.append(
            "operator_candidate_cap_exceeded"
        )

    candidate_keys = candidate_key_sequence(
        candidates_1
    )

    duplicate_candidate_key_count = (
        len(candidate_keys)
        - len(set(candidate_keys))
    )

    if duplicate_candidate_key_count:
        canary_blockers.append(
            f"duplicate_candidate_key_count:"
            f"{duplicate_candidate_key_count}"
        )

    if len(pools["expiry_dtes"]) > MAX_UNIQUE_EXPIRIES_PER_REQUEST:
        canary_blockers.append(
            "expiry_pool_cap_exceeded"
        )

    if len(
        pools["ordered_expiry_pairs"]
    ) > MAX_ORDERED_EXPIRY_PAIRS_PER_REQUEST:
        canary_blockers.append(
            "ordered_expiry_pair_cap_exceeded"
        )

    max_strike_pool_size = max(
        (
            len(pool)
            for pool in pools["strike_pools"].values()
        ),
        default=0,
    )

    if max_strike_pool_size > MAX_STRIKES_PER_RIGHT_PER_EXPIRY:
        canary_blockers.append(
            f"strike_pool_cap_exceeded:"
            f"{max_strike_pool_size}"
        )

    equal_strike_diagonal_count = 0

    for candidate in candidates_1:
        if candidate["operator_id"] not in {
            "call_diagonal",
            "put_diagonal",
        }:
            continue

        legs = candidate["legs"]

        if float(legs[0]["strike"]) == float(legs[1]["strike"]):
            equal_strike_diagonal_count += 1

    if equal_strike_diagonal_count:
        canary_blockers.append(
            f"equal_strike_diagonal_count:"
            f"{equal_strike_diagonal_count}"
        )

    validation_rows = []
    validation_exceptions = []

    for idx, candidate in enumerate(candidates_1):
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
        canary_blockers.append(
            f"frozen_validation_exception_count:"
            f"{len(validation_exceptions)}"
        )

    if len(validation_rows) != len(candidates_1):
        canary_blockers.append(
            "frozen_validation_result_count_mismatch"
        )

    if invalid_count:
        canary_blockers.append(
            f"frozen_invalid_candidate_count:"
            f"{invalid_count}"
        )

    if valid_count != len(candidates_1):
        canary_blockers.append(
            f"frozen_valid_count:"
            f"{valid_count}!={len(candidates_1)}"
        )

    frozen_input_calls = sum(
        row["input_validator_invoked"]
        for row in validation_rows
    )
    frozen_generator_calls = sum(
        row["frozen_generator_invoked"]
        for row in validation_rows
    )

    if frozen_input_calls != len(candidates_1):
        canary_blockers.append(
            "frozen_input_validator_not_invoked_for_every_candidate"
        )

    if frozen_generator_calls != len(candidates_1):
        canary_blockers.append(
            "frozen_family_generator_not_invoked_for_every_candidate"
        )

    by_operator_valid = Counter(
        row["operator_id"]
        for row in validation_rows
        if row["is_valid"]
    )
    by_operator_invalid = Counter(
        row["operator_id"]
        for row in validation_rows
        if not row["is_valid"]
    )

    # Candidate payload must remain pre-valuation.
    nonnull_economic_score_count = sum(
        candidate.get("economic_score") is not None
        for candidate in candidates_1
    )

    nonnull_historical_expectancy_count = sum(
        candidate.get("historical_expectancy_score") is not None
        for candidate in candidates_1
    )

    if nonnull_economic_score_count:
        canary_blockers.append(
            f"economic_score_present_prevaluation:"
            f"{nonnull_economic_score_count}"
        )

    if nonnull_historical_expectancy_count:
        canary_blockers.append(
            "historical_expectancy_score_present:"
            f"{nonnull_historical_expectancy_count}"
        )

    ready = not canary_blockers

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    candidates_path = (
        out_dir
        / "one_request_current_date_candidates_v1440.jsonl"
    )

    with candidates_path.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as fh:
        for candidate in candidates_1:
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
        / "one_request_current_date_frozen_validation_v1440.jsonl"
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

    forecast_snapshot_path = (
        out_dir
        / "one_request_forecast_bundle_v1440.json"
    )
    write_json(
        forecast_snapshot_path,
        {
            "symbol": symbol,
            "decision_date": DECISION_DATE,
            "source_path": str(forecast_path.resolve()),
            "source_sha256": sha256_file(forecast_path),
            "rows": forecast_rows,
        },
    )

    envelope_snapshot_path = (
        out_dir
        / "one_request_envelope_v1440.json"
    )
    write_json(
        envelope_snapshot_path,
        envelope,
    )

    result = {
        "artifact_type":
            "signalforge_one_request_current_date_bounded_construction_canary_result",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY_ACCEPTED"
            if ready
            else "ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY_BLOCKED"
        ),
        "decision_date":
            DECISION_DATE,
        "disk_governance": {
            "free_gib": round(free_gib, 6),
            "reserve_gib": RESERVE_GIB,
            "post_reserve_free_gib":
                round(post_reserve_free_gib, 6),
            "hard_floor_gib":
                HARD_FREE_FLOOR_GIB,
        },
        "request_population": {
            "accepted_request_count":
                len(envelopes),
            "request_unit":
                "SYMBOL_DECISION_DATE",
            "canary_request_count":
                1,
            "selection":
                selection,
            "selected_request_id":
                first_scalar(
                    envelope,
                    (
                        "request_id",
                        "construction_request_id",
                        "search_request_id",
                    ),
                )
                or f"{symbol}|{DECISION_DATE}",
            "envelope_path":
                str(envelopes_path.resolve()),
            "envelope_sha256":
                sha256_file(envelopes_path),
            "envelope_snapshot":
                str(envelope_snapshot_path.resolve()),
            "envelope_snapshot_sha256":
                sha256_file(envelope_snapshot_path),
        },
        "option_universe": {
            "authority":
                "FULL_V1120_168416_CONTRACT_UNIVERSE",
            **universe_validation,
            "selected_symbol_contract_count":
                len(contracts),
            "selected_symbol_expiration_count":
                selection["selected_expiration_count"],
            "selected_symbol_right_counts":
                selection["selected_right_counts"],
            "discovery_attempt_count":
                len(universe_attempts),
        },
        "forecast_binding": {
            "source_path":
                str(forecast_path.resolve()),
            "source_sha256":
                sha256_file(forecast_path),
            "horizons":
                [
                    int(
                        first_scalar(
                            row,
                            (
                                "horizon_days",
                                "horizon",
                            ),
                        )
                    )
                    for row in forecast_rows
                ],
            "expected_absolute_moves":
                [
                    numeric_leaf(
                        row,
                        "expected_absolute_move",
                    )
                    for row in forecast_rows
                ],
            "forecast_row_count":
                len(forecast_rows),
            "discovery_attempt_count":
                len(forecast_attempts),
            "snapshot":
                str(forecast_snapshot_path.resolve()),
            "snapshot_sha256":
                sha256_file(forecast_snapshot_path),
        },
        "bounded_pool": {
            "selected_expiry_dtes":
                list(pools["expiry_dtes"]),
            "selected_expiry_count":
                len(pools["expiry_dtes"]),
            "ordered_expiry_pairs":
                [
                    list(pair)
                    for pair in pools["ordered_expiry_pairs"]
                ],
            "ordered_expiry_pair_count":
                len(pools["ordered_expiry_pairs"]),
            "bounded_contract_reference_count":
                pools["bounded_contract_reference_count"],
            "max_strike_pool_size":
                max_strike_pool_size,
        },
        "candidate_generation": {
            "candidate_count":
                len(candidates_1),
            "operator_coverage_count":
                len(by_operator),
            "operator_candidate_counts":
                dict(sorted(by_operator.items())),
            "max_operator_candidate_count":
                max(by_operator.values())
                if by_operator
                else 0,
            "duplicate_candidate_key_count":
                duplicate_candidate_key_count,
            "equal_strike_diagonal_count":
                equal_strike_diagonal_count,
            "deterministic_replay":
                candidate_key_sequence(candidates_1)
                == candidate_key_sequence(candidates_2),
            "remaining_global_budget_first_pass":
                budget_1.global_remaining,
            "remaining_global_budget_replay":
                budget_2.global_remaining,
            "candidate_jsonl":
                str(candidates_path.resolve()),
            "candidate_jsonl_sha256":
                sha256_file(candidates_path),
        },
        "frozen_validation": {
            "validator_binding":
                "COMPLETE_ACCEPTED_V1439",
            "validation_result_count":
                len(validation_rows),
            "validation_exception_count":
                len(validation_exceptions),
            "valid_count":
                valid_count,
            "invalid_count":
                invalid_count,
            "parity_fraction":
                (
                    valid_count / len(candidates_1)
                    if candidates_1
                    else 0.0
                ),
            "frozen_input_validator_invoked_count":
                frozen_input_calls,
            "frozen_family_generator_invoked_count":
                frozen_generator_calls,
            "by_operator_valid":
                dict(sorted(by_operator_valid.items())),
            "by_operator_invalid":
                dict(sorted(by_operator_invalid.items())),
            "validation_jsonl":
                str(validation_path.resolve()),
            "validation_jsonl_sha256":
                sha256_file(validation_path),
        },
        "governance": {
            "forecast_role":
                "QUANTITATIVE_SEARCH_AUTHORITY",
            "opportunity_context_present_in_request_envelope":
                any(
                    "opportunity" in str(key).lower()
                    for key in envelope.keys()
                ),
            "opportunity_consumed_by_generator":
                False,
            "opportunity_adapter_pending":
                True,
            "strategy_family_eligibility_authority":
                False,
            "historical_expectancy_search_input":
                False,
            "old_stage04_strategy_mapping_used":
                False,
            "full_cartesian_materialization":
                False,
            "live_current_universe_used":
                True,
            "live_distinct_request_count_generated":
                1,
            "live_193_request_generation":
                False,
            "final_economic_ranking":
                False,
            "forecast_conditioned_valuation_started":
                False,
            "execution_fill_advance":
                False,
            "source_mutation":
                False,
            "workflow_mutation":
                False,
        },
        "blocker_count":
            len(canary_blockers),
        "blockers":
            canary_blockers,
        "next_gate": (
            "DOCUMENT_ONE_REQUEST_CURRENT_DATE_CANARY_COMPLETE_ACCEPTED"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1440_CANARY_BLOCKERS"
        ),
    }

    result_path = (
        out_dir
        / "one_request_current_date_bounded_construction_canary_result_v1440.json"
    )
    write_json(
        result_path,
        result,
    )

    print(
        "--- One-request current-date bounded Construction canary "
        "v1.0.440 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"decision_date:                    {DECISION_DATE}")
    print(
        f"accepted_request_count:           "
        f"{len(envelopes)}"
    )
    print("canary_request_count:             1")
    print(
        f"selection_policy:                 "
        f"{selection['policy']}"
    )
    print(
        f"median_contract_count:            "
        f"{selection['median_contract_count']}"
    )
    print(
        f"selected_symbol:                  "
        f"{symbol}"
    )
    print(
        f"selected_symbol_contract_count:   "
        f"{len(contracts)}"
    )
    print(
        f"selected_symbol_expiration_count: "
        f"{selection['selected_expiration_count']}"
    )
    print(
        f"selected_symbol_right_counts:     "
        f"{selection['selected_right_counts']}"
    )
    print(
        f"full_universe_path:               "
        f"{universe_path}"
    )
    print(
        f"full_universe_contract_count:     "
        f"{universe_validation['row_count']}"
    )
    print(
        f"full_universe_symbol_count:       "
        f"{universe_validation['symbol_count']}"
    )
    print(
        f"forecast_source_path:             "
        f"{forecast_path}"
    )
    print(
        f"forecast_horizons:                "
        f"{EXPECTED_HORIZONS}"
    )
    print(
        f"selected_expiry_dtes:             "
        f"{list(pools['expiry_dtes'])}"
    )
    print(
        f"ordered_expiry_pair_count:        "
        f"{len(pools['ordered_expiry_pairs'])}"
    )
    print(
        f"bounded_contract_reference_count: "
        f"{pools['bounded_contract_reference_count']}"
    )
    print(
        f"max_strike_pool_size:             "
        f"{max_strike_pool_size}"
    )
    print(
        f"candidate_count:                  "
        f"{len(candidates_1)}"
    )
    print(
        f"operator_coverage_count:          "
        f"{len(by_operator)}"
    )
    print(
        f"max_operator_candidate_count:     "
        f"{max(by_operator.values()) if by_operator else 0}"
    )
    print(
        f"duplicate_candidate_key_count:    "
        f"{duplicate_candidate_key_count}"
    )
    print(
        f"equal_strike_diagonal_count:      "
        f"{equal_strike_diagonal_count}"
    )
    print(
        "deterministic_replay:             "
        f"{candidate_key_sequence(candidates_1) == candidate_key_sequence(candidates_2)}"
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
        f"{(valid_count / len(candidates_1) if candidates_1 else 0.0):.6f}"
    )
    print(
        f"frozen_input_validator_invoked_count:"
        f"{frozen_input_calls}"
    )
    print(
        f"frozen_family_generator_invoked_count:"
        f"{frozen_generator_calls}"
    )

    print()
    print("--- live canary candidates by operator ---")
    for op, count in sorted(by_operator.items()):
        print(
            f"{op}: total={count} "
            f"valid={by_operator_valid.get(op, 0)} "
            f"invalid={by_operator_invalid.get(op, 0)}"
        )

    print()
    print("--- governance ---")
    print("strategy_family_eligibility_authority:False")
    print("historical_expectancy_search_input:False")
    print("old_stage04_strategy_mapping_used:False")
    print("full_cartesian_materialization:   False")
    print("live_current_universe_used:       True")
    print("live_distinct_request_count_generated:1")
    print("live_193_request_generation:      False")
    print("opportunity_consumed_by_generator:False")
    print("opportunity_adapter_pending:      True")
    print("final_economic_ranking:           False")
    print("forecast_conditioned_valuation_started:False")
    print("execution_fill_advance:           False")
    print("source_mutation:                  False")
    print("workflow_mutation:                False")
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
        f"{len(canary_blockers)}"
    )

    for blocker in canary_blockers:
        print(f"  BLOCKER: {blocker}")

    print(
        f"candidates:                        "
        f"{candidates_path}"
    )
    print(
        f"validation:                        "
        f"{validation_path}"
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
