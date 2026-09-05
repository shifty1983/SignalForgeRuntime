
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import hashlib
import importlib
import inspect
import json
import math
import re
import shutil
import sys
import traceback
from pathlib import Path
from typing import Any

VERSION = "1.0.192"
CURRENT_DATE = "2026-08-27"
HISTORICAL_DATE = "2026-07-10"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
CURRENT_CHAIN_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
V190_EVIDENCE_REL = Path(
    "artifacts/current_run/04_stage04a_chain_loader_extraction_trace_v1190/"
    "stage04a_chain_loader_extraction_trace_evidence_v1190.json"
)
V190_SUMMARY_REL = Path(
    "artifacts/current_run/04_stage04a_chain_loader_extraction_trace_v1190/"
    "stage04a_chain_loader_extraction_summary_v1190.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_standalone_chain_loader_parity_pilot_v1192"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def norm_key(v: Any) -> str:
    return str(v).strip().lower().replace("-", "_").replace(" ", "_")


def clean_scalar(v: Any) -> Any:
    # Normalize numpy/pandas scalars without requiring pandas imports here.
    if hasattr(v, "item") and callable(v.item):
        try:
            return v.item()
        except Exception:
            pass
    if isinstance(v, Path):
        return str(v)
    return v


def normalize_row(row: Any) -> dict[str, Any]:
    if isinstance(row, dict):
        return {str(k): clean_scalar(v) for k, v in row.items()}
    if hasattr(row, "to_dict") and callable(row.to_dict):
        d = row.to_dict()
        if isinstance(d, dict):
            return {str(k): clean_scalar(v) for k, v in d.items()}
    raise TypeError(f"cannot normalize row type {type(row).__name__}")


def normalize_merge_result(result: Any) -> list[dict[str, Any]]:
    if result is None:
        return []

    # pandas DataFrame
    if hasattr(result, "to_dict") and callable(result.to_dict):
        try:
            records = result.to_dict(orient="records")
            if isinstance(records, list):
                return [normalize_row(x) for x in records]
        except TypeError:
            pass
        except Exception:
            pass

    if isinstance(result, dict):
        # Common wrapper keys.
        for key in ("rows", "records", "data", "merged_rows", "chain_rows"):
            value = result.get(key)
            if isinstance(value, list):
                return [normalize_row(x) for x in value]
        # Single physical row.
        if any(
            norm_key(k) in {"symbol", "expiration", "strike", "right", "option_type"}
            for k in result
        ):
            return [normalize_row(result)]

    if isinstance(result, (list, tuple)):
        if not result:
            return []

        # Some workers return (symbol, rows), (rows, diagnostics), etc.
        for item in result:
            if isinstance(item, list) and (
                not item or isinstance(item[0], dict) or hasattr(item[0], "to_dict")
            ):
                return [normalize_row(x) for x in item]

        if all(isinstance(x, dict) or hasattr(x, "to_dict") for x in result):
            return [normalize_row(x) for x in result]

    raise TypeError(
        f"unrecognized merge_symbol return type: {type(result).__name__}; "
        f"repr={repr(result)[:1000]}"
    )


def iter_jsonl(path: Path):
    with path.open("r", encoding="utf-8-sig", errors="strict") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"{path}:{line_no}: expected JSON object")
            yield obj


def row_symbol(row: dict[str, Any]) -> str | None:
    for key, value in row.items():
        if norm_key(key) in {"symbol", "ticker", "underlying"} and value not in (None, ""):
            return str(value).upper().strip()
    return None


def current_chain_symbols(path: Path) -> list[str]:
    symbols = set()
    rows = 0
    for row in iter_jsonl(path):
        rows += 1
        sym = row_symbol(row)
        if sym:
            symbols.add(sym)
    if rows != 168416:
        raise RuntimeError(
            f"accepted current chain row count changed: {rows} != 168416"
        )
    if len(symbols) != 193:
        raise RuntimeError(
            f"accepted current chain symbol count changed: {len(symbols)} != 193"
        )
    return sorted(symbols)


