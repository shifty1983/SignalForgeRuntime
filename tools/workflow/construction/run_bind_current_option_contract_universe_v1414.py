
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, Iterable

VERSION = "1.0.414"

V1413_REL = Path(
    "artifacts/current_run/"
    "06_materialize_193_construction_search_request_envelopes_v1413/"
    "materialize_193_construction_search_request_envelopes_result_v1413.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "06_bind_current_option_contract_universe_v1414"
)

DECISION_DATE = "2026-08-27"
EXPECTED_REQUESTS = 193
PRIOR_STAGE05_CONTRACT_ANCHOR = 104_940

HARD_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0

SYMBOL_ALIASES = ("symbol", "underlying", "underlying_symbol", "ticker")
DATE_ALIASES = ("decision_date", "date", "quote_date", "as_of_date", "trade_date")
EXPIRATION_ALIASES = ("expiration", "expiration_date", "expiry", "expiry_date")
RIGHT_ALIASES = ("right", "option_type", "put_call", "call_put", "cp")
STRIKE_ALIASES = ("strike", "strike_price")

CAPABILITY_ALIASES = {
    "bid": ("bid", "bid_price"),
    "ask": ("ask", "ask_price"),
    "mid": ("mid", "mark", "mid_price", "mark_price"),
    "iv": ("iv", "implied_volatility", "implied_vol"),
    "delta": ("delta",),
    "gamma": ("gamma",),
    "theta": ("theta",),
    "vega": ("vega",),
    "open_interest": ("open_interest", "oi"),
    "volume": ("volume",),
}

DATA_EXTENSIONS = {".jsonl", ".json", ".csv", ".parquet"}
TEXT_EXTENSIONS = {".json", ".py", ".ps1", ".txt", ".md", ".yaml", ".yml"}
MAX_EVIDENCE_BYTES = 25 * 1024 * 1024
MAX_EVIDENCE_FILES = 2500
MAX_DATA_CANDIDATES = 80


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


