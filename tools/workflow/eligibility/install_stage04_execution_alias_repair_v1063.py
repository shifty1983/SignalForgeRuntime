from __future__ import annotations

import argparse
import re
from pathlib import Path

SOURCE_NAME = "run_stage04_feature_native_eligibility_v1062b.py"
OUTPUT_NAME = "run_stage04_feature_native_eligibility_v1063.py"
RUNTIME_VERSION = "1.0.63"

EXECUTION_ALIAS_KEYS = (
    "expiration_count",
    "liquidity_state",
    "spread_state",
    "strike_count",
    "term_expiration_count",
)

DOMAIN_LOOP = 'for dom,keys in (("asset",ASSET_KEYS),("option",OPTION_KEYS),("regime",REGIME_KEYS)):'

ALIAS_BLOCK = (
    'for k in EXECUTION_ALIAS_KEYS:\n'
    '                features[k] = op["features"].get(k)\n'
    '                availability[k] = bool(op["availability"].get(k))\n'
    '            '
)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, type=Path)
    args = ap.parse_args()

    repo = args.repo.resolve()
    stage_root = repo / "tools" / "workflow" / "eligibility"
    src = stage_root / SOURCE_NAME
    dst = stage_root / OUTPUT_NAME

    if not src.is_file():
        raise RuntimeError(f"installed Stage 04 v1.0.62b runner missing: {src}")

    text = src.read_text(encoding="utf-8")

    if '(root / "normalized").rglob("*.zst")' not in text:
        raise RuntimeError(
            "v1.0.62b normalized-authority resolver binding is not present; "
            "refusing to patch a different Stage 04 source"
        )

    # VERSION participates in the existing per-symbol shard fingerprint.
    # Preserve it exactly so the 193 completed current shards can be reused.
    version_patterns = (
        'VERSION = "1.0.62b"',
        'VERSION="1.0.62b"',
    )
    version_hit = next((p for p in version_patterns if p in text), None)
    if version_hit is None:
        raise RuntimeError(
            "expected Stage 04 shard fingerprint VERSION 1.0.62b not found"
        )

    if "RUNTIME_VERSION" in text:
        raise RuntimeError("runner already contains a RUNTIME_VERSION repair marker")

    text = text.replace(
        version_hit,
        version_hit + f'\nRUNTIME_VERSION = "{RUNTIME_VERSION}"',
        1,
    )

    option_line_match = re.search(
        r'(?m)^OPTION_KEYS\s*=\s*\([^\n]+\)\s*$',
        text,
    )
    if not option_line_match:
        raise RuntimeError("could not locate OPTION_KEYS declaration in v1.0.62b runner")

    option_line = option_line_match.group(0)
    missing_from_option_keys = [
        k for k in EXECUTION_ALIAS_KEYS if f'"{k}"' not in option_line
    ]
    if missing_from_option_keys:
        raise RuntimeError(
            "v1.0.62b rich-option extraction is missing required execution fields: "
            + ",".join(missing_from_option_keys)
        )

    alias_decl = (
        "EXECUTION_ALIAS_KEYS = "
        + repr(EXECUTION_ALIAS_KEYS).replace("'", '"')
    )
    text = (
        text[: option_line_match.end()]
        + "\n"
        + alias_decl
        + text[option_line_match.end():]
    )

    # Restore direct execution aliases while preserving nested domains.
    domain_loop_count = text.count(DOMAIN_LOOP)
    if domain_loop_count != 1:
        raise RuntimeError(
            f"expected exactly one Stage 04 domain validation loop, found {domain_loop_count}"
        )
    text = text.replace(DOMAIN_LOOP, ALIAS_BLOCK + DOMAIN_LOOP, 1)

    runtime_summary_count = text.count('"runtime_version":VERSION')
    if runtime_summary_count != 1:
        raise RuntimeError(
            f"expected exactly one runtime_version summary binding, found {runtime_summary_count}"
        )
    text = text.replace(
        '"runtime_version":VERSION',
        '"runtime_version":RUNTIME_VERSION',
        1,
    )

    # A zero-candidate result cannot be a physical READY gate.
    blocker_anchor = (
        'if any(regfeat.get(k) is None for k in REGIME_KEYS): '
        'blockers.append("missing_current_regime_feature")'
    )
    if blocker_anchor not in text:
        raise RuntimeError("could not locate Stage 04 physical blocker anchor")

    stronger_gate = blocker_anchor + '''
    if ccount <= 0:
        blockers.append("candidate_basis_row_count_zero")
    if rows_with <= 0:
        blockers.append("decision_rows_with_candidate_zero")'''
    text = text.replace(blocker_anchor, stronger_gate, 1)

    policy_anchor = (
        '"policy":{"economic_score_hard_gate":False,'
        '"execution_feasibility_hard_gate":True,'
        '"defined_risk_only_is_constraint_not_family":True,'
        '"legacy_candidate_generation_used":False}'
    )
    if policy_anchor not in text:
        raise RuntimeError("could not locate Stage 04 policy summary block")

    adapter_contract = policy_anchor + (
        ',"execution_alias_adapter":{'
        '"runtime_version":RUNTIME_VERSION,'
        '"source_shard_fingerprint_version":VERSION,'
        '"direct_feature_aliases":list(EXECUTION_ALIAS_KEYS),'
        '"nested_feature_domains_preserved":True,'
        '"map_core_modified":False,'
        '"family_core_modified":False}'
    )
    text = text.replace(policy_anchor, adapter_contract, 1)

    text = text.replace(
        "current Stage 04 feature-native eligibility v1.0.62b",
        "current Stage 04 feature-native eligibility v1.0.63",
    )

    dst.write_text(text, encoding="utf-8", newline="\n")

    installed = dst.read_text(encoding="utf-8")
    checks = {
        "normalized_authority_only": '(root / "normalized").rglob("*.zst")' in installed,
        "shard_fingerprint_version_preserved": version_hit in installed,
        "runtime_version_1063": 'RUNTIME_VERSION = "1.0.63"' in installed,
        "execution_alias_keys_defined": "EXECUTION_ALIAS_KEYS" in installed,
        "direct_feature_alias_assignment": 'features[k] = op["features"].get(k)' in installed,
        "direct_availability_alias_assignment": 'availability[k] = bool(op["availability"].get(k))' in installed,
        "zero_candidate_gate": 'blockers.append("candidate_basis_row_count_zero")' in installed,
    }
    failed = [k for k, v in checks.items() if not v]
    if failed:
        raise RuntimeError("installed v1.0.63 verification failed: " + ",".join(failed))

    print("--- install Stage 04 execution-alias adapter repair v1.0.63 ---")
    print(f"source runner:       {src}")
    print(f"repaired runner:     {dst}")
    print("rich-option shards:  fingerprint contract preserved at v1.0.62b")
    print("expected shard reuse:193/193")
    print("direct aliases:      expiration_count, liquidity_state, spread_state, strike_count, term_expiration_count")
    print("nested domains:      preserved")
    print("strategy-map core:   unchanged")
    print("family core:         unchanged")
    print("economic score gate: unchanged (false)")
    print("execution gate:      unchanged (true)")
    print("zero-candidate READY:prohibited")
    print("tracker mutation:    none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