def canonicalize_value(v: Any) -> Any:
    v = clean_scalar(v)

    if isinstance(v, float):
        if math.isnan(v):
            return "__NaN__"
        if math.isinf(v):
            return "__Inf__" if v > 0 else "__-Inf__"
        # Preserve physical value while normalizing negative zero.
        if v == 0:
            return 0.0
        return v

    if isinstance(v, dict):
        return {
            str(k): canonicalize_value(vv)
            for k, vv in sorted(v.items(), key=lambda kv: str(kv[0]))
        }

    if isinstance(v, (list, tuple)):
        return [canonicalize_value(x) for x in v]

    return v


def row_token(row: dict[str, Any]) -> str:
    return json.dumps(
        canonicalize_value(row),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )


def multiset_digest(rows: list[dict[str, Any]]) -> dict[str, Any]:
    counter = collections.Counter(row_token(row) for row in rows)
    h = hashlib.sha256()
    for token, count in sorted(counter.items()):
        h.update(str(count).encode("ascii"))
        h.update(b"\0")
        h.update(token.encode("utf-8"))
        h.update(b"\n")
    return {
        "row_count": len(rows),
        "unique_row_count": len(counter),
        "sha256": h.hexdigest(),
        "counter": counter,
    }


def load_accepted_rows(path: Path) -> list[dict[str, Any]]:
    return [row for row in iter_jsonl(path)]


def import_accepted_producer(source_path: Path):
    # Import by real module filename from its physical directory. We deliberately
    # do not invoke main().
    module_dir = str(source_path.parent)
    if module_dir not in sys.path:
        sys.path.insert(0, module_dir)

    module_name = source_path.stem
    if module_name in sys.modules:
        del sys.modules[module_name]

    module = importlib.import_module(module_name)

    if not hasattr(module, "merge_symbol"):
        raise RuntimeError("accepted producer module exposes no merge_symbol")

    return module


def identify_date_globals(module, v190: dict[str, Any]) -> list[dict[str, Any]]:
    globals_req = v190.get("merge_slice_global_requirements") or {}
    out = []

    for name, rec in globals_req.items():
        if not hasattr(module, name):
            continue

        value = getattr(module, name)

        if isinstance(value, str) and (
            value == CURRENT_DATE
            or value == CURRENT_DATE.replace("-", "")
        ):
            out.append({
                "name": name,
                "original_value": value,
                "kind": "compact_date" if "-" not in value else "iso_date",
            })

    # merge_symbol may read a current date global that v190 categorized but whose
    # assignment was not a literal. Inspect runtime globals as a safe fallback,
    # bounded only to globals in the proven merge slice.
    for name in globals_req:
        if any(x["name"] == name for x in out):
            continue
        if not hasattr(module, name):
            continue
        value = getattr(module, name)
        if isinstance(value, str):
            if CURRENT_DATE in value or CURRENT_DATE.replace("-", "") in value:
                out.append({
                    "name": name,
                    "original_value": value,
                    "kind": "embedded_date_string",
                })

    return out


def set_target_date_globals(module, date_globals: list[dict[str, Any]], target_date: str):
    changes = []
    for rec in date_globals:
        name = rec["name"]
        old = getattr(module, name)
        new = old

        if old == CURRENT_DATE:
            new = target_date
        elif old == CURRENT_DATE.replace("-", ""):
            new = target_date.replace("-", "")
        elif isinstance(old, str):
            new = (
                old.replace(CURRENT_DATE, target_date)
                .replace(CURRENT_DATE.replace("-", ""), target_date.replace("-", ""))
            )

        setattr(module, name, new)
        changes.append({
            "name": name,
            "before": old,
            "after": new,
        })

    return changes


