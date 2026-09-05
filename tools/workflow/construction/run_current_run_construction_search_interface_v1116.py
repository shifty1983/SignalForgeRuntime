from __future__ import annotations

import argparse
import ast
import hashlib
import inspect
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.116"
DECISION_DATE = "2026-08-27"

REQ_ROWS_REL = Path(
    "artifacts/current_run/04_construction_search_request_shadow/"
    "signalforge_structure_search_request_rows_v1115.jsonl"
)
REQ_SUMMARY_REL = Path(
    "artifacts/current_run/04_construction_search_request_shadow/"
    "structure_search_request_stage_summary_v1115.json"
)

CURRENT_RUN = Path("artifacts/current_run")

SOURCE_HINTS = (
    "construction",
    "option_chain",
    "strategy",
    "structure",
)

FORBIDDEN = (
    "strategy_family_eligibility",
    "family_eligibility",
)

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def safe_text(path: Path, max_bytes: int = 20_000_000) -> str | None:
    try:
        if path.stat().st_size > max_bytes:
            return None
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None

def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))

def read_jsonl(path: Path, max_rows: int | None = None) -> list[dict[str, Any]]:
    out = []
    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            if isinstance(obj, dict):
                out.append(obj)
            if max_rows is not None and len(out) >= max_rows:
                break
    return out

