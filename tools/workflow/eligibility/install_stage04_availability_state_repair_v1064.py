from __future__ import annotations

import argparse
from pathlib import Path

SOURCE_NAME = "run_stage04_feature_native_eligibility_v1063.py"
OUTPUT_NAME = "run_stage04_feature_native_eligibility_v1064.py"

ANCHOR = 'for dom,keys in (("asset",ASSET_KEYS),("option",OPTION_KEYS),("regime",REGIME_KEYS)):'

NORMALIZE_BLOCK = '''for domain in ("asset", "option", "regime"):
                for feature_key, availability_state in list(availability[domain].items()):
                    state_text = str(availability_state or "").strip().lower()
                    if state_text in {"available", "constrained", "missing"}:
                        availability[domain][feature_key] = state_text
                    else:
                        availability[domain][feature_key] = (
                            "available" if bool(availability_state) else "missing"
                        )
            '''


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, type=Path)
    args = ap.parse_args()

    repo = args.repo.resolve()
    stage_root = repo / "tools" / "workflow" / "eligibility"
    src = stage_root / SOURCE_NAME
    dst = stage_root / OUTPUT_NAME

    if not src.is_file():
        raise RuntimeError(f"installed Stage 04 v1.0.63 runner missing: {src}")

    text = src.read_text(encoding="utf-8")

    # Keep the proven option-shard fingerprint version unchanged so all
    # 193 current rich-option shards remain reusable.
    if 'VERSION = "1.0.62b"' not in text and 'VERSION="1.0.62b"' not in text:
        raise RuntimeError(
            "expected preserved Stage 04 rich-option shard fingerprint VERSION 1.0.62b"
        )

    if 'RUNTIME_VERSION = "1.0.63"' not in text:
        raise RuntimeError("expected v1.0.63 runtime marker not found")

    anchor_count = text.count(ANCHOR)
    if anchor_count != 1:
        raise RuntimeError(
            f"expected exactly one domain availability loop anchor, found {anchor_count}"
        )

    text = text.replace(
        'RUNTIME_VERSION = "1.0.63"',
        'RUNTIME_VERSION = "1.0.64"',
        1,
    )

    # _feature() in the existing strategy-map core requires availability
    # states to be the strings available/constrained/missing. The current
    # adapter supplied booleans, so every True became text 'true' and was
    # deliberately interpreted by _feature() as missing.
    text = text.replace(
        ANCHOR,
        NORMALIZE_BLOCK + ANCHOR,
        1,
    )

    text = text.replace(
        "current Stage 04 feature-native eligibility v1.0.63",
        "current Stage 04 feature-native eligibility v1.0.64",
    )

    # Extend existing adapter provenance if present.
    provenance_anchor = '"nested_feature_domains_preserved":True,'
    if provenance_anchor in text:
        text = text.replace(
            provenance_anchor,
            provenance_anchor
            + '"availability_state_contract":"available|constrained|missing",'
            + '"boolean_availability_normalized":True,',
            1,
        )

    dst.write_text(text, encoding="utf-8", newline="\n")

    installed = dst.read_text(encoding="utf-8")
    checks = {
        "fingerprint_version_preserved":
            ('VERSION = "1.0.62b"' in installed or 'VERSION="1.0.62b"' in installed),
        "runtime_1064": 'RUNTIME_VERSION = "1.0.64"' in installed,
        "availability_state_normalizer":
            '"available" if bool(availability_state) else "missing"' in installed,
        "zero_candidate_gate_preserved":
            'blockers.append("candidate_basis_row_count_zero")' in installed,
        "normalized_authority_only":
            '(root / "normalized").rglob("*.zst")' in installed,
    }
    failed = [name for name, ok in checks.items() if not ok]
    if failed:
        raise RuntimeError(
            "installed v1.0.64 verification failed: " + ",".join(failed)
        )

    print("--- install Stage 04 availability-state contract repair v1.0.64 ---")
    print(f"source runner:       {src}")
    print(f"repaired runner:     {dst}")
    print("root cause:          nested availability used booleans")
    print("core contract:       available | constrained | missing")
    print("repair:              True->available, False->missing")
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
