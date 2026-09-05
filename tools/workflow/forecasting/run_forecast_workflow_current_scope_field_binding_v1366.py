
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.366"

WORKFLOW_FILES = [
    "README.md",
    "DECISIONS.md",
    "signalforge_current_workflow.json",
    "signalforge_current_stage_status.json",
    "signalforge_current_provenance_manifest.json",
    "CURRENT_WORKFLOW.lock.json",
]

TOKENS = [
    "1282",
    "1313",
    "2026-07-10",
    "2026-08-21",
    "2026-08-27",
    "historical",
    "materialization",
    "forecast",
    "v148",
    "v1314",
    "v1358",
    "v1268",
]

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_workflow_current_scope_field_binding_v1366"
)


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def escape_pointer_token(value: str) -> str:
    return value.replace("~", "~0").replace("/", "~1")


def walk_json(
    obj: Any,
    pointer: str = "",
) -> list[dict[str, Any]]:
    out = []

    if isinstance(obj, dict):
        for key, value in obj.items():
            child = pointer + "/" + escape_pointer_token(str(key))
            out.extend(walk_json(value, child))

    elif isinstance(obj, list):
        for idx, value in enumerate(obj):
            child = pointer + "/" + str(idx)
            out.extend(walk_json(value, child))

    else:
        text = str(obj)
        matched = [
            token
            for token in TOKENS
            if token.lower() in text.lower()
        ]

        if matched:
            out.append(
                {
                    "pointer": pointer or "/",
                    "value_type": type(obj).__name__,
                    "value": obj,
                    "matched_tokens": matched,
                }
            )

    return out


def markdown_hits(text: str) -> list[dict[str, Any]]:
    hits = []

    lines = text.splitlines()

    for line_no, line in enumerate(lines, 1):
        matched = [
            token
            for token in TOKENS
            if token.lower() in line.lower()
        ]

        if not matched:
            continue

        context_start = max(1, line_no - 2)
        context_end = min(len(lines), line_no + 2)

        hits.append(
            {
                "line": line_no,
                "text": line,
                "matched_tokens": matched,
                "context": [
                    {
                        "line": idx,
                        "text": lines[idx - 1],
                    }
                    for idx in range(
                        context_start,
                        context_end + 1,
                    )
                ],
            }
        )

    return hits


def likely_scope_pointer(rec: dict[str, Any]) -> bool:
    pointer = rec["pointer"].lower()
    value = str(rec["value"]).lower()

    scope_terms = (
        "historical",
        "material",
        "forecast",
        "date",
        "count",
        "scope",
        "terminal",
        "complete",
        "accepted",
        "v148",
    )

    return any(
        term in pointer or term in value
        for term in scope_terms
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    workflow_root = repo / "workflow/current"

    if not workflow_root.is_dir():
        raise RuntimeError(
            f"workflow/current missing: {workflow_root}"
        )

    results = {}
    missing = []

    for name in WORKFLOW_FILES:
        path = workflow_root / name

        if not path.is_file():
            missing.append(name)
            continue

        if path.suffix.lower() == ".json":
            obj = json.loads(
                path.read_text(
                    encoding="utf-8-sig",
                )
            )
            hits = walk_json(obj)

            results[name] = {
                "path": str(path),
                "kind": "json",
                "hits": hits,
                "likely_scope_hits": [
                    rec
                    for rec in hits
                    if likely_scope_pointer(rec)
                ],
            }

        else:
            text = path.read_text(
                encoding="utf-8-sig",
                errors="replace",
            )
            hits = markdown_hits(text)

            results[name] = {
                "path": str(path),
                "kind": "markdown",
                "hits": hits,
            }

    token_inventory = {
        token: {
            "total_hits": 0,
            "files": [],
        }
        for token in TOKENS
    }

    for name, data in results.items():
        seen_tokens = set()

        for rec in data["hits"]:
            for token in rec["matched_tokens"]:
                token_inventory[token]["total_hits"] += 1
                seen_tokens.add(token)

        for token in seen_tokens:
            token_inventory[token]["files"].append(name)

    # High-signal JSON fields that must be reviewed during the atomic reclosure.
    stale_scope_json = []

    for name, data in results.items():
        if data["kind"] != "json":
            continue

        for rec in data["likely_scope_hits"]:
            text = str(rec["value"])

            if (
                "1282" in text
                or "2026-07-10" in text
            ):
                stale_scope_json.append(
                    {
                        "file": name,
                        **rec,
                    }
                )

    corrected_scope_json = []

    for name, data in results.items():
        if data["kind"] != "json":
            continue

        for rec in data["likely_scope_hits"]:
            text = str(rec["value"])

            if (
                "1313" in text
                or "2026-08-21" in text
                or "2026-08-27" in text
            ):
                corrected_scope_json.append(
                    {
                        "file": name,
                        **rec,
                    }
                )

    result = {
        "artifact_type":
            "signalforge_forecast_workflow_current_scope_field_binding",
        "runtime_version":
            VERSION,
        "is_ready":
            not missing,
        "decision":
            (
                "FORECAST_WORKFLOW_CURRENT_SCOPE_FIELDS_BOUND_FOR_ATOMIC_RECLOSURE"
                if not missing
                else "FORECAST_WORKFLOW_CURRENT_SCOPE_FIELD_BINDING_BLOCKED"
            ),
        "workflow_root":
            str(workflow_root),
        "missing_files":
            missing,
        "token_inventory":
            token_inventory,
        "per_file":
            results,
        "stale_scope_json_candidates":
            stale_scope_json,
        "corrected_scope_json_candidates":
            corrected_scope_json,
        "workflow_mutation":
            False,
        "canonical_mutation":
            False,
        "next_gate":
            (
                "AFTER_V1364_VALIDATION_BUILD_SCHEMA_BOUND_ATOMIC_WORKFLOW_RECLOSURE"
                if not missing
                else "RESTORE_MISSING_WORKFLOW_CURRENT_FILE"
            ),
    }

    out_dir = (repo / OUT_REL).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    result_path = (
        out_dir
        / "forecast_workflow_current_scope_field_binding_v1366.json"
    )

    write_json(result_path, result)

    print(
        "--- Forecast workflow/current scope field binding v1.0.366 ---"
    )
    print(
        f"is_ready:                     {result['is_ready']}"
    )
    print(
        f"decision:                     {result['decision']}"
    )
    print(
        f"workflow files missing:       {len(missing)}"
    )

    print()
    print("--- token inventory ---")

    for token in TOKENS:
        item = token_inventory[token]
        print(
            f"{token}: "
            f"hits={item['total_hits']} "
            f"files={item['files']}"
        )

    print()
    print("--- likely stale active-scope JSON fields ---")

    for rec in stale_scope_json:
        print(
            f"{rec['file']} {rec['pointer']} = {rec['value']!r}"
        )

    print()
    print("--- existing corrected/current-scope JSON fields ---")

    for rec in corrected_scope_json:
        print(
            f"{rec['file']} {rec['pointer']} = {rec['value']!r}"
        )

    print()
    print("workflow_mutation:            False")
    print("canonical_mutation:           False")
    print(
        f"next_gate:                    {result['next_gate']}"
    )
    print(
        f"evidence:                     {result_path}"
    )

    return 0 if not missing else 1


if __name__ == "__main__":
    raise SystemExit(main())
