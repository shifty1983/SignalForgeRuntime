
from __future__ import annotations

import argparse
import ast
import json
import math
from pathlib import Path
from typing import Any

VERSION = "1.0.303"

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
    "04_v1291_surface_semantic_divergence_attribution_v1303"
)

V1291_FIELDS = (
    "skew_25delta_iv_30d",
    "atm_term_slope_annualized",
    "atm_iv_30d",
    "atm_iv_60d",
    "term_dte_gap_days",
    "term_iv_change_30d_to_60d",
)

V220_FIELDS = (
    "skew_25delta",
    "atm_term_slope",
)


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


def load_index(path: Path, fields: tuple[str, ...]):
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


def exact_compare(overlap, v220, v1291, target, candidate_name, candidate_fn):
    comparable = 0
    exact = 0
    max_abs_diff = 0.0
    finite_status_mismatch = 0
    mismatch_sample = []

    for key in overlap:
        expected = v220[key].get(target)

        try:
            candidate = candidate_fn(v1291[key])
        except Exception:
            candidate = None

        efin = finite(expected)
        cfin = finite(candidate)

        if efin != cfin:
            finite_status_mismatch += 1
            if len(mismatch_sample) < 12:
                mismatch_sample.append(
                    {
                        "identity": key,
                        "expected": expected,
                        "candidate": candidate,
                        "reason": "finite_status_mismatch",
                    }
                )
            continue

        if not efin:
            continue

        comparable += 1
        diff = abs(float(expected) - float(candidate))
        max_abs_diff = max(max_abs_diff, diff)

        if diff == 0.0:
            exact += 1
        elif len(mismatch_sample) < 12:
            mismatch_sample.append(
                {
                    "identity": key,
                    "expected": expected,
                    "candidate": candidate,
                    "abs_diff": diff,
                    "reason": "numeric_mismatch",
                }
            )

    return {
        "target": target,
        "candidate": candidate_name,
        "comparable_finite_rows": comparable,
        "exact_equal_rows": exact,
        "exact_equal_fraction": (
            exact / comparable if comparable else 0.0
        ),
        "finite_status_mismatch_rows": finite_status_mismatch,
        "max_absolute_difference": max_abs_diff,
        "mismatch_sample": mismatch_sample,
    }


def discover_sources(repo: Path):
    hits = []

    for root in (repo / "tools", repo / "src"):
        if not root.exists():
            continue

        for path in root.rglob("*.py"):
            try:
                text = path.read_text(
                    encoding="utf-8-sig",
                    errors="ignore",
                )
            except Exception:
                continue

            low = text.lower()

            if (
                "skew_25delta" in low
                or "atm_term_slope" in low
                or "skew_25delta_iv_30d" in low
                or "atm_term_slope_annualized" in low
            ):
                hits.append((path, text))

    return hits