def merge_signature_contract(merge_fn) -> dict[str, Any]:
    sig = inspect.signature(merge_fn)
    params = []

    for name, param in sig.parameters.items():
        params.append({
            "name": name,
            "kind": str(param.kind),
            "has_default": param.default is not inspect.Parameter.empty,
            "default": (
                None if param.default is inspect.Parameter.empty else repr(param.default)
            ),
        })

    return {
        "signature": str(sig),
        "parameters": params,
    }


def value_for_parameter(
    name: str,
    repo: Path,
    symbol: str,
    target_date: str,
):
    nk = norm_key(name)

    if nk in {"symbol", "sym", "ticker", "underlying"}:
        return symbol

    if nk in {"repo_text"}:
        return str(repo)

    if nk in {"repo", "repository", "repo_root", "root"}:
        return repo

    if nk in {"day", "date", "decision_date", "target_date", "as_of", "quote_date"}:
        return target_date

    if nk in {"compact_date", "yyyymmdd", "date_compact"}:
        return target_date.replace("-", "")

    raise KeyError(name)


def build_simple_invoker(merge_fn, repo: Path, target_date: str):
    sig = inspect.signature(merge_fn)
    params = list(sig.parameters.values())

    # The accepted loader slice should expose a small worker contract. We allow
    # only parameter names whose values are independently known here.
    unsupported = []
    mapped = {}

    for p in params:
        try:
            mapped[p.name] = value_for_parameter(
                p.name,
                repo,
                "__SYMBOL__",
                target_date,
            )
        except KeyError:
            if p.default is inspect.Parameter.empty:
                unsupported.append(p.name)

    if unsupported:
        raise RuntimeError(
            "standalone merge_symbol invocation is not yet directly parameterizable; "
            f"signature={sig}; unsupported_required_params={unsupported}"
        )

    def invoke(symbol: str):
        args = []
        kwargs = {}

        for p in params:
            if p.name not in mapped:
                # Optional param: use producer default.
                continue

            value = mapped[p.name]
            if value == "__SYMBOL__":
                value = symbol

            if p.kind in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            ):
                args.append(value)
            elif p.kind == inspect.Parameter.KEYWORD_ONLY:
                kwargs[p.name] = value
            else:
                raise RuntimeError(
                    f"unsupported merge_symbol parameter kind {p.kind} for {p.name}"
                )

        return merge_fn(*args, **kwargs)

    return invoke, {
        "mode": "signature_name_binding",
        "signature": str(sig),
        "mapped_parameters": sorted(mapped),
        "unsupported_required_parameters": [],
    }


