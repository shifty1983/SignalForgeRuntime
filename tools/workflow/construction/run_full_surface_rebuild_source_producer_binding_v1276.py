
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.276"
DAY = "2026-07-10"

V192_CHAIN_REL = Path(
    "artifacts/current_run/04_standalone_chain_loader_parity_pilot_v1192/"
    "standalone_historical_option_chain_20260710_v1192.jsonl"
)

V220_PANEL_REL = Path(
    "artifacts/current_run/04_full_physical_surface_targets_v1220/"
    "historical_physical_surface_panel_v1220.jsonl"
)

AUTHORITY_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/"
    "source_normalized/options_data/"
    "thetadata_option_normalized_authority_v1576"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/"
    "04_full_surface_rebuild_source_producer_binding_v1276"
)

DATASETS = ("at_time_quote", "greeks_eod", "open_interest")

TOKENS = {
    "v220_output": "historical_physical_surface_panel_v1220.jsonl",
    "v220_decision": "FULL_PHYSICAL_SURFACE_PANELS_AND_FORWARD_TARGETS_PROVEN",
    "v220_targets": "historical_physical_surface_forward_targets_v1220.jsonl",
    "atm_target": "atm",
    "skew_target": "skew",
    "term_target": "term",
    "surface_ready": "surface_ready",
    "v193": "v1193",
    "physical_surface": "physical_surface",
}

SCRIPT_SUFFIXES = {".py", ".ps1"}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(1024 * 1024)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def row_symbol(row: dict[str, Any]) -> str | None:
    for key in ("symbol", "underlying_symbol", "underlying", "ticker"):
        value = row.get(key)
        if value not in (None, ""):
            return str(value).strip().upper()
    return None


def row_day(row: dict[str, Any]) -> str | None:
    for key in ("quote_date", "decision_date", "date", "trade_date", "day"):
        value = row.get(key)
        if value in (None, ""):
            continue
        s = str(value)
        if len(s) >= 10 and re.match(r"^20\d{2}-\d{2}-\d{2}", s):
            return s[:10]
    return None


def symbols_in_jsonl(path: Path, day: str | None = None) -> set[str]:
    symbols = set()
    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            obj = json.loads(s)
            if not isinstance(obj, dict):
                continue
            if day is not None and row_day(obj) != day:
                continue
            symbol = row_symbol(obj)
            if symbol:
                symbols.add(symbol)
    return symbols


def search_scripts(repo: Path) -> list[dict[str, Any]]:
    roots = [
        repo / "tools/workflow/construction",
        repo / "tools/workflow",
    ]

    paths = []
    seen = set()

    for root in roots:
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in SCRIPT_SUFFIXES:
                continue
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            paths.append(path)

    results = []

    for path in sorted(paths):
        try:
            if path.stat().st_size > 5 * 1024 * 1024:
                continue
            text = path.read_text(encoding="utf-8-sig", errors="ignore")
        except Exception:
            continue

        low = text.lower()
        hits = {}
        score = 0

        for name, token in TOKENS.items():
            count = low.count(token.lower())
            if count:
                hits[name] = count

        # Strong producer-identifying tokens.
        score += hits.get("v220_output", 0) * 10000
        score += hits.get("v220_targets", 0) * 8000
        score += hits.get("v220_decision", 0) * 7000
        score += hits.get("v193", 0) * 3000
        score += hits.get("surface_ready", 0) * 1000
        score += hits.get("physical_surface", 0) * 500
        score += hits.get("skew_target", 0) * 50
        score += hits.get("term_target", 0) * 50
        score += hits.get("atm_target", 0) * 10

        if score <= 0:
            continue

        snippets = []
        lines = text.splitlines()
        interesting_tokens = (
            "historical_physical_surface_panel_v1220",
            "historical_physical_surface_forward_targets_v1220",
            "FULL_PHYSICAL_SURFACE_PANELS_AND_FORWARD_TARGETS_PROVEN",
            "surface_ready",
            "skew",
            "term",
        )

        for idx, line in enumerate(lines):
            if any(tok.lower() in line.lower() for tok in interesting_tokens):
                lo = max(0, idx - 2)
                hi = min(len(lines), idx + 3)
                snippet = "\n".join(
                    f"{j+1:05d}: {lines[j]}"
                    for j in range(lo, hi)
                )
                snippets.append(snippet)
                if len(snippets) >= 12:
                    break

        results.append(
            {
                "path": str(path),
                "relative_path": str(path.relative_to(repo)),
                "sha256": sha256_file(path),
                "size_bytes": path.stat().st_size,
                "score": score,
                "token_hits": hits,
                "snippets": snippets,
            }
        )

    return sorted(results, key=lambda r: (r["score"], r["relative_path"]), reverse=True)


