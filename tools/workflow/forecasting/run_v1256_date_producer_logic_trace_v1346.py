
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.346"

V1343_REL = Path(
    "artifacts/current_run/"
    "04_v148_v1256_dates_authority_binding_v1343/"
    "v148_v1256_dates_authority_binding_v1343.json"
)

V1345_REL = Path(
    "artifacts/current_run/"
    "04_forecast_history_decision_date_semantic_reconciliation_v1345/"
    "forecast_history_decision_date_semantic_reconciliation_v1345.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1256_date_producer_logic_trace_v1346"
)

AUTHORITY_FILENAME = "required_forecast_decision_dates_v1256.json"
OLD_TERMINAL = "2026-07-10"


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


def source_segment(text: str, node: ast.AST) -> str | None:
    try:
        return ast.get_source_segment(text, node)
    except Exception:
        return None


def find_candidate_producers(
    repo: Path,
    authority_path: Path,
) -> list[dict[str, Any]]:
    root = repo / "tools/workflow/forecasting"
    if not root.is_dir():
        raise RuntimeError(
            f"forecasting tools root missing: {root}"
        )

    filename = authority_path.name
    candidates = []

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

        hits = []

        for line_no, line in enumerate(
            text.splitlines(),
            1,
        ):
            if filename in line:
                hits.append({
                    "line": line_no,
                    "text": line.strip(),
                })

        score = 0
        low = text.lower()

        if "write_json" in low:
            score += 3
        if "json.dump" in low or "write_text" in low:
            score += 2
        if "required_forecast_decision_dates_v1256.json" in text:
            score += 2
        if "dates" in low:
            score += 1
        if "v1256" in path.name.lower():
            score += 2

        candidates.append({
            "path": str(path.resolve()),
            "suffix": path.suffix.lower(),
            "sha256": sha256_file(path),
            "hits": hits,
            "score": score,
        })

    candidates.sort(
        key=lambda rec: (
            -rec["score"],
            rec["path"],
        )
    )

    return candidates


def parse_python_candidate(
    path: Path,
) -> dict[str, Any]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    tree = ast.parse(
        text,
        filename=str(path),
    )

    filename_mentions = []
    writer_calls = []
    dates_assignments = []
    date_literal_hits = []
    relevant_functions = []

    parent_map = {}

    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parent_map[child] = parent

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and AUTHORITY_FILENAME in node.value
        ):
            filename_mentions.append({
                "line": int(node.lineno),
                "value": node.value,
                "source": source_segment(text, node),
            })

        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value == OLD_TERMINAL
        ):
            date_literal_hits.append({
                "line": int(node.lineno),
                "source": source_segment(text, node),
            })

        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            if isinstance(node, ast.Assign):
                targets = node.targets
                value = node.value
            else:
                targets = [node.target]
                value = node.value

            names = []

            for target in targets:
                if isinstance(target, ast.Name):
                    names.append(target.id)

            for name in names:
                if "date" in name.lower():
                    dates_assignments.append({
                        "line": int(node.lineno),
                        "target": name,
                        "rhs_source": (
                            source_segment(text, value)
                            if value is not None
                            else None
                        ),
                        "source": source_segment(text, node),
                    })

        if isinstance(node, ast.Call):
            fn_name = None

            if isinstance(node.func, ast.Name):
                fn_name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                fn_name = node.func.attr

            if fn_name in {
                "write_json",
                "dump",
                "dumps",
                "write_text",
                "open",
            }:
                call_source = source_segment(
                    text,
                    node,
                ) or ""

                if (
                    AUTHORITY_FILENAME in call_source
                    or "required_forecast_decision_dates" in call_source
                ):
                    writer_calls.append({
                        "line": int(node.lineno),
                        "function": fn_name,
                        "source": call_source,
                    })

        if isinstance(
            node,
            (ast.FunctionDef, ast.AsyncFunctionDef),
        ):
            fn_source = source_segment(text, node) or ""

            if (
                AUTHORITY_FILENAME in fn_source
                or "required_forecast_decision_dates" in fn_source
                or "target-eligible" in fn_source.lower()
                or "target eligible" in fn_source.lower()
            ):
                relevant_functions.append({
                    "name": node.name,
                    "line": int(node.lineno),
                    "loaded_names": sorted({
                        child.id
                        for child in ast.walk(node)
                        if isinstance(child, ast.Name)
                        and isinstance(child.ctx, ast.Load)
                    }),
                    "source": fn_source,
                })

    return {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "filename_mentions": filename_mentions,
        "writer_calls": writer_calls,
        "dates_assignments": dates_assignments,
        "date_literal_hits": date_literal_hits,
        "relevant_functions": relevant_functions,
    }


