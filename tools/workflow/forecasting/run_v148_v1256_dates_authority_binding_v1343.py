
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

VERSION = "1.0.343"

V1342_REL = Path(
    "artifacts/current_run/"
    "04_v148_upstream_dates_manifest_source_binding_v1342/"
    "v148_upstream_dates_manifest_source_binding_v1342.json"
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
    "04_v148_v1256_dates_authority_binding_v1343"
)

OLD_TERMINAL = "2026-07-10"
NEW_TERMINAL = "2026-08-27"

DATE_RE = re.compile(r"(20\d{2}-\d{2}-\d{2})")
REPLAY_NAME = "signalforge_calibrated_forecast_replay_v148.jsonl"

PROBE_BEGIN = "SF_V1343_V1256_DATES_AUTHORITY_BEGIN"
PROBE_END = "SF_V1343_V1256_DATES_AUTHORITY_END"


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


def node_span(node: ast.AST, starts: list[int]) -> tuple[int, int]:
    if not hasattr(node, "end_lineno"):
        raise RuntimeError("AST end positions unavailable")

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
                    f"unsupported terminal-date literal: {literal!r}"
                )

            edits.append({
                "line": int(node.lineno),
                "start": start,
                "end": end,
                "old": literal,
                "new": literal[0] + NEW_TERMINAL + literal[-1],
            })

    if len(edits) != 2:
        raise RuntimeError(
            f"expected exactly two stale terminal-date literals; found {len(edits)}"
        )

    patched = text

    for edit in sorted(edits, key=lambda r: r["start"], reverse=True):
        patched = (
            patched[:edit["start"]]
            + edit["new"]
            + patched[edit["end"]:]
        )

    return patched, edits


def find_v1256_subscript_use(text: str) -> dict[str, Any]:
    tree = ast.parse(text)
    starts = line_offsets(text)
    matches = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Subscript):
            continue

        if not (
            isinstance(node.value, ast.Name)
            and node.value.id == "required"
        ):
            continue

        sl = node.slice
        key = None

        if isinstance(sl, ast.Constant):
            key = sl.value

        if key != "v1256_dates":
            continue

        start, end = node_span(node, starts)

        matches.append({
            "line": int(node.lineno),
            "start": start,
            "end": end,
            "source": text[start:end],
        })

    if not matches:
        raise RuntimeError(
            'could not find required["v1256_dates"] use in v1269'
        )

    matches.sort(key=lambda rec: (rec["line"], rec["start"]))

    return {
        "use_count": len(matches),
        "uses": matches,
        "first_use": matches[0],
    }


def find_required_assignments(text: str, before_line: int) -> list[dict[str, Any]]:
    tree = ast.parse(text)
    out = []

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

        if not any(
            isinstance(t, ast.Name)
            and t.id == "required"
            for t in targets
        ):
            continue

        out.append({
            "line": int(node.lineno),
            "source": ast.get_source_segment(text, node),
            "rhs_source": (
                ast.get_source_segment(text, value)
                if value is not None
                else None
            ),
            "loaded_names": sorted({
                child.id
                for child in ast.walk(value)
                if isinstance(child, ast.Name)
                and isinstance(child.ctx, ast.Load)
            }) if value is not None else [],
        })

    out.sort(key=lambda rec: rec["line"])

    return out


def bind_dates_manifest_assignment(text: str) -> dict[str, Any]:
    tree = ast.parse(text)
    starts = line_offsets(text)
    matches = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue

        if len(node.targets) != 1:
            continue

        target = node.targets[0]

        if not (
            isinstance(target, ast.Name)
            and target.id == "dates_manifest"
        ):
            continue

        start, end = node_span(node, starts)

        matches.append({
            "line": int(node.lineno),
            "end_line": int(node.end_lineno),
            "start": start,
            "end": end,
            "source": text[start:end],
            "indent": " " * node.col_offset,
        })

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one dates_manifest assignment; found {len(matches)}"
        )

    return matches[0]


