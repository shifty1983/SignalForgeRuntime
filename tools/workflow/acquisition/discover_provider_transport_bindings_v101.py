from __future__ import annotations

import argparse
import ast
import csv
import json
import re
from pathlib import Path

VERSION = "1.0.1"
EXCLUDE = {
    ".git", ".venv", "artifacts", "data", "__pycache__", "node_modules",
    ".pytest_cache", "legacy", "source_snapshots"
}
EXTS = {".py", ".ps1"}

RULES = {
    "fred": {
        "markers": {
            "api.stlouisfed.org": 40,
            "fredapi": 35,
            "series/observations": 30,
            "fred.stlouisfed.org": 20,
            "fred_regime_pipeline": 6,
            "requests.get": 3,
            "requests.post": 3,
        },
        "required_any": (
            "api.stlouisfed.org", "fredapi", "series/observations",
            "fred.stlouisfed.org"
        ),
    },
    "market_price": {
        "markers": {
            "yfinance": 40,
            "yf.download": 40,
            "query1.finance.yahoo.com": 40,
            "query2.finance.yahoo.com": 40,
            "polygon.io": 35,
            "alpaca": 30,
            "alphavantage": 30,
            "stooq": 30,
            "tiingo": 30,
            "eodhd": 30,
            "twelvedata": 30,
            "marketstack": 30,
            "daily bars": 5,
            "ohlc": 5,
            "requests.get": 3,
        },
        "required_any": (
            "yfinance", "yf.download", "query1.finance.yahoo.com",
            "query2.finance.yahoo.com", "polygon.io", "alpaca",
            "alphavantage", "stooq", "tiingo", "eodhd", "twelvedata",
            "marketstack"
        ),
    },
    "options": {
        "markers": {
            "thetadata": 35,
            "thetaclient": 40,
            "option_at_time_quote": 40,
            "option_history_greeks_eod": 40,
            "option_history_open_interest": 40,
            "expiration decomposition": 8,
            "provider_no_data": 6,
        },
        "required_any": (
            "thetaclient", "option_at_time_quote",
            "option_history_greeks_eod", "option_history_open_interest"
        ),
    },
}

DATE_TOKENS = {
    "repository_root": ("repositoryroot", "repository-root"),
    "start_date": ("startdate", "start-date", "start_date"),
    "end_date": ("enddate", "end-date", "end_date"),
    "date": ("quotedate", "quote-date", "quote_date", "date"),
    "symbols": ("symbols", "symbol"),
    "force": ("force",),
    "workers": ("workers", "concurrency"),
    "output": ("output", "outputroot", "output-root", "output_root"),
}


def read_text(path: Path):
    try:
        if path.stat().st_size > 3_000_000:
            return ""
        return path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def rel(repo: Path, p: Path):
    return str(p.resolve().relative_to(repo)).replace("\\", "/")


def eligible(repo: Path, path: Path):
    try:
        parts = path.resolve().relative_to(repo).parts
    except Exception:
        return False
    if any(part in EXCLUDE for part in parts):
        return False
    if (
        "tools" in parts and "workflow" in parts and "acquisition" in parts
        and path.name.startswith("discover_")
    ):
        return False
    return True


def capabilities(text: str):
    low = text.lower()
    return {
        k: any(tok in low for tok in toks)
        for k, toks in DATE_TOKENS.items()
    }


def score_source(source: str, text: str, path: Path):
    low = text.lower()
    rules = RULES[source]
    if not any(x in low for x in rules["required_any"]):
        return None

    score = 0
    hits = []
    for marker, points in rules["markers"].items():
        if marker in low:
            score += points
            hits.append(f"+{points}:{marker}")

    name = path.name.lower()
    if path.suffix.lower() == ".ps1":
        score += 4
        hits.append("+4:powershell")
    if name.startswith("run_"):
        score += 3
        hits.append("+3:run_prefix")
    if any(x in name for x in ("audit", "certif", "parity", "replay", "backtest")):
        score -= 10
        hits.append("-10:non_acquisition_name")
    if "canary" in name:
        score -= 5
        hits.append("-5:canary_name")
    if any(x in name for x in ("repair", "prefill", "restore")):
        score -= 3
        hits.append("-3:repair_name")

    caps = capabilities(text)
    if caps["start_date"] and caps["end_date"]:
        score += 20
        hits.append("+20:date_range")
    elif caps["date"]:
        score += 7
        hits.append("+7:date_capability")
    if caps["repository_root"]:
        score += 4
        hits.append("+4:repository_root")
    if caps["symbols"]:
        score += 3
        hits.append("+3:symbols")

    return score, hits, caps