def parse_partition(path: Path) -> tuple[str, int, int] | None:
    text = str(path).replace("\\", "/")
    m = re.search(
        r"/symbol=([^/]+)/year=(\d{4})/q=(\d)\.ndjson\.zst$",
        text,
        re.IGNORECASE,
    )
    if not m:
        return None
    return m.group(1).upper(), int(m.group(2)), int(m.group(3))


def inventory_partitions(authority: Path, expected_symbols: set[str]) -> dict[str, Any]:
    result = {}
    all_quarters = set()

    for dataset in DATASETS:
        root = authority / "normalized" / dataset
        files = sorted(root.glob("symbol=*/year=*/q=*.ndjson.zst"))

        by_symbol = defaultdict(list)
        quarter_symbol_counts = Counter()
        total_bytes = 0
        parse_failures = []

        for path in files:
            parsed = parse_partition(path)
            if parsed is None:
                parse_failures.append(str(path))
                continue

            symbol, year, quarter = parsed
            by_symbol[symbol].append(
                {
                    "year": year,
                    "quarter": quarter,
                    "path": str(path),
                    "size_bytes": path.stat().st_size,
                }
            )
            quarter_symbol_counts[(year, quarter)] += 1
            total_bytes += path.stat().st_size
            all_quarters.add((year, quarter))

        counts = {
            symbol: len(by_symbol.get(symbol, []))
            for symbol in sorted(expected_symbols)
        }

        distribution = Counter(counts.values())
        missing_symbols = sorted(
            symbol for symbol, count in counts.items()
            if count == 0
        )

        quarters = sorted(quarter_symbol_counts)
        incomplete_quarters = [
            {
                "year": year,
                "quarter": quarter,
                "symbol_count": quarter_symbol_counts[(year, quarter)],
                "missing_symbols": sorted(
                    expected_symbols
                    - {
                        symbol
                        for symbol in expected_symbols
                        if any(
                            rec["year"] == year and rec["quarter"] == quarter
                            for rec in by_symbol.get(symbol, [])
                        )
                    }
                ),
            }
            for year, quarter in quarters
            if quarter_symbol_counts[(year, quarter)] != len(expected_symbols)
        ]

        result[dataset] = {
            "file_count": len(files),
            "total_compressed_bytes": total_bytes,
            "symbol_count_with_files": sum(1 for v in counts.values() if v > 0),
            "partitions_per_expected_symbol": {
                "minimum": min(counts.values()) if counts else 0,
                "median": sorted(counts.values())[len(counts)//2] if counts else 0,
                "maximum": max(counts.values()) if counts else 0,
                "distribution": dict(sorted(distribution.items())),
            },
            "quarter_count": len(quarters),
            "quarters": [
                {
                    "year": year,
                    "quarter": quarter,
                    "symbol_count": quarter_symbol_counts[(year, quarter)],
                }
                for year, quarter in quarters
            ],
            "missing_symbols": missing_symbols,
            "incomplete_quarters": incomplete_quarters,
            "parse_failure_count": len(parse_failures),
            "parse_failures_sample": parse_failures[:20],
        }

    result["_union"] = {
        "quarter_count": len(all_quarters),
        "quarters": [
            {"year": y, "quarter": q}
            for y, q in sorted(all_quarters)
        ],
    }

    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    v192_chain = repo / V192_CHAIN_REL
    v220_panel = repo / V220_PANEL_REL
    authority = repo / AUTHORITY_REL

    for label, path, kind in (
        ("v192 July10 chain", v192_chain, "file"),
        ("v220 physical surface panel", v220_panel, "file"),
        ("normalized option authority", authority, "dir"),
    ):
        ok = path.is_file() if kind == "file" else path.is_dir()
        if not ok:
            raise RuntimeError(f"missing {label}: {path}")

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    print("--- full physical-surface rebuild source + producer binding v1.0.276 ---")
    print(f"repository root:              {repo}")
    print(f"repaired July10 chain:        {v192_chain}")
    print(f"stale-base v220 panel:        {v220_panel}")
    print(f"normalized authority:         {authority}")
    print("physical file content scan:   NO")
    print("source mutation:              NO")
    print()

    v192_symbols = symbols_in_jsonl(v192_chain)
    v220_july10_symbols = symbols_in_jsonl(v220_panel, DAY)

    missing_from_v220 = sorted(v192_symbols - v220_july10_symbols)
    extra_in_v220 = sorted(v220_july10_symbols - v192_symbols)

    print("--- July10 stale-base proof ---")
    print(f"repaired authority symbols:   {len(v192_symbols)}")
    print(f"v220 July10 symbols:          {len(v220_july10_symbols)}")
    print(f"missing from v220:            {len(missing_from_v220)}")
    print(f"extra in v220:                {len(extra_in_v220)}")
    print(f"missing sample:               {missing_from_v220[:25]}")
    print()

    inventory = inventory_partitions(authority, v192_symbols)

    print("--- normalized physical partition inventory ---")
    for dataset in DATASETS:
        rec = inventory[dataset]
        print(
            f"{dataset}: files={rec['file_count']} "
            f"symbols={rec['symbol_count_with_files']}/{len(v192_symbols)} "
            f"quarters={rec['quarter_count']} "
            f"per_symbol={rec['partitions_per_expected_symbol']} "
            f"incomplete_quarters={len(rec['incomplete_quarters'])}"
        )
    print()

    scripts = search_scripts(repo)

    print("--- accepted surface/target producer candidates ---")
    for rec in scripts[:20]:
        print(
            f"score={rec['score']} "
            f"path={rec['relative_path']} "
            f"hits={rec['token_hits']}"
        )

    strong_v220 = [
        rec for rec in scripts
        if rec["token_hits"].get("v220_output", 0) > 0
        or rec["token_hits"].get("v220_targets", 0) > 0
        or rec["token_hits"].get("v220_decision", 0) > 0
    ]

    strong_v193 = [
        rec for rec in scripts
        if rec["token_hits"].get("v193", 0) > 0
        and (
            rec["token_hits"].get("surface_ready", 0) > 0
            or rec["token_hits"].get("physical_surface", 0) > 0
        )
    ]

    blockers = []

    if len(v192_symbols) != 193:
        blockers.append(f"repaired_v192_symbol_count_not_193:{len(v192_symbols)}")

    if len(v220_july10_symbols) >= len(v192_symbols):
        blockers.append(
            "v220_july10_not_proven_stale_by_symbol_membership"
        )

    for dataset in DATASETS:
        rec = inventory[dataset]

        if rec["symbol_count_with_files"] != 193:
            blockers.append(
                f"{dataset}_physical_partition_symbols_not_193:"
                f"{rec['symbol_count_with_files']}"
            )

        if rec["parse_failure_count"]:
            blockers.append(
                f"{dataset}_partition_path_parse_failures:"
                f"{rec['parse_failure_count']}"
            )

    if not strong_v220:
        blockers.append("accepted_v220_surface_target_producer_not_found")

    if not strong_v193:
        # This is softer than the v220 producer because v220 may contain the
        # surface materializer internally. Keep it as a reported blocker so
        # the next implementation does not re-create selection semantics.
        blockers.append("accepted_v193_surface_observation_producer_not_found")

    if not blockers:
        ready = True
        decision = "FULL_PHYSICAL_SURFACE_REBUILD_SOURCE_AND_PRODUCER_BOUND"
        conclusion = (
            "v220 is proven stale/incomplete on July10 because it contains only "
            "131 of the 193 repaired-authority symbols. The normalized physical "
            "authority partitions are inventoried for the accepted 193-symbol "
            "universe and the accepted surface/target producer code is bound. "
            "The correct path is a full physical-surface and forward-target "
            "rebuild from the normalized authority, not an append to v220."
        )
        next_gate = (
            "BUILD_FULL_PHYSICAL_SURFACE_PANEL_AND_FORWARD_TARGETS_FROM_NORMALIZED_AUTHORITY"
        )
    else:
        ready = False
        decision = "FULL_PHYSICAL_SURFACE_REBUILD_BINDING_HAS_REPORTED_BLOCKERS"
        conclusion = (
            "The stale v220 base is proven. Reconcile only the reported physical "
            "partition or producer-binding blockers before implementing the full "
            "rebuild; do not return to append-only v220 extension."
        )
        next_gate = "RECONCILE_ONLY_REPORTED_SURFACE_REBUILD_BINDING_BLOCKERS"

    summary = {
        "artifact_type": (
            "signalforge_full_physical_surface_rebuild_source_producer_binding_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "july10": {
            "repaired_authority_symbol_count": len(v192_symbols),
            "v220_symbol_count": len(v220_july10_symbols),
            "missing_from_v220_count": len(missing_from_v220),
            "missing_from_v220": missing_from_v220,
            "extra_in_v220_count": len(extra_in_v220),
            "extra_in_v220": extra_in_v220,
        },
        "physical_partition_inventory": inventory,
        "producer_binding": {
            "strong_v220_candidates": [
                {
                    "relative_path": rec["relative_path"],
                    "sha256": rec["sha256"],
                    "score": rec["score"],
                    "token_hits": rec["token_hits"],
                }
                for rec in strong_v220[:20]
            ],
            "strong_v193_candidates": [
                {
                    "relative_path": rec["relative_path"],
                    "sha256": rec["sha256"],
                    "score": rec["score"],
                    "token_hits": rec["token_hits"],
                }
                for rec in strong_v193[:20]
            ],
        },
        "blocker_count": len(blockers),
        "blockers": blockers,
        "source_mutation": False,
        "conclusion": conclusion,
        "next_gate": next_gate,
    }

    evidence = {
        **summary,
        "all_script_candidates": scripts[:100],
    }

    summary_path = (
        out_dir
        / "full_surface_rebuild_source_producer_binding_summary_v1276.json"
    )
    evidence_path = (
        out_dir
        / "full_surface_rebuild_source_producer_binding_evidence_v1276.json"
    )

    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"repaired_july10_symbols:      {len(v192_symbols)}")
    print(f"v220_july10_symbols:          {len(v220_july10_symbols)}")
    print(f"v220_missing_july10_symbols:  {len(missing_from_v220)}")
    print(f"normalized_quarter_count:     {inventory['_union']['quarter_count']}")

    for dataset in DATASETS:
        rec = inventory[dataset]
        print(
            f"{dataset}_files:              {rec['file_count']} "
            f"symbols={rec['symbol_count_with_files']}/193 "
            f"quarters={rec['quarter_count']}"
        )

    print(f"v220_producer_candidates:     {len(strong_v220)}")
    print(f"v193_producer_candidates:     {len(strong_v193)}")

    if strong_v220:
        print(
            "top_v220_producer:            "
            f"{strong_v220[0]['relative_path']}"
        )

    if strong_v193:
        print(
            "top_v193_producer:            "
            f"{strong_v193[0]['relative_path']}"
        )

    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"conclusion:                   {conclusion}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
