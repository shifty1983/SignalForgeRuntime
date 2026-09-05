
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.354"

V1353_REL = Path(
    "artifacts/current_run/"
    "04_v1256_date_scan_immediate_input_evaluation_v1353/"
    "v1256_date_scan_immediate_input_evaluation_v1353.json"
)

V1349_REL = Path(
    "artifacts/current_run/"
    "04_v1256_stale_scope_runtime_caller_binding_v1349/"
    "v1256_stale_scope_runtime_caller_binding_v1349.json"
)

V1314_REL = Path(
    "artifacts/current_run/"
    "04_physical_surface_semantic_closure_v1314/"
    "physical_surface_semantic_closure_v1314.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1256_v220_target_source_and_scan_contract_binding_v1354"
)

OLD_COUNT = 1282
OLD_TERMINAL = "2026-07-10"
CURRENT_TERMINAL = "2026-08-27"

DATE_RE = re.compile(r"(20\d{2}-\d{2}-\d{2})")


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


def find_function(
    text: str,
    name: str,
) -> dict[str, Any]:
    tree = ast.parse(text)
    matches = []

    for node in ast.walk(tree):
        if not isinstance(
            node,
            (ast.FunctionDef, ast.AsyncFunctionDef),
        ):
            continue

        if node.name != name:
            continue

        matches.append({
            "line": int(node.lineno),
            "end_line": int(node.end_lineno),
            "source": ast.get_source_segment(text, node),
            "args": [arg.arg for arg in node.args.args],
            "loaded_names": sorted({
                child.id
                for child in ast.walk(node)
                if isinstance(child, ast.Name)
                and isinstance(child.ctx, ast.Load)
            }),
            "string_literals": sorted({
                child.value
                for child in ast.walk(node)
                if isinstance(child, ast.Constant)
                and isinstance(child.value, str)
            }),
            "called_functions": sorted({
                (
                    child.func.id
                    if isinstance(child.func, ast.Name)
                    else child.func.attr
                    if isinstance(child.func, ast.Attribute)
                    else "<dynamic>"
                )
                for child in ast.walk(node)
                if isinstance(child, ast.Call)
            }),
        })

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one function {name}; found {len(matches)}"
        )

    return matches[0]


def find_required_assignment(
    text: str,
) -> dict[str, Any]:
    tree = ast.parse(text)
    matches = []

    for node in ast.walk(tree):
        if not isinstance(
            node,
            (ast.Assign, ast.AnnAssign),
        ):
            continue

        if isinstance(node, ast.Assign):
            targets = node.targets
            value = node.value
        else:
            targets = [node.target]
            value = node.value

        if not any(
            isinstance(target, ast.Name)
            and target.id == "required"
            for target in targets
        ):
            continue

        matches.append({
            "line": int(node.lineno),
            "source": ast.get_source_segment(text, node),
            "rhs_source": (
                ast.get_source_segment(text, value)
                if value is not None
                else None
            ),
        })

    if not matches:
        raise RuntimeError(
            "producer has no assignment to required"
        )

    matches.sort(key=lambda rec: rec["line"])
    return matches[-1]


def extract_v220_path_from_v1353(
    e1353: dict[str, Any],
) -> str | None:
    probe = e1353.get("runtime_probe") or {}

    for rec in probe.get("immediate_inputs") or []:
        if rec.get("name") != "required":
            continue

        summary = rec.get("summary") or {}
        children = summary.get("selected_children") or {}

        child = children.get("v220_targets")

        if isinstance(child, dict):
            value = child.get("value")
            if isinstance(value, str):
                return value

        # Fallback: inspect any selected child with this key nested one level.
        for key, value in children.items():
            if key == "v220_targets" and isinstance(value, dict):
                raw = value.get("value")
                if isinstance(raw, str):
                    return raw

    return None


