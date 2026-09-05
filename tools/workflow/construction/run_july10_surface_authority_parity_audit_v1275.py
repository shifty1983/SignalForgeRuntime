
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.275"
DAY = "2026-07-10"

V192_CHAIN_REL = Path(
    "artifacts/current_run/04_standalone_chain_loader_parity_pilot_v1192/"
    "standalone_historical_option_chain_20260710_v1192.jsonl"
)

V220_PANEL_REL = Path(
    "artifacts/current_run/04_full_physical_surface_targets_v1220/"
    "historical_physical_surface_panel_v1220.jsonl"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_july10_surface_authority_parity_audit_v1275"
)

PHYSICAL_TOKENS = (
    "atm",
    "skew",
    "term",
    "iv",
    "vol",
    "expiry",
    "expiration",
    "dte",
    "delta",
    "contract",
    "strike",
    "call",
    "put",
    "near",
    "far",
)

IGNORE_ROOT_KEYS = {
    "forward_targets",
    "targets",
    "target",
}

IGNORE_PATH_PARTS = {
    "forward_targets",
}

IDENTITY_KEYS = {
    "symbol",
    "quote_date",
    "decision_date",
    "date",
}

NUM_TOL = 1e-12


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(1024 * 1024)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except Exception:
        return False


def norm_day(value: Any) -> str | None:
    if value in (None, ""):
        return None
    s = str(value)
    if len(s) >= 10 and re.match(r"^20\d{2}-\d{2}-\d{2}", s):
        return s[:10]
    return None


def row_symbol(row: dict[str, Any]) -> str | None:
    for key in ("symbol", "underlying_symbol", "underlying", "ticker"):
        value = row.get(key)
        if value not in (None, ""):
            return str(value).strip().upper()
    return None


def row_day(row: dict[str, Any]) -> str | None:
    for key in ("quote_date", "decision_date", "date", "trade_date", "day"):
        if key in row:
            day = norm_day(row.get(key))
            if day:
                return day
    return None


def read_day_rows(path: Path, day: str) -> dict[str, dict[str, Any]]:
    rows = {}

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="ignore",
    ) as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue

            obj = json.loads(s)
            if not isinstance(obj, dict):
                continue

            if row_day(obj) != day:
                continue

            symbol = row_symbol(obj)
            if not symbol:
                continue

            if symbol in rows:
                raise RuntimeError(
                    f"duplicate {day} symbol in {path}: {symbol}"
                )

            rows[symbol] = obj

    return rows


def chain_symbols(path: Path) -> set[str]:
    symbols = set()

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="ignore",
    ) as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue

            obj = json.loads(s)
            if not isinstance(obj, dict):
                continue

            symbol = row_symbol(obj)
            if symbol:
                symbols.add(symbol)

    return symbols


def flatten(
    obj: Any,
    prefix: tuple[str, ...] = (),
) -> dict[tuple[str, ...], Any]:
    out = {}

    if isinstance(obj, dict):
        for key, value in obj.items():
            key_s = str(key)

            if not prefix and key_s in IGNORE_ROOT_KEYS:
                continue

            if key_s in IGNORE_PATH_PARTS:
                continue

            out.update(
                flatten(
                    value,
                    prefix + (key_s,),
                )
            )

    elif isinstance(obj, list):
        # Lists are preserved canonically as one leaf. Physical surface rows
        # should primarily be scalar/mapping based, but this keeps parity exact
        # if a selector records a small list of IDs or coordinates.
        out[prefix] = obj

    else:
        out[prefix] = obj

    return out


def is_physical_path(path: tuple[str, ...]) -> bool:
    text = ".".join(path).lower()
    return any(token in text for token in PHYSICAL_TOKENS)


def values_equal(a: Any, b: Any) -> bool:
    if a is None and b is None:
        return True

    if finite(a) and finite(b):
        return abs(float(a) - float(b)) <= NUM_TOL

    return a == b


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )


