
from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import math
import shutil
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.314"

V1291_PANEL_REL = Path(
    "artifacts/current_run/"
    "04_Greek_only_quarter_native_full_surface_targets_v1291/"
    "historical_physical_surface_panel_v1291.jsonl"
)
V1313_REL = Path(
    "artifacts/current_run/"
    "04_physical_surface_semantic_closure_v1313/"
    "physical_surface_semantic_closure_v1313.json"
)
V1304_REL = Path(
    "artifacts/current_run/"
    "04_canonical_surface_minimum_replay_scope_binding_v1304/"
    "canonical_surface_minimum_replay_scope_binding_v1304.json"
)
V1309_REL = Path(
    "artifacts/current_run/"
    "04_v1291_external_alias_producer_binding_v1309/"
    "v1291_external_alias_producer_binding_v1309.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_physical_surface_semantic_closure_v1314"
)

HORIZONS = (5, 10, 20, 40, 60)
COORDINATES = (
    "atm_iv_30d",
    "skew_25delta",
    "atm_term_slope",
)
EXPECTED_TARGET_KEYS = {
    f"{coord}|{h}"
    for coord in COORDINATES
    for h in HORIZONS
}

ALIAS_TO_CANONICAL = {
    "skew_25delta_iv_30d": "skew_25delta",
    "atm_term_slope_annualized": "atm_term_slope",
}

HARD_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="ignore")


def free_gib(path: Path) -> float:
    return shutil.disk_usage(path).free / (1024 ** 3)


def finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except Exception:
        return False


