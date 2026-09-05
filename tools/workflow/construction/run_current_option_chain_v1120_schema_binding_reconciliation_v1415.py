
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any

VERSION = "1.0.415"

V1414_REL = Path(
    "artifacts/current_run/"
    "06_bind_current_option_contract_universe_v1414/"
    "current_option_contract_universe_binding_v1414.json"
)

V1414_DISCOVERY_REL = Path(
    "artifacts/current_run/"
    "06_bind_current_option_contract_universe_v1414/"
    "current_option_contract_universe_discovery_v1414.json"
)

V1413_REL = Path(
    "artifacts/current_run/"
    "06_materialize_193_construction_search_request_envelopes_v1413/"
    "materialize_193_construction_search_request_envelopes_result_v1413.json"
)

CHAIN_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)

CHAIN_DIR_REL = Path(
    "artifacts/current_run/04_current_option_chain"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "06_current_option_chain_v1120_schema_binding_reconciliation_v1415"
)

DECISION_DATE = "2026-08-27"
EXPECTED_REQUEST_SYMBOLS = 193
EXPECTED_CONTRACTS = 104_940
MAX_DEPTH = 12
MAX_PATHS_PER_KIND = 30
MAX_COMBINATIONS = 50_000

ALIASES = {
    "symbol": {
        "symbol",
        "underlying",
        "underlying_symbol",
        "ticker",
        "root",
    },
    "decision_date": {
        "decision_date",
        "date",
        "quote_date",
        "as_of_date",
        "trade_date",
        "observation_date",
    },
    "expiration": {
        "expiration",
        "expiration_date",
        "expiry",
        "expiry_date",
        "exp",
    },
    "right": {
        "right",
        "option_type",
        "put_call",
        "call_put",
        "cp",
        "side",
    },
    "strike": {
        "strike",
        "strike_price",
    },
}

CAPABILITY_ALIASES = {
    "bid": {"bid", "bid_price"},
    "ask": {"ask", "ask_price"},
    "mid": {"mid", "mark", "mid_price", "mark_price"},
    "iv": {"iv", "implied_volatility", "implied_vol"},
    "delta": {"delta"},
    "gamma": {"gamma"},
    "theta": {"theta"},
    "vega": {"vega"},
    "open_interest": {"open_interest", "oi"},
    "volume": {"volume"},
}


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


def snapshot(path: Path) -> dict[str, Any]:
    return {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "size_bytes": path.stat().st_size,
        "mtime_ns": path.stat().st_mtime_ns,
    }


def get_by_dotted(obj: Any, dotted: str) -> Any:
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def collect_scalar_paths(
    obj: Any,
    prefix: tuple[str, ...] = (),
    depth: int = 0,
) -> dict[str, Any]:
    out = {}

    if depth > MAX_DEPTH:
        return out

    if not isinstance(obj, dict):
        return out

    for key, value in obj.items():
        path = prefix + (str(key),)

        if isinstance(value, dict):
            out.update(
                collect_scalar_paths(
                    value,
                    path,
                    depth + 1,
                )
            )
        elif not isinstance(value, (list, tuple)):
            out[".".join(path)] = value

    return out


def leaf(path: str) -> str:
    return path.split(".")[-1].lower()