def discover_v193_candidates(repo: Path) -> list[Path]:
    current = repo / "artifacts/current_run"
    if not current.is_dir():
        return []

    candidates = []

    # First preference: paths explicitly carrying the accepted v1193 marker.
    for path in current.rglob("*.jsonl"):
        low = str(path).lower()

        if "v1193" in low and "physical" in low and "surface" in low:
            candidates.append(path)

    # Fallback: any compact physical surface observation artifact, but not v220.
    if not candidates:
        for path in current.rglob("*.jsonl"):
            low = str(path).lower()

            if path == repo / V220_PANEL_REL:
                continue

            if (
                "physical_surface" in low
                and "forward_targets" not in low
                and "full_physical_surface_targets_v1220" not in low
            ):
                candidates.append(path)

    return sorted(set(candidates))


def score_candidate(
    path: Path,
) -> dict[str, Any]:
    try:
        rows = read_day_rows(path, DAY)
    except Exception as exc:
        return {
            "path": str(path),
            "score": -1,
            "error": f"{type(exc).__name__}:{exc}",
            "row_count": 0,
            "symbol_count": 0,
        }

    if not rows:
        return {
            "path": str(path),
            "score": 0,
            "error": None,
            "row_count": 0,
            "symbol_count": 0,
        }

    sample = next(iter(rows.values()))
    flat = flatten(sample)

    physical_leaf_count = sum(
        1 for p in flat if is_physical_path(p)
    )

    score = 0
    score += min(len(rows), 193) * 100
    score += min(physical_leaf_count, 1000)

    low = str(path).lower()
    if "v1193" in low:
        score += 100000
    if "historical" in low:
        score += 1000
    if "observation" in low:
        score += 500

    return {
        "path": str(path),
        "score": score,
        "error": None,
        "row_count": len(rows),
        "symbol_count": len(rows),
        "physical_leaf_count_sample": physical_leaf_count,
    }


def nearby_lineage_evidence(
    candidate: Path,
    v192_chain: Path,
) -> dict[str, Any]:
    needles = (
        str(v192_chain),
        v192_chain.name,
        "v1192",
        "standalone_historical_option_chain_20260710",
    )

    hits = []

    # Inspect only compact JSON metadata adjacent to the chosen surface artifact.
    for path in sorted(candidate.parent.glob("*.json")):
        try:
            if path.stat().st_size > 20 * 1024 * 1024:
                continue

            text = path.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )
        except Exception:
            continue

        matching = [
            needle
            for needle in needles
            if needle.lower() in text.lower()
        ]

        if matching:
            hits.append(
                {
                    "path": str(path),
                    "matching_needles": matching,
                }
            )

    return {
        "lineage_reference_found": bool(hits),
        "hits": hits,
    }


