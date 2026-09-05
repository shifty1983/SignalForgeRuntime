
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

VERSION = "1.0.302"

V1291_PANEL_REL = Path(
    "artifacts/current_run/"
    "04_Greek_only_quarter_native_full_surface_targets_v1291/"
    "historical_physical_surface_panel_v1291.jsonl"
)
V220_PANEL_REL = Path(
    "artifacts/current_run/"
    "04_full_physical_surface_targets_v1220/"
    "historical_physical_surface_panel_v1220.jsonl"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1291_surface_alias_semantic_parity_v1302"
)

ALIASES = {
    "skew_25delta": "skew_25delta_iv_30d",
    "atm_term_slope": "atm_term_slope_annualized",
}


def finite(v: Any) -> bool:
    try:
        return math.isfinite(float(v))
    except Exception:
        return False


def ident(row: dict[str, Any]) -> tuple[str, str]:
    symbol = str(
        row.get("symbol")
        or row.get("underlying_symbol")
        or ""
    ).strip().upper()

    day = str(
        row.get("quote_date")
        or row.get("decision_date")
        or row.get("observation_date")
        or ""
    )[:10]

    if not symbol or len(day) != 10:
        raise RuntimeError(
            f"cannot bind row identity: symbol={symbol!r}, day={day!r}"
        )

    return symbol, day


def load_index(path: Path, fields: set[str]) -> dict[tuple[str, str], dict[str, Any]]:
    out = {}

    with path.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue

            row = json.loads(s)
            if not isinstance(row, dict):
                continue

            key = ident(row)

            if key in out:
                raise RuntimeError(
                    f"duplicate symbol/date identity in {path}: {key}"
                )

            out[key] = {
                field: row.get(field)
                for field in fields
            }

    return out


def compare_pair(
    v220: dict[tuple[str, str], dict[str, Any]],
    v1291: dict[tuple[str, str], dict[str, Any]],
    expected: str,
    alias: str,
) -> dict[str, Any]:
    overlap = sorted(set(v220) & set(v1291))

    comparable = 0
    exact = 0
    abs_diff_max = 0.0
    mismatches = []
    v220_finite = 0
    v1291_finite = 0
    both_missing = 0

    for key in overlap:
        a = v220[key].get(expected)
        b = v1291[key].get(alias)

        a_fin = finite(a)
        b_fin = finite(b)

        if a_fin:
            v220_finite += 1
        if b_fin:
            v1291_finite += 1

        if not a_fin and not b_fin:
            both_missing += 1
            continue

        if a_fin != b_fin:
            if len(mismatches) < 20:
                mismatches.append(
                    {
                        "identity": key,
                        "v220_expected": a,
                        "v1291_alias": b,
                        "reason": "finite_status_mismatch",
                    }
                )
            continue

        comparable += 1
        diff = abs(float(a) - float(b))
        abs_diff_max = max(abs_diff_max, diff)

        if diff == 0.0:
            exact += 1
        elif len(mismatches) < 20:
            mismatches.append(
                {
                    "identity": key,
                    "v220_expected": a,
                    "v1291_alias": b,
                    "abs_diff": diff,
                    "reason": "numeric_mismatch",
                }
            )

    return {
        "expected_field": expected,
        "alias_field": alias,
        "overlap_rows": len(overlap),
        "v220_finite_rows": v220_finite,
        "v1291_alias_finite_rows": v1291_finite,
        "comparable_finite_rows": comparable,
        "exact_equal_rows": exact,
        "exact_equal_fraction": (
            exact / comparable if comparable else 0.0
        ),
        "max_absolute_difference": abs_diff_max,
        "both_missing_rows": both_missing,
        "mismatch_count_sampled": len(mismatches),
        "mismatch_sample": mismatches,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    v1291_path = repo / V1291_PANEL_REL
    v220_path = repo / V220_PANEL_REL

    for label, path in (
        ("v1291 panel", v1291_path),
        ("v220 panel", v220_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    v220_fields = set(ALIASES.keys())
    v1291_fields = set(ALIASES.values())

    v220 = load_index(v220_path, v220_fields)
    v1291 = load_index(v1291_path, v1291_fields)

    comparisons = {
        expected: compare_pair(
            v220,
            v1291,
            expected,
            alias,
        )
        for expected, alias in ALIASES.items()
    }

    blockers = []

    for expected, rec in comparisons.items():
        if rec["comparable_finite_rows"] <= 0:
            blockers.append(
                f"{expected}:no_comparable_finite_overlap"
            )
            continue

        if (
            rec["exact_equal_rows"]
            != rec["comparable_finite_rows"]
        ):
            blockers.append(
                f"{expected}:not_exact_numeric_parity"
            )

        # Exact field semantics should also preserve finite/missing status
        # over the overlapping accepted v220 membership.
        if (
            rec["v220_finite_rows"]
            != rec["v1291_alias_finite_rows"]
        ):
            blockers.append(
                f"{expected}:finite_coverage_differs_on_overlap"
            )

    ready = not blockers

    decision = (
        "V1291_SURFACE_ALIASES_EXACTLY_MATCH_ACCEPTED_V220_PHYSICAL_SEMANTICS"
        if ready
        else "V1291_SURFACE_ALIAS_SEMANTIC_PARITY_BLOCKED"
    )

    next_gate = (
        "PROJECT_ACCEPTED_ALIAS_FIELDS_TO_CANONICAL_SURFACE_SCHEMA_WITHOUT_RECOMPUTATION"
        if ready
        else "RECONCILE_ONLY_REPORTED_ALIAS_SEMANTIC_MISMATCH"
    )

    result = {
        "artifact_type": (
            "signalforge_v1291_surface_alias_semantic_parity"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "v220_rows": len(v220),
        "v1291_rows": len(v1291),
        "overlap_rows": len(set(v220) & set(v1291)),
        "aliases": ALIASES,
        "comparisons": comparisons,
        "surface_rerun": False,
        "target_regeneration": False,
        "forecast_replay": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    out_path = (
        out_dir
        / "v1291_surface_alias_semantic_parity_v1302.json"
    )
    out_path.write_text(
        json.dumps(
            result,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )

    print("--- v1291 surface-alias semantic parity v1.0.302 ---")
    print(f"repository root:              {repo}")
    print("surface rerun:                NO")
    print("target regeneration:          NO")
    print("Forecast replay:              NO")
    print()
    print(f"v220_rows:                    {len(v220)}")
    print(f"v1291_rows:                   {len(v1291)}")
    print(
        f"overlap_rows:                 "
        f"{len(set(v220) & set(v1291))}"
    )
    print()
    print("--- alias parity ---")
    for expected, rec in comparisons.items():
        print(
            f"{expected} <- {rec['alias_field']}: "
            f"comparable={rec['comparable_finite_rows']} "
            f"exact={rec['exact_equal_rows']} "
            f"max_abs_diff={rec['max_absolute_difference']} "
            f"v220_finite={rec['v220_finite_rows']} "
            f"v1291_finite={rec['v1291_alias_finite_rows']}"
        )
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(
        "alias_projection:             "
        "skew_25delta <- skew_25delta_iv_30d; "
        "atm_term_slope <- atm_term_slope_annualized"
    )
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
