
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.342"

V1336_REL = Path(
    "artifacts/current_run/"
    "04_forecast_history_current_scope_gap_audit_v1336/"
    "forecast_history_current_scope_gap_audit_v1336.json"
)

V1341_REL = Path(
    "artifacts/current_run/"
    "04_v148_target_eligible_manifest_runtime_probe_v1341/"
    "v148_target_eligible_manifest_runtime_probe_v1341.json"
)

V1269_REL = Path(
    "tools/workflow/forecasting/"
    "run_v148_native_horizon_ramp_full_materialization_v1269.py"
)

CANONICAL_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_v148_native_horizon_ramp_full_materialization_v1268"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v148_upstream_dates_manifest_source_binding_v1342"
)

OLD_TERMINAL = "2026-07-10"
NEW_TERMINAL = "2026-08-27"

DATE_RE = re.compile(r"(20\d{2}-\d{2}-\d{2})")
REPLAY_NAME = "signalforge_calibrated_forecast_replay_v148.jsonl"

PROBE_BEGIN = "SF_V1342_DATES_MANIFEST_SOURCE_BEGIN"
PROBE_END = "SF_V1342_DATES_MANIFEST_SOURCE_END"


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


def accepted_partition_dates(root: Path) -> list[str]:
    dates = set()

    for path in root.rglob(REPLAY_NAME):
        if any(
            str(part).startswith(".tmp_decision_date=")
            for part in path.parts
        ):
            continue

        found = DATE_RE.findall(str(path))

        if found:
            dates.add(found[-1])

    return sorted(dates)


def line_offsets(text: str) -> list[int]:
    starts = [0]

    for m in re.finditer(r"\n", text):
        starts.append(m.end())

    return starts


def node_span(
    node: ast.AST,
    starts: list[int],
) -> tuple[int, int]:
    if not hasattr(node, "end_lineno"):
        raise RuntimeError(
            "AST end positions unavailable"
        )

    return (
        starts[node.lineno - 1] + node.col_offset,
        starts[node.end_lineno - 1] + node.end_col_offset,
    )


def patch_terminal_dates(
    text: str,
) -> tuple[str, list[dict[str, Any]]]:
    tree = ast.parse(text)
    starts = line_offsets(text)
    edits = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value == OLD_TERMINAL
        ):
            start, end = node_span(node, starts)
            literal = text[start:end]

            if (
                len(literal) < 2
                or literal[0] not in ("'", '"')
                or literal[-1] != literal[0]
            ):
                raise RuntimeError(
                    f"unsupported terminal literal: {literal!r}"
                )

            edits.append({
                "line": int(node.lineno),
                "start": start,
                "end": end,
                "old": literal,
                "new":
                    literal[0]
                    + NEW_TERMINAL
                    + literal[-1],
            })

    if len(edits) != 2:
        raise RuntimeError(
            f"expected exactly two stale terminal-date literals; "
            f"found {len(edits)}"
        )

    patched = text

    for edit in sorted(
        edits,
        key=lambda rec: rec["start"],
        reverse=True,
    ):
        patched = (
            patched[:edit["start"]]
            + edit["new"]
            + patched[edit["end"]:]
        )

    return patched, edits


def bind_assignment(
    text: str,
    target_name: str,
) -> dict[str, Any]:
    tree = ast.parse(text)
    starts = line_offsets(text)

    matches = []

    for node in ast.walk(tree):
        if not isinstance(
            node,
            (ast.Assign, ast.AnnAssign),
        ):
            continue

        if isinstance(node, ast.Assign):
            if len(node.targets) != 1:
                continue
            target = node.targets[0]
            value = node.value
        else:
            target = node.target
            value = node.value

        if not (
            isinstance(target, ast.Name)
            and target.id == target_name
        ):
            continue

        start, end = node_span(
            node,
            starts,
        )

        rhs_source = (
            ast.get_source_segment(
                text,
                value,
            )
            if value is not None
            else None
        )

        loaded_names = sorted({
            child.id
            for child in ast.walk(value)
            if isinstance(child, ast.Name)
            and isinstance(child.ctx, ast.Load)
        }) if value is not None else []

        matches.append({
            "line": int(node.lineno),
            "end_line": int(node.end_lineno),
            "start": start,
            "end": end,
            "source": text[start:end],
            "rhs_source": rhs_source,
            "loaded_names": loaded_names,
            "indent": " " * node.col_offset,
        })

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one assignment to {target_name}; "
            f"found {len(matches)}"
        )

    return matches[0]


