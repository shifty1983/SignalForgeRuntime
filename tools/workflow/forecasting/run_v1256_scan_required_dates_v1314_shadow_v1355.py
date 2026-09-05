
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.355"

V1354_REL = Path(
    "artifacts/current_run/"
    "04_v1256_v220_target_source_and_scan_contract_binding_v1354/"
    "v1256_v220_target_source_and_scan_contract_binding_v1354.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1256_scan_required_dates_v1314_shadow_v1355"
)

OLD_COUNT = 1282
OLD_TERMINAL = "2026-07-10"
CURRENT_TERMINAL = "2026-08-27"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_module(path: Path):
    spec = importlib.util.spec_from_file_location(
        "signalforge_v1256_scan_shadow_module",
        str(path),
    )

    if spec is None or spec.loader is None:
        raise RuntimeError(
            f"could not create import spec for {path}"
        )

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_scan_shape(
    label: str,
    obj: Any,
) -> dict[str, Any]:
    if not isinstance(obj, dict):
        raise RuntimeError(
            f"{label} scan result is not a dict"
        )

    required_keys = {
        "required_dates",
        "required_date_count",
        "first_required_date",
        "last_required_date",
    }

    missing = required_keys - set(obj)

    if missing:
        raise RuntimeError(
            f"{label} scan result missing keys: {sorted(missing)}"
        )

    dates = list(
        obj.get("required_dates") or []
    )

    if dates != sorted(dates):
        raise RuntimeError(
            f"{label} required_dates are not sorted"
        )

    if len(dates) != len(set(dates)):
        raise RuntimeError(
            f"{label} required_dates are not unique"
        )

    if obj.get("required_date_count") != len(dates):
        raise RuntimeError(
            f"{label} required_date_count does not match list length"
        )

    first = dates[0] if dates else None
    last = dates[-1] if dates else None

    if obj.get("first_required_date") != first:
        raise RuntimeError(
            f"{label} first_required_date does not match list"
        )

    if obj.get("last_required_date") != last:
        raise RuntimeError(
            f"{label} last_required_date does not match list"
        )

    return {
        "required_dates": dates,
        "required_date_count": len(dates),
        "first_required_date": first,
        "last_required_date": last,
        "all_date_count": obj.get("all_date_count"),
        "all_dates": list(obj.get("all_dates") or []),
        "missing_date_count": obj.get("missing_date_count"),
        "excluded_zero_usable_target_dates":
            list(
                obj.get(
                    "excluded_zero_usable_target_dates"
                ) or []
            ),
        "date_field": obj.get("date_field"),
        "date_records": obj.get("date_records"),
        "raw": obj,
    }


