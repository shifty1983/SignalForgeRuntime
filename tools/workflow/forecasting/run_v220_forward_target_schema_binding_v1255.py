
from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.255"

V220_TARGET_REL = Path(
    "artifacts/current_run/04_full_physical_surface_targets_v1220/"
    "historical_physical_surface_forward_targets_v1220.jsonl"
)
V220_SUMMARY_REL = Path(
    "artifacts/current_run/04_full_physical_surface_targets_v1220/"
    "full_physical_surface_targets_summary_v1220.json"
)
V220_CONTRACT_REL = Path(
    "artifacts/current_run/04_full_physical_surface_targets_v1220/"
    "full_physical_surface_targets_contract_v1220.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v220_forward_target_schema_binding_v1255"
)

SAMPLE_ROWS = 25
DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ].*)?$")
TARGET_KEY_RE = re.compile(
    r"^(?P<coordinate>[^|]+)\|(?P<horizon>\d+)$"
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def date_like(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    return bool(DATE_RE.match(value.strip()))


def finite_number(value: Any) -> bool:
    try:
        x = float(value)
        return x == x and x not in (float("inf"), float("-inf"))
    except Exception:
        return False


def candidate_identity_fields(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {}

    all_keys = sorted(
        set().union(*(row.keys() for row in rows))
    )

    records = []

    for key in all_keys:
        values = [
            row.get(key)
            for row in rows
            if key in row
        ]

        scalar_values = [
            v
            for v in values
            if not isinstance(v, (dict, list))
        ]

        date_count = sum(
            1
            for v in scalar_values
            if date_like(v)
        )

        unique = []
        seen = set()

        for v in scalar_values:
            marker = repr(v)
            if marker not in seen:
                seen.add(marker)
                unique.append(v)

        records.append({
            "key": key,
            "value_type_names": sorted({
                type(v).__name__
                for v in values
            }),
            "present_count": len(values),
            "scalar_count": len(scalar_values),
            "date_like_count": date_count,
            "all_present_scalar_values_date_like": (
                bool(scalar_values)
                and date_count == len(scalar_values)
            ),
            "unique_sample": unique[:10],
        })

    date_candidates = [
        rec
        for rec in records
        if rec[
            "all_present_scalar_values_date_like"
        ]
    ]

    return {
        "top_level_key_count": len(all_keys),
        "top_level_keys": all_keys,
        "field_records": records,
        "date_candidates": date_candidates,
    }


def inspect_forward_targets(rows: list[dict[str, Any]]) -> dict[str, Any]:
    containers = []

    for row in rows:
        value = row.get("forward_targets")
        if isinstance(value, dict):
            containers.append(value)

    if not containers:
        return {
            "forward_targets_present": False,
            "container_count": 0,
            "target_key_count": 0,
            "target_keys": [],
            "coordinates": [],
            "horizons": [],
            "key_parse_failures": [],
            "value_schema": {},
        }

    keys = sorted(
        set().union(*(container.keys() for container in containers))
    )

    parsed = []
    failures = []

    for key in keys:
        m = TARGET_KEY_RE.match(str(key))
        if not m:
            failures.append(str(key))
            continue

        parsed.append({
            "key": str(key),
            "coordinate": m.group("coordinate"),
            "horizon": int(m.group("horizon")),
        })

    value_fields = {}

    for key in keys:
        observed = []

        for container in containers:
            if key in container:
                observed.append(
                    container[key]
                )

        field_names = set()
        type_names = set()

        for value in observed:
            type_names.add(type(value).__name__)
            if isinstance(value, dict):
                field_names.update(value.keys())

        value_fields[str(key)] = {
            "value_type_names": sorted(type_names),
            "dict_fields": sorted(field_names),
            "sample": observed[:2],
        }

    coordinates = sorted({
        item["coordinate"]
        for item in parsed
    })
    horizons = sorted({
        item["horizon"]
        for item in parsed
    })

    return {
        "forward_targets_present": True,
        "container_count": len(containers),
        "target_key_count": len(keys),
        "target_keys": keys,
        "parsed_target_keys": parsed,
        "coordinates": coordinates,
        "horizons": horizons,
        "key_parse_failures": failures,
        "value_schema": value_fields,
    }


def infer_date_field(
    identity: dict[str, Any],
) -> tuple[str | None, list[str]]:
    candidates = identity.get(
        "date_candidates"
    ) or []

    names = [
        rec["key"]
        for rec in candidates
    ]

    preference = (
        "observation_date",
        "surface_date",
        "quote_date",
        "decision_date",
        "date",
        "as_of_date",
        "current_date",
        "feature_date",
    )

    for preferred in preference:
        if preferred in names:
            return preferred, names

    if len(names) == 1:
        return names[0], names

    return None, names


def bind_coordinates(
    forward: dict[str, Any],
) -> dict[str, Any]:
    coordinates = forward.get(
        "coordinates"
    ) or []

    bound = {
        "atm": None,
        "skew": None,
        "term": None,
    }

    for coord in coordinates:
        low = coord.lower()

        if (
            bound["atm"] is None
            and "atm" in low
            and "iv" in low
            and "term" not in low
        ):
            bound["atm"] = coord

        if (
            bound["skew"] is None
            and "skew" in low
        ):
            bound["skew"] = coord

        if (
            bound["term"] is None
            and "term" in low
            and "slope" in low
        ):
            bound["term"] = coord

    return bound


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v220_targets": repo / V220_TARGET_REL,
        "v220_summary": repo / V220_SUMMARY_REL,
        "v220_contract": repo / V220_CONTRACT_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing required {label}: {path}"
            )

    wf = read_json(
        required["workflow"]
    )

    if (
        wf.get("active_next_stage_id")
        != "04j_structure_valuation"
    ):
        raise RuntimeError(
            "workflow/current active stage is not 04j"
        )

    free_gib = (
        shutil.disk_usage(repo).free
        / (1024 ** 3)
    )

    if (
        free_gib - DISK_RESERVE_GIB
        < DISK_FLOOR_GIB
    ):
        raise RuntimeError(
            "disk safety floor failed"
        )

    print(
        "--- v220 forward-target schema binding v1.0.255 ---"
    )
    print(
        "Forecast replay:              NO"
    )
    print(
        "Forecast history read:        NO"
    )
    print(
        "model load:                   NO"
    )
    print(
        "source mutation:              NO"
    )
    print(
        f"sample row target:            {SAMPLE_ROWS}"
    )
    print()

    rows = []

    with required[
        "v220_targets"
    ].open(
        "r",
        encoding="utf-8-sig",
        errors="ignore",
    ) as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue

            obj = json.loads(s)

            if isinstance(obj, dict):
                rows.append(obj)

            if len(rows) >= SAMPLE_ROWS:
                break

    if not rows:
        raise RuntimeError(
            "v220 forward-target JSONL yielded zero sample rows"
        )

    identity = candidate_identity_fields(
        rows
    )
    forward = inspect_forward_targets(
        rows
    )
    bound_date, all_date_candidates = (
        infer_date_field(
            identity
        )
    )
    bound_coordinates = bind_coordinates(
        forward
    )

    print(
        "--- top-level row identity ---"
    )
    print(
        f"top_level_keys:               "
        f"{identity['top_level_keys']}"
    )
    print(
        f"date_candidates:              "
        f"{all_date_candidates}"
    )
    print(
        f"bound_date_field:             "
        f"{bound_date}"
    )
    print()

    print(
        "--- forward_targets grammar ---"
    )
    print(
        f"forward_targets_present:      "
        f"{forward['forward_targets_present']}"
    )
    print(
        f"target_key_count:             "
        f"{forward['target_key_count']}"
    )
    print(
        f"coordinates:                  "
        f"{forward['coordinates']}"
    )
    print(
        f"horizons:                     "
        f"{forward['horizons']}"
    )
    print(
        f"key_parse_failures:           "
        f"{forward['key_parse_failures']}"
    )
    print(
        f"bound_coordinates:            "
        f"{bound_coordinates}"
    )
    print()

    blockers = []
    warnings = []

    if bound_date is None:
        blockers.append(
            "exact_top_level_date_field_not_uniquely_bound:"
            + ",".join(
                all_date_candidates
            )
        )

    if not forward[
        "forward_targets_present"
    ]:
        blockers.append(
            "forward_targets_container_absent"
        )

    if forward[
        "key_parse_failures"
    ]:
        blockers.append(
            "one_or_more_forward_target_keys_do_not_match_coordinate_pipe_horizon"
        )

    if sorted(
        forward[
            "horizons"
        ]
    ) != [5, 10, 20, 40, 60]:
        blockers.append(
            "forward_target_horizons_not_exact_5_10_20_40_60:"
            + ",".join(
                str(x)
                for x in forward["horizons"]
            )
        )

    for name, value in bound_coordinates.items():
        if value is None:
            blockers.append(
                f"physical_coordinate_not_bound:{name}"
            )

    # Require the per-target record to expose the fields v220 clearly showed
    # in the failure output, without guessing target inclusion yet.
    required_value_fields = {
        "change",
        "target_found",
        "requested_horizon_days",
    }

    missing_field_keys = []

    for parsed in forward[
        "parsed_target_keys"
    ]:
        schema = forward[
            "value_schema"
        ][parsed["key"]]
        fields = set(
            schema["dict_fields"]
        )

        missing = sorted(
            required_value_fields - fields
        )

        if missing:
            missing_field_keys.append({
                "key": parsed["key"],
                "missing": missing,
            })

    if missing_field_keys:
        blockers.append(
            "one_or_more_forward_target_records_missing_required_fields"
        )

    ready = not blockers

    if ready:
        decision = (
            "V220_WIDE_FORWARD_TARGET_SCHEMA_BOUND"
        )
        next_gate = (
            "REBUILD_FULL_HISTORY_MATERIALIZATION_DESIGN_USING_WIDE_FORWARD_TARGET_SCHEMA"
        )
    else:
        decision = (
            "V220_WIDE_FORWARD_TARGET_SCHEMA_BINDING_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_EXACT_V220_ROW_IDENTITY_OR_TARGET_GRAMMAR"
        )

    out_dir = (
        repo / OUT_DIR_REL
    )
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    evidence = {
        "artifact_type": (
            "signalforge_v220_wide_forward_target_schema_binding_evidence"
        ),
        "runtime_version": VERSION,
        "sample_row_count": len(rows),
        "identity": identity,
        "forward_targets": forward,
        "bound_date_field": bound_date,
        "all_date_candidates": all_date_candidates,
        "bound_coordinates": bound_coordinates,
        "required_forward_target_value_fields": sorted(
            required_value_fields
        ),
        "missing_required_value_field_records": (
            missing_field_keys
        ),
        "forecast_replay_used": False,
        "forecast_history_read_used": False,
        "model_load_used": False,
        "source_mutation_used": False,
    }

    evidence_path = (
        out_dir
        / "v220_wide_forward_target_schema_binding_evidence_v1255.json"
    )
    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_v220_wide_forward_target_schema_binding_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "sample_row_count": len(rows),
        "top_level_keys": identity[
            "top_level_keys"
        ],
        "bound_date_field": bound_date,
        "date_candidates": all_date_candidates,
        "forward_target_key_count": forward[
            "target_key_count"
        ],
        "coordinates": forward[
            "coordinates"
        ],
        "horizons": forward[
            "horizons"
        ],
        "bound_coordinates": bound_coordinates,
        "forward_target_value_required_fields": sorted(
            required_value_fields
        ),
        "full_history_materialization_authorized": False,
        "warning_count": len(
            warnings
        ),
        "warnings": warnings,
        "blocker_count": len(
            blockers
        ),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(
            evidence_path
        ),
    }

    summary_path = (
        out_dir
        / "v220_wide_forward_target_schema_binding_summary_v1255.json"
    )
    write_json(
        summary_path,
        summary,
    )

    print(
        "--- compact result ---"
    )
    print(
        f"is_ready:                     "
        f"{ready}"
    )
    print(
        f"decision:                     "
        f"{decision}"
    )
    print(
        f"sample_row_count:             "
        f"{len(rows)}"
    )
    print(
        f"bound_date_field:             "
        f"{bound_date}"
    )
    print(
        f"date_candidates:              "
        f"{all_date_candidates}"
    )
    print(
        f"forward_target_key_count:     "
        f"{forward['target_key_count']}"
    )
    print(
        f"coordinates:                  "
        f"{forward['coordinates']}"
    )
    print(
        f"horizons:                     "
        f"{forward['horizons']}"
    )
    print(
        f"bound_coordinates:            "
        f"{bound_coordinates}"
    )
    print(
        "Forecast replay used:         False"
    )
    print(
        "Forecast history read used:   False"
    )
    print(
        "full_history_authorized:      False"
    )
    print(
        f"warning_count:                "
        f"{len(warnings)}"
    )
    for warning in warnings:
        print(
            f"  WARNING: {warning}"
        )
    print(
        f"blocker_count:                "
        f"{len(blockers)}"
    )
    for blocker in blockers:
        print(
            f"  BLOCKER: {blocker}"
        )
    print(
        f"next_gate:                    "
        f"{next_gate}"
    )
    print(
        f"evidence:                     "
        f"{evidence_path}"
    )
    print(
        f"summary:                      "
        f"{summary_path}"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
