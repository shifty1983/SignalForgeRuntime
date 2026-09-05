from __future__ import annotations

import argparse
from pathlib import Path

SOURCE_CANDIDATES = (
    "run_stage04_feature_native_eligibility_v1062a.py",
    "run_stage04_feature_native_eligibility_v1061.py",
)
OUTPUT_NAME = "run_stage04_feature_native_eligibility_v1062b.py"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, type=Path)
    args = ap.parse_args()

    repo = args.repo.resolve()
    root = repo / "tools" / "workflow" / "eligibility"

    src = None
    for name in SOURCE_CANDIDATES:
        candidate = root / name
        if candidate.is_file():
            src = candidate
            break

    if src is None:
        raise RuntimeError(
            "no installed Stage 04 v1.0.61/v1.0.62a runner found"
        )

    text = src.read_text(encoding="utf-8")
    old = 'root.rglob("*.zst")'
    new = '(root / "normalized").rglob("*.zst")'

    count = text.count(old)
    if count != 1:
        raise RuntimeError(
            f"expected exactly one {old!r} resolver expression, found {count}"
        )

    text = text.replace(old, new, 1)
    text = text.replace('VERSION="1.0.62a"', 'VERSION="1.0.62b"', 1)
    text = text.replace('VERSION = "1.0.62a"', 'VERSION = "1.0.62b"', 1)
    text = text.replace('VERSION="1.0.61"', 'VERSION="1.0.62b"', 1)
    text = text.replace('VERSION = "1.0.61"', 'VERSION = "1.0.62b"', 1)

    text = text.replace(
        "current Stage 04 feature-native eligibility v1.0.62a",
        "current Stage 04 feature-native eligibility v1.0.62b",
    )
    text = text.replace(
        "current Stage 04 feature-native eligibility v1.0.61",
        "current Stage 04 feature-native eligibility v1.0.62b",
    )

    dst = root / OUTPUT_NAME
    dst.write_text(text, encoding="utf-8", newline="\n")

    print("--- install Stage 04 normalized-authority binding repair v1.0.62b ---")
    print(f"source runner:       {src}")
    print(f"repaired runner:     {dst}")
    print("resolver root:       <authority>/normalized only")
    print("quarantine trees:    excluded")
    print("eligibility logic:   unchanged")
    print("rich-option logic:   unchanged")
    print("candidate policy:    unchanged")
    print("tracker mutation:    none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
