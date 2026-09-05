
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.224"

PRODUCER_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_replay.py"
)
FROZEN_ROOT_REL = Path(
    "artifacts/current_run/02_forecast/02C_frozen_v148"
)
V1223_SUMMARY_REL = Path(
    "artifacts/current_run/04_bounded_v148_historical_replay_v1223/"
    "bounded_v148_historical_replay_summary_v1223.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_model_map_binding_v1224"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

MAX_TEXT_BYTES = 20 * 1024 * 1024
MAX_JSON_BYTES = 50 * 1024 * 1024

MODEL_KEYWORDS = [
    "model_map",
    "model-map",
    "model map",
    "model",
    "horizon",
    "forecast",
    "artifact",
    "path",
]

PATH_RE = re.compile(
    r'([A-Za-z]:\\[^"\']+|(?:artifacts|data|models|config|configs|workflow|src)[\\/][^"\']+)',
    re.IGNORECASE,
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def resolve_repo_path(repo: Path, raw: str) -> dict[str, Any]:
    raw = raw.strip().strip('"').strip("'").rstrip(",)")
    raw = raw.replace("\\\\", "\\")

    p = Path(raw)
    if not p.is_absolute():
        p = repo / Path(raw.replace("\\", os.sep).replace("/", os.sep))

    return {
        "raw": raw,
        "resolved": str(p),
        "exists": p.exists(),
        "is_file": p.is_file(),
        "is_dir": p.is_dir(),
        "size_bytes": p.stat().st_size if p.is_file() else None,
    }


def source_trace(path: Path) -> dict[str, Any]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    lines = text.splitlines()

    relevant = []
    for i, line in enumerate(lines, 1):
        lower = line.lower()
        if (
            "model_map" in lower
            or "--model-map" in lower
            or "model map" in lower
        ):
            start = max(1, i - 8)
            end = min(len(lines), i + 18)
            relevant.append({
                "anchor_line": i,
                "start_line": start,
                "end_line": end,
                "lines": [
                    {
                        "line": j,
                        "text": lines[j - 1][:2500],
                    }
                    for j in range(start, end + 1)
                ],
            })

    try:
        tree = ast.parse(text)
    except Exception as exc:
        tree = None
        ast_error = str(exc)
    else:
        ast_error = None

    functions = []
    assignments = []
    calls = []

    if tree is not None:
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                functions.append({
                    "name": node.name,
                    "line": node.lineno,
                    "args": [a.arg for a in node.args.args],
                })
            elif isinstance(node, ast.Assign):
                try:
                    target = ast.unparse(node.targets[0])
                    value = ast.unparse(node.value)
                except Exception:
                    continue
                if "model" in target.lower() or "model" in value.lower():
                    assignments.append({
                        "line": node.lineno,
                        "target": target,
                        "value": value[:3000],
                    })
            elif isinstance(node, ast.Call):
                try:
                    call_text = ast.unparse(node)
                except Exception:
                    continue
                if "model" in call_text.lower():
                    calls.append({
                        "line": getattr(node, "lineno", None),
                        "call": call_text[:3000],
                    })

    path_literals = []
    seen = set()

    for match in PATH_RE.finditer(text):
        raw = match.group(1)
        if not any(k in raw.lower() for k in ("model", "forecast", "artifact", "config")):
            continue
        rp = resolve_repo_path(path.parent.parent.parent.parent.parent, raw)
        key = (rp["raw"], rp["resolved"])
        if key in seen:
            continue
        seen.add(key)
        path_literals.append(rp)

    return {
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "relevant_model_map_blocks": relevant,
        "functions": functions,
        "model_related_assignments": assignments,
        "model_related_calls": calls,
        "path_literals": path_literals,
        "ast_error": ast_error,
    }


def flatten_json(
    value: Any,
    path: str = "$",
    out: list[dict[str, Any]] | None = None,
    depth: int = 0,
) -> list[dict[str, Any]]:
    if out is None:
        out = []
    if depth > 8:
        return out

    if isinstance(value, dict):
        for k, v in value.items():
            child = f"{path}.{k}"
            lower = str(k).lower()
            if any(keyword in lower for keyword in MODEL_KEYWORDS):
                out.append({
                    "json_path": child,
                    "key": str(k),
                    "value_type": type(v).__name__,
                    "value_preview": preview(v),
                })
            flatten_json(v, child, out, depth + 1)
    elif isinstance(value, list):
        for i, v in enumerate(value[:1000]):
            flatten_json(v, f"{path}[{i}]", out, depth + 1)
    elif isinstance(value, str):
        lower = value.lower()
        if any(keyword in lower for keyword in MODEL_KEYWORDS):
            out.append({
                "json_path": path,
                "key": None,
                "value_type": "str",
                "value_preview": value[:3000],
            })

    return out


def preview(v: Any) -> Any:
    if isinstance(v, str):
        return v[:3000]
    if isinstance(v, (int, float, bool)) or v is None:
        return v
    if isinstance(v, list):
        return f"list[{len(v)}]"
    if isinstance(v, dict):
        return f"dict[{len(v)}]"
    return str(v)[:3000]


def inspect_frozen_file(repo: Path, path: Path) -> dict[str, Any]:
    rec = {
        "relative_path": str(path.relative_to(repo)),
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "suffix": path.suffix.lower(),
        "keys_or_header": [],
        "model_related_entries": [],
        "resolved_paths": [],
        "sample_error": None,
        "score": 0,
    }

    suffix = path.suffix.lower()

    try:
        if suffix == ".json" and path.stat().st_size <= MAX_JSON_BYTES:
            obj = read_json(path)

            if isinstance(obj, dict):
                rec["keys_or_header"] = sorted(obj.keys())[:500]
            elif isinstance(obj, list) and obj and isinstance(obj[0], dict):
                rec["keys_or_header"] = sorted(obj[0].keys())[:500]

            entries = flatten_json(obj)
            rec["model_related_entries"] = entries[:500]

            resolved = []
            seen = set()
            for e in entries:
                val = e.get("value_preview")
                if not isinstance(val, str):
                    continue
                if "\\" not in val and "/" not in val:
                    continue

                rp = resolve_repo_path(repo, val)
                key = (rp["raw"], rp["resolved"])
                if key in seen:
                    continue
                seen.add(key)
                resolved.append({
                    "json_path": e["json_path"],
                    **rp,
                })
            rec["resolved_paths"] = resolved

        elif suffix == ".jsonl":
            with path.open("rb") as fh:
                for _ in range(10):
                    raw = fh.readline()
                    if not raw:
                        break
                    try:
                        obj = json.loads(raw.decode("utf-8-sig"))
                    except Exception:
                        continue
                    if isinstance(obj, dict):
                        rec["keys_or_header"] = sorted(obj.keys())[:500]
                        rec["model_related_entries"] = flatten_json(obj)[:200]
                        break

        elif suffix in {".csv", ".tsv"}:
            delimiter = "," if suffix == ".csv" else "\t"
            with path.open(
                "r",
                encoding="utf-8-sig",
                errors="ignore",
            ) as fh:
                first = fh.readline()
            rec["keys_or_header"] = [
                x.strip()
                for x in first.rstrip("\r\n").split(delimiter)
            ][:500]

        elif suffix in {".txt", ".md", ".ps1", ".py", ".yaml", ".yml"}:
            if path.stat().st_size <= MAX_TEXT_BYTES:
                text = path.read_text(
                    encoding="utf-8-sig",
                    errors="ignore",
                )
                hits = []
                for i, line in enumerate(text.splitlines(), 1):
                    lower = line.lower()
                    if any(k in lower for k in MODEL_KEYWORDS):
                        hits.append({
                            "line": i,
                            "text": line[:2500],
                        })
                rec["model_related_entries"] = hits[:500]

    except Exception as exc:
        rec["sample_error"] = str(exc)

    name_lower = path.name.lower()
    rel_lower = rec["relative_path"].lower()
    keyset = {str(x).lower() for x in rec["keys_or_header"]}
    entry_text = json.dumps(
        rec["model_related_entries"],
        default=str,
    ).lower()

    score = 0

    if "model_map" in name_lower or "model-map" in name_lower:
        score += 500
    elif "model" in name_lower and "map" in name_lower:
        score += 400
    elif "model" in name_lower:
        score += 150

    if "v148" in rel_lower:
        score += 50

    if any("horizon" in k for k in keyset):
        score += 100
    if any("model" in k for k in keyset):
        score += 100
    if "model_map" in entry_text or "model-map" in entry_text:
        score += 400

    existing_paths = [
        p for p in rec["resolved_paths"]
        if p["exists"]
    ]
    rec["existing_resolved_path_count"] = len(existing_paths)
    rec["existing_resolved_paths"] = existing_paths

    if existing_paths:
        score += 200

    rec["score"] = score
    return rec


def inspect_frozen_root(repo: Path, root: Path) -> list[dict[str, Any]]:
    records = []

    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue

        rec = inspect_frozen_file(
            repo,
            path,
        )
        records.append(rec)

    records.sort(
        key=lambda r: (
            -r["score"],
            r["relative_path"],
        )
    )
    return records


def choose_bound_model_map(
    records: list[dict[str, Any]],
) -> dict[str, Any] | None:
    candidates = []

    for rec in records:
        # Direct candidate.
        if rec["suffix"] == ".json" and rec["score"] >= 300:
            candidates.append({
                "binding_type": "direct_frozen_json",
                "path": rec["path"],
                "relative_path": rec["relative_path"],
                "source_record": rec["relative_path"],
                "score": rec["score"],
            })

        # Referenced candidate.
        for rp in rec.get("existing_resolved_paths") or []:
            target = Path(rp["resolved"])
            if not target.is_file():
                continue
            if target.suffix.lower() != ".json":
                continue

            lower = target.name.lower()
            score = rec["score"] + 250

            if "model_map" in lower or "model-map" in lower:
                score += 500
            elif "model" in lower:
                score += 150

            candidates.append({
                "binding_type": "referenced_existing_json",
                "path": str(target),
                "relative_path": None,
                "source_record": rec["relative_path"],
                "source_json_path": rp.get("json_path"),
                "score": score,
            })

    if not candidates:
        return None

    candidates.sort(
        key=lambda x: (
            -x["score"],
            x["path"],
        )
    )
    return candidates[0]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "producer": repo / PRODUCER_REL,
        "frozen_root": repo / FROZEN_ROOT_REL,
        "v1223_summary": repo / V1223_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if label == "frozen_root":
            if not path.is_dir():
                raise RuntimeError(
                    f"missing required {label}: {path}"
                )
        elif not path.is_file():
            raise RuntimeError(
                f"missing required {label}: {path}"
            )

    wf = read_json(required["workflow"])
    if (
        wf.get("active_next_stage_id")
        != "04j_structure_valuation"
    ):
        raise RuntimeError(
            "workflow/current active stage is not 04j"
        )

    free_gib = (
        shutil.disk_usage(repo).free / (1024**3)
    )
    if (
        free_gib - DISK_RESERVE_GIB
        < DISK_FLOOR_GIB
    ):
        raise RuntimeError("disk safety floor failed")

    s1223 = read_json(required["v1223_summary"])
    if (
        s1223.get("decision")
        != "BOUNDED_V148_HISTORICAL_REPLAY_BLOCKED"
    ):
        raise RuntimeError(
            "v1.0.223 is not in expected model-map blocked state"
        )

    if s1223.get("model_map") is not None:
        raise RuntimeError(
            "v1.0.223 model_map unexpectedly non-null"
        )

    print("--- v1.4.8 frozen model-map binding v1.0.224 ---")
    print(f"producer:                     {required['producer']}")
    print(f"frozen root:                  {required['frozen_root']}")
    print("repository search:            NO")
    print("inspection scope:             PRODUCER + FROZEN V148 ROOT ONLY")
    print()

    trace = source_trace(
        required["producer"]
    )

    print("--- producer model-map usage ---")
    for block in trace["relevant_model_map_blocks"]:
        print(
            f"anchor line {block['anchor_line']} "
            f"range {block['start_line']}..{block['end_line']}"
        )
        for line in block["lines"]:
            print(
                f"  {line['line']:5d}: {line['text']}"
            )
    print()

    print("--- frozen v148 file inventory ---")
    records = inspect_frozen_root(
        repo,
        required["frozen_root"],
    )
    print(f"frozen file count:            {len(records)}")

    for rec in records[:80]:
        if rec["score"] <= 0:
            continue
        print(
            f"score={rec['score']} "
            f"bytes={rec['size_bytes']} "
            f"{rec['relative_path']}"
        )
        if rec["keys_or_header"]:
            print(
                f"  keys/header={rec['keys_or_header'][:100]}"
            )
        for rp in rec.get("existing_resolved_paths") or []:
            print(
                f"  EXISTING_REF: "
                f"{rp.get('json_path')} -> {rp['resolved']}"
            )
    print()

    bound = choose_bound_model_map(
        records
    )

    blockers = []
    warnings = []

    if bound is None:
        blockers.append(
            "no_model_map_or_existing_model_map_reference_in_frozen_v148_root"
        )

    if not trace["relevant_model_map_blocks"]:
        warnings.append(
            "producer_model_map_usage_block_not_found"
        )

    ready = not blockers

    if ready:
        decision = (
            "FROZEN_V148_MODEL_MAP_BINDING_PROVEN"
        )
        next_gate = (
            "RERUN_BOUNDED_MULTI_DATE_V148_REPLAY_WITH_BOUND_MODEL_MAP"
        )
    else:
        decision = (
            "FROZEN_V148_MODEL_MAP_BINDING_BLOCKED"
        )
        next_gate = (
            "INSPECT_ONLY_PRODUCER_MODEL_MAP_SCHEMA_AND_FROZEN_FORECAST_PROVENANCE"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    binding_artifact = {
        "artifact_type": (
            "signalforge_frozen_v148_model_map_binding"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "producer": str(required["producer"]),
        "frozen_root": str(required["frozen_root"]),
        "bound_model_map": bound,
        "repository_search_used": False,
    }
    binding_path = (
        out_dir / "frozen_v148_model_map_binding_v1224.json"
    )
    write_json(
        binding_path,
        binding_artifact,
    )

    evidence = {
        "artifact_type": (
            "signalforge_frozen_v148_model_map_binding_evidence"
        ),
        "runtime_version": VERSION,
        "producer_trace": trace,
        "frozen_file_records": records,
        "bound_model_map": bound,
        "repository_search_used": False,
        "inspection_scope": [
            str(PRODUCER_REL),
            str(FROZEN_ROOT_REL),
        ],
    }
    evidence_path = (
        out_dir
        / "frozen_v148_model_map_binding_evidence_v1224.json"
    )
    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_frozen_v148_model_map_binding_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "frozen_file_count": len(records),
        "producer_model_map_block_count": len(
            trace["relevant_model_map_blocks"]
        ),
        "bound_model_map": bound,
        "binding_artifact": str(binding_path),
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }
    summary_path = (
        out_dir
        / "frozen_v148_model_map_binding_summary_v1224.json"
    )
    write_json(
        summary_path,
        summary,
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"frozen_file_count:            {len(records)}")
    print(
        f"producer_model_map_blocks:    "
        f"{len(trace['relevant_model_map_blocks'])}"
    )
    print(
        f"bound_model_map:              "
        f"{bound['path'] if bound else None}"
    )
    if bound:
        print(
            f"binding_type:                 "
            f"{bound['binding_type']}"
        )
        print(
            f"binding_source:               "
            f"{bound['source_record']}"
        )
    print(f"warning_count:                {len(warnings)}")
    for warning in warnings:
        print(f"  WARNING: {warning}")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {next_gate}")
    print(f"binding:                      {binding_path}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