def trace_sources(repo: Path):
    traces = []

    for path, text in discover_sources(repo):
        try:
            tree = ast.parse(text)
        except Exception:
            continue

        interesting = []

        for node in ast.walk(tree):
            if not isinstance(
                node,
                (
                    ast.Assign,
                    ast.AnnAssign,
                    ast.Return,
                    ast.Dict,
                    ast.Call,
                ),
            ):
                continue

            snippet = ast.get_source_segment(text, node) or ""
            low = snippet.lower()

            if any(
                token in low
                for token in (
                    "skew_25delta",
                    "atm_term_slope",
                    "skew_25delta_iv_30d",
                    "atm_term_slope_annualized",
                    "term_iv_change_30d_to_60d",
                    "term_dte_gap_days",
                )
            ):
                interesting.append(
                    {
                        "lineno": getattr(node, "lineno", None),
                        "type": type(node).__name__,
                        "source": snippet,
                    }
                )

        if not interesting:
            continue

        seen = set()
        deduped = []

        for rec in sorted(
            interesting,
            key=lambda r: (
                r["lineno"] or 0,
                r["type"],
            ),
        ):
            key = (rec["lineno"], rec["source"])
            if key in seen:
                continue
            seen.add(key)
            deduped.append(rec)

        traces.append(
            {
                "path": str(path),
                "nodes": deduped[:120],
            }
        )

    return traces[:30]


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

    v1291 = load_index(v1291_path, V1291_FIELDS)
    v220 = load_index(v220_path, V220_FIELDS)
    overlap = sorted(set(v1291) & set(v220))

    candidates = []

    # Skew candidates.
    candidates.append(
        exact_compare(
            overlap,
            v220,
            v1291,
            "skew_25delta",
            "skew_25delta_iv_30d",
            lambda r: r.get("skew_25delta_iv_30d"),
        )
    )
    candidates.append(
        exact_compare(
            overlap,
            v220,
            v1291,
            "skew_25delta",
            "-skew_25delta_iv_30d",
            lambda r: (
                -float(r["skew_25delta_iv_30d"])
                if finite(r.get("skew_25delta_iv_30d"))
                else None
            ),
        )
    )

    # Term candidates.
    candidates.append(
        exact_compare(
            overlap,
            v220,
            v1291,
            "atm_term_slope",
            "atm_term_slope_annualized",
            lambda r: r.get("atm_term_slope_annualized"),
        )
    )
    candidates.append(
        exact_compare(
            overlap,
            v220,
            v1291,
            "atm_term_slope",
            "term_iv_change_30d_to_60d / (term_dte_gap_days/365)",
            lambda r: (
                float(r["term_iv_change_30d_to_60d"])
                / (float(r["term_dte_gap_days"]) / 365.0)
                if (
                    finite(r.get("term_iv_change_30d_to_60d"))
                    and finite(r.get("term_dte_gap_days"))
                    and float(r["term_dte_gap_days"]) != 0.0
                )
                else None
            ),
        )
    )
    candidates.append(
        exact_compare(
            overlap,
            v220,
            v1291,
            "atm_term_slope",
            "(atm_iv_60d-atm_iv_30d)/(term_dte_gap_days/365)",
            lambda r: (
                (
                    float(r["atm_iv_60d"])
                    - float(r["atm_iv_30d"])
                )
                / (float(r["term_dte_gap_days"]) / 365.0)
                if (
                    finite(r.get("atm_iv_60d"))
                    and finite(r.get("atm_iv_30d"))
                    and finite(r.get("term_dte_gap_days"))
                    and float(r["term_dte_gap_days"]) != 0.0
                )
                else None
            ),
        )
    )
    candidates.append(
        exact_compare(
            overlap,
            v220,
            v1291,
            "atm_term_slope",
            "term_iv_change_30d_to_60d",
            lambda r: r.get("term_iv_change_30d_to_60d"),
        )
    )

    best_by_target = {}

    for target in V220_FIELDS:
        subset = [
            rec for rec in candidates
            if rec["target"] == target
        ]
        subset.sort(
            key=lambda r: (
                r["exact_equal_fraction"],
                -r["finite_status_mismatch_rows"],
                -r["max_absolute_difference"],
            ),
            reverse=True,
        )
        best_by_target[target] = subset[0] if subset else None

    exact_reconstruction = {
        target: (
            rec is not None
            and rec["comparable_finite_rows"] > 0
            and rec["exact_equal_rows"] == rec["comparable_finite_rows"]
            and rec["finite_status_mismatch_rows"] == 0
        )
        for target, rec in best_by_target.items()
    }

    source_traces = trace_sources(repo)

    blockers = []

    for target, exact in exact_reconstruction.items():
        if not exact:
            blockers.append(
                f"{target}:no_exact_reconstruction_from_tested_v1291_fields"
            )

    ready = True

    if all(exact_reconstruction.values()):
        decision = (
            "V1291_CANONICAL_SURFACE_FIELDS_EXACTLY_RECONSTRUCTABLE_FROM_EXISTING_FIELDS"
        )
        next_gate = (
            "PROJECT_EXACT_RECONSTRUCTIONS_AND_BUILD_FULL_15_KEY_TARGETS"
        )
    else:
        decision = (
            "V1291_CANONICAL_SURFACE_SEMANTIC_DIVERGENCE_ATTRIBUTED"
        )
        next_gate = (
            "USE_SOURCE_TRACE_TO_BIND_MINIMUM_CANONICAL_SURFACE_REPLAY_SCOPE"
        )

    result = {
        "artifact_type": (
            "signalforge_v1291_surface_semantic_divergence_attribution"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "v220_rows": len(v220),
        "v1291_rows": len(v1291),
        "overlap_rows": len(overlap),
        "candidate_relationships": candidates,
        "best_candidate_by_target": best_by_target,
        "exact_reconstruction": exact_reconstruction,
        "source_traces": source_traces,
        "surface_rerun": False,
        "target_regeneration": False,
        "forecast_replay": False,
        "reported_reconstruction_blockers": blockers,
        "next_gate": next_gate,
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = (
        out_dir
        / "v1291_surface_semantic_divergence_attribution_v1303.json"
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

    print("--- v1291 surface-semantic divergence attribution v1.0.303 ---")
    print(f"repository root:              {repo}")
    print("surface rerun:                NO")
    print("target regeneration:          NO")
    print("Forecast replay:              NO")
    print()
    print(f"v220_rows:                    {len(v220)}")
    print(f"v1291_rows:                   {len(v1291)}")
    print(f"overlap_rows:                 {len(overlap)}")
    print()

    print("--- tested exact relationships ---")
    for rec in candidates:
        print(
            f"{rec['target']} <- {rec['candidate']}: "
            f"comparable={rec['comparable_finite_rows']} "
            f"exact={rec['exact_equal_rows']} "
            f"fraction={rec['exact_equal_fraction']:.6f} "
            f"finite_status_mismatch={rec['finite_status_mismatch_rows']} "
            f"max_abs_diff={rec['max_absolute_difference']}"
        )
    print()

    print("--- best candidate by canonical field ---")
    for target, rec in best_by_target.items():
        if rec is None:
            print(f"{target}: NONE")
        else:
            print(
                f"{target}: {rec['candidate']} "
                f"exact_fraction={rec['exact_equal_fraction']:.6f} "
                f"finite_status_mismatch={rec['finite_status_mismatch_rows']}"
            )
    print()

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(
        "exact_reconstruction:          "
        f"{exact_reconstruction}"
    )
    print(
        f"source_trace_file_count:       {len(source_traces)}"
    )
    print(
        "next_gate:                    "
        f"{next_gate}"
    )
    print(f"evidence:                     {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