def instrument_probe(
    text: str,
    assignment: dict[str, Any],
) -> str:
    indent = assignment["indent"]

    lines = [
        "",
        f'{indent}print("{PROBE_BEGIN}")',
        f'{indent}_sf_v1343_required_value = required.get("v1256_dates") if isinstance(required, dict) else None',
        f'{indent}print("required_type=" + type(required).__name__)',
        f'{indent}print("required_keys=" + json.dumps(sorted(str(k) for k in required.keys()) if isinstance(required, dict) else [], separators=(",", ":")))',
        f'{indent}print("v1256_dates_value=" + json.dumps(str(_sf_v1343_required_value) if _sf_v1343_required_value is not None else None))',
        f'{indent}_sf_v1343_path = None',
        f'{indent}if _sf_v1343_required_value is not None:',
        f'{indent}    _sf_v1343_path = Path(str(_sf_v1343_required_value))',
        f'{indent}    if not _sf_v1343_path.is_absolute():',
        f'{indent}        _sf_v1343_path = (repo / _sf_v1343_path)',
        f'{indent}    _sf_v1343_path = _sf_v1343_path.resolve()',
        f'{indent}print("resolved_path=" + json.dumps(str(_sf_v1343_path) if _sf_v1343_path is not None else None))',
        f'{indent}print("path_exists=" + str(bool(_sf_v1343_path is not None and _sf_v1343_path.exists())))',
        f'{indent}print("path_is_file=" + str(bool(_sf_v1343_path is not None and _sf_v1343_path.is_file())))',
        f'{indent}if _sf_v1343_path is not None and _sf_v1343_path.is_file():',
        f'{indent}    _sf_v1343_obj = read_json(_sf_v1343_path)',
        f'{indent}    _sf_v1343_dates = list(_sf_v1343_obj.get("dates") or []) if isinstance(_sf_v1343_obj, dict) else []',
        f'{indent}    print("authority_keys=" + json.dumps(sorted(str(k) for k in _sf_v1343_obj.keys()) if isinstance(_sf_v1343_obj, dict) else [], separators=(",", ":")))',
        f'{indent}    print("authority_date_count=" + str(len(_sf_v1343_dates)))',
        f'{indent}    print("authority_first_date=" + (str(_sf_v1343_dates[0]) if _sf_v1343_dates else "None"))',
        f'{indent}    print("authority_last_date=" + (str(_sf_v1343_dates[-1]) if _sf_v1343_dates else "None"))',
        f'{indent}    _sf_v1343_meta = []',
        f'{indent}    def _sf_v1343_collect(obj, path="", depth=0):',
        f'{indent}        if depth > 5:',
        f'{indent}            return',
        f'{indent}        if isinstance(obj, dict):',
        f'{indent}            for k, v in obj.items():',
        f'{indent}                kp = (path + "." + str(k)) if path else str(k)',
        f'{indent}                kl = str(k).lower()',
        f'{indent}                if isinstance(v, str) and (',
        f'{indent}                    any(tok in kl for tok in ("source","producer","path","artifact","evidence","summary","manifest","file","root","version"))',
        f'{indent}                    or v.endswith(".json")',
        f'{indent}                    or v.endswith(".jsonl")',
        f'{indent}                    or "\\\\" in v',
        f'{indent}                    or "/" in v',
        f'{indent}                ):',
        f'{indent}                    _sf_v1343_meta.append({{"path":kp,"value":v}})',
        f'{indent}                elif isinstance(v, (dict, list, tuple)):',
        f'{indent}                    _sf_v1343_collect(v, kp, depth + 1)',
        f'{indent}        elif isinstance(obj, (list, tuple)):',
        f'{indent}            for i, v in enumerate(obj[:100]):',
        f'{indent}                _sf_v1343_collect(v, path + "[" + str(i) + "]", depth + 1)',
        f'{indent}    _sf_v1343_collect(_sf_v1343_obj)',
        f'{indent}    print("authority_provenance=" + json.dumps(_sf_v1343_meta[:300], separators=(",", ":")))',
        f'{indent}else:',
        f'{indent}    print("authority_keys=[]")',
        f'{indent}    print("authority_date_count=0")',
        f'{indent}    print("authority_first_date=None")',
        f'{indent}    print("authority_last_date=None")',
        f'{indent}    print("authority_provenance=[]")',
        f'{indent}print("{PROBE_END}")',
        f'{indent}raise SystemExit(0)',
        "",
    ]

    probe = "\n".join(lines)

    return (
        text[:assignment["end"]]
        + probe
        + text[assignment["end"]:]
    )