def normalize_symbol(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().upper()
    return text or None


def normalize_date(value: Any) -> str | None:
    if value is None:
        return None

    text = str(value).strip()

    # ISO date.
    if len(text) >= 10:
        candidate = text[:10]
        try:
            return date.fromisoformat(candidate).isoformat()
        except Exception:
            pass

    # Compact YYYYMMDD.
    if re.fullmatch(r"\d{8}", text):
        try:
            return date(
                int(text[:4]),
                int(text[4:6]),
                int(text[6:8]),
            ).isoformat()
        except Exception:
            pass

    return None


def normalize_right(value: Any) -> str | None:
    if value is None:
        return None

    text = str(value).strip().lower()

    mapping = {
        "c": "call",
        "call": "call",
        "calls": "call",
        "p": "put",
        "put": "put",
        "puts": "put",
    }

    return mapping.get(text)


def normalize_strike(value: Any) -> float | None:
    if value is None:
        return None

    try:
        strike = float(value)
    except Exception:
        return None

    if not (strike > 0):
        return None

    return strike


def canonical_contract_id(
    symbol: str,
    expiration: str,
    right: str,
    strike: float,
) -> str:
    return f"{symbol}|{expiration}|{right}|{strike:.8f}"


def load_rows(path: Path) -> list[dict[str, Any]]:
    rows = []

    with path.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line_number, line in enumerate(fh, 1):
            raw = line.strip()
            if not raw:
                continue

            row = json.loads(raw)

            if not isinstance(row, dict):
                raise RuntimeError(
                    f"non-object JSONL row at line {line_number}"
                )

            rows.append(row)

    return rows


def read_request_symbols(path: Path) -> set[str]:
    symbols = set()

    with path.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line in fh:
            raw = line.strip()
            if not raw:
                continue

            row = json.loads(raw)
            identity = row.get("identity") or {}

            symbol = normalize_symbol(identity.get("symbol"))
            if symbol:
                symbols.add(symbol)

    return symbols


def profile_path(
    rows: list[dict[str, Any]],
    path: str,
    kind: str,
    request_symbols: set[str],
) -> dict[str, Any]:
    values = []

    for row in rows:
        raw = get_by_dotted(row, path)

        if kind == "symbol":
            value = normalize_symbol(raw)
        elif kind in ("decision_date", "expiration"):
            value = normalize_date(raw)
        elif kind == "right":
            value = normalize_right(raw)
        elif kind == "strike":
            value = normalize_strike(raw)
        else:
            raise ValueError(kind)

        values.append(value)

    nonnull = [v for v in values if v is not None]
    counts = Counter(nonnull)

    result = {
        "path": path,
        "kind": kind,
        "nonnull_count": len(nonnull),
        "null_count": len(values) - len(nonnull),
        "unique_count": len(set(nonnull)),
        "top_values": [
            {"value": value, "count": count}
            for value, count in counts.most_common(25)
        ],
    }

    if kind == "symbol":
        symbols = set(nonnull)
        result["request_symbol_coverage_count"] = len(
            symbols & request_symbols
        )
        result["request_symbol_missing_count"] = len(
            request_symbols - symbols
        )
        result["request_symbol_extra_count"] = len(
            symbols - request_symbols
        )

    return result


def viable_paths(
    profiles: list[dict[str, Any]],
    kind: str,
) -> list[str]:
    out = []

    for rec in profiles:
        nonnull = rec["nonnull_count"]

        if kind == "symbol":
            if (
                nonnull > 0
                and rec["request_symbol_coverage_count"] > 0
            ):
                out.append(rec["path"])

        elif kind == "decision_date":
            values = {
                item["value"]
                for item in rec["top_values"]
            }
            if (
                nonnull > 0
                and DECISION_DATE in values
            ):
                out.append(rec["path"])

        elif kind == "expiration":
            if nonnull > 0 and rec["unique_count"] > 0:
                out.append(rec["path"])

        elif kind == "right":
            values = {
                item["value"]
                for item in rec["top_values"]
            }
            if nonnull > 0 and {"call", "put"} & values:
                out.append(rec["path"])

        elif kind == "strike":
            if nonnull > 0 and rec["unique_count"] > 1:
                out.append(rec["path"])

    return out[:MAX_PATHS_PER_KIND]


def discover_candidate_paths(
    rows: list[dict[str, Any]],
) -> dict[str, list[str]]:
    paths = {
        kind: set()
        for kind in ALIASES
    }

    sample_limit = min(len(rows), 1000)

    for row in rows[:sample_limit]:
        scalar = collect_scalar_paths(row)

        for path in scalar:
            name = leaf(path)

            for kind, aliases in ALIASES.items():
                if name in aliases:
                    paths[kind].add(path)

    return {
        kind: sorted(values)
        for kind, values in paths.items()
    }


def sibling_date_evidence(
    chain_dir: Path,
) -> list[dict[str, Any]]:
    evidence = []

    for path in sorted(chain_dir.glob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() not in {
            ".json",
            ".txt",
            ".md",
        }:
            continue
        if path.stat().st_size > 10 * 1024 * 1024:
            continue

        try:
            text = path.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )
        except Exception:
            continue

        if (
            "2026-08-27" not in text
            and "20260827" not in text
        ):
            continue

        lines = []

        for line_number, line in enumerate(
            text.splitlines(),
            1,
        ):
            if (
                "2026-08-27" in line
                or "20260827" in line
                or "104940" in line.replace(",", "")
            ):
                lines.append({
                    "line": line_number,
                    "text": line.strip()[:1000],
                })

        evidence.append({
            "path": str(path.resolve()),
            "sha256": sha256_file(path),
            "lines": lines[:100],
        })

    return evidence


def evaluate_binding(
    rows: list[dict[str, Any]],
    *,
    symbol_path: str,
    expiration_path: str,
    right_path: str,
    strike_path: str,
    request_symbols: set[str],
    decision_date_path: str | None,
    file_scope_date: str | None,
) -> dict[str, Any]:
    ids = set()
    duplicates = 0
    invalid = 0
    current_rows = 0
    symbols = set()
    expirations = set()
    rights = Counter()
    dtes = []

    for row in rows:
        symbol = normalize_symbol(
            get_by_dotted(row, symbol_path)
        )
        expiration = normalize_date(
            get_by_dotted(row, expiration_path)
        )
        right = normalize_right(
            get_by_dotted(row, right_path)
        )
        strike = normalize_strike(
            get_by_dotted(row, strike_path)
        )

        if decision_date_path is not None:
            decision_date = normalize_date(
                get_by_dotted(row, decision_date_path)
            )
        else:
            decision_date = file_scope_date

        if decision_date != DECISION_DATE:
            continue

        if None in (
            symbol,
            expiration,
            right,
            strike,
        ):
            invalid += 1
            continue

        current_rows += 1

        cid = canonical_contract_id(
            symbol,
            expiration,
            right,
            strike,
        )

        if cid in ids:
            duplicates += 1

        ids.add(cid)
        symbols.add(symbol)
        expirations.add(expiration)
        rights[right] += 1

        dte = (
            date.fromisoformat(expiration)
            - date.fromisoformat(DECISION_DATE)
        ).days

        dtes.append(dte)

    missing_symbols = request_symbols - symbols
    extra_symbols = symbols - request_symbols
    dtes_sorted = sorted(dtes)

    return {
        "binding": {
            "symbol_path": symbol_path,
            "decision_date_path": decision_date_path,
            "decision_date_scope":
                "ROW" if decision_date_path else "FILE_SCOPE",
            "expiration_path": expiration_path,
            "right_path": right_path,
            "strike_path": strike_path,
        },
        "current_rows": current_rows,
        "unique_contract_ids": len(ids),
        "duplicate_contract_ids": duplicates,
        "invalid_rows": invalid,
        "symbol_count": len(symbols),
        "request_symbol_coverage_count":
            len(symbols & request_symbols),
        "request_symbol_missing_count":
            len(missing_symbols),
        "request_symbol_extra_count":
            len(extra_symbols),
        "request_symbol_missing_sample":
            sorted(missing_symbols)[:50],
        "request_symbol_extra_sample":
            sorted(extra_symbols)[:50],
        "expiration_count": len(expirations),
        "right_counts": dict(rights),
        "dte_min":
            min(dtes_sorted) if dtes_sorted else None,
        "dte_median":
            (
                dtes_sorted[len(dtes_sorted) // 2]
                if dtes_sorted
                else None
            ),
        "dte_max":
            max(dtes_sorted) if dtes_sorted else None,
        "exact_104940_anchor":
            len(ids) == EXPECTED_CONTRACTS,
        "no_duplicates":
            duplicates == 0,
        "no_expired_contracts":
            bool(dtes_sorted) and min(dtes_sorted) >= 0,
    }


def capability_profiles(
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    candidates = {
        capability: set()
        for capability in CAPABILITY_ALIASES
    }

    for row in rows[:1000]:
        scalar = collect_scalar_paths(row)

        for path in scalar:
            name = leaf(path)

            for capability, aliases in CAPABILITY_ALIASES.items():
                if name in aliases:
                    candidates[capability].add(path)

    profiles = {}

    for capability, paths in candidates.items():
        recs = []

        for path in sorted(paths):
            nonnull = 0

            for row in rows:
                value = get_by_dotted(row, path)
                if value not in (
                    None,
                    "",
                    "null",
                    "None",
                ):
                    nonnull += 1

            recs.append({
                "path": path,
                "nonnull_count": nonnull,
            })

        profiles[capability] = recs

    return profiles


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1414_path = repo / V1414_REL
    v1414_discovery_path = repo / V1414_DISCOVERY_REL
    v1413_path = repo / V1413_REL
    chain_path = repo / CHAIN_REL
    chain_dir = repo / CHAIN_DIR_REL

    for label, path in (
        ("v1414 binding result", v1414_path),
        ("v1414 discovery manifest", v1414_discovery_path),
        ("v1413 request materialization", v1413_path),
        ("current option chain v1120", chain_path),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    v1414 = read_json(v1414_path)
    v1414_discovery = read_json(v1414_discovery_path)
    v1413 = read_json(v1413_path)

    blockers = []

    if v1414.get("is_ready") is not False:
        blockers.append(
            "v1414_not_blocked_as_expected"
        )

    if v1414.get("decision") != (
        "CURRENT_OPTION_CONTRACT_UNIVERSE_BINDING_BLOCKED"
    ):
        blockers.append(
            "v1414_decision_mismatch"
        )

    if v1414.get("blocker_count") != 1:
        blockers.append(
            "v1414_blocker_count_not_1:"
            + str(v1414.get("blocker_count"))
        )

    if v1414.get("blockers") != [
        "no_unique_current_contract_source_matches_stage05_104940_anchor"
    ]:
        blockers.append(
            "v1414_blocker_not_expected_single_anchor_miss"
        )

    if v1413.get("is_ready") is not True:
        blockers.append(
            "v1413_not_ready"
        )

    if v1413.get("request_count") != 193:
        blockers.append(
            "v1413_request_count_not_193"
        )

    if v1413.get(
        "option_contract_universe_bound"
    ) is not False:
        blockers.append(
            "v1413_option_universe_already_bound"
        )

    evaluations = (
        v1414_discovery
        .get("evaluations")
        or []
    )

    chain_eval = [
        rec for rec in evaluations
        if Path(
            str(rec.get("path", ""))
        ).resolve() == chain_path.resolve()
    ]

    if len(chain_eval) != 1:
        blockers.append(
            "v1414_v1120_candidate_evaluation_count_not_1:"
            + str(len(chain_eval))
        )

    if blockers:
        raise RuntimeError(
            "v1415 preflight blocked: "
            + "; ".join(blockers)
        )

    envelopes_path = Path(
        v1413["request_envelopes"]
    ).resolve()

    if not envelopes_path.is_file():
        raise RuntimeError(
            f"v1413 request envelopes missing: {envelopes_path}"
        )

    chain_before = snapshot(chain_path)
    envelopes_before = snapshot(envelopes_path)

    request_symbols = read_request_symbols(
        envelopes_path
    )

    if len(request_symbols) != EXPECTED_REQUEST_SYMBOLS:
        raise RuntimeError(
            f"expected 193 request symbols, got {len(request_symbols)}"
        )

    rows = load_rows(chain_path)

    candidate_paths = discover_candidate_paths(
        rows
    )

    profiles = {
        kind: [
            profile_path(
                rows,
                path,
                kind,
                request_symbols,
            )
            for path in paths
        ]
        for kind, paths in candidate_paths.items()
    }

    viable = {
        kind: viable_paths(
            profiles[kind],
            kind,
        )
        for kind in profiles
    }

    sibling_evidence = sibling_date_evidence(
        chain_dir
    )

    # File scope date is only allowed if row-level decision date is unavailable
    # and the current chain authority is independently date-scoped by both
    # filename and sibling/lineage evidence.
    filename_date_scoped = (
        "20260827"
        in chain_path.name
    )

    sibling_date_scoped = bool(
        sibling_evidence
    )

    allow_file_scope_date = (
        filename_date_scoped
        and sibling_date_scoped
    )

    decision_date_modes = []

    for path in viable["decision_date"]:
        decision_date_modes.append(
            ("ROW", path)
        )

    if allow_file_scope_date:
        decision_date_modes.append(
            ("FILE_SCOPE", None)
        )

    blockers = []

    for kind in (
        "symbol",
        "expiration",
        "right",
        "strike",
    ):
        if not viable[kind]:
            blockers.append(
                f"no_viable_{kind}_path"
            )

    if not decision_date_modes:
        blockers.append(
            "no_viable_decision_date_binding_or_proven_file_scope_date"
        )

    combination_count = (
        len(viable["symbol"])
        * len(viable["expiration"])
        * len(viable["right"])
        * len(viable["strike"])
        * len(decision_date_modes)
    )

    if combination_count > MAX_COMBINATIONS:
        blockers.append(
            "binding_combination_limit_exceeded:"
            + str(combination_count)
        )

    exact_bindings = []
    evaluated_bindings = []

    if not blockers:
        for (
            symbol_path,
            expiration_path,
            right_path,
            strike_path,
            decision_mode,
        ) in itertools.product(
            viable["symbol"],
            viable["expiration"],
            viable["right"],
            viable["strike"],
            decision_date_modes,
        ):
            scope, decision_path = decision_mode

            rec = evaluate_binding(
                rows,
                symbol_path=symbol_path,
                expiration_path=expiration_path,
                right_path=right_path,
                strike_path=strike_path,
                request_symbols=request_symbols,
                decision_date_path=decision_path,
                file_scope_date=(
                    DECISION_DATE
                    if scope == "FILE_SCOPE"
                    else None
                ),
            )

            evaluated_bindings.append(rec)

            if (
                rec["exact_104940_anchor"]
                and rec["no_duplicates"]
                and rec["no_expired_contracts"]
                and rec["right_counts"].get(
                    "call",
                    0,
                ) > 0
                and rec["right_counts"].get(
                    "put",
                    0,
                ) > 0
            ):
                exact_bindings.append(rec)

    if len(exact_bindings) != 1:
        blockers.append(
            "exact_v1120_binding_count_not_1:"
            + str(len(exact_bindings))
        )

    selected = (
        exact_bindings[0]
        if len(exact_bindings) == 1
        else None
    )

    capabilities = capability_profiles(
        rows
    )

    chain_after = snapshot(chain_path)
    envelopes_after = snapshot(envelopes_path)

    if chain_before != chain_after:
        blockers.append(
            "current_option_chain_changed_during_v1415"
        )

    if envelopes_before != envelopes_after:
        blockers.append(
            "request_envelopes_changed_during_v1415"
        )

    ready = not blockers

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    manifest = {
        "artifact_type":
            "signalforge_current_option_chain_v1120_schema_binding_reconciliation",
        "runtime_version":
            VERSION,
        "status":
            (
                "EXACT_BINDING_RECONCILED_READY"
                if ready
                else "BLOCKED"
            ),
        "chain_authority":
            chain_after,
        "request_envelopes":
            envelopes_after,
        "request_symbol_count":
            len(request_symbols),
        "row_count":
            len(rows),
        "candidate_paths":
            candidate_paths,
        "candidate_profiles":
            profiles,
        "viable_paths":
            viable,
        "filename_date_scoped":
            filename_date_scoped,
        "sibling_date_scoped":
            sibling_date_scoped,
        "file_scope_date_allowed":
            allow_file_scope_date,
        "sibling_date_evidence":
            sibling_evidence,
        "decision_date_modes_tested": [
            {
                "scope": scope,
                "path": path,
            }
            for scope, path in decision_date_modes
        ],
        "binding_combination_count":
            combination_count,
        "evaluated_binding_count":
            len(evaluated_bindings),
        "evaluated_bindings":
            evaluated_bindings[:1000],
        "exact_binding_count":
            len(exact_bindings),
        "exact_bindings":
            exact_bindings,
        "selected_binding":
            selected,
        "capability_profiles":
            capabilities,
        "contract_id_semantics":
            'f"{symbol}|{expiration}|{right}|{strike:.8f}"',
        "dte_semantics":
            "(expiration_date - decision_date).days",
        "v1414_failure_class":
            "FLAT_FIELD_BINDER_INCOMPATIBLE_WITH_V1120_SCHEMA",
        "construction_semantics_changed":
            False,
        "old_stage05_cartesian_workflow_authorized":
            False,
        "structure_enumeration":
            False,
        "search_caps_bound":
            False,
        "workflow_mutation":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
    }

    manifest_path = (
        out_dir
        / "current_option_chain_v1120_schema_binding_reconciliation_v1415.json"
    )

    write_json(
        manifest_path,
        manifest,
    )

    result = {
        "artifact_type":
            "signalforge_current_option_chain_v1120_schema_binding_reconciliation_result",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "CURRENT_OPTION_CHAIN_V1120_EXACT_CONTRACT_BINDING_RECONCILED_READY"
            if ready
            else "CURRENT_OPTION_CHAIN_V1120_SCHEMA_BINDING_RECONCILIATION_BLOCKED"
        ),
        "v1414_failure_class":
            "FLAT_FIELD_BINDER_INCOMPATIBLE_WITH_V1120_SCHEMA",
        "chain_rows":
            len(rows),
        "candidate_symbol_paths":
            len(candidate_paths["symbol"]),
        "candidate_decision_date_paths":
            len(candidate_paths["decision_date"]),
        "candidate_expiration_paths":
            len(candidate_paths["expiration"]),
        "candidate_right_paths":
            len(candidate_paths["right"]),
        "candidate_strike_paths":
            len(candidate_paths["strike"]),
        "viable_symbol_paths":
            len(viable["symbol"]),
        "viable_decision_date_paths":
            len(viable["decision_date"]),
        "viable_expiration_paths":
            len(viable["expiration"]),
        "viable_right_paths":
            len(viable["right"]),
        "viable_strike_paths":
            len(viable["strike"]),
        "filename_date_scoped":
            filename_date_scoped,
        "sibling_date_scoped":
            sibling_date_scoped,
        "file_scope_date_allowed":
            allow_file_scope_date,
        "tested_binding_combinations":
            len(evaluated_bindings),
        "exact_binding_count":
            len(exact_bindings),
        "selected_binding": (
            selected["binding"]
            if selected
            else None
        ),
        "contract_count": (
            selected["unique_contract_ids"]
            if selected
            else None
        ),
        "duplicate_contract_ids": (
            selected["duplicate_contract_ids"]
            if selected
            else None
        ),
        "contract_symbol_count": (
            selected["symbol_count"]
            if selected
            else None
        ),
        "request_symbol_coverage_count": (
            selected["request_symbol_coverage_count"]
            if selected
            else None
        ),
        "request_symbol_missing_count": (
            selected["request_symbol_missing_count"]
            if selected
            else None
        ),
        "request_symbol_extra_count": (
            selected["request_symbol_extra_count"]
            if selected
            else None
        ),
        "expiration_count": (
            selected["expiration_count"]
            if selected
            else None
        ),
        "right_counts": (
            selected["right_counts"]
            if selected
            else None
        ),
        "dte_min": (
            selected["dte_min"]
            if selected
            else None
        ),
        "dte_median": (
            selected["dte_median"]
            if selected
            else None
        ),
        "dte_max": (
            selected["dte_max"]
            if selected
            else None
        ),
        "contract_id_semantics":
            'f"{symbol}|{expiration}|{right}|{strike:.8f}"',
        "dte_semantics":
            "(expiration_date - decision_date).days",
        "construction_semantics_changed":
            False,
        "structure_enumeration":
            False,
        "candidate_generation":
            False,
        "search_caps_bound":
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
        "next_gate": (
            "BIND_V1120_CURRENT_OPTION_CONTRACT_UNIVERSE_WITH_EXACT_SCHEMA"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1415_BLOCKERS"
        ),
    }

    result_path = (
        out_dir
        / "current_option_chain_v1120_schema_binding_reconciliation_result_v1415.json"
    )

    write_json(
        result_path,
        result,
    )

    print(
        "--- Current option chain v1120 schema/binding reconciliation "
        "v1.0.415 ---"
    )
    print(
        f"is_ready:                         "
        f"{ready}"
    )
    print(
        f"decision:                         "
        f"{result['decision']}"
    )
    print(
        f"v1414_failure_class:              "
        f"{result['v1414_failure_class']}"
    )
    print(
        f"chain_rows:                       "
        f"{len(rows)}"
    )
    print(
        f"candidate_symbol_paths:           "
        f"{len(candidate_paths['symbol'])}"
    )
    print(
        f"candidate_decision_date_paths:    "
        f"{len(candidate_paths['decision_date'])}"
    )
    print(
        f"candidate_expiration_paths:       "
        f"{len(candidate_paths['expiration'])}"
    )
    print(
        f"candidate_right_paths:            "
        f"{len(candidate_paths['right'])}"
    )
    print(
        f"candidate_strike_paths:           "
        f"{len(candidate_paths['strike'])}"
    )
    print(
        f"viable_symbol_paths:              "
        f"{len(viable['symbol'])}"
    )
    print(
        f"viable_decision_date_paths:       "
        f"{len(viable['decision_date'])}"
    )
    print(
        f"viable_expiration_paths:          "
        f"{len(viable['expiration'])}"
    )
    print(
        f"viable_right_paths:               "
        f"{len(viable['right'])}"
    )
    print(
        f"viable_strike_paths:              "
        f"{len(viable['strike'])}"
    )
    print(
        f"filename_date_scoped:             "
        f"{filename_date_scoped}"
    )
    print(
        f"sibling_date_scoped:              "
        f"{sibling_date_scoped}"
    )
    print(
        f"file_scope_date_allowed:          "
        f"{allow_file_scope_date}"
    )
    print(
        f"tested_binding_combinations:      "
        f"{len(evaluated_bindings)}"
    )
    print(
        f"exact_binding_count:              "
        f"{len(exact_bindings)}"
    )

    if selected:
        print(
            f"selected_binding:                 "
            f"{selected['binding']}"
        )
        print(
            f"contract_count:                   "
            f"{selected['unique_contract_ids']}"
        )
        print(
            f"duplicate_contract_ids:           "
            f"{selected['duplicate_contract_ids']}"
        )
        print(
            f"contract_symbol_count:            "
            f"{selected['symbol_count']}"
        )
        print(
            f"request_symbol_coverage_count:    "
            f"{selected['request_symbol_coverage_count']}"
        )
        print(
            f"request_symbol_missing_count:     "
            f"{selected['request_symbol_missing_count']}"
        )
        print(
            f"request_symbol_extra_count:       "
            f"{selected['request_symbol_extra_count']}"
        )
        print(
            f"expiration_count:                 "
            f"{selected['expiration_count']}"
        )
        print(
            f"right_counts:                     "
            f"{selected['right_counts']}"
        )
        print(
            f"dte_min_median_max:               "
            f"{selected['dte_min']} / "
            f"{selected['dte_median']} / "
            f"{selected['dte_max']}"
        )

    print(
        'contract_id_semantics:            '
        'f"{symbol}|{expiration}|{right}|{strike:.8f}"'
    )
    print(
        "dte_semantics:                    "
        "(expiration_date - decision_date).days"
    )
    print(
        "construction_semantics_changed:   False"
    )
    print(
        "structure_enumeration:            False"
    )
    print(
        "candidate_generation:             False"
    )
    print(
        "search_caps_bound:                False"
    )
    print(
        "workflow_mutation:                False"
    )
    print(
        f"blocker_count:                     "
        f"{len(blockers)}"
    )

    if viable["symbol"]:
        print()
        print("--- viable symbol paths ---")
        for path in viable["symbol"]:
            print(f"  {path}")

    if viable["decision_date"]:
        print()
        print("--- viable decision-date paths ---")
        for path in viable["decision_date"]:
            print(f"  {path}")

    if viable["expiration"]:
        print()
        print("--- viable expiration paths ---")
        for path in viable["expiration"]:
            print(f"  {path}")

    if viable["right"]:
        print()
        print("--- viable right paths ---")
        for path in viable["right"]:
            print(f"  {path}")

    if viable["strike"]:
        print()
        print("--- viable strike paths ---")
        for path in viable["strike"]:
            print(f"  {path}")

    for blocker in blockers:
        print(
            f"  BLOCKER: {blocker}"
        )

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