def prior_assignments_for_names(
    text: str,
    names: list[str],
    before_line: int,
) -> dict[str, list[dict[str, Any]]]:
    tree = ast.parse(text)
    out = {
        name: []
        for name in names
    }

    for node in ast.walk(tree):
        if not isinstance(
            node,
            (ast.Assign, ast.AnnAssign),
        ):
            continue

        if int(node.lineno) >= before_line:
            continue

        if isinstance(node, ast.Assign):
            targets = node.targets
            value = node.value
        else:
            targets = [node.target]
            value = node.value

        target_names = []

        for target in targets:
            if isinstance(target, ast.Name):
                target_names.append(target.id)

        for name in names:
            if name not in target_names:
                continue

            out[name].append({
                "line": int(node.lineno),
                "source":
                    ast.get_source_segment(
                        text,
                        node,
                    ),
                "rhs_source": (
                    ast.get_source_segment(
                        text,
                        value,
                    )
                    if value is not None
                    else None
                ),
            })

    for name in out:
        out[name].sort(
            key=lambda rec: rec["line"]
        )

    return out


def instrument_probe(
    text: str,
    assignment: dict[str, Any],
) -> str:
    indent = assignment["indent"]
    loaded_names_literal = repr(assignment["loaded_names"])

    lines = [
        "",
        f'{indent}print("{PROBE_BEGIN}")',
        f'{indent}_sf_v1342_manifest = dates_manifest',
        f'{indent}_sf_v1342_dates = list(_sf_v1342_manifest.get("dates") or []) if isinstance(_sf_v1342_manifest, dict) else []',
        f'{indent}print("manifest_type=" + type(_sf_v1342_manifest).__name__)',
        f'{indent}print("manifest_keys=" + json.dumps(sorted(str(k) for k in _sf_v1342_manifest.keys()) if isinstance(_sf_v1342_manifest, dict) else [], separators=(",", ":")))',
        f'{indent}print("date_count=" + str(len(_sf_v1342_dates)))',
        f'{indent}print("first_date=" + (str(_sf_v1342_dates[0]) if _sf_v1342_dates else "None"))',
        f'{indent}print("last_date=" + (str(_sf_v1342_dates[-1]) if _sf_v1342_dates else "None"))',
        f'{indent}_sf_v1342_provenance = []',
        f'{indent}def _sf_v1342_collect(obj, path="", depth=0):',
        f'{indent}    if depth > 5:',
        f'{indent}        return',
        f'{indent}    if isinstance(obj, dict):',
        f'{indent}        for k, v in obj.items():',
        f'{indent}            kp = (path + "." + str(k)) if path else str(k)',
        f'{indent}            kl = str(k).lower()',
        f'{indent}            if isinstance(v, str) and (',
        f'{indent}                any(tok in kl for tok in ("path","source","producer","artifact","manifest","evidence","summary","root","file"))',
        f'{indent}                or v.endswith(".json")',
        f'{indent}                or v.endswith(".jsonl")',
        f'{indent}                or "\\\\" in v',
        f'{indent}                or "/" in v',
        f'{indent}            ):',
        f'{indent}                _sf_v1342_provenance.append({{"path":kp,"value":v}})',
        f'{indent}            elif isinstance(v, (dict, list, tuple)):',
        f'{indent}                _sf_v1342_collect(v, kp, depth + 1)',
        f'{indent}    elif isinstance(obj, (list, tuple)):',
        f'{indent}        for i, v in enumerate(obj[:100]):',
        f'{indent}            _sf_v1342_collect(v, path + "[" + str(i) + "]", depth + 1)',
        f'{indent}_sf_v1342_collect(_sf_v1342_manifest)',
        f'{indent}print("manifest_provenance=" + json.dumps(_sf_v1342_provenance[:200], separators=(",", ":")))',
        f'{indent}_sf_v1342_loaded = {loaded_names_literal}',
        f'{indent}_sf_v1342_locals = []',
        f'{indent}for _sf_v1342_name in _sf_v1342_loaded:',
        f'{indent}    if _sf_v1342_name in locals():',
        f'{indent}        _sf_v1342_value = locals()[_sf_v1342_name]',
        f'{indent}        _sf_v1342_rec = {{"name":_sf_v1342_name,"type":type(_sf_v1342_value).__name__}}',
        f'{indent}        if isinstance(_sf_v1342_value, (str,int,float,bool)) or _sf_v1342_value is None:',
        f'{indent}            _sf_v1342_rec["value"] = _sf_v1342_value',
        f'{indent}        elif isinstance(_sf_v1342_value, dict):',
        f'{indent}            _sf_v1342_rec["keys"] = sorted(str(k) for k in _sf_v1342_value.keys())[:100]',
        f'{indent}            _sf_v1342_nested = []',
        f'{indent}            def _sf_v1342_collect_local(obj, path="", depth=0):',
        f'{indent}                if depth > 4:',
        f'{indent}                    return',
        f'{indent}                if isinstance(obj, dict):',
        f'{indent}                    for k, v in obj.items():',
        f'{indent}                        kp = (path + "." + str(k)) if path else str(k)',
        f'{indent}                        kl = str(k).lower()',
        f'{indent}                        if isinstance(v, str) and (',
        f'{indent}                            any(tok in kl for tok in ("path","source","producer","artifact","manifest","evidence","summary","root","file"))',
        f'{indent}                            or v.endswith(".json")',
        f'{indent}                            or v.endswith(".jsonl")',
        f'{indent}                            or "\\\\" in v',
        f'{indent}                            or "/" in v',
        f'{indent}                        ):',
        f'{indent}                            _sf_v1342_nested.append({{"path":kp,"value":v}})',
        f'{indent}                        elif isinstance(v, (dict, list, tuple)):',
        f'{indent}                            _sf_v1342_collect_local(v, kp, depth + 1)',
        f'{indent}                elif isinstance(obj, (list, tuple)):',
        f'{indent}                    for i, v in enumerate(obj[:100]):',
        f'{indent}                        _sf_v1342_collect_local(v, path + "[" + str(i) + "]", depth + 1)',
        f'{indent}            _sf_v1342_collect_local(_sf_v1342_value)',
        f'{indent}            _sf_v1342_rec["provenance"] = _sf_v1342_nested[:200]',
        f'{indent}        _sf_v1342_locals.append(_sf_v1342_rec)',
        f'{indent}print("rhs_runtime_dependencies=" + json.dumps(_sf_v1342_locals, separators=(",", ":")))',
        f'{indent}print("{PROBE_END}")',
        f'{indent}raise SystemExit(0)',
        "",
    ]

    probe = "\n".join(lines)
    insertion = assignment["end"]

    return (
        text[:insertion]
        + probe
        + text[insertion:]
    )