def parse_probe(stdout: str) -> dict[str, Any]:
    begin = stdout.find(PROBE_BEGIN)
    end = stdout.find(PROBE_END)

    if begin < 0 or end < 0 or end <= begin:
        raise RuntimeError(
            "instrumented runner did not emit complete v1343 markers"
        )

    payload = stdout[
        begin + len(PROBE_BEGIN):
        end
    ]

    parsed: dict[str, Any] = {}

    for raw in payload.splitlines():
        line = raw.strip()

        if not line or "=" not in line:
            continue

        key, value = line.split("=", 1)

        if key in {
            "required_keys",
            "v1256_dates_value",
            "resolved_path",
            "authority_keys",
            "authority_provenance",
        }:
            parsed[key] = json.loads(value)
        elif key in {
            "authority_date_count",
        }:
            parsed[key] = int(value)
        elif key in {
            "path_exists",
            "path_is_file",
        }:
            parsed[key] = value == "True"
        else:
            parsed[key] = value

    required_fields = {
        "required_type",
        "required_keys",
        "v1256_dates_value",
        "resolved_path",
        "path_exists",
        "path_is_file",
        "authority_keys",
        "authority_date_count",
        "authority_first_date",
        "authority_last_date",
        "authority_provenance",
    }

    missing = required_fields - set(parsed)

    if missing:
        raise RuntimeError(
            f"v1343 probe output missing keys: {sorted(missing)}"
        )

    return parsed