def extract_relevant_lines(text: str, source: str):
    lines = text.splitlines()
    markers = tuple(RULES[source]["markers"].keys())
    patterns = list(markers) + [
        "add_argument", "param(", "[parameter", "startdate", "enddate",
        "start_date", "end_date", "repositoryroot", "repository-root",
        "symbols", "workers", "force"
    ]
    out = []
    for i, line in enumerate(lines, start=1):
        low = line.lower()
        if any(p in low for p in patterns):
            clean = line.strip()
            if clean and len(clean) <= 260:
                out.append({"line": i, "text": clean})
        if len(out) >= 40:
            break
    return out


def python_functions(text: str):
    try:
        tree = ast.parse(text)
    except Exception:
        return []
    funcs = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = [a.arg for a in node.args.args]
            funcs.append({"name": node.name, "args": args, "line": node.lineno})
    return funcs[:80]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    a = ap.parse_args()
    repo = Path(a.repository_root).resolve()

    out_dir = (
        repo / "artifacts/current_run/00_sources/data_acquisition/"
        "provider_transport_binding_discovery_v101"
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    results = {s: [] for s in RULES}

    roots = [repo / "src", repo / "tools", repo]
    seen = set()

    for base in roots:
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in EXTS:
                continue
            if not eligible(repo, path):
                continue
            key = str(path.resolve())
            if key in seen:
                continue
            seen.add(key)
            text = read_text(path)
            if not text:
                continue

            for source in RULES:
                scored = score_source(source, text, path)
                if scored is None:
                    continue
                score, hits, caps = scored
                results[source].append({
                    "source": source,
                    "score": score,
                    "path": rel(repo, path),
                    "capabilities": caps,
                    "hits": hits,
                    "relevant_lines": extract_relevant_lines(text, source),
                    "python_functions": (
                        python_functions(text)
                        if path.suffix.lower() == ".py"
                        else []
                    ),
                })

    for source in results:
        results[source].sort(key=lambda x: (-x["score"], x["path"]))

    detail_path = out_dir / "provider_transport_candidates_v101.json"
    detail_path.write_text(
        json.dumps(results, indent=2, sort_keys=True), encoding="utf-8"
    )

    csv_path = out_dir / "provider_transport_candidates_v101.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        fields = [
            "source", "score", "path", "repository_root", "start_date",
            "end_date", "date", "symbols", "force", "workers", "output", "hits"
        ]
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for source in results:
            for r in results[source]:
                c = r["capabilities"]
                w.writerow({
                    "source": source,
                    "score": r["score"],
                    "path": r["path"],
                    **{k: c[k] for k in (
                        "repository_root", "start_date", "end_date", "date",
                        "symbols", "force", "workers", "output"
                    )},
                    "hits": "|".join(r["hits"]),
                })

    compact = {
        "artifact_type": "signalforge_provider_transport_binding_discovery",
        "version": VERSION,
        "candidate_counts": {s: len(results[s]) for s in results},
        "top_candidates": {s: results[s][:6] for s in results},
        "decision": "PROVIDER_TRANSPORT_CANDIDATES_DISCOVERED_READY_FOR_EXACT_BINDING",
        "next_gate": "FREEZE_FRED_MARKET_PRICE_OPTIONS_PROVIDER_BINDINGS",
        "detail_path": str(detail_path),
        "csv_path": str(csv_path),
    }
    summary_path = out_dir / "signalforge_provider_transport_binding_discovery_v101_summary.json"
    summary_path.write_text(
        json.dumps(compact, indent=2, sort_keys=True), encoding="utf-8"
    )

    print("\n--- provider transport binding discovery v1.0.1 ---")
    print("provider calls:      NONE")
    print("canonical mutation:  NONE")
    print("legacy/artifacts:    EXCLUDED")
    for source in ("fred", "market_price", "options"):
        print(f"\n{source}: {len(results[source])} transport candidates")
        for r in results[source][:6]:
            c = r["capabilities"]
            print(
                f"  score={r['score']:>3} "
                f"range={c['start_date'] and c['end_date']} "
                f"date={c['date']} repo={c['repository_root']} "
                f"symbols={c['symbols']} :: {r['path']}"
            )
            for x in r["relevant_lines"][:6]:
                print(f"      L{x['line']}: {x['text']}")
    print(f"\nsummary: {summary_path}")
    print(f"detail:  {detail_path}")
    print("decision: PROVIDER_TRANSPORT_CANDIDATES_DISCOVERED_READY_FOR_EXACT_BINDING")

if __name__ == "__main__":
    main()
