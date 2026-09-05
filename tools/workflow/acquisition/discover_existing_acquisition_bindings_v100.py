from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from acquisition_common_v100 import (
    SOURCE_NAMES, invocation_capabilities, normalize_rel, read_text_safe,
    sha256_text, atomic_write_json
)

EXCLUDE_PARTS = {
    ".git", ".venv", "artifacts", "data", "__pycache__",
    "node_modules", ".pytest_cache"
}

EXTS = {".ps1", ".py"}

SOURCE_RULES = {
    "fred": {
        "positive": [
            ("fred", 10),
            ("regime", 3),
            ("release", 2),
            ("observation", 2),
            ("signalforge_fred_regime_pipeline", 10),
        ],
        "negative": [
            ("test", -4),
            ("audit", -5),
            ("replay", -3),
            ("backtest", -5),
        ],
    },
    "market_price": {
        "positive": [
            ("market_price", 10),
            ("market price", 8),
            ("price_history", 7),
            ("ohlc", 4),
            ("daily bar", 4),
            ("signalforge_qc_replay_market_price_behavior_input", 10),
        ],
        "negative": [
            ("test", -4),
            ("audit", -5),
            ("replay", -2),
            ("backtest", -5),
        ],
    },
    "options": {
        "positive": [
            ("thetadata", 12),
            ("thetaclient", 8),
            ("option_at_time_quote", 8),
            ("option_history_greeks_eod", 8),
            ("option_history_open_interest", 8),
            ("expiration decomposition", 5),
            ("provider_no_data", 4),
        ],
        "negative": [
            ("certif", -4),
            ("audit", -4),
            ("normaliz", -4),
            ("parity", -4),
            ("canary", -2),
        ],
    },
}

def score(source, path, text):
    lower = (str(path) + "\n" + text).lower()
    s = 0
    hits = []
    for token, pts in SOURCE_RULES[source]["positive"]:
        if token in lower:
            s += pts
            hits.append(f"+{pts}:{token}")
    for token, pts in SOURCE_RULES[source]["negative"]:
        if token in lower:
            s += pts
            hits.append(f"{pts}:{token}")
    # Operational runners are preferred to libraries.
    if path.suffix.lower() == ".ps1":
        s += 3
        hits.append("+3:powershell_runner")
    name = path.name.lower()
    if name.startswith("run_"):
        s += 2
        hits.append("+2:run_prefix")
    return s, hits

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    a = ap.parse_args()
    repo = Path(a.repository_root).resolve()

    out_dir = repo / "artifacts/current_run/00_sources/data_acquisition/binding_inventory_v100"
    out_dir.mkdir(parents=True, exist_ok=True)

    candidates = {s: [] for s in SOURCE_NAMES}

    roots = [repo, repo / "tools", repo / "src", repo / "scripts"]
    seen_paths = set()

    for base in roots:
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in EXTS:
                continue
            try:
                rel_parts = path.resolve().relative_to(repo).parts
            except Exception:
                continue
            if any(p in EXCLUDE_PARTS for p in rel_parts):
                continue
            if "tools" in rel_parts and "workflow" in rel_parts and "acquisition" in rel_parts:
                continue
            rp = str(path.resolve())
            if rp in seen_paths:
                continue
            seen_paths.add(rp)

            text = read_text_safe(path)
            if not text:
                continue

            for source in SOURCE_NAMES:
                sc, hits = score(source, path, text)
                if sc <= 0:
                    continue
                candidates[source].append({
                    "source": source,
                    "score": sc,
                    "path": normalize_rel(repo, path),
                    "suffix": path.suffix.lower(),
                    "sha256_text": sha256_text(text),
                    "capabilities": invocation_capabilities(path, text),
                    "hits": hits,
                })

    for source in SOURCE_NAMES:
        candidates[source].sort(key=lambda x: (-x["score"], x["path"]))

    flat = [row for source in SOURCE_NAMES for row in candidates[source]]
    csv_path = out_dir / "acquisition_binding_candidates_v100.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        fields = ["source", "score", "path", "suffix", "sha256_text",
                  "repository_root", "start_date", "end_date", "symbols",
                  "force", "workers", "hits"]
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for row in flat:
            caps = row["capabilities"]
            w.writerow({
                "source": row["source"],
                "score": row["score"],
                "path": row["path"],
                "suffix": row["suffix"],
                "sha256_text": row["sha256_text"],
                "repository_root": caps["repository_root"],
                "start_date": caps["start_date"],
                "end_date": caps["end_date"],
                "symbols": caps["symbols"],
                "force": caps["force"],
                "workers": caps["workers"],
                "hits": "|".join(row["hits"]),
            })

    summary = {
        "artifact_type": "signalforge_acquisition_binding_inventory",
        "version": "1.0.0",
        "repository_root": str(repo),
        "source_candidate_counts": {s: len(candidates[s]) for s in SOURCE_NAMES},
        "top_candidates": {s: candidates[s][:10] for s in SOURCE_NAMES},
        "decision": "EXISTING_PROVIDER_ENTRY_POINTS_INVENTORIED_READY_FOR_BINDING",
        "next_gate": "FREEZE_PERMANENT_SOURCE_BINDINGS_AND_ENABLE_ACQUISITION",
        "candidate_csv": str(csv_path),
    }
    summary_path = out_dir / "signalforge_acquisition_binding_inventory_v100_summary.json"
    atomic_write_json(summary_path, summary)

    print("\n--- permanent acquisition binding inventory v1.0.0 ---")
    for source in SOURCE_NAMES:
        print(f"\n{source}: {len(candidates[source])} candidates")
        for row in candidates[source][:8]:
            caps = row["capabilities"]
            print(
                f"  score={row['score']:>3} "
                f"range={caps['start_date'] and caps['end_date']} "
                f"repo={caps['repository_root']} "
                f"{row['path']}"
            )
    print(f"\nsummary: {summary_path}")
    print(f"candidates: {csv_path}")
    print("decision: EXISTING_PROVIDER_ENTRY_POINTS_INVENTORIED_READY_FOR_BINDING")

if __name__ == "__main__":
    main()
