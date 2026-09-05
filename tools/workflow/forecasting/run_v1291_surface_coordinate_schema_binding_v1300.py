
from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from pathlib import Path
from typing import Any

VERSION = "1.0.300"

PANEL_REL = Path(
    "artifacts/current_run/"
    "04_Greek_only_quarter_native_full_surface_targets_v1291/"
    "historical_physical_surface_panel_v1291.jsonl"
)
TARGETS_REL = Path(
    "artifacts/current_run/"
    "04_Greek_only_quarter_native_full_surface_targets_v1291/"
    "historical_physical_surface_forward_targets_v1291.jsonl"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1291_surface_coordinate_schema_binding_v1300"
)

COORDS = ("atm_iv_30d", "skew_25delta", "atm_term_slope")
HORIZONS = (5, 10, 20, 40, 60)


def finite(v: Any) -> bool:
    try:
        return math.isfinite(float(v))
    except Exception:
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    panel = repo / PANEL_REL
    targets = repo / TARGETS_REL

    for label, path in (
        ("v1291 panel", panel),
        ("v1291 targets", targets),
    ):
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    panel_rows = 0
    all_keys = Counter()
    coord_present = Counter()
    coord_nonnull = Counter()
    coord_finite = Counter()
    sample_rows = {coord: None for coord in COORDS}
    date_counts = {coord: set() for coord in COORDS}
    symbol_counts = {coord: set() for coord in COORDS}

    with panel.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            row = json.loads(s)
            if not isinstance(row, dict):
                continue

            panel_rows += 1
            all_keys.update(row.keys())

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

            for coord in COORDS:
                if coord in row:
                    coord_present[coord] += 1
                value = row.get(coord)
                if value is not None:
                    coord_nonnull[coord] += 1
                if finite(value):
                    coord_finite[coord] += 1
                    if symbol:
                        symbol_counts[coord].add(symbol)
                    if len(day) == 10:
                        date_counts[coord].add(day)
                    if sample_rows[coord] is None:
                        sample_rows[coord] = {
                            "symbol": symbol,
                            "date": day,
                            "value": value,
                            "keys": sorted(row.keys()),
                        }

    target_rows = 0
    target_root_key_union = set()
    target_root_key_counts = Counter()

    with targets.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            row = json.loads(s)
            if not isinstance(row, dict):
                continue

            target_rows += 1
            ft = row.get("forward_targets")
            if isinstance(ft, dict):
                target_root_key_union.update(ft.keys())
                target_root_key_counts.update(ft.keys())

    expected_target_keys = {
        f"{coord}|{h}"
        for coord in COORDS
        for h in HORIZONS
    }

    missing_panel_coords = [
        coord for coord in COORDS if coord_present[coord] == 0
    ]
    zero_finite_coords = [
        coord for coord in COORDS if coord_finite[coord] == 0
    ]
    missing_target_keys = sorted(
        expected_target_keys - target_root_key_union
    )

    blockers = []
    if panel_rows != 250239:
        blockers.append(
            f"unexpected_v1291_panel_row_count:{panel_rows}"
        )
    if target_rows != panel_rows:
        blockers.append(
            f"v1291_target_row_count_mismatch:{target_rows}!={panel_rows}"
        )
    if missing_panel_coords:
        blockers.append(
            "panel_missing_coordinate_fields:"
            + ",".join(missing_panel_coords)
        )
    if zero_finite_coords:
        blockers.append(
            "panel_zero_finite_coordinates:"
            + ",".join(zero_finite_coords)
        )

    # Missing target keys are the known open issue, not a blocker to this
    # schema-binding diagnostic.
    ready = not blockers

    if ready:
        if missing_target_keys:
            decision = (
                "V1291_PANEL_HAS_ALL_PHYSICAL_COORDINATES_"
                "BUT_TARGET_ARTIFACT_OMITS_SKEW_TERM_KEYS"
            )
            next_gate = (
                "TRACE_V1291_TARGET_GENERATION_GLOBAL_BINDING_"
                "WITHOUT_REBUILDING_SURFACE"
            )
        else:
            decision = (
                "V1291_PANEL_AND_TARGET_COORDINATE_SCHEMA_COMPLETE"
            )
            next_gate = (
                "DOCUMENT_AND_CLOSE_PHYSICAL_SURFACE_TARGET_SUBLAYER"
            )
    else:
        decision = "V1291_SURFACE_COORDINATE_SCHEMA_BINDING_BLOCKED"
        next_gate = "RECONCILE_ONLY_REPORTED_PANEL_SCHEMA_BLOCKER"

    result = {
        "artifact_type": (
            "signalforge_v1291_surface_coordinate_schema_binding"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "panel_rows": panel_rows,
        "target_rows": target_rows,
        "panel_key_count": len(all_keys),
        "panel_keys": sorted(all_keys),
        "coordinate_presence": {
            coord: {
                "present_rows": coord_present[coord],
                "nonnull_rows": coord_nonnull[coord],
                "finite_rows": coord_finite[coord],
                "finite_date_count": len(date_counts[coord]),
                "finite_symbol_count": len(symbol_counts[coord]),
                "sample": sample_rows[coord],
            }
            for coord in COORDS
        },
        "target_root_key_union": sorted(target_root_key_union),
        "target_root_key_counts": dict(target_root_key_counts),
        "expected_target_keys": sorted(expected_target_keys),
        "missing_target_keys": missing_target_keys,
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
        / "v1291_surface_coordinate_schema_binding_v1300.json"
    )
    out_path.write_text(
        json.dumps(result, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- v1291 surface-coordinate schema binding v1.0.300 ---")
    print(f"repository root:              {repo}")
    print("surface rerun:                NO")
    print("target regeneration:          NO")
    print("Forecast replay:              NO")
    print()
    print(f"panel_rows:                   {panel_rows}")
    print(f"target_rows:                  {target_rows}")
    print(f"panel_key_count:              {len(all_keys)}")
    print()
    print("--- physical coordinate coverage ---")
    for coord in COORDS:
        rec = result["coordinate_presence"][coord]
        print(
            f"{coord}: present={rec['present_rows']} "
            f"nonnull={rec['nonnull_rows']} "
            f"finite={rec['finite_rows']} "
            f"dates={rec['finite_date_count']} "
            f"symbols={rec['finite_symbol_count']}"
        )
    print()
    print("--- target root schema ---")
    print(f"target_root_key_count:        {len(target_root_key_union)}")
    print(
        f"target_root_keys:             "
        f"{sorted(target_root_key_union)}"
    )
    print(
        f"missing_target_keys:          {missing_target_keys}"
    )
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
