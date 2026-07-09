from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any


REPO = Path(".").resolve()
OUT = REPO / "artifacts/stage40d4a_legacy_rulebook_reference_classification"

D4_SUMMARY = REPO / "artifacts/stage40d4_canonical_core_ownership_audit/signalforge_stage40d4_canonical_core_ownership_audit_summary.json"

LEGACY_PATH = "src/signalforge/rulebooks/v3_2_2.py"
LEGACY_MODULE = "signalforge.rulebooks.v3_2_2"

NEEDLES = [
    "rulebooks/v3_2_2",
    "rulebooks.v3_2_2",
    "src/signalforge/rulebooks/v3_2_2.py",
    LEGACY_MODULE,
]


BENIGN_PATH_PREFIXES = [
    "artifacts/",
    "docs/",
    "tools/stage40c",
    "tools/stage40d",
]

BENIGN_PATH_CONTAINS = [
    "legacy_domain_layer_inventory",
    "stage40c9",
    "stage40c10",
    "stage40d4",
    "rulebook_reference_classification",
]

PRODUCTION_CODE_PREFIXES = [
    "src/signalforge/",
]


def rel(path: Path) -> str:
    try:
        return path.relative_to(REPO).as_posix()
    except Exception:
        return path.as_posix()


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def find_imports(path: Path) -> list[str]:
    if path.suffix.lower() != ".py":
        return []

    try:
        tree = ast.parse(read_text(path))
    except Exception:
        return []

    imports: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)

        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            imports.append(module)

    return imports


def classify_path(path_text: str, matched_needles: list[str]) -> dict[str, Any]:
    path = REPO / path_text
    normalized = path_text.replace("\\", "/")

    exists = path.exists()
    suffix = path.suffix.lower() if exists else Path(path_text).suffix.lower()

    imports = find_imports(path) if exists else []
    active_import_hits = [
        imp for imp in imports
        if imp == LEGACY_MODULE or imp.endswith(".rulebooks.v3_2_2") or imp.endswith("rulebooks.v3_2_2")
    ]

    direct_legacy_file = normalized == LEGACY_PATH

    benign_by_path = (
        direct_legacy_file
        or any(normalized.startswith(prefix) for prefix in BENIGN_PATH_PREFIXES)
        or any(token in normalized for token in BENIGN_PATH_CONTAINS)
    )

    production_code = (
        normalized.startswith(tuple(PRODUCTION_CODE_PREFIXES))
        and suffix == ".py"
        and not direct_legacy_file
    )

    has_active_import = len(active_import_hits) > 0

    if has_active_import and production_code:
        classification = "blocking_active_production_import"
    elif production_code and not benign_by_path:
        # A string mention in production code is worth reviewing, even if not an import.
        classification = "review_production_string_reference"
    else:
        classification = "benign_reference_to_excluded_legacy_rulebook"

    is_blocking = classification in {
        "blocking_active_production_import",
        "review_production_string_reference",
    }

    return {
        "path": normalized,
        "exists": exists,
        "suffix": suffix,
        "matched_needles": matched_needles,
        "imports": imports,
        "active_import_hits": active_import_hits,
        "production_code": production_code,
        "direct_legacy_file": direct_legacy_file,
        "classification": classification,
        "is_blocking": is_blocking,
    }


def rescan_hits() -> list[dict[str, Any]]:
    roots = [
        REPO / "data/canonical/signalforge_pipeline",
        REPO / "src/signalforge",
        REPO / "tools",
    ]

    hits: list[dict[str, Any]] = []

    for root in roots:
        if not root.exists():
            continue

        for path in root.rglob("*"):
            if not path.is_file():
                continue

            if path.suffix.lower() not in {".py", ".json", ".jsonl", ".md", ".txt"}:
                continue

            text = read_text(path)
            normalized_text = text.replace("\\", "/")

            matched = [
                needle for needle in NEEDLES
                if needle in text or needle in normalized_text
            ]

            if matched:
                hits.append({
                    "path": rel(path),
                    "matched_needles": sorted(set(matched)),
                })

    return sorted(hits, key=lambda row: row["path"])


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)

    d4 = json.loads(D4_SUMMARY.read_text(encoding="utf-8")) if D4_SUMMARY.exists() else {}

    d4_hits = (
        d4.get("legacy_rulebook_audit", {})
        .get("hits", [])
    )

    rescanned_hits = rescan_hits()

    # Use rescan as source of truth, because the D4 summary may cap/display hits.
    classified = [
        classify_path(hit["path"], hit.get("matched_needles", []))
        for hit in rescanned_hits
    ]

    blocking = [row for row in classified if row["is_blocking"]]
    benign = [row for row in classified if not row["is_blocking"]]

    classification_counts: dict[str, int] = {}
    for row in classified:
        classification_counts[row["classification"]] = classification_counts.get(row["classification"], 0) + 1

    summary = {
        "adapter_type": "stage40d4a_legacy_rulebook_reference_classifier",
        "artifact_type": "signalforge_stage40d4a_legacy_rulebook_reference_classification",
        "contract": "stage40d4a_legacy_rulebook_reference_classification",
        "legacy_rulebook": LEGACY_PATH,
        "legacy_module": LEGACY_MODULE,
        "is_ready": len(blocking) == 0,
        "closure_state": "legacy_rulebook_references_benign" if len(blocking) == 0 else "legacy_rulebook_active_references_blocking",
        "d4_reported_reference_count": d4.get("legacy_rulebook_audit", {}).get("reference_count"),
        "d4_reported_hit_count": len(d4_hits),
        "rescanned_reference_count": len(rescanned_hits),
        "blocking_reference_count": len(blocking),
        "benign_reference_count": len(benign),
        "classification_counts": classification_counts,
        "blocking_references": blocking,
        "benign_references": benign,
        "paths": {
            "summary_path": "artifacts/stage40d4a_legacy_rulebook_reference_classification/signalforge_stage40d4a_legacy_rulebook_reference_classification_summary.json",
            "detail_path": "artifacts/stage40d4a_legacy_rulebook_reference_classification/signalforge_stage40d4a_legacy_rulebook_reference_classification_detail.json",
        },
    }

    detail = dict(summary)

    (OUT / "signalforge_stage40d4a_legacy_rulebook_reference_classification_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    (OUT / "signalforge_stage40d4a_legacy_rulebook_reference_classification_detail.json").write_text(
        json.dumps(detail, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2, sort_keys=True))

    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
