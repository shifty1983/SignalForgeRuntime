from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any


REPO = Path(".").resolve()
OUT = REPO / "artifacts/stage41d2_quantconnect_option_export_package_format_audit"

CANDIDATE_PATHS = [
    REPO / "tools/quantconnect",
    REPO / "src/signalforge/data",
]

NEEDLES = [
    "zipfile",
    ".zip",
    "ZipFile",
    "BytesIO",
    "base64",
    "gzip",
    ".gz",
    "ObjectStore",
    "object_store",
    "Save",
    "save",
    "SaveBytes",
    "save_bytes",
    "Read",
    "read",
    "EXPORT",
    "BEGIN",
    "END",
    "decode",
    "extract",
]


def rel(path: Path) -> str:
    try:
        return path.relative_to(REPO).as_posix()
    except Exception:
        return path.as_posix()


def safe_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def ast_imports(text: str) -> list[str]:
    imports = []

    try:
        tree = ast.parse(text)
    except Exception:
        return imports

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            imports.append(node.module or "")

    return sorted(set(imports))


def matching_lines(path: Path, text: str) -> list[dict[str, Any]]:
    rows = []

    for line_no, line in enumerate(text.splitlines(), start=1):
        lowered = line.lower()

        matched = [
            needle
            for needle in NEEDLES
            if needle.lower() in lowered
        ]

        if matched:
            rows.append({
                "line_number": line_no,
                "matched_needles": matched,
                "line": line.strip(),
            })

    return rows


def summarize_file(path: Path) -> dict[str, Any]:
    text = safe_text(path)
    lines = matching_lines(path, text)
    imports = ast_imports(text)

    return {
        "path": rel(path),
        "name": path.name,
        "size_bytes": path.stat().st_size,
        "imports": imports,
        "has_zipfile": "zipfile" in imports or "ZipFile" in text or ".zip" in text,
        "has_gzip": "gzip" in imports or ".gz" in text,
        "has_base64": "base64" in imports or "base64" in text,
        "has_object_store": "ObjectStore" in text or "object_store" in text,
        "has_save_bytes": "SaveBytes" in text or "save_bytes" in text,
        "has_save_string": "SaveString" in text or "save_string" in text or ".Save(" in text or ".save(" in text,
        "has_marker_export": "_BEGIN" in text or "_END" in text or "BEGIN" in text and "END" in text,
        "matching_line_count": len(lines),
        "matching_lines": lines[:200],
    }


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)

    candidates = []

    for root in CANDIDATE_PATHS:
        if not root.exists():
            continue

        for path in root.rglob("*.py"):
            lowered = path.as_posix().lower()

            if not any(token in lowered for token in ["option", "quantconnect", "research", "export", "decode", "extract"]):
                continue

            text = safe_text(path)

            if not any(needle.lower() in text.lower() for needle in NEEDLES):
                continue

            candidates.append(summarize_file(path))

    candidates = sorted(
        candidates,
        key=lambda row: (
            not row["has_zipfile"],
            not row["has_object_store"],
            row["path"],
        ),
    )

    zip_candidates = [row for row in candidates if row["has_zipfile"]]
    object_store_candidates = [row for row in candidates if row["has_object_store"]]
    marker_candidates = [row for row in candidates if row["has_marker_export"]]

    summary = {
        "adapter_type": "stage41d2_quantconnect_option_export_package_format_auditor",
        "artifact_type": "signalforge_stage41d2_quantconnect_option_export_package_format_audit",
        "contract": "stage41d2_quantconnect_option_export_package_format_audit",
        "is_ready": True,
        "closure_state": "quantconnect_option_export_package_format_audited",
        "candidate_file_count": len(candidates),
        "zip_candidate_count": len(zip_candidates),
        "object_store_candidate_count": len(object_store_candidates),
        "marker_candidate_count": len(marker_candidates),
        "zip_candidates": [
            {
                "path": row["path"],
                "imports": row["imports"],
                "has_object_store": row["has_object_store"],
                "has_save_bytes": row["has_save_bytes"],
                "has_save_string": row["has_save_string"],
                "matching_lines": row["matching_lines"][:80],
            }
            for row in zip_candidates
        ],
        "object_store_candidates": [
            {
                "path": row["path"],
                "imports": row["imports"],
                "has_zipfile": row["has_zipfile"],
                "has_gzip": row["has_gzip"],
                "has_base64": row["has_base64"],
                "has_save_bytes": row["has_save_bytes"],
                "has_save_string": row["has_save_string"],
                "matching_lines": row["matching_lines"][:80],
            }
            for row in object_store_candidates
        ],
        "marker_candidates": [
            {
                "path": row["path"],
                "imports": row["imports"],
                "has_zipfile": row["has_zipfile"],
                "matching_lines": row["matching_lines"][:80],
            }
            for row in marker_candidates
        ],
        "paths": {
            "summary_path": "artifacts/stage41d2_quantconnect_option_export_package_format_audit/signalforge_stage41d2_quantconnect_option_export_package_format_audit_summary.json",
            "detail_path": "artifacts/stage41d2_quantconnect_option_export_package_format_audit/signalforge_stage41d2_quantconnect_option_export_package_format_audit_detail.json",
        },
    }

    detail = {
        **summary,
        "all_candidates": candidates,
    }

    (OUT / "signalforge_stage41d2_quantconnect_option_export_package_format_audit_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    (OUT / "signalforge_stage41d2_quantconnect_option_export_package_format_audit_detail.json").write_text(
        json.dumps(detail, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2, sort_keys=True))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