def inspect_authority(
    authority_path: Path,
) -> dict[str, Any]:
    obj = read_json(authority_path)

    if not isinstance(obj, dict):
        raise RuntimeError(
            "v1256 authority is not a JSON object"
        )

    dates = list(obj.get("dates") or [])

    return {
        "keys": sorted(str(k) for k in obj.keys()),
        "date_count": len(dates),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "provenance": [
            {
                "key": str(k),
                "value": v,
            }
            for k, v in obj.items()
            if (
                isinstance(v, str)
                and (
                    "path" in str(k).lower()
                    or "source" in str(k).lower()
                    or "producer" in str(k).lower()
                    or "artifact" in str(k).lower()
                    or "version" in str(k).lower()
                    or v.endswith(".json")
                    or v.endswith(".jsonl")
                    or "\\" in v
                    or "/" in v
                )
            )
        ],
    }


def classify_producer(
    parsed_candidates: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, list[str]]:
    reasons = []

    ranked = []

    for rec in parsed_candidates:
        score = 0

        if rec["filename_mentions"]:
            score += 2

        if rec["writer_calls"]:
            score += 8

        if rec["relevant_functions"]:
            score += 4

        if any(
            item["target"] == "dates"
            or "required" in item["target"].lower()
            or "decision" in item["target"].lower()
            for item in rec["dates_assignments"]
        ):
            score += 3

        if "v1256" in Path(rec["path"]).name.lower():
            score += 3

        ranked.append(
            (
                score,
                rec,
            )
        )

    ranked.sort(
        key=lambda pair: (
            -pair[0],
            pair[1]["path"],
        )
    )

    if not ranked:
        return None, [
            "no_python_producer_candidates"
        ]

    top_score = ranked[0][0]
    tied = [
        rec
        for score, rec in ranked
        if score == top_score
    ]

    if top_score <= 0:
        reasons.append(
            "producer_candidates_not_semantically_bound"
        )
        return None, reasons

    if len(tied) != 1:
        reasons.append(
            "multiple_equally_ranked_producer_candidates"
        )
        return None, reasons

    return tied[0], reasons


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

    e1343_path = (
        repo / V1343_REL
    ).resolve()

    e1345_path = (
        repo / V1345_REL
    ).resolve()

    if not e1343_path.is_file():
        raise RuntimeError(
            f"missing v1343 evidence: {e1343_path}"
        )

    if not e1345_path.is_file():
        raise RuntimeError(
            f"missing v1345 evidence: {e1345_path}"
        )

    e1343 = read_json(
        e1343_path
    )
    e1345 = read_json(
        e1345_path
    )

    if (
        e1343.get(
            "decision"
        )
        != "V1256_DATES_AUTHORITY_FILE_BOUND_WITH_PRODUCER_LINEAGE"
    ):
        raise RuntimeError(
            "v1343 did not bind v1256 authority with lineage"
        )

    if (
        e1345.get(
            "decision"
        )
        != "NO_FORECAST_HISTORY_ROW_DATE_PATH_EXACTLY_REPRODUCES_V1256_AUTHORITY"
    ):
        raise RuntimeError(
            "v1345 did not authorize producer-logic tracing"
        )

    authority_path = Path(
        e1343[
            "resolved_authority_path"
        ]
    ).resolve()

    if not authority_path.is_file():
        raise RuntimeError(
            f"bound v1256 authority missing: {authority_path}"
        )

    expected_sha = e1343.get(
        "resolved_authority_sha256"
    )

    authority_sha = sha256_file(
        authority_path
    )

    if (
        expected_sha
        and authority_sha
        != expected_sha
    ):
        raise RuntimeError(
            "v1256 authority changed since v1343"
        )

    authority = inspect_authority(
        authority_path
    )

    if (
        authority["date_count"] != 1282
        or authority["last_date"] != OLD_TERMINAL
    ):
        raise RuntimeError(
            "v1256 authority is no longer the accepted 1,282-date July-10 object"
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

    print(
        "--- v1256 date-producer logic trace v1.0.346 ---"
    )
    print(
        f"repository root:              {repo}"
    )
    print(
        f"v1256 authority:              {authority_path}"
    )
    print(
        f"authority sha256:             {authority_sha}"
    )
    print(
        f"authority date count:         {authority['date_count']}"
    )
    print(
        f"authority terminal:           {authority['last_date']}"
    )
    print(
        "source mutation:              NO"
    )
    print(
        "authority mutation:           NO"
    )
    print(
        "Forecast replay:              NO"
    )
    print()

    print(
        "--- exact filename producer candidates ---"
    )

    candidates = find_candidate_producers(
        repo,
        authority_path,
    )

    print(
        f"candidate count:              {len(candidates)}"
    )

    for rec in candidates:
        print(
            f"score={rec['score']} "
            f"{rec['path']}"
        )

        for hit in rec["hits"]:
            print(
                f"  line {hit['line']}: "
                f"{hit['text']}"
            )

    parsed = []

    for candidate in candidates:
        if candidate[
            "suffix"
        ] != ".py":
            continue

        parsed.append(
            parse_python_candidate(
                Path(
                    candidate["path"]
                )
            )
        )

    producer, producer_reasons = (
        classify_producer(
            parsed
        )
    )

    print()
    print(
        "--- parsed Python producer semantics ---"
    )

    for rec in parsed:
        print(
            f"{rec['path']}"
        )
        print(
            f"  filename_mentions: "
            f"{len(rec['filename_mentions'])}"
        )
        print(
            f"  writer_calls: "
            f"{len(rec['writer_calls'])}"
        )
        print(
            f"  date_assignments: "
            f"{len(rec['dates_assignments'])}"
        )
        print(
            f"  relevant_functions: "
            f"{len(rec['relevant_functions'])}"
        )

        for writer in rec[
            "writer_calls"
        ]:
            print(
                f"    writer line {writer['line']}: "
                f"{writer['source']}"
            )

        for assignment in rec[
            "dates_assignments"
        ][
            :30
        ]:
            print(
                f"    date assignment line {assignment['line']}: "
                f"{assignment['target']} = "
                f"{assignment['rhs_source']}"
            )

    blockers = []

    if producer is None:
        blockers.extend(
            producer_reasons
        )

    if producer is not None:
        relevant_functions = producer[
            "relevant_functions"
        ]

        if not relevant_functions:
            blockers.append(
                "bound_producer_has_no_relevant_function_body"
            )

    ready = not blockers

    if ready:
        decision = (
            "V1256_DATE_PRODUCER_LOGIC_BOUND"
        )
        next_gate = (
            "REPLAY_V1256_DATE_PRODUCER_LOGIC_AGAINST_CURRENT_FORECAST_HISTORY_AS_SHADOW"
        )
    else:
        decision = (
            "V1256_DATE_PRODUCER_LOGIC_TRACE_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_V1256_PRODUCER_BINDING_BLOCKER"
        )

    result = {
        "artifact_type":
            "signalforge_v1256_date_producer_logic_trace",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            decision,
        "source_v1343_evidence":
            str(
                e1343_path
            ),
        "source_v1345_evidence":
            str(
                e1345_path
            ),
        "v1256_authority":
            str(
                authority_path
            ),
        "v1256_authority_sha256":
            authority_sha,
        "v1256_authority_summary":
            authority,
        "candidate_producers":
            candidates,
        "parsed_python_candidates":
            parsed,
        "bound_producer": (
            producer
            if producer is not None
            else None
        ),
        "source_mutation":
            False,
        "authority_mutation":
            False,
        "forecast_replay":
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
        / "v1256_date_producer_logic_trace_v1346.json"
    )

    write_json(
        result_path,
        result,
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
        f"producer_candidate_count:     {len(candidates)}"
    )
    print(
        f"python_candidate_count:       {len(parsed)}"
    )
    print(
        f"bound_producer_path:          "
        f"{producer['path'] if producer else None}"
    )
    print(
        f"bound_producer_sha256:        "
        f"{producer['sha256'] if producer else None}"
    )
    print(
        f"bound_relevant_function_count:"
        f" {len(producer['relevant_functions']) if producer else None}"
    )
    print(
        f"bound_date_assignment_count:  "
        f"{len(producer['dates_assignments']) if producer else None}"
    )
    print(
        "source_mutation:              False"
    )
    print(
        "authority_mutation:           False"
    )
    print(
        "forecast_replay:              False"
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