def parse_probe(
    stdout: str,
) -> dict[str, Any]:
    begin = stdout.find(
        PROBE_BEGIN
    )
    end = stdout.find(
        PROBE_END
    )

    if (
        begin < 0
        or end < 0
        or end <= begin
    ):
        raise RuntimeError(
            "instrumented v1269 did not emit complete v1342 markers"
        )

    payload = stdout[
        begin + len(PROBE_BEGIN):
        end
    ]

    parsed: dict[str, Any] = {}

    for raw in payload.splitlines():
        line = raw.strip()

        if (
            not line
            or "=" not in line
        ):
            continue

        key, value = line.split(
            "=",
            1,
        )

        if key == "date_count":
            parsed[key] = int(value)
        elif key in {
            "manifest_keys",
            "manifest_provenance",
            "rhs_runtime_dependencies",
        }:
            parsed[key] = json.loads(
                value
            )
        else:
            parsed[key] = value

    required = {
        "manifest_type",
        "manifest_keys",
        "date_count",
        "first_date",
        "last_date",
        "manifest_provenance",
        "rhs_runtime_dependencies",
    }

    missing = required - set(
        parsed
    )

    if missing:
        raise RuntimeError(
            f"v1342 probe missing keys: {sorted(missing)}"
        )

    return parsed