def find_source_mentions(
    repo: Path,
    resolved_path: Path,
) -> list[dict[str, Any]]:
    """
    Bounded producer trace: inspect workflow/forecasting Python/PowerShell files
    for the exact authority filename only. No broad repository archaeology.
    """
    filename = resolved_path.name
    roots = [
        repo / "tools/workflow/forecasting",
    ]

    hits = []

    for root in roots:
        if not root.is_dir():
            continue

        for path in root.rglob("*"):
            if (
                not path.is_file()
                or path.suffix.lower() not in {".py", ".ps1"}
            ):
                continue

            try:
                text = path.read_text(
                    encoding="utf-8-sig",
                    errors="ignore",
                )
            except Exception:
                continue

            if filename not in text:
                continue

            for line_no, line in enumerate(
                text.splitlines(),
                1,
            ):
                if filename in line:
                    hits.append({
                        "path": str(path.resolve()),
                        "line": line_no,
                        "text": line.strip(),
                    })

    hits.sort(
        key=lambda rec: (
            rec["path"],
            rec["line"],
        )
    )

    return hits[:200]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    e1342_path = (repo / V1342_REL).resolve()
    runner_path = (repo / V1269_REL).resolve()
    canonical_root = (repo / CANONICAL_ROOT_REL).resolve()

    if not e1342_path.is_file():
        raise RuntimeError(
            f"missing v1342 evidence: {e1342_path}"
        )

    if not runner_path.is_file():
        raise RuntimeError(
            f"missing frozen v1269 runner: {runner_path}"
        )

    if not canonical_root.is_dir():
        raise RuntimeError(
            f"missing canonical root: {canonical_root}"
        )

    e1342 = read_json(e1342_path)

    if (
        e1342.get("decision")
        != "UPSTREAM_DATES_MANIFEST_RUNTIME_OBJECT_BOUND_TRACE_PRODUCER_EXPRESSION_NEXT"
    ):
        raise RuntimeError(
            "v1342 does not authorize tracing required['v1256_dates']"
        )

    if (
        e1342.get(
            "dates_manifest_assignment",
            {},
        ).get("rhs_source")
        != 'read_json(required["v1256_dates"])'
    ):
        raise RuntimeError(
            "v1342 dates_manifest RHS changed"
        )

    runner_sha = sha256_file(runner_path)

    expected_runner_sha = e1342.get(
        "frozen_v1269_runner_sha256"
    )

    if (
        expected_runner_sha
        and runner_sha != expected_runner_sha
    ):
        raise RuntimeError(
            "frozen v1269 runner changed since v1342"
        )

    canonical_before = accepted_partition_dates(
        canonical_root
    )

    if (
        len(canonical_before) != 1282
        or not canonical_before
        or canonical_before[-1] != OLD_TERMINAL
    ):
        raise RuntimeError(
            "canonical state changed before v1256 authority binding"
        )

    out_dir = (repo / OUT_REL).resolve()

    if out_dir.exists():
        shutil.rmtree(out_dir)

    out_dir.mkdir(parents=True, exist_ok=True)

    source = runner_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    terminal_patched, terminal_edits = patch_terminal_dates(
        source
    )

    use = find_v1256_subscript_use(
        terminal_patched
    )

    required_assignments = find_required_assignments(
        terminal_patched,
        use["first_use"]["line"],
    )

    dates_assignment = bind_dates_manifest_assignment(
        terminal_patched
    )

    instrumented = instrument_probe(
        terminal_patched,
        dates_assignment,
    )

    probe_runner = (
        out_dir
        / "run_v148_native_horizon_ramp_full_materialization_v1269_v1256_dates_authority_probe_v1343.py"
    )

    probe_runner.write_text(
        instrumented,
        encoding="utf-8",
        newline="\n",
    )

    print(
        "--- v1.4.8 v1256 dates authority binding v1.0.343 ---"
    )
    print(f"repository root:              {repo}")
    print(f"v1342 evidence:               {e1342_path}")
    print(f"frozen v1269 runner:          {runner_path}")
    print(
        f'required["v1256_dates"] uses:{use["use_count"]}'
    )

    for rec in use["uses"]:
        print(
            f"  line {rec['line']}: {rec['source']}"
        )

    print(
        f"required prior assignments:   {len(required_assignments)}"
    )

    for rec in required_assignments[-20:]:
        print(
            f"  line {rec['line']}: "
            f"{str(rec['source']).strip()}"
        )

    print("Forecast replay materialization:NO")
    print("canonical mutation:           NO")
    print("frozen v1269 mutation:        NO")
    print()

    cmd = [
        sys.executable,
        "-u",
        str(probe_runner),
        "--repo",
        str(repo),
        "--max-dates",
        "34",
    ]

    completed = subprocess.run(
        cmd,
        cwd=str(repo),
        check=False,
        capture_output=True,
        text=True,
    )

    if completed.stdout:
        print(completed.stdout, end="")

    if completed.stderr:
        print(
            completed.stderr,
            end="",
            file=sys.stderr,
        )

    exit_code = int(completed.returncode)

    probe = parse_probe(
        completed.stdout
    )

    resolved_path = (
        Path(probe["resolved_path"]).resolve()
        if probe["resolved_path"] is not None
        else None
    )

    producer_mentions = (
        find_source_mentions(
            repo,
            resolved_path,
        )
        if resolved_path is not None
        and resolved_path.is_file()
        else []
    )

    canonical_after = accepted_partition_dates(
        canonical_root
    )

    blockers = []

    if exit_code != 0:
        blockers.append(
            f"instrumented_runner_exit_code:{exit_code}"
        )

    if canonical_after != canonical_before:
        blockers.append(
            "canonical_partitions_changed_during_probe"
        )

    if not probe["path_exists"]:
        blockers.append(
            "required_v1256_dates_path_does_not_exist"
        )

    if not probe["path_is_file"]:
        blockers.append(
            "required_v1256_dates_path_is_not_file"
        )

    if probe["authority_date_count"] != 1282:
        blockers.append(
            f"v1256_dates_authority_count:"
            f"{probe['authority_date_count']}!=1282"
        )

    if probe["authority_last_date"] != OLD_TERMINAL:
        blockers.append(
            f"v1256_dates_authority_last:"
            f"{probe['authority_last_date']}!={OLD_TERMINAL}"
        )

    ready = not blockers

    if ready:
        if producer_mentions or probe["authority_provenance"]:
            decision = (
                "V1256_DATES_AUTHORITY_FILE_BOUND_WITH_PRODUCER_LINEAGE"
            )
            next_gate = (
                "EXTEND_V1256_DATES_AUTHORITY_FROM_CURRENT_FORECAST_HISTORY_TO_2026_08_27"
            )
        else:
            decision = (
                "V1256_DATES_AUTHORITY_FILE_BOUND_PRODUCER_NOT_EMBEDDED"
            )
            next_gate = (
                "BIND_V1256_DATES_PRODUCER_FROM_EXACT_AUTHORITY_FILENAME"
            )
    else:
        decision = (
            "V1256_DATES_AUTHORITY_BINDING_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_V1256_DATES_AUTHORITY_BINDING_BLOCKER"
        )

    result = {
        "artifact_type":
            "signalforge_v148_v1256_dates_authority_binding",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            decision,
        "source_binding_evidence":
            str(e1342_path),
        "frozen_v1269_runner":
            str(runner_path),
        "frozen_v1269_runner_sha256":
            runner_sha,
        "terminal_probe_edits":
            terminal_edits,
        "required_v1256_dates_use":
            use,
        "required_prior_assignments":
            required_assignments,
        "runtime_probe":
            probe,
        "resolved_authority_path": (
            str(resolved_path)
            if resolved_path is not None
            else None
        ),
        "resolved_authority_sha256": (
            sha256_file(resolved_path)
            if resolved_path is not None
            and resolved_path.is_file()
            else None
        ),
        "producer_mentions":
            producer_mentions,
        "probe_runner":
            str(probe_runner),
        "probe_runner_sha256":
            sha256_file(probe_runner),
        "canonical_before": {
            "partition_date_count":
                len(canonical_before),
            "last_partition_date":
                canonical_before[-1],
        },
        "canonical_after": {
            "partition_date_count":
                len(canonical_after),
            "last_partition_date":
                canonical_after[-1]
                if canonical_after
                else None,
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
            len(blockers),
        "blockers":
            blockers,
        "next_gate":
            next_gate,
    }

    result_path = (
        out_dir
        / "v148_v1256_dates_authority_binding_v1343.json"
    )

    write_json(
        result_path,
        result,
    )

    print()
    print(
        "--- bound v1256 dates authority ---"
    )
    print(
        f"required value:               "
        f"{probe['v1256_dates_value']}"
    )
    print(
        f"resolved path:                "
        f"{probe['resolved_path']}"
    )
    print(
        f"path exists:                  "
        f"{probe['path_exists']}"
    )
    print(
        f"authority date count:         "
        f"{probe['authority_date_count']}"
    )
    print(
        f"authority first date:         "
        f"{probe['authority_first_date']}"
    )
    print(
        f"authority last date:          "
        f"{probe['authority_last_date']}"
    )
    print(
        f"authority provenance records: "
        f"{len(probe['authority_provenance'])}"
    )

    for rec in probe[
        "authority_provenance"
    ][
        :50
    ]:
        print(
            f"  {rec.get('path')}: "
            f"{rec.get('value')}"
        )

    print()
    print(
        "--- producer filename mentions ---"
    )
    print(
        f"producer mention count:       "
        f"{len(producer_mentions)}"
    )

    for rec in producer_mentions[
        :50
    ]:
        print(
            f"  {rec['path']}:{rec['line']}: "
            f"{rec['text']}"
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
        f"v1256_dates_path:             "
        f"{probe['resolved_path']}"
    )
    print(
        f"v1256_dates_count:            "
        f"{probe['authority_date_count']}"
    )
    print(
        f"v1256_dates_last_date:        "
        f"{probe['authority_last_date']}"
    )
    print(
        f"producer_mentions:            "
        f"{len(producer_mentions)}"
    )
    print(
        f"canonical_partition_dates:    "
        f"{len(canonical_after)}"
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
        f"next_gate:                    {next_gate}"
    )
    print(
        f"evidence:                     {result_path}"
    )

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
