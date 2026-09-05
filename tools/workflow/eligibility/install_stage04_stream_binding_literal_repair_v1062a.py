from __future__ import annotations

import argparse
import re
from pathlib import Path

OLD = "run_stage04_feature_native_eligibility_v1061.py"
NEW = "run_stage04_feature_native_eligibility_v1062a.py"

PATTERNS = (
    '"2026q3" in str(p).lower()',
    "'2026q3' in str(p).lower()",
    '"2026Q3" in str(p)',
    "'2026Q3' in str(p)",
)

REPLACEMENT = (
    '("year=2026" in str(p).lower() '
    'and "q=3.ndjson.zst" in str(p).lower())'
)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, required=True)
    args = ap.parse_args()

    repo = args.repo.resolve()
    root = repo / "tools" / "workflow" / "eligibility"
    src = root / OLD
    dst = root / NEW

    if not src.is_file():
        raise RuntimeError(f"installed Stage 04 v1.0.61 runner missing: {src}")

    text = src.read_text(encoding="utf-8")
    original = text

    replacements = 0
    for pattern in PATTERNS:
        count = text.count(pattern)
        if count:
            text = text.replace(pattern, REPLACEMENT)
            replacements += count

    # Fallback regex handles whitespace/minified formatting variants.
    if replacements == 0:
        regex = re.compile(
            r'["\']2026q3["\']\s+in\s+str\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)\.lower\(\)',
            flags=re.IGNORECASE,
        )

        def repl(match: re.Match[str]) -> str:
            name = match.group(1)
            return (
                f'("year=2026" in str({name}).lower() and '
                f'"q=3.ndjson.zst" in str({name}).lower())'
            )

        text, replacements = regex.subn(repl, text)

    if replacements == 0:
        hits = []
        for i, line in enumerate(original.splitlines(), 1):
            low = line.lower()
            if any(token in low for token in ("2026q3", "rglob", "stream_discovery", "q=3")):
                hits.append(f"{i}: {line}")
        diagnostic = "\n".join(hits[:80]) or "(no matching diagnostic lines)"
        raise RuntimeError(
            "could not locate the bad 2026Q3 literal filter in v1.0.61.\n"
            "Relevant installed-source lines:\n" + diagnostic
        )

    # Cosmetic/runtime version only; do not alter any semantic constants.
    text = text.replace('VERSION="1.0.61"', 'VERSION="1.0.62a"', 1)
    text = text.replace('VERSION = "1.0.61"', 'VERSION = "1.0.62a"', 1)
    text = text.replace(
        "Stage 04 feature-native eligibility v1.0.61",
        "Stage 04 feature-native eligibility v1.0.62a",
    )
    text = text.replace(
        "current Stage 04 feature-native eligibility v1.0.61",
        "current Stage 04 feature-native eligibility v1.0.62a",
    )

    dst.write_text(text, encoding="utf-8", newline="\n")

    print("--- install Stage 04 stream binding literal repair v1.0.62a ---")
    print(f"source runner:       {src}")
    print(f"repaired runner:     {dst}")
    print(f"literal replacements:{replacements}")
    print("old filter:          path contains 2026Q3")
    print("new filter:          path contains year=2026 AND q=3.ndjson.zst")
    print("eligibility logic:   unchanged")
    print("rich-option logic:   unchanged")
    print("candidate policy:    unchanged")
    print("tracker mutation:    none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