def candidate_existing_paths(
    repo: Path,
    probe: dict[str, Any],
) -> list[dict[str, Any]]:
    candidates = []
    strings = []

    for rec in probe[
        "manifest_provenance"
    ]:
        strings.append(
            (
                "manifest",
                rec.get("path"),
                rec.get("value"),
            )
        )

    for dep in probe[
        "rhs_runtime_dependencies"
    ]:
        for rec in dep.get(
            "provenance",
            [],
        ):
            strings.append(
                (
                    f"dependency:{dep.get('name')}",
                    rec.get("path"),
                    rec.get("value"),
                )
            )

        value = dep.get(
            "value"
        )

        if isinstance(
            value,
            str,
        ):
            strings.append(
                (
                    f"dependency:{dep.get('name')}",
                    "",
                    value,
                )
            )

    seen = set()

    for origin, key_path, value in strings:
        if not isinstance(
            value,
            str,
        ):
            continue

        raw = value.strip()

        if not raw:
            continue

        path = Path(raw)

        test_paths = []

        if path.is_absolute():
            test_paths.append(
                path
            )
        else:
            test_paths.append(
                repo / path
            )

        for test in test_paths:
            try:
                resolved = test.resolve()
            except Exception:
                continue

            identity = str(
                resolved
            ).lower()

            if identity in seen:
                continue

            seen.add(
                identity
            )

            if not resolved.exists():
                continue

            candidates.append({
                "origin":
                    origin,
                "key_path":
                    key_path,
                "value":
                    value,
                "resolved_path":
                    str(resolved),
                "is_file":
                    resolved.is_file(),
                "is_dir":
                    resolved.is_dir(),
                "sha256": (
                    sha256_file(
                        resolved
                    )
                    if resolved.is_file()
                    and resolved.stat().st_size
                    <= 512 * 1024 * 1024
                    else None
                ),
                "bytes": (
                    resolved.stat().st_size
                    if resolved.is_file()
                    else None
                ),
            })

    return candidates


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

    e1336_path = (
        repo / V1336_REL
    ).resolve()

    e1341_path = (
        repo / V1341_REL
    ).resolve()

    runner_path = (
        repo / V1269_REL
    ).resolve()

    canonical_root = (
        repo / CANONICAL_ROOT_REL
    ).resolve()

    for label, path in (
        (
            "v1336 evidence",
            e1336_path,
        ),
        (
            "v1341 evidence",
            e1341_path,
        ),
        (
            "frozen v1269 runner",
            runner_path,
        ),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    if not canonical_root.is_dir():
        raise RuntimeError(
            f"canonical root missing: {canonical_root}"
        )

    e1336 = read_json(
        e1336_path
    )
    e1341 = read_json(
        e1341_path
    )

    if (
        e1336.get(
            "decision"
        )
        != "V1269_ELIGIBLE_DATE_SCOPE_STALE_RECONCILE_RUNNER_DATE_UNIVERSE"
    ):
        raise RuntimeError(
            "v1336 does not authorize upstream date-manifest binding"
        )

    if (
        e1341.get(
            "decision"
        )
        != "TARGET_ELIGIBLE_MANIFEST_REMAINS_1282_BIND_UPSTREAM_DATE_MANIFEST_SOURCE"
    ):
        raise RuntimeError(
            "v1341 did not prove the runtime dates_manifest remains stale"
        )

    if (
        e1341.get(
            "probe",
            {},
        ).get(
            "count"
        )
        != 1282
        or e1341.get(
            "probe",
            {},
        ).get(
            "last"
        )
        != OLD_TERMINAL
    ):
        raise RuntimeError(
            "v1341 runtime manifest shape changed"
        )

    runner_sha = sha256_file(
        runner_path
    )

    expected_runner_sha = (
        e1336.get(
            "v1269_runner",
            {},
        ).get(
            "sha256"
        )
    )

    if (
        expected_runner_sha
        and runner_sha
        != expected_runner_sha
    ):
        raise RuntimeError(
            "frozen v1269 runner changed since v1336"
        )

    canonical_before = (
        accepted_partition_dates(
            canonical_root
        )
    )

    if (
        len(
            canonical_before
        )
        != 1282
        or not canonical_before
        or canonical_before[
            -1
        ]
        != OLD_TERMINAL
    ):
        raise RuntimeError(
            "canonical state changed before upstream manifest probe"
        )

    out_dir = (
        repo / OUT_REL
    ).resolve()

    if out_dir.exists():
        shutil.rmtree(
            out_dir
        )

    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    source = runner_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    terminal_patched, terminal_edits = (
        patch_terminal_dates(
            source
        )
    )

    assignment = bind_assignment(
        terminal_patched,
        "dates_manifest",
    )

    prior = prior_assignments_for_names(
        terminal_patched,
        assignment[
            "loaded_names"
        ],
        assignment[
            "line"
        ],
    )

    instrumented = instrument_probe(
        terminal_patched,
        assignment,
    )

    probe_runner = (
        out_dir
        / "run_v148_native_horizon_ramp_full_materialization_v1269_dates_manifest_source_probe_v1342.py"
    )

    probe_runner.write_text(
        instrumented,
        encoding="utf-8",
        newline="\n",
    )

    print(
        "--- v1.4.8 upstream dates-manifest source binding v1.0.342 ---"
    )
    print(
        f"repository root:              {repo}"
    )
    print(
        f"v1336 evidence:               {e1336_path}"
    )
    print(
        f"v1341 evidence:               {e1341_path}"
    )
    print(
        f"frozen v1269 runner:          {runner_path}"
    )
    print(
        f"dates_manifest assignment:    line {assignment['line']}"
    )
    print(
        f"dates_manifest RHS:           {assignment['rhs_source']}"
    )
    print(
        f"RHS loaded names:             {assignment['loaded_names']}"
    )
    print(
        "Forecast replay materialization:NO"
    )
    print(
        "canonical mutation:           NO"
    )
    print(
        "frozen v1269 mutation:        NO"
    )
    print()

    print(
        "--- static prior bindings for dates_manifest RHS names ---"
    )

    for name in assignment[
        "loaded_names"
    ]:
        print(
            f"{name}:"
        )

        records = prior.get(
            name,
            [],
        )

        if not records:
            print(
                "  <no prior assignment in module AST>"
            )
            continue

        for rec in records[
            -10:
        ]:
            print(
                f"  line {rec['line']}: "
                f"{str(rec['source']).strip()}"
            )

    print()

    cmd = [
        sys.executable,
        "-u",
        str(
            probe_runner
        ),
        "--repo",
        str(
            repo
        ),
        "--max-dates",
        "34",
    ]

    completed = subprocess.run(
        cmd,
        cwd=str(
            repo
        ),
        check=False,
        capture_output=True,
        text=True,
    )

    if completed.stdout:
        print(
            completed.stdout,
            end="",
        )

    if completed.stderr:
        print(
            completed.stderr,
            end="",
            file=sys.stderr,
        )

    exit_code = int(
        completed.returncode
    )

    probe = parse_probe(
        completed.stdout
    )

    path_candidates = (
        candidate_existing_paths(
            repo,
            probe,
        )
    )

    canonical_after = (
        accepted_partition_dates(
            canonical_root
        )
    )

    blockers = []

    if exit_code != 0:
        blockers.append(
            f"instrumented_runner_exit_code:"
            f"{exit_code}"
        )

    if canonical_after != canonical_before:
        blockers.append(
            "canonical_partitions_changed_during_probe"
        )

    if (
        probe[
            "date_count"
        ]
        != 1282
        or probe[
            "last_date"
        ]
        != OLD_TERMINAL
    ):
        blockers.append(
            "runtime_dates_manifest_changed_from_v1341"
        )

    ready = not blockers

    if path_candidates:
        decision = (
            "UPSTREAM_DATES_MANIFEST_SOURCE_BOUND_FROM_RUNTIME_PROVENANCE"
        )
    else:
        decision = (
            "UPSTREAM_DATES_MANIFEST_RUNTIME_OBJECT_BOUND_TRACE_PRODUCER_EXPRESSION_NEXT"
        )

    if not ready:
        decision = (
            "UPSTREAM_DATES_MANIFEST_SOURCE_BINDING_BLOCKED"
        )

    result = {
        "artifact_type":
            "signalforge_v148_upstream_dates_manifest_source_binding",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            decision,
        "source_gap_evidence":
            str(
                e1336_path
            ),
        "source_runtime_manifest_evidence":
            str(
                e1341_path
            ),
        "frozen_v1269_runner":
            str(
                runner_path
            ),
        "frozen_v1269_runner_sha256":
            runner_sha,
        "terminal_probe_edits":
            terminal_edits,
        "dates_manifest_assignment":
            assignment,
        "static_prior_bindings":
            prior,
        "runtime_probe":
            probe,
        "existing_path_candidates":
            path_candidates,
        "probe_runner":
            str(
                probe_runner
            ),
        "probe_runner_sha256":
            sha256_file(
                probe_runner
            ),
        "canonical_before": {
            "partition_date_count":
                len(
                    canonical_before
                ),
            "last_partition_date":
                canonical_before[
                    -1
                ],
        },
        "canonical_after": {
            "partition_date_count":
                len(
                    canonical_after
                ),
            "last_partition_date":
                (
                    canonical_after[
                        -1
                    ]
                    if canonical_after
                    else None
                ),
        },
        "forecast_replay_materialization":
            False,
        "canonical_mutation":
            False,
        "frozen_v1269_source_mutation":
            False,
        "physical_target_mutation":
            False,
        "workflow_mutation":
            False,
        "blocker_count":
            len(
                blockers
            ),
        "blockers":
            blockers,
        "next_gate": (
            (
                "EXTEND_BOUND_UPSTREAM_DATES_MANIFEST_TO_2026_08_27_AND_MATERIALIZE_ONLY_34_DATES"
                if path_candidates
                else
                "TRACE_BOUND_DATES_MANIFEST_RHS_TO_OWNING_PRODUCER_ARTIFACT"
            )
            if ready
            else
            "RECONCILE_ONLY_REPORTED_UPSTREAM_DATES_MANIFEST_BINDING_BLOCKER"
        ),
    }

    result_path = (
        out_dir
        / "v148_upstream_dates_manifest_source_binding_v1342.json"
    )

    write_json(
        result_path,
        result,
    )

    print()
    print(
        "--- bound runtime manifest provenance ---"
    )
    print(
        f"manifest type:                {probe['manifest_type']}"
    )
    print(
        f"manifest keys:                {probe['manifest_keys']}"
    )
    print(
        f"manifest date count:          {probe['date_count']}"
    )
    print(
        f"manifest first date:          {probe['first_date']}"
    )
    print(
        f"manifest last date:           {probe['last_date']}"
    )
    print(
        f"provenance record count:      {len(probe['manifest_provenance'])}"
    )

    for rec in probe[
        "manifest_provenance"
    ][
        :50
    ]:
        print(
            f"  {rec.get('path')}: "
            f"{rec.get('value')}"
        )

    print()
    print(
        "--- existing path candidates ---"
    )
    print(
        f"candidate count:              {len(path_candidates)}"
    )

    for rec in path_candidates[
        :50
    ]:
        print(
            f"  {rec['origin']} "
            f"{rec['key_path']} -> "
            f"{rec['resolved_path']}"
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
        f"dates_manifest_assignment_line:{assignment['line']}"
    )
    print(
        f"dates_manifest_rhs:           {assignment['rhs_source']}"
    )
    print(
        f"runtime_manifest_date_count:  {probe['date_count']}"
    )
    print(
        f"runtime_manifest_last_date:   {probe['last_date']}"
    )
    print(
        f"existing_source_path_candidates:{len(path_candidates)}"
    )
    print(
        f"canonical_partition_dates:    {len(canonical_after)}"
    )
    print(
        f"canonical_last_partition_date:"
        f" {canonical_after[-1] if canonical_after else None}"
    )
    print(
        "forecast_replay_materialization: False"
    )
    print(
        "canonical_mutation:           False"
    )
    print(
        "frozen_v1269_source_mutation: False"
    )
    print(
        f"blocker_count:                {len(blockers)}"
    )

    for blocker in blockers:
        print(
            f"  BLOCKER: {blocker}"
        )

    print(
        f"next_gate:                    {result['next_gate']}"
    )
    print(
        f"evidence:                     {result_path}"
    )

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