def normalize_date(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if len(text) < 10:
        return None
    text = text[:10]
    try:
        return date.fromisoformat(text).isoformat()
    except Exception:
        return None


def normalize_symbol(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().upper()
    return text or None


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
    try:
        strike = float(value)
    except Exception:
        return None
    return strike if strike > 0 else None


def canonical_contract_id(
    symbol: str,
    expiration: str,
    right: str,
    strike: float,
) -> str:
    return f"{symbol}|{expiration}|{right}|{strike:.8f}"


def first_alias(row: dict[str, Any], aliases: tuple[str, ...]) -> str | None:
    lower = {str(k).lower(): str(k) for k in row.keys()}
    hits = [lower[a] for a in aliases if a in lower]
    hits = list(dict.fromkeys(hits))
    return hits[0] if len(hits) == 1 else None


def bind_contract_fields(row: dict[str, Any]) -> dict[str, str] | None:
    binding = {
        "symbol": first_alias(row, SYMBOL_ALIASES),
        "decision_date": first_alias(row, DATE_ALIASES),
        "expiration": first_alias(row, EXPIRATION_ALIASES),
        "right": first_alias(row, RIGHT_ALIASES),
        "strike": first_alias(row, STRIKE_ALIASES),
    }
    return binding if all(binding.values()) else None


def bind_capabilities(row: dict[str, Any]) -> dict[str, str | None]:
    lower = {str(k).lower(): str(k) for k in row.keys()}
    out = {}
    for capability, aliases in CAPABILITY_ALIASES.items():
        hits = [lower[a] for a in aliases if a in lower]
        hits = list(dict.fromkeys(hits))
        out[capability] = hits[0] if len(hits) == 1 else None
    return out


def iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line in fh:
            raw = line.strip()
            if not raw:
                continue
            try:
                row = json.loads(raw)
            except Exception:
                continue
            if isinstance(row, dict):
                yield row


def iter_csv(path: Path) -> Iterable[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh):
            if isinstance(row, dict):
                yield row


def iter_json(path: Path) -> Iterable[dict[str, Any]]:
    obj = read_json(path)
    if isinstance(obj, list):
        for row in obj:
            if isinstance(row, dict):
                yield row
        return

    if isinstance(obj, dict):
        for key in ("rows", "contracts", "records", "data"):
            rows = obj.get(key)
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict):
                        yield row
                return


def iter_parquet(path: Path) -> Iterable[dict[str, Any]]:
    try:
        import pyarrow.parquet as pq
    except Exception as exc:
        raise RuntimeError(f"pyarrow unavailable: {exc}")

    pf = pq.ParquetFile(path)
    names = list(pf.schema.names)

    wanted = set(
        SYMBOL_ALIASES
        + DATE_ALIASES
        + EXPIRATION_ALIASES
        + RIGHT_ALIASES
        + STRIKE_ALIASES
    )
    for aliases in CAPABILITY_ALIASES.values():
        wanted.update(aliases)

    columns = [name for name in names if name.lower() in wanted]
    if not columns:
        return

    for batch in pf.iter_batches(batch_size=65536, columns=columns):
        for row in batch.to_pylist():
            if isinstance(row, dict):
                yield row


def row_iterator(path: Path) -> Iterable[dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix == ".jsonl":
        return iter_jsonl(path)
    if suffix == ".csv":
        return iter_csv(path)
    if suffix == ".json":
        return iter_json(path)
    if suffix == ".parquet":
        return iter_parquet(path)
    raise ValueError(f"unsupported extension: {suffix}")


def evaluate_candidate(path: Path, request_symbols: set[str]) -> dict[str, Any]:
    result = {
        "path": str(path.resolve()),
        "size_bytes": path.stat().st_size,
        "is_contract_shaped": False,
        "binding": None,
        "capability_bindings": None,
        "decision_date_rows": 0,
        "unique_contract_ids": 0,
        "duplicate_contract_ids": 0,
        "symbol_count": 0,
        "request_symbol_coverage_count": 0,
        "request_symbol_missing_count": len(request_symbols),
        "request_symbol_extra_count": 0,
        "expiration_count": 0,
        "right_counts": {},
        "dte_min": None,
        "dte_median": None,
        "dte_max": None,
        "capability_nonnull_counts": {},
        "matches_prior_stage05_contract_anchor": False,
        "blockers": [],
    }

    binding = None
    caps = None
    ids = set()
    duplicates = 0
    symbols = set()
    expirations = set()
    rights = Counter()
    dtes = []
    capability_counts = Counter()
    current_rows = 0

    try:
        for row in row_iterator(path):
            if binding is None:
                binding = bind_contract_fields(row)
                if binding is not None:
                    caps = bind_capabilities(row)

            if binding is None:
                continue

            decision_date = normalize_date(row.get(binding["decision_date"]))
            if decision_date != DECISION_DATE:
                continue

            symbol = normalize_symbol(row.get(binding["symbol"]))
            expiration = normalize_date(row.get(binding["expiration"]))
            right = normalize_right(row.get(binding["right"]))
            strike = normalize_strike(row.get(binding["strike"]))

            if None in (symbol, expiration, right, strike):
                continue

            current_rows += 1
            cid = canonical_contract_id(symbol, expiration, right, strike)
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

            if caps:
                for capability, key in caps.items():
                    if key is None:
                        continue
                    value = row.get(key)
                    if value not in (None, "", "null", "None"):
                        capability_counts[capability] += 1

    except Exception as exc:
        result["blockers"].append(f"scan_failed:{exc}")
        return result

    if binding is None:
        result["blockers"].append("contract_field_binding_failed")
        return result

    dtes_sorted = sorted(dtes)
    covered = symbols & request_symbols
    missing = request_symbols - symbols
    extra = symbols - request_symbols

    result.update({
        "is_contract_shaped": True,
        "binding": binding,
        "capability_bindings": caps,
        "decision_date_rows": current_rows,
        "unique_contract_ids": len(ids),
        "duplicate_contract_ids": duplicates,
        "symbol_count": len(symbols),
        "request_symbol_coverage_count": len(covered),
        "request_symbol_missing_count": len(missing),
        "request_symbol_extra_count": len(extra),
        "request_symbol_missing_sample": sorted(missing)[:50],
        "request_symbol_extra_sample": sorted(extra)[:50],
        "expiration_count": len(expirations),
        "right_counts": dict(rights),
        "dte_min": min(dtes_sorted) if dtes_sorted else None,
        "dte_median": dtes_sorted[len(dtes_sorted) // 2] if dtes_sorted else None,
        "dte_max": max(dtes_sorted) if dtes_sorted else None,
        "capability_nonnull_counts": dict(capability_counts),
        "matches_prior_stage05_contract_anchor":
            len(ids) == PRIOR_STAGE05_CONTRACT_ANCHOR,
    })

    if current_rows == 0:
        result["blockers"].append("no_2026_08_27_rows")
    if len(ids) == 0:
        result["blockers"].append("no_unique_contracts")
    if duplicates != 0:
        result["blockers"].append(f"duplicate_contract_ids:{duplicates}")
    if dtes and min(dtes) < 0:
        result["blockers"].append("expired_contracts_present")

    return result


def discover_evidence(repo: Path) -> list[Path]:
    roots = [
        repo / "tools" / "workflow" / "construction",
        repo / "artifacts" / "current_run",
        repo / "artifacts",
    ]

    found = []
    seen = set()

    for root in roots:
        if not root.exists():
            continue

        for dirpath, dirnames, filenames in os.walk(root):
            rel_depth = len(Path(dirpath).relative_to(root).parts)

            if root == repo / "artifacts" and rel_depth > 3:
                dirnames[:] = []
                continue

            for name in filenames:
                low = name.lower()
                if not (
                    "v1073" in low
                    or "stage05" in low
                    or "construction_preflight" in low
                ):
                    continue

                path = Path(dirpath) / name
                if path in seen:
                    continue
                seen.add(path)

                try:
                    if path.stat().st_size > MAX_EVIDENCE_BYTES:
                        continue
                except Exception:
                    continue

                found.append(path)
                if len(found) >= MAX_EVIDENCE_FILES:
                    return sorted(found)

    return sorted(found)


def add_possible_path(text: str, repo: Path, out: set[Path]) -> None:
    cleaned = (
        text.strip()
        .strip('"')
        .strip("'")
        .rstrip(",;)]}")
    )

    if not cleaned:
        return

    # Try full value first.
    candidates = [cleaned]

    # Also try quote-delimited and whitespace-delimited tokens.
    candidates.extend(cleaned.replace('"', " ").replace("'", " ").split())

    for token in candidates:
        token = token.strip().rstrip(",;)]}")
        if not token:
            continue

        looks_like_path = (
            ":\\" in token
            or token.startswith("data/")
            or token.startswith("data\\")
            or token.startswith("artifacts/")
            or token.startswith("artifacts\\")
            or token.startswith("./")
            or token.startswith(".\\")
            or token.startswith("../")
            or token.startswith("..\\")
        )

        if not looks_like_path:
            continue

        try:
            path = Path(token)
            if not path.is_absolute():
                path = repo / path
            path = path.resolve()
        except Exception:
            continue

        if path.exists():
            out.add(path)


def extract_json_paths(obj: Any, repo: Path, out: set[Path]) -> None:
    if isinstance(obj, dict):
        for value in obj.values():
            extract_json_paths(value, repo, out)
    elif isinstance(obj, list):
        for value in obj:
            extract_json_paths(value, repo, out)
    elif isinstance(obj, str):
        add_possible_path(obj, repo, out)


def extract_referenced_paths(
    evidence_files: list[Path],
    repo: Path,
) -> set[Path]:
    out = set()

    for path in evidence_files:
        try:
            if path.suffix.lower() == ".json":
                extract_json_paths(read_json(path), repo, out)
                continue

            if path.suffix.lower() not in TEXT_EXTENSIONS:
                continue

            text = path.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )

            for line in text.splitlines():
                low = line.lower()
                if not (
                    "option" in low
                    or "contract" in low
                    or "source" in low
                    or "input" in low
                ):
                    continue
                add_possible_path(line, repo, out)

        except Exception:
            continue

    return out


def expand_data_candidates(referenced: set[Path]) -> list[Path]:
    candidates = set()
    date_tokens = ("2026-08-27", "20260827", "2026_08_27")

    for path in referenced:
        if path.is_file() and path.suffix.lower() in DATA_EXTENSIONS:
            candidates.add(path)
            continue

        if not path.is_dir():
            continue

        matched = 0
        for child in path.rglob("*"):
            if not child.is_file():
                continue
            if child.suffix.lower() not in DATA_EXTENSIONS:
                continue

            if any(token in child.name for token in date_tokens):
                candidates.add(child)
                matched += 1
                if matched >= 500:
                    break

    return sorted(candidates)[:MAX_DATA_CANDIDATES]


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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    disk = disk_check(repo)

    if not disk["is_ready"]:
        raise RuntimeError(
            "v1414 disk governance blocked: "
            f"free={disk['disk_free_gib']} "
            f"post_reserve={disk['post_reserve_free_gib']} "
            f"hard_floor={disk['hard_floor_gib']}"
        )

    v1413_path = repo / V1413_REL
    if not v1413_path.is_file():
        raise RuntimeError(f"v1413 result missing: {v1413_path}")

    v1413 = read_json(v1413_path)

    blockers = []

    if v1413.get("is_ready") is not True:
        blockers.append("v1413_not_ready")
    if v1413.get("decision") != (
        "CONSTRUCTION_SEARCH_193_REQUEST_ENVELOPES_MATERIALIZED_ACCEPTED"
    ):
        blockers.append("v1413_decision_mismatch")
    if v1413.get("blocker_count") != 0:
        blockers.append("v1413_has_blockers")
    if v1413.get("request_count") != EXPECTED_REQUESTS:
        blockers.append("v1413_request_count_not_193")
    if v1413.get("option_contract_universe_bound") is not False:
        blockers.append("v1413_option_universe_already_bound")
    if v1413.get("structure_enumeration") is not False:
        blockers.append("v1413_structure_enumeration_not_false")

    envelopes_path = Path(v1413["request_envelopes"]).resolve()
    if not envelopes_path.is_file():
        blockers.append(f"request_envelopes_missing:{envelopes_path}")

    if blockers:
        raise RuntimeError(
            "v1414 preflight blocked: " + "; ".join(blockers)
        )

    envelopes_before = snapshot(envelopes_path)
    request_symbols = read_request_symbols(envelopes_path)

    if len(request_symbols) != EXPECTED_REQUESTS:
        raise RuntimeError(
            f"request symbol count expected 193, got {len(request_symbols)}"
        )

    evidence_files = discover_evidence(repo)
    referenced_paths = extract_referenced_paths(evidence_files, repo)
    data_candidates = expand_data_candidates(referenced_paths)

    evaluations = []
    for path in data_candidates:
        evaluations.append(
            evaluate_candidate(path, request_symbols)
        )

    exact_candidates = [
        rec
        for rec in evaluations
        if rec.get("is_contract_shaped") is True
        and rec.get("decision_date_rows", 0) > 0
        and rec.get("duplicate_contract_ids") == 0
        and rec.get("unique_contract_ids") == PRIOR_STAGE05_CONTRACT_ANCHOR
        and not rec.get("blockers")
    ]

    selected = (
        exact_candidates[0]
        if len(exact_candidates) == 1
        else None
    )

    blockers = []

    if not evidence_files:
        blockers.append("no_stage05_v1073_evidence_files_found")
    if not data_candidates:
        blockers.append("no_referenced_contract_data_candidates_found")
    if len(exact_candidates) == 0:
        blockers.append(
            "no_unique_current_contract_source_matches_stage05_104940_anchor"
        )
    elif len(exact_candidates) > 1:
        blockers.append(
            f"multiple_current_contract_sources_match_104940_anchor:"
            f"{len(exact_candidates)}"
        )

    if selected is not None:
        if selected["right_counts"].get("call", 0) == 0:
            blockers.append("selected_source_has_no_calls")
        if selected["right_counts"].get("put", 0) == 0:
            blockers.append("selected_source_has_no_puts")
        if selected["dte_min"] is not None and selected["dte_min"] < 0:
            blockers.append("selected_source_contains_expired_contracts")

    envelopes_after = snapshot(envelopes_path)
    if envelopes_before != envelopes_after:
        blockers.append("request_envelopes_changed_during_v1414")

    ready = not blockers

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    discovery = {
        "artifact_type":
            "signalforge_current_option_contract_universe_discovery",
        "runtime_version": VERSION,
        "status": "BOUND_ACCEPTED" if ready else "BLOCKED",
        "decision_date": DECISION_DATE,
        "request_symbol_count": len(request_symbols),
        "stage05_v1073_evidence_file_count": len(evidence_files),
        "stage05_v1073_evidence_files": [
            {
                "path": str(path.resolve()),
                "sha256": sha256_file(path),
                "size_bytes": path.stat().st_size,
            }
            for path in evidence_files[:500]
        ],
        "referenced_existing_path_count": len(referenced_paths),
        "referenced_existing_paths": [
            str(path) for path in sorted(referenced_paths)[:500]
        ],
        "evaluated_data_candidate_count": len(evaluations),
        "evaluations": evaluations,
        "prior_stage05_contract_count_anchor":
            PRIOR_STAGE05_CONTRACT_ANCHOR,
        "exact_anchor_candidate_count": len(exact_candidates),
        "selected_authority": selected,
        "selection_policy":
            "UNIQUE_REFERENCED_CURRENT_CONTRACT_SOURCE_MATCHING_STAGE05_104940_COUNT",
        "old_stage05_cartesian_workflow_authorized": False,
        "workflow_mutation": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
    }

    discovery_path = (
        out_dir / "current_option_contract_universe_discovery_v1414.json"
    )
    write_json(discovery_path, discovery)

    authority = None
    if selected is not None:
        selected_path = Path(selected["path"])
        authority = {
            "path": selected["path"],
            "sha256": sha256_file(selected_path),
            "binding": selected["binding"],
            "capability_bindings": selected["capability_bindings"],
            "contract_id_semantics":
                'f"{symbol}|{expiration}|{right}|{strike:.8f}"',
            "dte_semantics":
                "(expiration_date - decision_date).days",
            "contract_count": selected["unique_contract_ids"],
            "symbol_count": selected["symbol_count"],
            "request_symbol_coverage_count":
                selected["request_symbol_coverage_count"],
            "request_symbol_missing_count":
                selected["request_symbol_missing_count"],
            "request_symbol_extra_count":
                selected["request_symbol_extra_count"],
            "request_symbol_missing_sample":
                selected.get("request_symbol_missing_sample", []),
            "request_symbol_extra_sample":
                selected.get("request_symbol_extra_sample", []),
            "expiration_count": selected["expiration_count"],
            "right_counts": selected["right_counts"],
            "dte_min": selected["dte_min"],
            "dte_median": selected["dte_median"],
            "dte_max": selected["dte_max"],
            "capability_nonnull_counts":
                selected["capability_nonnull_counts"],
        }

    binding = {
        "artifact_type":
            "signalforge_current_option_contract_universe_binding",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "CURRENT_OPTION_CONTRACT_UNIVERSE_BOUND_TO_193_CONSTRUCTION_SEARCH_REQUESTS_ACCEPTED"
            if ready
            else "CURRENT_OPTION_CONTRACT_UNIVERSE_BINDING_BLOCKED"
        ),
        "decision_date": DECISION_DATE,
        "request_count": EXPECTED_REQUESTS,
        "request_symbol_count": len(request_symbols),
        "authority": authority,
        "per_request_contract_lists_materialized": False,
        "search_caps_bound": False,
        "structure_enumeration": False,
        "candidate_generation": False,
        "old_stage05_cartesian_workflow_authorized": False,
        "strategy_family_eligibility_authority": False,
        "historical_expectancy_primary_live_ranker": False,
        "full_cartesian_structure_materialization": False,
        "workflow_mutation": False,
        "disk_governance": disk,
        "discovery_manifest": str(discovery_path),
        "discovery_manifest_sha256": sha256_file(discovery_path),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "PROFILE_OPTION_UNIVERSE_BY_193_REQUESTS_AND_BIND_SEARCH_DIMENSION_CAPS"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1414_BLOCKERS"
        ),
    }

    binding_path = (
        out_dir / "current_option_contract_universe_binding_v1414.json"
    )
    write_json(binding_path, binding)

    print(
        "--- Bind current option-contract universe to 193 Construction/Search "
        "requests v1.0.414 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {binding['decision']}")
    print(f"decision_date:                    {DECISION_DATE}")
    print(f"request_count:                    {EXPECTED_REQUESTS}")
    print(f"request_symbol_count:             {len(request_symbols)}")
    print(f"stage05_v1073_evidence_files:     {len(evidence_files)}")
    print(f"referenced_existing_paths:        {len(referenced_paths)}")
    print(f"evaluated_data_candidates:        {len(evaluations)}")
    print(f"exact_104940_anchor_candidates:   {len(exact_candidates)}")

    if selected is not None:
        print(f"selected_authority:               {selected['path']}")
        print(f"contract_field_binding:           {selected['binding']}")
        print(f"contract_count:                   {selected['unique_contract_ids']}")
        print(f"contract_symbol_count:            {selected['symbol_count']}")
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
        print(f"expiration_count:                 {selected['expiration_count']}")
        print(f"right_counts:                     {selected['right_counts']}")
        print(
            f"dte_min_median_max:               "
            f"{selected['dte_min']} / "
            f"{selected['dte_median']} / "
            f"{selected['dte_max']}"
        )
        print(
            f"capability_nonnull_counts:        "
            f"{selected['capability_nonnull_counts']}"
        )

    print(
        'contract_id_semantics:            '
        'f"{symbol}|{expiration}|{right}|{strike:.8f}"'
    )
    print(
        "dte_semantics:                    "
        "(expiration_date - decision_date).days"
    )
    print("per_request_contract_lists_materialized:False")
    print("search_caps_bound:                False")
    print("structure_enumeration:            False")
    print("candidate_generation:             False")
    print("old_stage05_cartesian_workflow_authorized:False")
    print("strategy_family_eligibility_authority:False")
    print("historical_expectancy_primary_live_ranker:False")
    print("full_cartesian_structure_materialization:False")
    print("workflow_mutation:                False")
    print(f"disk_free_gib:                    {disk['disk_free_gib']}")
    print(f"post_reserve_free_gib:            {disk['post_reserve_free_gib']}")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    if not ready and evaluations:
        print()
        print("--- closest evaluated contract candidates ---")
        ranked = sorted(
            evaluations,
            key=lambda rec: (
                abs(
                    rec.get("unique_contract_ids", 0)
                    - PRIOR_STAGE05_CONTRACT_ANCHOR
                ),
                -rec.get("decision_date_rows", 0),
            ),
        )
        for rec in ranked[:10]:
            print(
                f"  {rec.get('path')} :: "
                f"contracts={rec.get('unique_contract_ids')} "
                f"rows={rec.get('decision_date_rows')} "
                f"symbols={rec.get('symbol_count')} "
                f"dupes={rec.get('duplicate_contract_ids')} "
                f"blockers={rec.get('blockers')}"
            )

    print(f"discovery_manifest:                {discovery_path}")
    print(f"binding:                           {binding_path}")
    print(f"next_gate:                         {binding['next_gate']}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
