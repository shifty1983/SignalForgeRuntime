
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

VERSION = "1.0.291"

BASE_RUNNER_REL = Path(
    "tools/workflow/forecasting/"
    "run_Greek_only_quarter_native_full_surface_target_rebuild_v1289.py"
)

CORRECTED_CONTRACT_REL = Path(
    "artifacts/current_run/04_date_native_dte_reconciliation_v1290/"
    "Greek_backbone_date_native_transform_contract_v1290.json"
)

COMPAT_CONTRACT_REL = Path(
    "artifacts/current_run/04_date_native_dte_reconciliation_v1290/"
    "Greek_backbone_date_native_transform_contract_v1290_compat_for_v1291.json"
)

NEW_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_Greek_only_quarter_native_full_surface_targets_v1291"
)

GENERATED_RUNNER_REL = Path(
    "tools/workflow/forecasting/"
    "run_Greek_only_quarter_native_full_surface_target_rebuild_v1291_generated.py"
)

EXPECTED_FIELDS = {
    "delta",
    "dte",
    "expiration",
    "implied_volatility",
    "right",
    "strike",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)

    if count != 1:
        raise RuntimeError(
            f"patch anchor {label} expected exactly once, found {count}: {old!r}"
        )

    return text.replace(old, new, 1)


def validate_corrected_contract(path: Path) -> dict:
    obj = json.loads(path.read_text(encoding="utf-8"))

    if obj.get("runtime_version") != "1.0.290":
        raise RuntimeError(
            "corrected transform contract runtime version is not v1.0.290: "
            f"{obj.get('runtime_version')}"
        )

    if obj.get("transform_changed") is not True:
        raise RuntimeError(
            "v1290 did not prove a changed transform; refusing corrected rebuild"
        )

    transforms = obj.get("transforms")

    if not isinstance(transforms, dict):
        raise RuntimeError("v1290 corrected contract has no transforms object")

    if set(transforms) != EXPECTED_FIELDS:
        raise RuntimeError(
            "unexpected corrected transform field set: "
            f"{sorted(transforms)}"
        )

    if transforms.get("dte") != {"kind": "dte_calendar_formula"}:
        raise RuntimeError(
            "corrected DTE is not the proven date-native calendar formula: "
            f"{transforms.get('dte')}"
        )

    july = obj.get("July10_surface_parity") or {}
    aug = obj.get("Aug27_surface_parity") or {}

    for label, record in (("July10", july), ("Aug27", aug)):
        if (
            record.get("candidate_symbol_count") != 193
            or record.get("physical_mismatch_count") != 0
            or record.get("exact_physical_symbol_count") != 193
        ):
            raise RuntimeError(
                f"{label} parity is not accepted in v1290 corrected contract: "
                f"{record}"
            )

    field_parity = obj.get("Aug27_corrected_field_parity") or {}
    mismatch_counts = field_parity.get("field_mismatch_counts") or {}

    nonzero = {
        key: value
        for key, value in mismatch_counts.items()
        if value
    }

    if nonzero:
        raise RuntimeError(
            f"v1290 corrected Aug27 field parity still has mismatches: {nonzero}"
        )

    return obj