def load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load module: {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def discover_v1220_builder(repo: Path) -> Path:
    candidates = []
    root = repo / "tools/workflow/forecasting"

    for path in root.rglob("*.py"):
        try:
            text = read_text(path)
        except Exception:
            continue

        if "def build_forward_targets" not in text:
            continue
        if "COORDINATES" not in text:
            continue
        if "HORIZONS" not in text:
            continue

        score = 0
        low = path.name.lower()
        if "1220" in low:
            score += 100
        if "physical" in low:
            score += 20
        if "surface" in low:
            score += 20

        candidates.append((score, path.resolve()))

    if not candidates:
        raise RuntimeError(
            "could not locate v1220-compatible build_forward_targets source"
        )

    candidates.sort(
        key=lambda r: (-r[0], str(r[1]).lower())
    )

    return candidates[0][1]


def extract_v1220_contract(path: Path) -> dict[str, Any]:
    text = read_text(path)
    tree = ast.parse(text, filename=str(path))

    coordinates = None
    horizons = None
    has_builder = False

    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            if node.name == "build_forward_targets":
                has_builder = True

        if isinstance(node, ast.Assign):
            names = [
                t.id
                for t in node.targets
                if isinstance(t, ast.Name)
            ]

            if "COORDINATES" in names:
                try:
                    coordinates = ast.literal_eval(node.value)
                except Exception:
                    coordinates = None

            if "HORIZONS" in names:
                try:
                    horizons = ast.literal_eval(node.value)
                except Exception:
                    horizons = None

    return {
        "source": str(path),
        "has_build_forward_targets": has_builder,
        "coordinates": coordinates,
        "horizons": horizons,
        "source_contains_skew_25delta":
            "skew_25delta" in text,
        "source_contains_atm_term_slope":
            "atm_term_slope" in text,
        "source_contains_atm_iv_30d":
            "atm_iv_30d" in text,
    }


def source_contains_v1195_canonical_names(
    path: Path,
) -> dict[str, Any]:
    text = read_text(path)
    return {
        "source": str(path),
        "contains_surface_from_rows":
            "def surface_from_rows" in text,
        "contains_atm_iv_30d":
            "atm_iv_30d" in text,
        "contains_skew_25delta":
            "skew_25delta" in text,
        "contains_atm_term_slope":
            "atm_term_slope" in text,
    }


def project_panel(
    source: Path,
    output: Path,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    symbols = set()
    dates = set()

    counts = {
        "row_count": 0,
        "atm_iv_30d_finite": 0,
        "skew_25delta_finite": 0,
        "atm_term_slope_finite": 0,
        "skew_projection_count": 0,
        "term_projection_count": 0,
        "july10_rows": 0,
        "aug27_rows": 0,
    }

    with (
        source.open(
            "r",
            encoding="utf-8-sig",
            errors="strict",
        ) as src,
        output.open(
            "w",
            encoding="utf-8",
            newline="\n",
        ) as dst,
    ):
        for line in src:
            s = line.strip()
            if not s:
                continue

            row = json.loads(s)
            out = dict(row)

            if "skew_25delta" not in out:
                out["skew_25delta"] = out.get(
                    "skew_25delta_iv_30d"
                )
                counts["skew_projection_count"] += 1

            if "atm_term_slope" not in out:
                out["atm_term_slope"] = out.get(
                    "atm_term_slope_annualized"
                )
                counts["term_projection_count"] += 1

            counts["row_count"] += 1

            if finite(out.get("atm_iv_30d")):
                counts["atm_iv_30d_finite"] += 1
            if finite(out.get("skew_25delta")):
                counts["skew_25delta_finite"] += 1
            if finite(out.get("atm_term_slope")):
                counts["atm_term_slope_finite"] += 1

            symbol = str(
                out.get("symbol") or ""
            ).strip().upper()

            date = str(
                out.get("quote_date")
                or out.get("decision_date")
                or out.get("observation_date")
                or ""
            )[:10]

            if symbol:
                symbols.add(symbol)
            if len(date) == 10:
                dates.add(date)

            if date == "2026-07-10":
                counts["july10_rows"] += 1
            if date == "2026-08-27":
                counts["aug27_rows"] += 1

            rows.append(out)

            dst.write(
                json.dumps(
                    out,
                    separators=(",", ":"),
                    allow_nan=False,
                )
                + "\n"
            )

    counts["symbol_count"] = len(symbols)
    counts["date_count"] = len(dates)
    counts["first_date"] = (
        min(dates) if dates else None
    )
    counts["last_date"] = (
        max(dates) if dates else None
    )

    return rows, counts


def write_jsonl(
    path: Path,
    rows: list[dict[str, Any]],
) -> None:
    with path.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as fh:
        for row in rows:
            fh.write(
                json.dumps(
                    row,
                    separators=(",", ":"),
                    allow_nan=False,
                )
                + "\n"
            )


def validate_targets(
    rows: list[dict[str, Any]],
    expected_rows: int,
) -> dict[str, Any]:
    union = set()
    rows_with_targets = 0
    found_true = {
        key: 0
        for key in EXPECTED_TARGET_KEYS
    }
    finite_change = {
        key: 0
        for key in EXPECTED_TARGET_KEYS
    }

    for row in rows:
        ft = row.get("forward_targets")
        if not isinstance(ft, dict):
            continue

        rows_with_targets += 1
        union.update(ft.keys())

        for key in EXPECTED_TARGET_KEYS:
            payload = ft.get(key)
            if not isinstance(payload, dict):
                continue

            if payload.get("target_found") is True:
                found_true[key] += 1

            if finite(payload.get("change")):
                finite_change[key] += 1

    blockers = []

    if len(rows) != expected_rows:
        blockers.append(
            f"target_row_count:{len(rows)}!={expected_rows}"
        )

    if rows_with_targets != expected_rows:
        blockers.append(
            "rows_with_forward_targets:"
            f"{rows_with_targets}!={expected_rows}"
        )

    if union != EXPECTED_TARGET_KEYS:
        blockers.append(
            "forward_target_root_keys_not_exact_15"
        )

    for key in sorted(EXPECTED_TARGET_KEYS):
        if found_true[key] <= 0:
            blockers.append(
                f"{key}:zero_target_found_true"
            )

        if finite_change[key] <= 0:
            blockers.append(
                f"{key}:zero_finite_change"
            )

    return {
        "is_ready": not blockers,
        "target_row_count": len(rows),
        "rows_with_forward_targets":
            rows_with_targets,
        "target_root_key_count": len(union),
        "target_root_keys": sorted(union),
        "target_found_true_counts": found_true,
        "finite_change_counts": finite_change,
        "blocker_count": len(blockers),
        "blockers": blockers,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    panel_path = repo / V1291_PANEL_REL
    p1313 = repo / V1313_REL
    p1304 = repo / V1304_REL
    p1309 = repo / V1309_REL

    for label, path in (
        ("v1291 panel", panel_path),
        ("v1313 evidence", p1313),
        ("v1304 evidence", p1304),
        ("v1309 evidence", p1309),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"missing {label}: {path}"
            )

    free = free_gib(repo)
    if free - RESERVE_GIB < HARD_FLOOR_GIB:
        raise RuntimeError(
            f"disk floor failed: free={free:.3f} GiB "
            f"reserve={RESERVE_GIB:.1f} "
            f"hard_floor={HARD_FLOOR_GIB:.1f}"
        )

    e1313 = read_json(p1313)
    e1304 = read_json(p1304)
    e1309 = read_json(p1309)

    term_identity = (
        e1313
        .get("term_identity")
        or e1313
        .get("semantic_binding", {})
        .get("term_numeric_identity")
    )

    if not isinstance(term_identity, dict):
        raise RuntimeError(
            "v1313 evidence lacks term numeric identity"
        )

    if not (
        term_identity.get("compared_rows", 0) > 0
        and term_identity.get("matched_rows")
        == term_identity.get("compared_rows")
    ):
        raise RuntimeError(
            "v1313 did not prove exact v1291 term-slope numeric identity"
        )

    producer_rec = e1309.get(
        "selected_external_alias_producer"
    )
    if not isinstance(producer_rec, dict):
        raise RuntimeError(
            "v1309 lacks selected alias producer"
        )

    v1193_source = Path(
        producer_rec["path"]
    ).resolve()

    owner = e1304.get("canonical_surface_owner")
    if not isinstance(owner, dict):
        raise RuntimeError(
            "v1304 lacks canonical surface owner"
        )

    v1195_source = Path(
        owner["path"]
    ).resolve()

    alias_skew = (
        e1313
        .get("alias_skew")
        or e1313
        .get("semantic_binding", {})
        .get("v1193_alias_skew")
    )

    if not isinstance(alias_skew, dict):
        raise RuntimeError(
            "v1313 evidence lacks v1193 skew semantic binding"
        )

    if alias_skew.get("put_minus_call") is not True:
        raise RuntimeError(
            "v1313 did not prove v1193 skew orientation "
            "as put IV minus call IV"
        )

    builder_path = discover_v1220_builder(repo)
    builder_contract = extract_v1220_contract(
        builder_path
    )

    canonical_name_contract = (
        builder_contract["has_build_forward_targets"]
        and builder_contract["source_contains_atm_iv_30d"]
        and builder_contract["source_contains_skew_25delta"]
        and builder_contract["source_contains_atm_term_slope"]
    )

    coords = builder_contract.get("coordinates")
    if isinstance(coords, dict):
        canonical_name_contract = (
            canonical_name_contract
            and set(coords.keys())
            == set(COORDINATES)
        )

    v1195_names = source_contains_v1195_canonical_names(
        v1195_source
    )

    if not canonical_name_contract:
        raise RuntimeError(
            "v1220 target contract does not bind exact canonical "
            "coordinates atm_iv_30d, skew_25delta, atm_term_slope"
        )

    if not v1195_names["contains_surface_from_rows"]:
        raise RuntimeError(
            "v1195 source no longer exposes surface_from_rows"
        )

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    projected_path = (
        out_dir
        / "historical_physical_surface_panel_canonical_v1314.jsonl"
    )
    targets_path = (
        out_dir
        / "historical_physical_surface_forward_targets_canonical_v1314.jsonl"
    )

    print("--- physical-surface semantic closure v1.0.314 ---")
    print(f"repository root:              {repo}")
    print(f"v1291 panel:                  {panel_path}")
    print("Greek reads:                  NO")
    print("v220 numeric parity:          NOT REQUIRED")
    print("Forecast replay:              NO")
    print("Opportunity/Construction:     NO")
    print()
    print("--- accepted semantic evidence ---")
    print(
        "v1193 skew put-minus-call:     "
        f"{alias_skew.get('put_minus_call')}"
    )
    print(
        "v1291 term identity rows:      "
        f"{term_identity.get('matched_rows')}/"
        f"{term_identity.get('compared_rows')}"
    )
    print(
        "v1291 term max abs diff:       "
        f"{term_identity.get('max_abs_diff')}"
    )
    print(
        "v1220 canonical coordinate contract:"
        f" {coords}"
    )
    print(
        "v1195 surface_from_rows bound: "
        f"{v1195_names['contains_surface_from_rows']}"
    )
    print()

    panel_rows, projection = project_panel(
        panel_path,
        projected_path,
    )

    panel_blockers = []

    if projection["row_count"] != 250239:
        panel_blockers.append(
            f"panel_row_count:{projection['row_count']}!=250239"
        )

    if projection["symbol_count"] != 193:
        panel_blockers.append(
            f"symbol_count:{projection['symbol_count']}!=193"
        )

    if projection["date_count"] != 1317:
        panel_blockers.append(
            f"date_count:{projection['date_count']}!=1317"
        )

    if projection["first_date"] != "2021-06-01":
        panel_blockers.append(
            "first_date:"
            f"{projection['first_date']}!=2021-06-01"
        )

    if projection["last_date"] != "2026-08-27":
        panel_blockers.append(
            "last_date:"
            f"{projection['last_date']}!=2026-08-27"
        )

    if projection["july10_rows"] != 193:
        panel_blockers.append(
            f"july10_rows:{projection['july10_rows']}!=193"
        )

    if projection["aug27_rows"] != 193:
        panel_blockers.append(
            f"aug27_rows:{projection['aug27_rows']}!=193"
        )

    for key in (
        "atm_iv_30d_finite",
        "skew_25delta_finite",
        "atm_term_slope_finite",
    ):
        if projection[key] <= 0:
            panel_blockers.append(
                f"{key}:zero"
            )

    if panel_blockers:
        result = {
            "artifact_type":
                "signalforge_physical_surface_semantic_closure",
            "runtime_version": VERSION,
            "is_ready": False,
            "decision":
                "PHYSICAL_SURFACE_CANONICAL_PROJECTION_BLOCKED",
            "projection": projection,
            "blocker_count": len(panel_blockers),
            "blockers": panel_blockers,
            "next_gate":
                "RECONCILE_ONLY_REPORTED_CANONICAL_PROJECTION_BLOCKER",
        }

        out_path = (
            out_dir
            / "physical_surface_semantic_closure_v1314.json"
        )
        out_path.write_text(
            json.dumps(
                result,
                indent=2,
                sort_keys=True,
                default=str,
            ) + "\n",
            encoding="utf-8",
        )

        print("--- compact result ---")
        print("is_ready:                     False")
        print(
            "decision:                     "
            "PHYSICAL_SURFACE_CANONICAL_PROJECTION_BLOCKED"
        )
        print(
            f"blocker_count:                "
            f"{len(panel_blockers)}"
        )
        for blocker in panel_blockers:
            print(f"  BLOCKER: {blocker}")
        print(
            "next_gate:                    "
            "RECONCILE_ONLY_REPORTED_CANONICAL_PROJECTION_BLOCKER"
        )
        print(f"evidence:                     {out_path}")
        return 1

    module = load_module(
        builder_path,
        "sf_v1220_target_builder_v1314",
    )
    builder = getattr(
        module,
        "build_forward_targets",
        None,
    )

    if not callable(builder):
        raise RuntimeError(
            "v1220-compatible source lacks callable build_forward_targets"
        )

    built = builder(panel_rows)

    if (
        not isinstance(built, tuple)
        or not built
    ):
        raise RuntimeError(
            "build_forward_targets returned unexpected shape"
        )

    target_rows = built[0]
    target_coverage = (
        built[1] if len(built) > 1 else None
    )

    if not isinstance(target_rows, list):
        target_rows = list(target_rows)

    write_jsonl(
        targets_path,
        target_rows,
    )

    target_validation = validate_targets(
        target_rows,
        projection["row_count"],
    )

    blockers = list(
        target_validation["blockers"]
    )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_physical_surface_semantic_closure",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "PHYSICAL_SURFACE_SEMANTICS_AND_FULL_15_KEY_TARGETS_CLOSED"
            if ready
            else "PHYSICAL_SURFACE_FULL_TARGET_CLOSURE_BLOCKED"
        ),
        "governance": {
            "v220_numeric_parity_required": False,
            "v220_role":
                "stale physical base; semantic/schema reference only",
            "greek_partition_reread": False,
            "quote_reread": False,
            "open_interest_reread": False,
            "forecast_replay": False,
            "downstream_advance": False,
        },
        "semantic_authority": {
            "v1193_source": str(v1193_source),
            "v1193_skew_put_minus_call": True,
            "v1291_term_identity": term_identity,
            "v1195_source": str(v1195_source),
            "v1195_surface_from_rows_bound":
                v1195_names["contains_surface_from_rows"],
            "v1220_target_builder": str(builder_path),
            "v1220_contract": builder_contract,
        },
        "canonical_projection": {
            "mapping": ALIAS_TO_CANONICAL,
            "panel": str(projected_path),
            **projection,
        },
        "target_generation": {
            "targets": str(targets_path),
            "coverage_return": target_coverage,
            **target_validation,
        },
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "DOCUMENT_AND_MARK_PHYSICAL_SURFACE_TARGET_SUBLAYER_COMPLETE_ACCEPTED"
            if ready
            else "RECONCILE_ONLY_REPORTED_FULL_TARGET_CLOSURE_BLOCKER"
        ),
    }

    out_path = (
        out_dir
        / "physical_surface_semantic_closure_v1314.json"
    )
    out_path.write_text(
        json.dumps(
            result,
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    print("--- canonical projection ---")
    print(
        f"canonical_panel_rows:         "
        f"{projection['row_count']}"
    )
    print(
        f"canonical_symbols:            "
        f"{projection['symbol_count']}"
    )
    print(
        f"canonical_dates:              "
        f"{projection['date_count']}"
    )
    print(
        f"July10_rows:                  "
        f"{projection['july10_rows']}"
    )
    print(
        f"Aug27_rows:                   "
        f"{projection['aug27_rows']}"
    )
    print(
        f"skew_finite:                  "
        f"{projection['skew_25delta_finite']}"
    )
    print(
        f"term_finite:                  "
        f"{projection['atm_term_slope_finite']}"
    )
    print()

    print("--- full forward-target validation ---")
    print(
        f"target_rows:                  "
        f"{target_validation['target_row_count']}"
    )
    print(
        f"target_root_key_count:        "
        f"{target_validation['target_root_key_count']}"
    )
    print(
        f"target_blocker_count:         "
        f"{target_validation['blocker_count']}"
    )
    for blocker in target_validation["blockers"]:
        print(f"  BLOCKER: {blocker}")
    print()

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(
        f"decision:                     "
        f"{result['decision']}"
    )
    print("v220_numeric_parity_required: False")
    print("greek_partition_reread:       False")
    print(
        f"canonical_panel_rows:         "
        f"{projection['row_count']}"
    )
    print(
        f"canonical_symbols:            "
        f"{projection['symbol_count']}"
    )
    print(
        f"canonical_dates:              "
        f"{projection['date_count']}"
    )
    print(
        f"target_root_key_count:        "
        f"{target_validation['target_root_key_count']}"
    )
    print(f"blocker_count:                {len(blockers)}")
    print(
        f"next_gate:                    "
        f"{result['next_gate']}"
    )
    print(f"evidence:                     {out_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