def resolve_path(
    repo: Path,
    raw: str,
) -> Path:
    p = Path(raw)
    return (
        p.resolve()
        if p.is_absolute()
        else (repo / p).resolve()
    )


def compact_jsonl_date_scan(
    path: Path,
    candidate_keys: list[str],
) -> dict[str, Any]:
    """
    Bounded one-pass date inventory for the bound target file.

    We do not assume the exact scan_required_dates semantics here. We only
    inventory date-like scalar fields so the function source can be compared
    against the physical artifact.
    """
    key_counts = {}
    key_dates: dict[str, set[str]] = {}
    row_count = 0
    first_row_keys = None

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="strict",
    ) as fh:
        for line_no, line in enumerate(fh, 1):
            raw = line.strip()

            if not raw:
                continue

            row = json.loads(raw)

            if not isinstance(row, dict):
                raise RuntimeError(
                    f"target row {line_no} is not an object"
                )

            row_count += 1

            if first_row_keys is None:
                first_row_keys = sorted(
                    str(k) for k in row.keys()
                )

            keys = (
                candidate_keys
                if candidate_keys
                else list(row.keys())
            )

            for key in keys:
                if key not in row:
                    continue

                value = row[key]
                m = DATE_RE.search(str(value))

                if not m:
                    continue

                key_counts[key] = (
                    key_counts.get(key, 0) + 1
                )

                key_dates.setdefault(
                    key,
                    set(),
                ).add(
                    m.group(1)
                )

    summaries = []

    for key in sorted(key_dates):
        dates = sorted(key_dates[key])

        summaries.append({
            "key": key,
            "present_row_count":
                key_counts.get(key, 0),
            "unique_date_count":
                len(dates),
            "first_date":
                dates[0] if dates else None,
            "last_date":
                dates[-1] if dates else None,
        })

    return {
        "row_count": row_count,
        "first_row_keys": first_row_keys,
        "date_fields": summaries,
    }