def build_compat_contract(
    corrected: dict,
    corrected_path: Path,
    compat_path: Path,
) -> dict:
    compat = {
        "artifact_type": (
            "signalforge_Greek_backbone_date_native_transform_compat_contract"
        ),
        "runtime_version": VERSION,
        "source_corrected_contract": str(corrected_path),
        "source_corrected_contract_sha256": sha256_file(corrected_path),
        # v1289 expects only contract_id to remain unresolved and supplies the
        # exact accepted v1120 contract-id formula itself.
        "unresolved": ["contract_id"],
        "transforms": corrected["transforms"],
        "contract_id_formula": (
            'f"{symbol}|{exp}|{right}|{strike:.8f}"'
        ),
        "authorization": {
            "July10_exact_symbols": 193,
            "July10_physical_mismatch_count": 0,
            "Aug27_exact_symbols": 193,
            "Aug27_physical_mismatch_count": 0,
            "Aug27_all_consumed_field_mismatches": 0,
        },
    }

    compat_path.parent.mkdir(parents=True, exist_ok=True)
    compat_path.write_text(
        json.dumps(
            compat,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )

    return compat


def patch_runner(
    base_path: Path,
    generated_path: Path,
) -> dict:
    original = base_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    patched = original

    # Keep the proven v1289 implementation and change only:
    #   version token
    #   transform-contract binding
    #   output/checkpoint version/root
    patched = replace_once(
        patched,
        'VERSION = "1.0.289"',
        'VERSION = "1.0.291"',
        "version",
    )

    old_transform_dir = (
        '"artifacts/current_run/04_greek_backbone_exact_transform_canary_v1285/"'
    )
    new_transform_dir = (
        '"artifacts/current_run/04_date_native_dte_reconciliation_v1290/"'
    )

    patched = replace_once(
        patched,
        old_transform_dir,
        new_transform_dir,
        "transform directory",
    )

    patched = replace_once(
        patched,
        '"Greek_backbone_exact_transform_contract_v1285.json"',
        '"Greek_backbone_date_native_transform_contract_v1290_compat_for_v1291.json"',
        "transform filename",
    )

    # Every remaining v1289 token belongs to generated output/checkpoint names,
    # display text, or the artifact root. Moving all of them to v1291 ensures
    # stale v1289 quarter checkpoints cannot be reused.
    token_count = patched.count("v1289")

    if token_count < 5:
        raise RuntimeError(
            f"unexpectedly few v1289 output tokens in base runner: {token_count}"
        )

    patched = patched.replace("v1289", "v1291")

    generated_path.parent.mkdir(parents=True, exist_ok=True)
    generated_path.write_text(
        patched,
        encoding="utf-8",
        newline="\n",
    )

    compile(
        patched,
        str(generated_path),
        "exec",
    )

    return {
        "base_runner": str(base_path),
        "base_runner_sha256": sha256_file(base_path),
        "generated_runner": str(generated_path),
        "generated_runner_sha256": sha256_file(generated_path),
        "replaced_v1289_token_count": token_count,
    }


def write_transform_lock(
    root: Path,
    corrected_path: Path,
    compat_path: Path,
    patch_record: dict,
):
    root.mkdir(parents=True, exist_ok=True)
    lock_path = root / "DATE_NATIVE_TRANSFORM.lock.json"

    desired = {
        "artifact_type": (
            "signalforge_date_native_full_surface_rebuild_transform_lock"
        ),
        "runtime_version": VERSION,
        "corrected_contract": str(corrected_path),
        "corrected_contract_sha256": sha256_file(corrected_path),
        "compat_contract": str(compat_path),
        "compat_contract_sha256": sha256_file(compat_path),
        "base_runner_sha256": patch_record["base_runner_sha256"],
        "generated_runner_sha256": patch_record["generated_runner_sha256"],
        "dte_transform": {"kind": "dte_calendar_formula"},
        "stale_v1289_checkpoint_reuse_authorized": False,
    }

    if lock_path.is_file():
        existing = json.loads(lock_path.read_text(encoding="utf-8"))

        for key in (
            "corrected_contract_sha256",
            "compat_contract_sha256",
            "generated_runner_sha256",
        ):
            if existing.get(key) != desired.get(key):
                raise RuntimeError(
                    "v1291 transform lock changed after checkpoint creation. "
                    "Do not reuse v1291 checkpoints. "
                    f"mismatch field={key}"
                )

        return lock_path

    lock_path.write_text(
        json.dumps(
            desired,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )

    return lock_path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    base_path = repo / BASE_RUNNER_REL
    corrected_path = repo / CORRECTED_CONTRACT_REL
    compat_path = repo / COMPAT_CONTRACT_REL
    generated_path = repo / GENERATED_RUNNER_REL
    new_root = repo / NEW_ROOT_REL

    for label, path in (
        ("accepted v1289 implementation", base_path),
        ("accepted v1290 corrected transform contract", corrected_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    corrected = validate_corrected_contract(corrected_path)
    compat = build_compat_contract(
        corrected,
        corrected_path,
        compat_path,
    )
    patch_record = patch_runner(
        base_path,
        generated_path,
    )
    lock_path = write_transform_lock(
        new_root,
        corrected_path,
        compat_path,
        patch_record,
    )

    print("--- date-native full physical surface + target rebuild v1.0.291 ---")
    print(f"repository root:              {repo}")
    print(f"base implementation:          {base_path}")
    print(f"base implementation sha256:   {patch_record['base_runner_sha256']}")
    print(f"corrected transform:          {corrected_path}")
    print(f"corrected transform sha256:   {sha256_file(corrected_path)}")
    print(f"DTE transform:                {corrected['transforms']['dte']}")
    print(f"generated runner:             {generated_path}")
    print(f"new checkpoint root:          {new_root}")
    print(f"transform lock:               {lock_path}")
    print("reuse v1289 checkpoints:      NO")
    print("reuse v1291 checkpoints:      YES, only under unchanged transform lock")
    print("quote reads:                  0")
    print("open-interest reads:          0")
    print("merge_symbol calls:           0")
    print()

    cmd = [
        sys.executable,
        "-u",
        str(generated_path),
        "--repo",
        str(repo),
        "--workers",
        str(args.workers),
    ]

    completed = subprocess.run(
        cmd,
        cwd=str(repo),
        check=False,
    )

    if completed.returncode != 0:
        raise RuntimeError(
            "date-native generated full rebuild failed with exit code "
            f"{completed.returncode}"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