def run_symbols(
    merge_fn,
    repo: Path,
    symbols: list[str],
    target_date: str,
    workers: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    invoke, invocation = build_simple_invoker(
        merge_fn,
        repo,
        target_date,
    )

    rows = []
    failures = []
    empty_symbols = []
    row_counts = {}

    def work(symbol: str):
        try:
            result = invoke(symbol)
            normalized = normalize_merge_result(result)
            return symbol, normalized, None
        except Exception:
            return symbol, None, traceback.format_exc()

    # Thread pool avoids any pickling/import ambiguity while proving the
    # extracted callable contract. The accepted merge function performs the same
    # physical loading/merge logic.
    with concurrent.futures.ThreadPoolExecutor(
        max_workers=max(1, workers)
    ) as ex:
        futures = {
            ex.submit(work, symbol): symbol
            for symbol in symbols
        }

        done = 0
        for fut in concurrent.futures.as_completed(futures):
            symbol, result_rows, error = fut.result()
            done += 1

            if error:
                failures.append({
                    "symbol": symbol,
                    "traceback": error,
                })
            else:
                result_rows = result_rows or []
                row_counts[symbol] = len(result_rows)
                if not result_rows:
                    empty_symbols.append(symbol)
                rows.extend(result_rows)

            if done % 25 == 0 or done == len(symbols):
                print(
                    f"{target_date} standalone loader: "
                    f"{done}/{len(symbols)} symbols"
                )

    return rows, {
        "target_date": target_date,
        "candidate_symbol_count": len(symbols),
        "nonempty_symbol_count": sum(1 for x in row_counts.values() if x > 0),
        "empty_symbol_count": len(empty_symbols),
        "empty_symbols": sorted(empty_symbols),
        "failure_count": len(failures),
        "failures": failures,
        "row_counts_by_symbol": dict(sorted(row_counts.items())),
        "invocation": invocation,
        "execution_mode": "ThreadPoolExecutor_real_accepted_merge_symbol",
        "workers": workers,
    }


def inspect_chain(rows: list[dict[str, Any]], target_date: str) -> dict[str, Any]:
    symbols = set()
    duplicate_keys = 0
    keys = collections.Counter()
    finite_delta = 0
    finite_iv = 0
    atm_call = set()
    atm_put = set()
    d25_call = set()
    d25_put = set()
    date_counts = collections.Counter()

    def field(row, names):
        for key, value in row.items():
            if norm_key(key) in names:
                return value
        return None

    for row in rows:
        sym = row_symbol(row)
        if sym:
            symbols.add(sym)

        exp = field(row, {"expiration", "expiry", "expiration_date"})
        right = field(row, {"right", "option_type", "type", "put_call"})
        strike = field(row, {"strike"})

        if sym and exp is not None and right is not None and strike is not None:
            k = (
                sym,
                str(exp),
                str(right).lower(),
                str(strike),
            )
            keys[k] += 1

        delta = field(row, {"delta"})
        iv = field(row, {"implied_volatility", "iv"})

        try:
            d = float(delta)
            if math.isfinite(d):
                finite_delta += 1
                r = str(right).lower() if right is not None else ""
                if sym:
                    if "call" in r or r == "c":
                        if abs(d - 0.50) <= 0.15:
                            atm_call.add(sym)
                        if abs(d - 0.25) <= 0.10:
                            d25_call.add(sym)
                    elif "put" in r or r == "p":
                        if abs(d + 0.50) <= 0.15:
                            atm_put.add(sym)
                        if abs(d + 0.25) <= 0.10:
                            d25_put.add(sym)
        except Exception:
            pass

        try:
            x = float(iv)
            if math.isfinite(x):
                finite_iv += 1
        except Exception:
            pass

        for key, value in row.items():
            if norm_key(key) in {
                "decision_date",
                "quote_date",
                "as_of",
                "as_of_date",
                "date",
                "trade_date",
            } and value not in (None, ""):
                date_counts[str(value)[:10]] += 1

    duplicate_keys = sum(count - 1 for count in keys.values() if count > 1)

    target_date_consistent = True
    if date_counts:
        target_date_consistent = (
            set(date_counts) == {target_date}
        )

    surface_symbols = (
        atm_call
        & atm_put
        & d25_call
        & d25_put
    )

    return {
        "row_count": len(rows),
        "symbol_count": len(symbols),
        "duplicate_contract_keys": duplicate_keys,
        "finite_delta_rows": finite_delta,
        "finite_iv_rows": finite_iv,
        "atm_call_symbol_count": len(atm_call),
        "atm_put_symbol_count": len(atm_put),
        "d25_call_symbol_count": len(d25_call),
        "d25_put_symbol_count": len(d25_put),
        "surface_ready_symbol_count": len(surface_symbols),
        "date_counts": dict(sorted(date_counts.items())),
        "target_date_consistent": target_date_consistent,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    workers = max(1, min(16, args.workers))

    required = {
        "source": repo / SOURCE_REL,
        "current_chain": repo / CURRENT_CHAIN_REL,
        "v190_evidence": repo / V190_EVIDENCE_REL,
        "v190_summary": repo / V190_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    v190_summary = read_json(required["v190_summary"])
    if (
        v190_summary.get("decision")
        != "ACCEPTED_STAGE04A_CHAIN_LOADER_EXTRACTION_SLICE_PROVEN"
    ):
        raise RuntimeError("v1.0.190 extraction slice is not proven")

    if v190_summary.get("orchestration_in_merge_closure_count") != 0:
        raise RuntimeError(
            "v1.0.190 merge closure still contains orchestration contamination"
        )

    v190 = read_json(required["v190_evidence"])

    module = import_accepted_producer(required["source"])
    merge_fn = getattr(module, "merge_symbol")

    signature = merge_signature_contract(merge_fn)
    date_globals = identify_date_globals(module, v190)

    symbols = current_chain_symbols(required["current_chain"])

    print("--- standalone chain-loader parity pilot v1.0.192 ---")
    print("Search Request:               NOT USED")
    print("req_summary:                  NOT USED")
    print("EXPECTED_SYMBOLS gate:        NOT USED")
    print("Opportunity membership:       NOT USED")
    print("Strategy Family Eligibility: NOT USED")
    print(f"candidate symbols:            {len(symbols)}")
    print(f"merge_symbol signature:       {signature['signature']}")
    print("repo_text binding:            str(repo)")
    print(f"merge date globals:           {[x['name'] for x in date_globals]}")
    print(f"workers:                      {workers}")
    print()

    # ------------------------------------------------------------------
    # Gate 1: accepted-date exact parity.
    # ------------------------------------------------------------------
    current_global_changes = set_target_date_globals(
        module,
        date_globals,
        CURRENT_DATE,
    )

    print("--- current-date standalone loader parity ---")
    current_rows, current_run = run_symbols(
        merge_fn,
        repo,
        symbols,
        CURRENT_DATE,
        workers,
    )

    accepted_rows = load_accepted_rows(required["current_chain"])
    accepted_digest = multiset_digest(accepted_rows)
    current_digest = multiset_digest(current_rows)

    exact_current_parity = (
        accepted_digest["row_count"] == current_digest["row_count"]
        and accepted_digest["counter"] == current_digest["counter"]
    )

    print(f"accepted rows:                {len(accepted_rows)}")
    print(f"standalone rows:              {len(current_rows)}")
    print(f"standalone failures:          {current_run['failure_count']}")
    print(f"standalone nonempty symbols:  {current_run['nonempty_symbol_count']}")
    print(f"exact row-multiset parity:    {exact_current_parity}")
    print()

    blockers = []
    warnings = []

    if current_run["failure_count"]:
        blockers.append(
            f"current_date_merge_symbol_failures:{current_run['failure_count']}"
        )

    if not exact_current_parity:
        blockers.append("accepted_current_chain_exact_multiset_parity_failed")

    historical_rows = []
    historical_run = None
    historical_inspection = None
    historical_global_changes = []

    # ------------------------------------------------------------------
    # Gate 2 only after exact accepted-date parity.
    # ------------------------------------------------------------------
    if not blockers:
        historical_global_changes = set_target_date_globals(
            module,
            date_globals,
            HISTORICAL_DATE,
        )

        print("--- July 10 standalone historical loader pilot ---")
        historical_rows, historical_run = run_symbols(
            merge_fn,
            repo,
            symbols,
            HISTORICAL_DATE,
            workers,
        )
        historical_inspection = inspect_chain(
            historical_rows,
            HISTORICAL_DATE,
        )

        print(f"candidate symbols:            {len(symbols)}")
        print(f"nonempty symbols:             {historical_run['nonempty_symbol_count']}")
        print(f"empty symbols:                {historical_run['empty_symbol_count']}")
        print(f"failures:                     {historical_run['failure_count']}")
        print(f"historical rows:              {historical_inspection['row_count']}")
        print(f"historical symbols:           {historical_inspection['symbol_count']}")
        print(f"duplicate contract keys:      {historical_inspection['duplicate_contract_keys']}")
        print(f"finite delta rows:            {historical_inspection['finite_delta_rows']}")
        print(f"finite IV rows:               {historical_inspection['finite_iv_rows']}")
        print(f"surface-ready symbols:        {historical_inspection['surface_ready_symbol_count']}")
        print(f"date counts:                  {historical_inspection['date_counts']}")
        print()

        if historical_run["failure_count"]:
            blockers.append(
                f"historical_merge_symbol_failures:{historical_run['failure_count']}"
            )

        if historical_inspection["row_count"] <= 0:
            blockers.append("historical_standalone_chain_has_zero_rows")

        if historical_inspection["symbol_count"] <= 0:
            blockers.append("historical_standalone_chain_has_zero_symbols")

        if historical_inspection["duplicate_contract_keys"] != 0:
            blockers.append("historical_standalone_chain_duplicate_contract_keys")

        if historical_inspection["finite_delta_rows"] <= 0:
            blockers.append("historical_standalone_chain_has_no_finite_delta")

        if historical_inspection["finite_iv_rows"] <= 0:
            blockers.append("historical_standalone_chain_has_no_finite_iv")

        if not historical_inspection["target_date_consistent"]:
            blockers.append("historical_standalone_chain_explicit_date_mismatch")

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    historical_jsonl = out_dir / "standalone_historical_option_chain_20260710_v1192.jsonl"
    if historical_rows:
        with historical_jsonl.open("w", encoding="utf-8", newline="\n") as f:
            for row in historical_rows:
                f.write(
                    json.dumps(
                        canonicalize_value(row),
                        sort_keys=True,
                        ensure_ascii=False,
                        default=str,
                    )
                    + "\n"
                )

    if not blockers:
        decision = "DATE_PARAMETERIZED_STANDALONE_CHAIN_LOADER_PARITY_PILOT_PROVEN"
        next_gate = "BUILD_HISTORICAL_PHYSICAL_SURFACE_PANEL_MATERIALIZER"
        ready = True
    elif not exact_current_parity:
        decision = "STANDALONE_CHAIN_LOADER_CURRENT_PARITY_BLOCKED"
        next_gate = "RECONCILE_ONLY_MERGE_SYMBOL_INVOCATION_OR_GLOBAL_BINDING"
        ready = False
    else:
        decision = "STANDALONE_CHAIN_LOADER_HISTORICAL_PILOT_BLOCKED"
        next_gate = "RECONCILE_ONLY_HISTORICAL_DATE_BINDING_INSIDE_CLEAN_LOADER_SLICE"
        ready = False

    evidence = {
        "artifact_type": "signalforge_standalone_chain_loader_parity_pilot_evidence",
        "runtime_version": VERSION,
        "accepted_source": SOURCE_REL.as_posix(),
        "candidate_symbol_source": CURRENT_CHAIN_REL.as_posix(),
        "candidate_symbol_count": len(symbols),
        "candidate_symbols": symbols,
        "downstream_population_restriction_used": False,
        "search_request_used": False,
        "req_summary_used": False,
        "expected_symbols_gate_used": False,
        "opportunity_membership_used": False,
        "strategy_family_eligibility_used": False,
        "merge_signature": signature,
        "repo_text_binding": "str(repo)",
        "invocation_repair_from_v1191": (
            "map required merge_symbol parameter repo_text to repository path string"
        ),
        "date_globals": date_globals,
        "current_global_changes": current_global_changes,
        "current_run": current_run,
        "accepted_current_digest": {
            k: v for k, v in accepted_digest.items()
            if k != "counter"
        },
        "standalone_current_digest": {
            k: v for k, v in current_digest.items()
            if k != "counter"
        },
        "exact_current_row_multiset_parity": exact_current_parity,
        "historical_global_changes": historical_global_changes,
        "historical_run": historical_run,
        "historical_inspection": historical_inspection,
        "historical_chain_path": (
            str(historical_jsonl) if historical_jsonl.is_file() else None
        ),
    }

    evidence_path = out_dir / "standalone_chain_loader_parity_pilot_evidence_v1192.json"
    write_json(evidence_path, evidence)

    contract = {
        "artifact_type": "signalforge_standalone_chain_loader_parity_pilot_contract",
        "runtime_version": VERSION,
        "accepted_current_date": CURRENT_DATE,
        "historical_pilot_date": HISTORICAL_DATE,
        "accepted_current_chain_rows_expected": 168416,
        "accepted_current_chain_symbols_expected": 193,
        "current_exact_row_multiset_parity_required": True,
        "merge_symbol_repo_text_contract": "str(repo)",
        "historical_candidate_symbol_source": "accepted_current_chain_union_193",
        "historical_population_must_emerge_from_authority": True,
        "historical_expected_symbol_count_forced": False,
        "search_request_allowed": False,
        "req_summary_allowed": False,
        "expected_symbols_gate_allowed": False,
        "opportunity_population_restriction_allowed": False,
        "strategy_family_eligibility_allowed": False,
        "accepted_source_mutation_allowed": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "standalone_chain_loader_parity_pilot_contract_v1192.json"
    write_json(contract_path, contract)

    summary = {
        "artifact_type": "signalforge_standalone_chain_loader_parity_pilot_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "merge_symbol_signature": signature["signature"],
        "date_global_count": len(date_globals),
        "candidate_symbol_count": len(symbols),
        "current_standalone_rows": len(current_rows),
        "current_standalone_nonempty_symbols": current_run["nonempty_symbol_count"],
        "current_failure_count": current_run["failure_count"],
        "exact_current_row_multiset_parity": exact_current_parity,
        "historical_standalone_rows": (
            historical_inspection["row_count"]
            if historical_inspection else None
        ),
        "historical_standalone_symbols": (
            historical_inspection["symbol_count"]
            if historical_inspection else None
        ),
        "historical_candidate_symbols": len(symbols),
        "historical_nonempty_candidate_symbols": (
            historical_run["nonempty_symbol_count"]
            if historical_run else None
        ),
        "historical_failure_count": (
            historical_run["failure_count"]
            if historical_run else None
        ),
        "historical_surface_ready_symbols": (
            historical_inspection["surface_ready_symbol_count"]
            if historical_inspection else None
        ),
        "historical_chain_path": (
            str(historical_jsonl) if historical_jsonl.is_file() else None
        ),
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "standalone_chain_loader_parity_pilot_summary_v1192.json"
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"merge_symbol_signature:       {signature['signature']}")
    print("repo_text_binding:            str(repo)")
    print(f"date_globals:                 {[x['name'] for x in date_globals]}")
    print(f"candidate_symbols:            {len(symbols)}")
    print(f"current_rows:                 {len(current_rows)}")
    print(f"current_nonempty_symbols:     {current_run['nonempty_symbol_count']}")
    print(f"current_failures:             {current_run['failure_count']}")
    print(f"exact_current_parity:         {exact_current_parity}")
    print(
        "historical_rows:              "
        + str(historical_inspection["row_count"] if historical_inspection else None)
    )
    print(
        "historical_symbols:           "
        + str(historical_inspection["symbol_count"] if historical_inspection else None)
    )
    print(f"historical_candidate_symbols: {len(symbols)}")
    print(
        "historical_nonempty_symbols:  "
        + str(historical_run["nonempty_symbol_count"] if historical_run else None)
    )
    print(
        "historical_failures:          "
        + str(historical_run["failure_count"] if historical_run else None)
    )
    print(
        "surface_ready_symbols:        "
        + str(
            historical_inspection["surface_ready_symbol_count"]
            if historical_inspection else None
        )
    )
    print(f"search_request_used:           False")
    print(f"opportunity_restriction_used: False")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                    {next_gate}")
    print(f"historical_chain:             {summary['historical_chain_path']}")
    print(f"evidence:                     {evidence_path}")
    print(f"contract:                     {contract_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