def scan_current_target_candidate(
    path: Path,
    candidate_keys: list[str],
) -> dict[str, Any]:
    if not path.is_file():
        return {
            "exists": False,
            "path": str(path),
        }

    return {
        "exists": True,
        "path": str(path),
        "sha256": sha256_file(path),
        "scan": compact_jsonl_date_scan(
            path,
            candidate_keys,
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--repo",
        required=True,
    )
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    e1353_path = (
        repo / V1353_REL
    ).resolve()

    e1349_path = (
        repo / V1349_REL
    ).resolve()

    e1314_path = (
        repo / V1314_REL
    ).resolve()

    for label, path in (
        ("v1353 evidence", e1353_path),
        ("v1349 evidence", e1349_path),
        ("v1314 evidence", e1314_path),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    e1353 = read_json(
        e1353_path
    )
    e1349 = read_json(
        e1349_path
    )
    e1314 = read_json(
        e1314_path
    )

    if (
        e1353.get("decision")
        != "DATE_SCAN_SINGLE_JULY10_LIMITING_DOMAIN_BOUND"
    ):
        raise RuntimeError(
            "v1353 does not authorize v220 source/scan-contract binding"
        )

    assignment = (
        e1353.get(
            "date_scan_assignment"
        )
        or {}
    )

    if (
        "scan_required_dates" not in str(
            assignment.get(
                "rhs_source"
            )
        )
        or 'required["v220_targets"]'
        not in str(
            assignment.get(
                "rhs_source"
            )
        )
    ):
        raise RuntimeError(
            "v1353 date_scan assignment changed"
        )

    producer_path = Path(
        e1349[
            "bound_producer"
        ]
    ).resolve()

    if not producer_path.is_file():
        raise RuntimeError(
            f"bound producer missing: {producer_path}"
        )

    producer_sha = sha256_file(
        producer_path
    )

    if producer_sha != e1349.get(
        "bound_producer_sha256"
    ):
        raise RuntimeError(
            "accepted v1256 producer changed since v1349"
        )

    producer_text = producer_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    scan_fn = find_function(
        producer_text,
        "scan_required_dates",
    )

    required_assignment = find_required_assignment(
        producer_text
    )

    v220_raw = extract_v220_path_from_v1353(
        e1353
    )

    if not v220_raw:
        raise RuntimeError(
            "v1353 runtime evidence did not expose required['v220_targets'] path"
        )

    v220_path = resolve_path(
        repo,
        v220_raw,
    )

    if not v220_path.is_file():
        raise RuntimeError(
            f"bound v220 target artifact missing: {v220_path}"
        )

    v220_sha = sha256_file(
        v220_path
    )

    # Derive candidate date keys only from the exact function literals.
    date_like_literals = [
        s
        for s in scan_fn[
            "string_literals"
        ]
        if "date" in s.lower()
    ]

    # If the function does not use a string-literal date key (for example,
    # nested dynamic access), fall back to inventorying all top-level keys.
    v220_scan = compact_jsonl_date_scan(
        v220_path,
        date_like_literals,
    )

    v1314_decision = e1314.get(
        "decision"
    )

    if (
        v1314_decision
        != "PHYSICAL_SURFACE_SEMANTICS_AND_FULL_15_KEY_TARGETS_CLOSED"
    ):
        raise RuntimeError(
            "v1314 current physical target authority is not accepted"
        )

    current_targets_raw = (
        e1314.get(
            "canonical_forward_targets"
        )
        or e1314.get(
            "forward_targets"
        )
        or e1314.get(
            "canonical_full_forward_targets"
        )
    )

    # Robust fallback to the accepted path name if v1314 evidence uses a
    # different metadata key. This is not a semantic guess: the filename is
    # part of the accepted v1314 closure contract.
    if not current_targets_raw:
        current_targets_path = (
            repo
            / "artifacts/current_run/"
              "04_physical_surface_semantic_closure_v1314/"
              "historical_physical_surface_forward_targets_canonical_v1314.jsonl"
        ).resolve()
    else:
        current_targets_path = resolve_path(
            repo,
            str(current_targets_raw),
        )

    current_scan = scan_current_target_candidate(
        current_targets_path,
        date_like_literals,
    )

    blockers = []

    # v1353 proved scan_required_dates(v220_targets) returns 1282 / July10.
    if (
        e1353.get(
            "runtime_probe",
            {}
        ).get(
            "required_date_count"
        )
        != OLD_COUNT
    ):
        blockers.append(
            "v1353_required_date_count_changed"
        )

    if (
        e1353.get(
            "runtime_probe",
            {}
        ).get(
            "required_last_date"
        )
        != OLD_TERMINAL
    ):
        blockers.append(
            "v1353_required_terminal_changed"
        )

    if not current_scan.get(
        "exists"
    ):
        blockers.append(
            "accepted_v1314_forward_target_file_missing"
        )

    ready = not blockers

    if ready:
        decision = (
            "V220_TARGET_SOURCE_AND_SCAN_REQUIRED_DATES_CONTRACT_BOUND"
        )
        next_gate = (
            "SHADOW_SCAN_REQUIRED_DATES_AGAINST_ACCEPTED_V1314_CURRENT_TARGET_AUTHORITY"
        )
    else:
        decision = (
            "V220_TARGET_SOURCE_AND_SCAN_CONTRACT_BINDING_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_V220_SCAN_CONTRACT_BLOCKER"
        )

    out_dir = (
        repo / OUT_REL
    ).resolve()

    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    result = {
        "artifact_type":
            "signalforge_v1256_v220_target_source_and_scan_contract_binding",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            decision,
        "source_v1353_evidence":
            str(
                e1353_path
            ),
        "source_v1349_evidence":
            str(
                e1349_path
            ),
        "source_v1314_evidence":
            str(
                e1314_path
            ),
        "bound_v1256_producer":
            str(
                producer_path
            ),
        "bound_v1256_producer_sha256":
            producer_sha,
        "date_scan_assignment":
            assignment,
        "scan_required_dates_function":
            scan_fn,
        "required_assignment":
            required_assignment,
        "bound_v220_targets":
            str(
                v220_path
            ),
        "bound_v220_targets_sha256":
            v220_sha,
        "v220_target_date_inventory":
            v220_scan,
        "accepted_v1314_forward_targets":
            str(
                current_targets_path
            ),
        "accepted_v1314_forward_target_scan":
            current_scan,
        "v1353_required_date_count":
            e1353.get(
                "runtime_probe",
                {}
            ).get(
                "required_date_count"
            ),
        "v1353_required_last_date":
            e1353.get(
                "runtime_probe",
                {}
            ).get(
                "required_last_date"
            ),
        "v220_is_reference_only_for_current_scope":
            True,
        "v220_promotion_authorized":
            False,
        "source_mutation":
            False,
        "authority_mutation":
            False,
        "canonical_mutation":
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
        / "v1256_v220_target_source_and_scan_contract_binding_v1354.json"
    )

    write_json(
        result_path,
        result,
    )

    print(
        "--- v1256 v220 target-source + scan contract binding v1.0.354 ---"
    )
    print(
        f"repository root:              {repo}"
    )
    print(
        f"bound producer:               {producer_path}"
    )
    print(
        f"scan_required_dates line:     "
        f"{scan_fn['line']}->{scan_fn['end_line']}"
    )
    print(
        f"scan_required_dates args:     "
        f"{scan_fn['args']}"
    )
    print(
        f"scan date-like literals:      "
        f"{date_like_literals}"
    )
    print(
        f"bound v220 targets:           {v220_path}"
    )
    print(
        f"v220 targets sha256:          {v220_sha}"
    )
    print(
        f"accepted v1314 targets:       {current_targets_path}"
    )
    print(
        "v220 current-scope promotion: NO"
    )
    print(
        "source mutation:              NO"
    )
    print()

    print(
        "--- exact scan_required_dates source ---"
    )
    print(
        scan_fn[
            "source"
        ]
    )

    print()
    print(
        "--- v220 target date inventory ---"
    )
    print(
        f"row_count:                    "
        f"{v220_scan['row_count']}"
    )

    for rec in v220_scan[
        "date_fields"
    ]:
        print(
            f"  {rec['key']}: "
            f"unique={rec['unique_date_count']} "
            f"{rec['first_date']}->{rec['last_date']}"
        )

    print()
    print(
        "--- accepted v1314 target date inventory ---"
    )

    if current_scan.get(
        "exists"
    ):
        print(
            f"row_count:                    "
            f"{current_scan['scan']['row_count']}"
        )

        for rec in current_scan[
            "scan"
        ][
            "date_fields"
        ]:
            print(
                f"  {rec['key']}: "
                f"unique={rec['unique_date_count']} "
                f"{rec['first_date']}->{rec['last_date']}"
            )
    else:
        print(
            "  accepted v1314 target file missing"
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
        f"date_scan_assignment_rhs:     "
        f"{assignment.get('rhs_source')}"
    )
    print(
        f"scan_required_dates_line:     "
        f"{scan_fn['line']}"
    )
    print(
        f"scan_required_dates_args:     "
        f"{scan_fn['args']}"
    )
    print(
        f"scan_required_dates_literals: "
        f"{date_like_literals}"
    )
    print(
        f"v220_targets_path:            {v220_path}"
    )
    print(
        f"v1353_required_date_count:    "
        f"{result['v1353_required_date_count']}"
    )
    print(
        f"v1353_required_last_date:     "
        f"{result['v1353_required_last_date']}"
    )
    print(
        f"v1314_targets_path:           "
        f"{current_targets_path}"
    )
    print(
        "v220_promotion_authorized:    False"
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
        f"evidence:                     {result_path}"
    )

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