def compare_rows(
    ref_rows: dict[str, dict[str, Any]],
    panel_rows: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    symbols = sorted(
        set(ref_rows)
        | set(panel_rows)
    )

    missing_ref = sorted(set(panel_rows) - set(ref_rows))
    missing_panel = sorted(set(ref_rows) - set(panel_rows))

    per_symbol = []
    mismatch_counts = Counter()
    common_physical_path_counts = Counter()
    only_ref_physical_path_counts = Counter()
    only_panel_physical_path_counts = Counter()

    total_common_leaves = 0
    total_common_physical_leaves = 0
    total_mismatched_common_leaves = 0
    total_mismatched_common_physical_leaves = 0
    exact_common_all_symbol_count = 0
    exact_common_physical_symbol_count = 0

    for symbol in symbols:
        if symbol not in ref_rows or symbol not in panel_rows:
            continue

        ref_flat = flatten(ref_rows[symbol])
        panel_flat = flatten(panel_rows[symbol])

        common_paths = sorted(
            set(ref_flat)
            & set(panel_flat)
        )

        common_physical = [
            path
            for path in common_paths
            if is_physical_path(path)
        ]

        only_ref_physical = sorted(
            path
            for path in (
                set(ref_flat)
                - set(panel_flat)
            )
            if is_physical_path(path)
        )

        only_panel_physical = sorted(
            path
            for path in (
                set(panel_flat)
                - set(ref_flat)
            )
            if is_physical_path(path)
        )

        mismatches = []
        physical_mismatches = []

        for path in common_paths:
            if not values_equal(
                ref_flat[path],
                panel_flat[path],
            ):
                item = {
                    "path": ".".join(path),
                    "reference": ref_flat[path],
                    "v220": panel_flat[path],
                }
                mismatches.append(item)
                mismatch_counts[
                    ".".join(path)
                ] += 1

                if is_physical_path(path):
                    physical_mismatches.append(item)

        for path in common_physical:
            common_physical_path_counts[
                ".".join(path)
            ] += 1

        for path in only_ref_physical:
            only_ref_physical_path_counts[
                ".".join(path)
            ] += 1

        for path in only_panel_physical:
            only_panel_physical_path_counts[
                ".".join(path)
            ] += 1

        total_common_leaves += len(common_paths)
        total_common_physical_leaves += len(common_physical)
        total_mismatched_common_leaves += len(mismatches)
        total_mismatched_common_physical_leaves += len(
            physical_mismatches
        )

        if not mismatches:
            exact_common_all_symbol_count += 1

        if not physical_mismatches:
            exact_common_physical_symbol_count += 1

        per_symbol.append(
            {
                "symbol": symbol,
                "common_leaf_count": len(common_paths),
                "common_physical_leaf_count": len(common_physical),
                "mismatch_count": len(mismatches),
                "physical_mismatch_count": len(physical_mismatches),
                "only_reference_physical_path_count": len(
                    only_ref_physical
                ),
                "only_v220_physical_path_count": len(
                    only_panel_physical
                ),
                "mismatches_sample": mismatches[:30],
                "physical_mismatches_sample": physical_mismatches[:30],
                "only_reference_physical_paths_sample": [
                    ".".join(path)
                    for path in only_ref_physical[:30]
                ],
                "only_v220_physical_paths_sample": [
                    ".".join(path)
                    for path in only_panel_physical[:30]
                ],
            }
        )

    return {
        "symbol_union_count": len(symbols),
        "missing_reference_symbols": missing_ref,
        "missing_v220_symbols": missing_panel,
        "compared_symbol_count": len(per_symbol),
        "exact_common_all_symbol_count": exact_common_all_symbol_count,
        "exact_common_physical_symbol_count": (
            exact_common_physical_symbol_count
        ),
        "total_common_leaf_count": total_common_leaves,
        "total_common_physical_leaf_count": (
            total_common_physical_leaves
        ),
        "total_mismatched_common_leaf_count": (
            total_mismatched_common_leaves
        ),
        "total_mismatched_common_physical_leaf_count": (
            total_mismatched_common_physical_leaves
        ),
        "mismatch_path_counts": mismatch_counts.most_common(100),
        "common_physical_path_counts": (
            common_physical_path_counts.most_common(100)
        ),
        "only_reference_physical_path_counts": (
            only_ref_physical_path_counts.most_common(100)
        ),
        "only_v220_physical_path_counts": (
            only_panel_physical_path_counts.most_common(100)
        ),
        "per_symbol": per_symbol,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v192_chain = repo / V192_CHAIN_REL
    v220_panel = repo / V220_PANEL_REL

    for label, path in {
        "accepted v1.0.192 July10 chain": v192_chain,
        "accepted v1.0.220 physical surface panel": v220_panel,
    }.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing {label}: {path}"
            )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    print(
        "--- July10 repaired-authority -> v220 physical-surface parity audit "
        "v1.0.275 ---"
    )
    print(f"repository root:              {repo}")
    print(f"accepted v192 chain:          {v192_chain}")
    print(f"accepted v220 panel:          {v220_panel}")
    print(f"comparison date:              {DAY}")
    print("source mutation:              NO")
    print()

    chain_symbol_set = chain_symbols(v192_chain)

    print("--- accepted v192 chain identity ---")
    print(f"chain symbols:                {len(chain_symbol_set)}")
    print(f"chain sha256:                 {sha256_file(v192_chain)}")

    if len(chain_symbol_set) != 193:
        raise RuntimeError(
            f"v192 July10 chain is not 193 symbols: {len(chain_symbol_set)}"
        )

    panel_rows = read_day_rows(v220_panel, DAY)

    print()
    print("--- v220 July10 panel slice ---")
    print(f"v220 July10 symbols:          {len(panel_rows)}")

    if len(panel_rows) != 193:
        raise RuntimeError(
            f"v220 July10 panel does not contain 193 symbols: {len(panel_rows)}"
        )

    candidates = discover_v193_candidates(repo)

    if not candidates:
        raise RuntimeError(
            "no candidate accepted pre-v220 physical surface observation "
            "JSONL found under artifacts/current_run"
        )

    scored = [
        score_candidate(path)
        for path in candidates
    ]

    scored = sorted(
        scored,
        key=lambda rec: rec["score"],
        reverse=True,
    )

    usable = [
        rec
        for rec in scored
        if rec["row_count"] == 193
        and rec["score"] > 0
    ]

    print()
    print("--- candidate repaired-authority surface references ---")

    for rec in scored[:20]:
        print(
            f"score={rec['score']} rows={rec['row_count']} "
            f"path={rec['path']} error={rec['error']}"
        )

    if not usable:
        raise RuntimeError(
            "no candidate surface reference contains exactly 193 July10 symbols"
        )

    reference_path = Path(
        usable[0]["path"]
    )

    ref_rows = read_day_rows(
        reference_path,
        DAY,
    )

    lineage = nearby_lineage_evidence(
        reference_path,
        v192_chain,
    )

    ref_symbols = set(ref_rows)

    print()
    print("--- selected July10 reference surface ---")
    print(f"reference path:               {reference_path}")
    print(f"reference symbols:            {len(ref_rows)}")
    print(
        f"reference/v192 symbol parity: "
        f"{ref_symbols == chain_symbol_set}"
    )
    print(
        f"v192 lineage metadata found:  "
        f"{lineage['lineage_reference_found']}"
    )

    comparison = compare_rows(
        ref_rows,
        panel_rows,
    )

    physical_path_names = [
        path
        for path, count
        in comparison[
            "common_physical_path_counts"
        ]
    ]

    physical_categories = {
        "atm": any(
            "atm" in path.lower()
            for path in physical_path_names
        ),
        "skew": any(
            "skew" in path.lower()
            for path in physical_path_names
        ),
        "term": any(
            "term" in path.lower()
            for path in physical_path_names
        ),
    }

    blockers = []

    if ref_symbols != chain_symbol_set:
        blockers.append(
            "reference_surface_symbol_set_differs_from_v192_chain"
        )

    # Lineage metadata is strong supporting evidence, but absence is not enough
    # to reject an accepted v1193 artifact if the path itself is explicitly
    # v1193 and its 193-symbol set matches the v192 chain.
    explicit_v1193 = "v1193" in str(reference_path).lower()

    if not (
        lineage[
            "lineage_reference_found"
        ]
        or explicit_v1193
    ):
        blockers.append(
            "reference_surface_not_bound_to_accepted_v1193_or_v192_lineage"
        )

    if comparison[
        "missing_reference_symbols"
    ]:
        blockers.append(
            "v220_has_symbols_missing_from_reference:"
            f"{comparison['missing_reference_symbols']}"
        )

    if comparison[
        "missing_v220_symbols"
    ]:
        blockers.append(
            "reference_has_symbols_missing_from_v220:"
            f"{comparison['missing_v220_symbols']}"
        )

    if comparison[
        "total_common_physical_leaf_count"
    ] == 0:
        blockers.append(
            "no_common_physical_surface_leaf_paths_to_compare"
        )

    for category, present in physical_categories.items():
        if not present:
            blockers.append(
                f"no_common_{category}_physical_surface_path"
            )

    if comparison[
        "total_mismatched_common_physical_leaf_count"
    ] != 0:
        blockers.append(
            "physical_surface_value_mismatches:"
            f"{comparison['total_mismatched_common_physical_leaf_count']}"
        )

    if comparison[
        "exact_common_physical_symbol_count"
    ] != 193:
        blockers.append(
            "not_all_193_symbols_exact_on_common_physical_fields:"
            f"{comparison['exact_common_physical_symbol_count']}"
        )

    if not blockers:
        ready = True
        decision = (
            "JULY10_V220_SURFACE_EXACT_PARITY_WITH_REPAIRED_AUTHORITY_PROVEN"
        )
        conclusion = (
            "The July10 physical surface stored in v220 is exactly equal on "
            "all common physical surface fields for all 193 symbols to the "
            "accepted pre-v220 July10 surface reference bound to the newer "
            "v1.0.192 normalized-authority chain. Existing pre-July15 v220 "
            "surface history can therefore be retained and the newly proven "
            "July16-Aug27 physical observations may be appended/extended."
        )
        next_gate = (
            "EXTEND_V220_PHYSICAL_SURFACE_PANEL_FROM_2026_07_16_THROUGH_2026_08_27"
        )
    else:
        ready = False
        decision = (
            "JULY10_V220_SURFACE_PARITY_WITH_REPAIRED_AUTHORITY_NOT_PROVEN"
        )
        conclusion = (
            "July10 parity between v220 and the repaired-authority reference "
            "was not proven. Do not append newer dates onto v220 until the "
            "reported mismatch/binding is reconciled; if physical values differ, "
            "rebuild the full physical surface panel from the repaired authority."
        )
        next_gate = (
            "RECONCILE_ONLY_JULY10_SURFACE_PARITY_BLOCKERS"
        )

    summary = {
        "artifact_type": (
            "signalforge_july10_surface_authority_parity_audit_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "comparison_date": DAY,
        "accepted_v192_chain": {
            "path": str(v192_chain),
            "sha256": sha256_file(v192_chain),
            "symbol_count": len(chain_symbol_set),
        },
        "selected_reference_surface": {
            "path": str(reference_path),
            "symbol_count": len(ref_rows),
            "explicit_v1193_path": explicit_v1193,
            "v192_lineage_metadata_found": (
                lineage["lineage_reference_found"]
            ),
        },
        "v220_panel": {
            "path": str(v220_panel),
            "july10_symbol_count": len(panel_rows),
        },
        "physical_categories_present": physical_categories,
        "comparison": {
            key: value
            for key, value in comparison.items()
            if key != "per_symbol"
        },
        "blocker_count": len(blockers),
        "blockers": blockers,
        "source_mutation": False,
        "conclusion": conclusion,
        "next_gate": next_gate,
    }

    evidence = {
        **summary,
        "candidate_reference_scores": scored,
        "lineage_evidence": lineage,
        "comparison_per_symbol": comparison["per_symbol"],
    }

    summary_path = (
        out_dir
        / "july10_surface_authority_parity_audit_summary_v1275.json"
    )
    evidence_path = (
        out_dir
        / "july10_surface_authority_parity_audit_evidence_v1275.json"
    )

    summary_path.write_text(
        json.dumps(
            summary,
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    evidence_path.write_text(
        json.dumps(
            evidence,
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"v192_chain_symbols:           {len(chain_symbol_set)}")
    print(f"reference_surface_symbols:    {len(ref_rows)}")
    print(f"v220_july10_symbols:          {len(panel_rows)}")
    print(
        "reference_matches_v192_symbols: "
        f"{ref_symbols == chain_symbol_set}"
    )
    print(
        "v192_lineage_metadata_found:  "
        f"{lineage['lineage_reference_found']}"
    )
    print(
        "common_physical_leaf_count:   "
        f"{comparison['total_common_physical_leaf_count']}"
    )
    print(
        "physical_mismatch_count:      "
        f"{comparison['total_mismatched_common_physical_leaf_count']}"
    )
    print(
        "exact_physical_symbol_count:  "
        f"{comparison['exact_common_physical_symbol_count']}/193"
    )
    print(
        f"physical_categories_present:  {physical_categories}"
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
