from __future__ import annotations

import importlib
import json
import py_compile
import shutil
from pathlib import Path
from typing import Any


REPO = Path(".").resolve()
OUT = REPO / "artifacts/stage40d4b_migrated_workflow_manifest_legacy_cleanup"

TARGET = REPO / "src/signalforge/backtesting/migrated_workflow_manifest.py"
BACKUP = OUT / "migrated_workflow_manifest.py.before_stage40d4b"

LEGACY_NEEDLES = [
    "signalforge.rulebooks.v3_2_2",
    "rulebooks.v3_2_2",
]


def rel(path: Path) -> str:
    try:
        return path.relative_to(REPO).as_posix()
    except Exception:
        return path.as_posix()


def context_lines(text: str, needles: list[str], radius: int = 3) -> list[dict[str, Any]]:
    lines = text.splitlines()
    contexts = []

    for index, line in enumerate(lines):
        if any(needle in line for needle in needles):
            start = max(0, index - radius)
            end = min(len(lines), index + radius + 1)

            contexts.append({
                "line_number": index + 1,
                "matched_line": line,
                "context": [
                    {
                        "line_number": i + 1,
                        "text": lines[i],
                    }
                    for i in range(start, end)
                ],
            })

    return contexts


def remove_legacy_reference_lines(text: str) -> tuple[str, list[dict[str, Any]]]:
    lines = text.splitlines(keepends=True)
    new_lines = []
    removed = []

    for index, line in enumerate(lines):
        if any(needle in line for needle in LEGACY_NEEDLES):
            removed.append({
                "line_number": index + 1,
                "line": line.rstrip("\n"),
            })
            continue

        new_lines.append(line)

    return "".join(new_lines), removed


def compile_and_import() -> tuple[bool, str | None]:
    try:
        py_compile.compile(str(TARGET), doraise=True)
        importlib.invalidate_caches()
        importlib.import_module("signalforge.backtesting.migrated_workflow_manifest")
        return True, None
    except Exception as exc:
        return False, repr(exc)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)

    if not TARGET.exists():
        raise FileNotFoundError(TARGET)

    original = TARGET.read_text(encoding="utf-8")
    before_context = context_lines(original, LEGACY_NEEDLES)

    patched, removed_lines = remove_legacy_reference_lines(original)

    changed = patched != original

    if changed:
        shutil.copy2(TARGET, BACKUP)
        TARGET.write_text(patched, encoding="utf-8")

    ok, error = compile_and_import()

    after_text = TARGET.read_text(encoding="utf-8")
    after_context = context_lines(after_text, LEGACY_NEEDLES)

    if changed and (not ok or after_context):
        shutil.copy2(BACKUP, TARGET)
        restored = True
    else:
        restored = False

    final_text = TARGET.read_text(encoding="utf-8")
    final_context = context_lines(final_text, LEGACY_NEEDLES)

    summary = {
        "adapter_type": "stage40d4b_migrated_workflow_manifest_legacy_cleanup",
        "artifact_type": "signalforge_stage40d4b_migrated_workflow_manifest_legacy_cleanup",
        "contract": "stage40d4b_migrated_workflow_manifest_legacy_cleanup",
        "target_path": rel(TARGET),
        "backup_path": rel(BACKUP) if BACKUP.exists() else None,
        "is_ready": changed and ok and not final_context and not restored,
        "closure_state": (
            "legacy_manifest_reference_removed"
            if changed and ok and not final_context and not restored
            else "legacy_manifest_reference_cleanup_blocked"
        ),
        "changed": changed,
        "restored_after_failed_patch": restored,
        "compile_import_ok": ok,
        "compile_import_error": error,
        "before_reference_count": len(before_context),
        "after_reference_count": len(final_context),
        "removed_line_count": len(removed_lines),
        "removed_lines": removed_lines,
        "before_context": before_context,
        "after_context": final_context,
        "paths": {
            "summary_path": "artifacts/stage40d4b_migrated_workflow_manifest_legacy_cleanup/signalforge_stage40d4b_migrated_workflow_manifest_legacy_cleanup_summary.json"
        },
    }

    (OUT / "signalforge_stage40d4b_migrated_workflow_manifest_legacy_cleanup_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2, sort_keys=True))

    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