def summarize_delta(
    old_dates: list[str],
    new_dates: list[str],
) -> dict[str, Any]:
    old_set = set(old_dates)
    new_set = set(new_dates)

    added = sorted(
        new_set - old_set
    )
    removed = sorted(
        old_set - new_set
    )
    common = sorted(
        old_set & new_set
    )

    exact_prefix_preserved = (
        new_dates[:len(old_dates)]
        == old_dates
    )

    post_july10 = [
        d
        for d in new_dates
        if d > OLD_TERMINAL
    ]

    return {
        "old_count": len(old_dates),
        "new_count": len(new_dates),
        "common_count": len(common),
        "added_count": len(added),
        "removed_count": len(removed),
        "added_dates": added,
        "removed_dates": removed,
        "exact_old_prefix_preserved":
            exact_prefix_preserved,
        "post_july10_count":
            len(post_july10),
        "post_july10_dates":
            post_july10,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--repo",
        required=True,
    )
    args = ap.parse_args()

    repo = Path(
        args.repo
    ).resolve()

    evidence_path = (
        repo / V1354_REL
    ).resolve()

    if not evidence_path.is_file():
        raise RuntimeError(
            f"missing v1354 evidence: {evidence_path}"
        )

    evidence = read_json(
        evidence_path
    )

    if (
        evidence.get("decision")
        != "V220_TARGET_SOURCE_AND_SCAN_REQUIRED_DATES_CONTRACT_BOUND"
    ):
        raise RuntimeError(
            "v1354 did not bind v220 source and scan contract"
        )

    producer_path = Path(
        evidence[
            "bound_v1256_producer"
        ]
    ).resolve()

    v220_path = Path(
        evidence[
            "bound_v220_targets"
        ]
    ).resolve()

    v1314_path = Path(
        evidence[
            "accepted_v1314_forward_targets"
        ]
    ).resolve()

    for label, path in (
        ("v1256 producer", producer_path),
        ("v220 targets", v220_path),
        ("v1314 targets", v1314_path),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    producer_sha = sha256_file(
        producer_path
    )
    v220_sha = sha256_file(
        v220_path
    )
    v1314_sha = sha256_file(
        v1314_path
    )

    expected_producer_sha = evidence.get(
        "bound_v1256_producer_sha256"
    )

    if (
        expected_producer_sha
        and producer_sha != expected_producer_sha
    ):
        raise RuntimeError(
            "v1256 producer changed since v1354"
        )

    expected_v220_sha = evidence.get(
        "bound_v220_targets_sha256"
    )

    if (
        expected_v220_sha
        and v220_sha != expected_v220_sha
    ):
        raise RuntimeError(
            "v220 target artifact changed since v1354"
        )

    current_scan_meta = evidence.get(
        "accepted_v1314_forward_target_scan"
    ) or {}

    expected_v1314_sha = current_scan_meta.get(
        "sha256"
    )

    if (
        expected_v1314_sha
        and v1314_sha != expected_v1314_sha
    ):
        raise RuntimeError(
            "v1314 target artifact changed since v1354"
        )

    print(
        "--- v1256 scan_required_dates v1314 shadow v1.0.355 ---"
    )
    print(
        f"repository root:              {repo}"
    )
    print(
        f"v1256 producer:               {producer_path}"
    )
    print(
        f"producer sha256:              {producer_sha}"
    )
    print(
        f"control v220 targets:         {v220_path}"
    )
    print(
        f"control v220 sha256:          {v220_sha}"
    )
    print(
        f"current v1314 targets:        {v1314_path}"
    )
    print(
        f"current v1314 sha256:         {v1314_sha}"
    )
    print(
        "source mutation:              NO"
    )
    print(
        "authority mutation:           NO"
    )
    print(
        "canonical materialization:    NO"
    )
    print()

    module = load_module(
        producer_path
    )

    scan_fn = getattr(
        module,
        "scan_required_dates",
        None,
    )

    if not callable(
        scan_fn
    ):
        raise RuntimeError(
            "bound producer does not expose callable scan_required_dates"
        )

    print(
        "--- exact v1256 scan_required_dates control replay on v220 ---"
    )

    v220_scan_raw = scan_fn(
        v220_path
    )

    v220_scan = validate_scan_shape(
        "v220",
        v220_scan_raw,
    )

    print(
        f"required_date_count:          "
        f"{v220_scan['required_date_count']}"
    )
    print(
        f"first_required_date:          "
        f"{v220_scan['first_required_date']}"
    )
    print(
        f"last_required_date:           "
        f"{v220_scan['last_required_date']}"
    )
    print(
        f"all_date_count:               "
        f"{v220_scan['all_date_count']}"
    )
    print(
        f"missing_date_count:           "
        f"{v220_scan['missing_date_count']}"
    )
    print(
        f"excluded_zero_usable_dates:   "
        f"{len(v220_scan['excluded_zero_usable_target_dates'])}"
    )
    print()

    blockers = []

    if (
        v220_scan["required_date_count"]
        != OLD_COUNT
    ):
        blockers.append(
            "v220_control_required_date_count_not_1282"
        )

    if (
        v220_scan["last_required_date"]
        != OLD_TERMINAL
    ):
        blockers.append(
            "v220_control_terminal_not_2026_07_10"
        )

    if (
        evidence.get(
            "v1353_required_date_count"
        )
        != v220_scan[
            "required_date_count"
        ]
    ):
        blockers.append(
            "v220_control_does_not_reproduce_v1353_count"
        )

    if (
        evidence.get(
            "v1353_required_last_date"
        )
        != v220_scan[
            "last_required_date"
        ]
    ):
        blockers.append(
            "v220_control_does_not_reproduce_v1353_terminal"
        )

    if blockers:
        raise RuntimeError(
            "v220 control replay failed: "
            + ", ".join(
                blockers
            )
        )

    print(
        "--- exact v1256 scan_required_dates shadow on accepted v1314 ---"
    )

    v1314_scan_raw = scan_fn(
        v1314_path
    )

    v1314_scan = validate_scan_shape(
        "v1314",
        v1314_scan_raw,
    )

    print(
        f"required_date_count:          "
        f"{v1314_scan['required_date_count']}"
    )
    print(
        f"first_required_date:          "
        f"{v1314_scan['first_required_date']}"
    )
    print(
        f"last_required_date:           "
        f"{v1314_scan['last_required_date']}"
    )
    print(
        f"all_date_count:               "
        f"{v1314_scan['all_date_count']}"
    )
    print(
        f"missing_date_count:           "
        f"{v1314_scan['missing_date_count']}"
    )
    print(
        f"excluded_zero_usable_dates:   "
        f"{len(v1314_scan['excluded_zero_usable_target_dates'])}"
    )

    delta = summarize_delta(
        v220_scan[
            "required_dates"
        ],
        v1314_scan[
            "required_dates"
        ],
    )

    blockers = []

    if not v1314_scan[
        "required_dates"
    ]:
        blockers.append(
            "v1314_scan_has_zero_required_dates"
        )

    if (
        v1314_scan[
            "first_required_date"
        ]
        != v220_scan[
            "first_required_date"
        ]
    ):
        blockers.append(
            "v1314_required_date_start_changed"
        )

    if delta[
        "removed_count"
    ] != 0:
        blockers.append(
            "v1314_scan_removes_previously_required_v220_dates"
        )

    if not delta[
        "exact_old_prefix_preserved"
    ]:
        blockers.append(
            "v1314_required_dates_do_not_preserve_exact_v220_prefix"
        )

    ready = not blockers

    if ready:
        if (
            v1314_scan[
                "last_required_date"
            ]
            == CURRENT_TERMINAL
        ):
            decision = (
                "V1314_CURRENT_TARGET_AUTHORITY_YIELDS_EXTENDED_V1256_DATE_SCOPE"
            )
            next_gate = (
                "CREATE_ADDITIVE_CURRENT_SCOPE_V1256_DATE_AUTHORITY_FROM_V1314_SCAN_RESULT"
            )
        else:
            decision = (
                "V1314_SCAN_VALID_BUT_CURRENT_SCOPE_TERMINAL_DIFFERS_FROM_AUG27"
            )
            next_gate = (
                "RECONCILE_ONLY_V1314_SCAN_TERMINAL_AND_RIGHT_CENSORING_SEMANTICS"
            )
    else:
        decision = (
            "V1314_SCAN_REQUIRED_DATES_SHADOW_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_V1314_SCAN_BLOCKER"
        )

    out_dir = (
        repo / OUT_REL
    ).resolve()

    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    shadow_manifest_path = (
        out_dir
        / "required_forecast_decision_dates_from_v1314_shadow_v1355.json"
    )

    shadow_manifest = {
        "artifact_type":
            "signalforge_required_forecast_decision_dates_shadow",
        "runtime_version":
            VERSION,
        "source_scan_function":
            "scan_required_dates",
        "source_v1256_producer":
            str(
                producer_path
            ),
        "source_v1256_producer_sha256":
            producer_sha,
        "source_target_authority":
            str(
                v1314_path
            ),
        "source_target_authority_sha256":
            v1314_sha,
        "dates":
            v1314_scan[
                "required_dates"
            ],
        "date_count":
            v1314_scan[
                "required_date_count"
            ],
        "first_date":
            v1314_scan[
                "first_required_date"
            ],
        "last_date":
            v1314_scan[
                "last_required_date"
            ],
        "scan_result":
            v1314_scan[
                "raw"
            ],
        "authority_status":
            "SHADOW_ONLY_NOT_PROMOTED",
    }

    write_json(
        shadow_manifest_path,
        shadow_manifest,
    )

    result = {
        "artifact_type":
            "signalforge_v1256_scan_required_dates_v1314_shadow",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            decision,
        "source_v1354_evidence":
            str(
                evidence_path
            ),
        "bound_v1256_producer":
            str(
                producer_path
            ),
        "bound_v1256_producer_sha256":
            producer_sha,
        "control_v220_targets":
            str(
                v220_path
            ),
        "control_v220_targets_sha256":
            v220_sha,
        "current_v1314_targets":
            str(
                v1314_path
            ),
        "current_v1314_targets_sha256":
            v1314_sha,
        "v220_control_scan":
            v220_scan[
                "raw"
            ],
        "v1314_shadow_scan":
            v1314_scan[
                "raw"
            ],
        "date_delta":
            delta,
        "shadow_manifest":
            str(
                shadow_manifest_path
            ),
        "shadow_manifest_sha256":
            sha256_file(
                shadow_manifest_path
            ),
        "source_mutation":
            False,
        "authority_mutation":
            False,
        "canonical_materialization":
            False,
        "workflow_mutation":
            False,
        "blocker_count":
            len(
                blockers
            ),
        "blockers":
            blockers,
        "next_gate":
            next_gate,
    }

    result_path = (
        out_dir
        / "v1256_scan_required_dates_v1314_shadow_v1355.json"
    )

    write_json(
        result_path,
        result,
    )

    print()
    print(
        "--- date-universe delta ---"
    )
    print(
        f"old required dates:           "
        f"{delta['old_count']}"
    )
    print(
        f"new required dates:           "
        f"{delta['new_count']}"
    )
    print(
        f"added dates:                  "
        f"{delta['added_count']}"
    )
    print(
        f"removed dates:                "
        f"{delta['removed_count']}"
    )
    print(
        f"exact old prefix preserved:   "
        f"{delta['exact_old_prefix_preserved']}"
    )
    print(
        f"post-July10 dates:            "
        f"{delta['post_july10_count']}"
    )

    if delta[
        "added_dates"
    ]:
        print(
            f"added first/last:             "
            f"{delta['added_dates'][0]} -> "
            f"{delta['added_dates'][-1]}"
        )

    if delta[
        "removed_dates"
    ]:
        print(
            f"removed dates:                "
            f"{delta['removed_dates']}"
        )

    print()
    print(
        "--- compact result ---"
    )
    print(
        f"is_ready:                     {ready}"
    )
    print(
        f"decision:                     {decision}"
    )
    print(
        f"v220_required_date_count:     "
        f"{v220_scan['required_date_count']}"
    )
    print(
        f"v220_last_required_date:      "
        f"{v220_scan['last_required_date']}"
    )
    print(
        f"v1314_required_date_count:    "
        f"{v1314_scan['required_date_count']}"
    )
    print(
        f"v1314_first_required_date:    "
        f"{v1314_scan['first_required_date']}"
    )
    print(
        f"v1314_last_required_date:     "
        f"{v1314_scan['last_required_date']}"
    )
    print(
        f"added_required_dates:         "
        f"{delta['added_count']}"
    )
    print(
        f"removed_required_dates:       "
        f"{delta['removed_count']}"
    )
    print(
        f"exact_old_prefix_preserved:   "
        f"{delta['exact_old_prefix_preserved']}"
    )
    print(
        f"post_july10_required_dates:   "
        f"{delta['post_july10_count']}"
    )
    print(
        "source_mutation:              False"
    )
    print(
        "authority_mutation:           False"
    )
    print(
        "canonical_materialization:    False"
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
        f"next_gate:                    {next_gate}"
    )
    print(
        f"shadow_manifest:              "
        f"{shadow_manifest_path}"
    )
    print(
        f"evidence:                     {result_path}"
    )

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
