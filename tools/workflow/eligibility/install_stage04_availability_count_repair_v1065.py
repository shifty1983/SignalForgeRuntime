from __future__ import annotations

import argparse
from pathlib import Path

SOURCE_NAME = "run_stage04_feature_native_eligibility_v1064.py"
OUTPUT_NAME = "run_stage04_feature_native_eligibility_v1065.py"

REPLACEMENTS = {
    'sum(availability["asset"].values())':
        'sum(1 for v in availability["asset"].values() if v in {"available","constrained"})',
    'sum(availability["option"].values())':
        'sum(1 for v in availability["option"].values() if v in {"available","constrained"})',
    'sum(availability["regime"].values())':
        'sum(1 for v in availability["regime"].values() if v in {"available","constrained"})',
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, type=Path)
    args = ap.parse_args()

    repo = args.repo.resolve()
    stage_root = repo / "tools" / "workflow" / "eligibility"
    src = stage_root / SOURCE_NAME
    dst = stage_root / OUTPUT_NAME

    if not src.is_file():
        raise RuntimeError(f"installed Stage 04 v1.0.64 runner missing: {src}")

    text = src.read_text(encoding="utf-8")

    if 'RUNTIME_VERSION = "1.0.64"' not in text:
        raise RuntimeError("expected v1.0.64 runtime marker not found")

    if 'VERSION = "1.0.62b"' not in text and 'VERSION="1.0.62b"' not in text:
        raise RuntimeError(
            "expected preserved rich-option shard fingerprint VERSION 1.0.62b"
        )

    for old, new in REPLACEMENTS.items():
        count = text.count(old)
        if count != 1:
            raise RuntimeError(
                f"expected exactly one availability count expression {old!r}, found {count}"
            )
        text = text.replace(old, new, 1)

    text = text.replace(
        'RUNTIME_VERSION = "1.0.64"',
        'RUNTIME_VERSION = "1.0.65"',
        1,
    )
    text = text.replace(
        "current Stage 04 feature-native eligibility v1.0.64",
        "current Stage 04 feature-native eligibility v1.0.65",
    )

    dst.write_text(text, encoding="utf-8", newline="\n")

    installed = dst.read_text(encoding="utf-8")
    checks = {
        "runtime_1065": 'RUNTIME_VERSION = "1.0.65"' in installed,
        "fingerprint_preserved":
            ('VERSION = "1.0.62b"' in installed or 'VERSION="1.0.62b"' in installed),
        "asset_state_count":
            'sum(1 for v in availability["asset"].values() if v in {"available","constrained"})'
            in installed,
        "option_state_count":
            'sum(1 for v in availability["option"].values() if v in {"available","constrained"})'
            in installed,
        "regime_state_count":
            'sum(1 for v in availability["regime"].values() if v in {"available","constrained"})'
            in installed,
        "zero_candidate_gate_preserved":
            'blockers.append("candidate_basis_row_count_zero")' in installed,
        "normalized_authority_only":
            '(root / "normalized").rglob("*.zst")' in installed,
    }
    failed = [name for name, ok in checks.items() if not ok]
    if failed:
        raise RuntimeError(
            "installed v1.0.65 verification failed: " + ",".join(failed)
        )

    print("--- install Stage 04 availability-count repair v1.0.65 ---")
    print(f"source runner:       {src}")
    print(f"repaired runner:     {dst}")
    print("root cause:          availability states are now strings, but counts still used sum(bool)")
    print("count contract:      available/constrained count as present; missing does not")
    print("rich-option shards:  fingerprint preserved at v1.0.62b")
    print("expected shard reuse:193/193")
    print("strategy-map core:   unchanged")
    print("family core:         unchanged")
    print("candidate policy:    unchanged")
    print("zero-candidate gate: preserved")
    print("tracker mutation:    none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