def rel(repo: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(repo.resolve()).as_posix()
    except Exception:
        return str(path)

def locate_option_chain_files(repo: Path) -> list[dict[str, Any]]:
    rows = []
    roots = [
        repo / CURRENT_RUN,
        repo / "data/canonical/signalforge_pipeline",
    ]
    name_terms = (
        "option_chain",
        "option_contract",
        "normalized_option",
        "current_option",
    )

    for root in roots:
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if not p.is_file():
                continue
            low = p.name.lower()
            if not any(t in low for t in name_terms):
                continue
            if p.suffix.lower() not in {".jsonl", ".json", ".csv", ".parquet"}:
                continue
            score = 0
            if "current_run" in str(p).lower():
                score += 80
            if "option_chain" in low:
                score += 50
            if p.suffix.lower() == ".jsonl":
                score += 20
            if "summary" in low or "manifest" in low:
                score -= 30
            rows.append({
                "path": str(p),
                "repo_relative": rel(repo, p),
                "size": p.stat().st_size,
                "sha256": sha256_file(p),
                "score": score,
            })
    return sorted(rows, key=lambda r: (-r["score"], r["repo_relative"]))[:200]

def candidate_construction_sources(repo: Path) -> list[dict[str, Any]]:
    rows = []
    roots = [repo / "src", repo / "tools/workflow/construction"]
    for root in roots:
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if not p.is_file() or p.suffix.lower() not in {".py", ".ps1", ".json"}:
                continue
            low = str(p).lower()
            if not any(t in low for t in SOURCE_HINTS):
                continue
            text = safe_text(p)
            text_low = text.lower() if text else ""
            score = 0
            if "/engines/" in low.replace("\\", "/"):
                score += 50
            if "construction" in p.name.lower():
                score += 40
            if "streaming_rule_compliant_construction" in text_low:
                score += 60
            if "registered" in text_low and "strategy" in text_low:
                score += 20
            if "stage05" in low:
                score += 15
            if "recovery" in low:
                score -= 30
            rows.append({
                "path": str(p),
                "repo_relative": rel(repo, p),
                "suffix": p.suffix.lower(),
                "size": p.stat().st_size,
                "sha256": sha256_file(p),
                "score": score,
            })
    return sorted(rows, key=lambda r: (-r["score"], r["repo_relative"]))[:250]

def ast_inventory(path: Path) -> dict[str, Any]:
    text = safe_text(path)
    out = {
        "path": str(path),
        "functions": [],
        "classes": [],
        "string_literals": [],
    }
    if text is None or path.suffix.lower() != ".py":
        return out
    try:
        tree = ast.parse(text)
    except Exception:
        return out

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out["functions"].append({
                "name": node.name,
                "args": [a.arg for a in node.args.args],
            })
        elif isinstance(node, ast.ClassDef):
            methods = []
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    methods.append({
                        "name": item.name,
                        "args": [a.arg for a in item.args.args],
                    })
            out["classes"].append({
                "name": node.name,
                "methods": methods,
            })

    literals = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            s = node.value
            low = s.lower()
            if any(k in low for k in (
                "long_call", "long_put", "spread", "condor", "butterfly",
                "calendar", "diagonal", "construction", "dte", "delta",
                "strike", "expiration", "defined_risk"
            )):
                literals.add(s)
    out["string_literals"] = sorted(literals)[:500]
    return out

def discover_strategy_names(inventories: list[dict[str, Any]]) -> list[str]:
    known = set()
    pattern = re.compile(
        r"\b(?:long_call|long_put|bull_call_debit_spread|bear_put_debit_spread|"
        r"call_credit_spread|put_credit_spread|iron_condor|iron_butterfly|"
        r"calendar_spread|diagonal_spread|call_calendar_spread|put_calendar_spread|"
        r"call_diagonal_spread|put_diagonal_spread|bull_put_credit_spread|"
        r"bear_call_credit_spread|bull_put_debit_spread|bear_call_debit_spread|"
        r"long_straddle|long_strangle|short_straddle|short_strangle)\b"
    )
    for inv in inventories:
        for s in inv.get("string_literals", []):
            for m in pattern.finditer(s):
                known.add(m.group(0))
    return sorted(known)

def jsonl_schema(path: Path, max_rows: int = 5000) -> dict[str, Any]:
    rows = read_jsonl(path, max_rows=max_rows)
    fields = Counter()
    types = defaultdict(Counter)
    examples = defaultdict(list)
    for r in rows:
        for k, v in r.items():
            fields[k] += 1
            types[k][type(v).__name__] += 1
            if len(examples[k]) < 4 and v not in examples[k]:
                examples[k].append(v)
    return {
        "sample_rows": len(rows),
        "fields": [
            {
                "field": k,
                "present": fields[k],
                "types": dict(types[k]),
                "examples": examples[k],
            }
            for k in sorted(fields)
        ],
    }

def infer_option_chain_product(candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
    for c in candidates:
        p = Path(c["path"])
        if p.suffix.lower() != ".jsonl":
            continue
        try:
            rows = read_jsonl(p, max_rows=300)
        except Exception:
            continue
        if not rows:
            continue
        keys = set().union(*(r.keys() for r in rows[:50]))
        low_keys = {str(k).lower() for k in keys}
        if (
            any(k in low_keys for k in ("symbol", "underlying_symbol"))
            and any(k in low_keys for k in ("expiration", "expiration_date"))
            and any(k in low_keys for k in ("strike", "strike_price"))
        ):
            return c
    return None

def getv(row: dict[str, Any], names: tuple[str, ...]) -> Any:
    for n in names:
        if n in row and row[n] is not None:
            return row[n]
    return None

def option_chain_compact(path: Path) -> dict[str, Any]:
    rows = read_jsonl(path)
    symbol_counts = Counter()
    right_counts = Counter()
    date_counts = Counter()
    expiration_counts = Counter()
    dte_values = []
    delta_values = []
    spread_values = []

    for r in rows:
        sym = str(getv(r, ("symbol", "underlying_symbol")) or "").upper()
        if sym:
            symbol_counts[sym] += 1
        right = str(getv(r, ("right", "option_type", "put_call")) or "").lower()
        if right:
            right_counts[right] += 1
        dtv = getv(r, ("decision_date", "quote_date", "date", "as_of"))
        if dtv is not None:
            date_counts[str(dtv)[:10]] += 1
        exp = getv(r, ("expiration", "expiration_date"))
        if exp is not None:
            expiration_counts[str(exp)[:10]] += 1
        dte = getv(r, ("dte", "days_to_expiration"))
        if isinstance(dte, (int, float)) and math.isfinite(float(dte)):
            dte_values.append(float(dte))
        delta = getv(r, ("delta",))
        if isinstance(delta, (int, float)) and math.isfinite(float(delta)):
            delta_values.append(float(delta))
        bid = getv(r, ("bid",))
        ask = getv(r, ("ask",))
        if isinstance(bid, (int, float)) and isinstance(ask, (int, float)) and ask >= bid:
            mid = (float(bid) + float(ask)) / 2.0
            if mid > 0:
                spread_values.append((float(ask) - float(bid)) / mid)

    def stats(vals):
        if not vals:
            return None
        vals = sorted(vals)
        n = len(vals)
        return {
            "count": n,
            "min": vals[0],
            "median": vals[n // 2],
            "max": vals[-1],
        }

    return {
        "row_count": len(rows),
        "symbol_count": len(symbol_counts),
        "top_symbol_counts": dict(symbol_counts.most_common(25)),
        "right_counts": dict(right_counts),
        "date_counts": dict(date_counts),
        "expiration_count": len(expiration_counts),
        "dte_stats": stats(dte_values),
        "delta_stats": stats(delta_values),
        "spread_pct_stats": stats(spread_values),
    }

def request_compact(path: Path) -> dict[str, Any]:
    rows = read_jsonl(path)
    symbols = Counter(str(r.get("symbol") or "").upper() for r in rows)
    horizons = Counter(int(r["horizon_days"]) for r in rows if r.get("horizon_days") is not None)
    return {
        "row_count": len(rows),
        "symbol_count": len(symbols),
        "horizon_counts": dict(sorted(horizons.items())),
        "symbols": sorted(symbols),
    }

def overlap_analysis(req: dict[str, Any], chain: dict[str, Any] | None) -> dict[str, Any]:
    if chain is None:
        return {
            "request_symbol_count": req["symbol_count"],
            "chain_symbol_count": 0,
            "overlap_symbol_count": 0,
            "missing_request_symbols": req["symbols"],
        }
    chain_syms = set(chain["top_symbol_counts"].keys())
    # top_symbol_counts may not include all, so caller can enrich later if needed.
    req_syms = set(req["symbols"])
    return {
        "request_symbol_count": len(req_syms),
        "chain_symbol_count_lower_bound": chain["symbol_count"],
        "top_chain_symbol_overlap_count": len(req_syms & chain_syms),
        "top_chain_symbol_overlap": sorted(req_syms & chain_syms),
    }

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    req_rows = repo / REQ_ROWS_REL
    req_summary = repo / REQ_SUMMARY_REL
    if not req_rows.is_file() or not req_summary.is_file():
        raise RuntimeError("v1.0.115 Structure Search Request shadow is missing")

    req_sum = read_json(req_summary)
    if req_sum.get("is_ready") is not True:
        raise RuntimeError("v1.0.115 Structure Search Request shadow is not ready")
    if str(req_sum.get("decision_date"))[:10] != DECISION_DATE:
        raise RuntimeError("v1.0.115 decision date is not 2026-08-27")

    request_info = request_compact(req_rows)

    option_candidates = locate_option_chain_files(repo)
    option_product = infer_option_chain_product(option_candidates)
    option_info = None
    option_schema = None
    if option_product is not None:
        p = Path(option_product["path"])
        option_info = option_chain_compact(p)
        option_schema = jsonl_schema(p, max_rows=3000)

    source_candidates = candidate_construction_sources(repo)
    inventories = []
    for rec in source_candidates[:60]:
        p = Path(rec["path"])
        if p.suffix.lower() == ".py":
            inventories.append(ast_inventory(p))

    strategies = discover_strategy_names(inventories)

    forbidden_source_hits = []
    for rec in source_candidates[:100]:
        text = safe_text(Path(rec["path"]))
        if not text:
            continue
        low = text.lower()
        hits = [term for term in FORBIDDEN if term in low]
        if hits:
            forbidden_source_hits.append({
                "path": rec["repo_relative"],
                "hits": hits,
            })

    blockers = []
    if request_info["row_count"] != 965:
        blockers.append("request_population_not_965")
    if request_info["symbol_count"] != 193:
        blockers.append("request_symbol_count_not_193")
    if option_product is None:
        blockers.append("current_option_chain_product_not_identified")
    if not source_candidates:
        blockers.append("construction_source_surface_not_identified")
    if not strategies:
        blockers.append("construction_strategy_grammar_not_identified")

    # This is an interface preflight, not promotion. Presence of old eligibility
    # references in source is evidence only and is not itself a blocker.
    is_ready = not blockers

    out_dir = repo / "artifacts/current_run/04_construction_search_interface_preflight"
    out_dir.mkdir(parents=True, exist_ok=True)

    report = {
        "artifact_type": "signalforge_current_run_construction_search_interface_preflight",
        "runtime_version": VERSION,
        "created_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "decision_date": DECISION_DATE,
        "mutation": "none",
        "shadow_only": True,
        "request_surface": {
            "rows_path": str(req_rows),
            "rows_sha256": sha256_file(req_rows),
            "summary_path": str(req_summary),
            "summary_sha256": sha256_file(req_summary),
            "compact": request_info,
        },
        "option_chain_candidates": option_candidates,
        "selected_option_chain_product": option_product,
        "selected_option_chain_compact": option_info,
        "selected_option_chain_schema": option_schema,
        "construction_source_candidates": source_candidates,
        "construction_ast_inventory": inventories,
        "registered_strategy_names_detected": strategies,
        "legacy_eligibility_source_references": forbidden_source_hits,
        "policy": {
            "strategy_family_eligibility_layer_used": False,
            "construction_materialization_authorized": False,
            "cartesian_full_enumeration_authorized": False,
            "execution_feasibility_applied": False,
            "portfolio_allocation_applied": False,
            "next_problem": (
                "define bounded forecast-conditioned Construction/Search traversal "
                "using existing grammar and current option-chain surface"
            ),
        },
        "blockers": blockers,
        "blocker_count": len(blockers),
        "is_ready": is_ready,
        "next_gate": (
            "FORECAST_CONDITIONED_CONSTRUCTION_SEARCH_DESIGN"
            if is_ready
            else "RESOLVE_CONSTRUCTION_SEARCH_INTERFACE_GAPS"
        ),
    }

    out_path = out_dir / "construction_search_interface_preflight_summary_v1116.json"
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")

    print("--- current-run Construction/Search interface preflight v1.0.116 ---")
    print(f"decision date:               {DECISION_DATE}")
    print(f"search requests:             {request_info['row_count']}")
    print(f"request symbols:             {request_info['symbol_count']}")
    print(f"request horizons:            {request_info['horizon_counts']}")
    print(f"option-chain product found:  {option_product is not None}")
    if option_product is not None:
        print(f"option-chain product:        {option_product['repo_relative']}")
        print(f"option rows:                 {option_info['row_count']}")
        print(f"option symbols:              {option_info['symbol_count']}")
        print(f"option rights:               {option_info['right_counts']}")
        print(f"option dates:                {option_info['date_counts']}")
        print(f"expirations:                 {option_info['expiration_count']}")
        print(f"DTE stats:                   {option_info['dte_stats']}")
        print(f"delta stats:                 {option_info['delta_stats']}")
        print(f"spread pct stats:            {option_info['spread_pct_stats']}")
    print(f"construction sources:        {len(source_candidates)}")
    print(f"strategy grammar names:      {len(strategies)}")
    print(f"legacy eligibility refs:     {len(forbidden_source_hits)}")
    print("strategy family eligibility: NOT USED")
    print("full enumeration:            NOT AUTHORIZED")
    print("mutation:                    none")
    print()

    print("--- detected Construction grammar ---")
    if strategies:
        for s in strategies:
            print(f"  {s}")
    else:
        print("  NONE")
    print()

    print("--- top Construction source candidates ---")
    for rec in source_candidates[:30]:
        print(
            f"score={rec['score']:>3} {rec['repo_relative']} "
            f"sha256={rec['sha256']}"
        )
    print()

    print("--- compact result ---")
    print(f"is_ready:                    {is_ready}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                    {report['next_gate']}")
    print(f"summary:                      {out_path}")

    if blockers:
        raise RuntimeError(
            "Construction/Search interface preflight blocked: " + ",".join(blockers)
        )
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
