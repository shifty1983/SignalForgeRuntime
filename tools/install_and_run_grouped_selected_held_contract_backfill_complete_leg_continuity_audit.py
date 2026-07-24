from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import shutil
import subprocess
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def copy_verified(source: Path, target: Path) -> None:
    if not source.is_file():
        raise FileNotFoundError(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    if sha256(source) != sha256(target):
        raise RuntimeError(f"Installed hash mismatch: {target}")


def run_checked(arguments: list[str], cwd: Path) -> None:
    completed = subprocess.run(
        arguments,
        cwd=cwd,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            "Command failed with exit code "
            f"{completed.returncode}: {arguments}"
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--delivery-path", required=True)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--memory-limit", default="8GB")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    repo_root = Path(args.repo_root).resolve()
    delivery_path = Path(args.delivery_path).resolve()
    package_root = Path(__file__).resolve().parents[1]
    python = repo_root / ".venv/Scripts/python.exe"

    if not python.is_file():
        raise FileNotFoundError(
            f"Missing repository Python: {python}"
        )
    if not delivery_path.exists():
        raise FileNotFoundError(
            f"Missing QuantConnect delivery source: {delivery_path}"
        )

    install_pairs = [
        (
            package_root
            / "src/signalforge/backtesting/"
              "grouped_selected_held_contract_backfill_"
              "complete_leg_continuity_audit.py",
            repo_root
            / "src/signalforge/backtesting/"
              "grouped_selected_held_contract_backfill_"
              "complete_leg_continuity_audit.py",
        ),
        (
            package_root
            / "src/signalforge/backtesting/"
              "grouped_selected_held_contract_backfill_"
              "complete_leg_continuity_audit_cli.py",
            repo_root
            / "src/signalforge/backtesting/"
              "grouped_selected_held_contract_backfill_"
              "complete_leg_continuity_audit_cli.py",
        ),
        (
            package_root
            / "tests/"
              "test_grouped_selected_held_contract_backfill_"
              "complete_leg_continuity_audit.py",
            repo_root
            / "tests/"
              "test_grouped_selected_held_contract_backfill_"
              "complete_leg_continuity_audit.py",
        ),
        (
            package_root / "tools/create_result_zip.py",
            repo_root
            / "tools/"
              "create_grouped_selected_held_contract_backfill_"
              "complete_leg_continuity_audit_result_zip.py",
        ),
        (
            package_root
            / "install_and_run_grouped_selected_held_contract_"
              "backfill_complete_leg_continuity_audit.ps1",
            repo_root
            / "tools/"
              "install_and_run_grouped_selected_held_contract_"
              "backfill_complete_leg_continuity_audit.ps1",
        ),
        (
            package_root
            / "tools/"
              "install_and_run_grouped_selected_held_contract_"
              "backfill_complete_leg_continuity_audit.py",
            repo_root
            / "tools/"
              "install_and_run_grouped_selected_held_contract_"
              "backfill_complete_leg_continuity_audit.py",
        ),
    ]

    backup_root = (
        repo_root
        / "artifacts/source_backups/"
          "grouped_selected_held_contract_backfill_"
          "complete_leg_continuity_audit"
    )
    backup_root.mkdir(parents=True, exist_ok=True)

    installed = []
    for source, target in install_pairs:
        if target.is_file():
            backup_name = str(
                target.relative_to(repo_root)
            ).replace("\\", "_").replace("/", "_")
            shutil.copy2(target, backup_root / backup_name)

        copy_verified(source, target)
        installed.append(
            {
                "target": str(target),
                "sha256": sha256(target),
            }
        )

    print("\n--- focused tests ---")
    run_checked(
        [
            str(python),
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            (
                "tests/"
                "test_grouped_selected_held_contract_backfill_"
                "complete_leg_continuity_audit.py"
            ),
        ],
        cwd=repo_root,
    )

    timestamp = dt.datetime.now(
        dt.timezone.utc
    ).strftime("%Y%m%dT%H%M%SZ")
    run_root = (
        repo_root
        / "artifacts/gshcbclca"
        / timestamp
    )
    output_dir = run_root / "o"
    bundle_dir = run_root / "bundle"
    output_dir.mkdir(parents=True, exist_ok=True)
    bundle_dir.mkdir(parents=True, exist_ok=True)

    print("\n--- complete-leg continuity audit ---")
    run_checked(
        [
            str(python),
            "-m",
            (
                "signalforge.backtesting."
                "grouped_selected_held_contract_backfill_"
                "complete_leg_continuity_audit_cli"
            ),
            "--repo-root",
            str(repo_root),
            "--delivery-path",
            str(delivery_path),
            "--output-dir",
            str(output_dir),
            "--threads",
            str(args.threads),
            "--memory-limit",
            str(args.memory_limit),
        ],
        cwd=repo_root,
    )

    result_zip = (
        bundle_dir
        / (
            "signalforge_grouped_selected_held_contract_"
            "backfill_complete_leg_continuity_audit_results_"
            + timestamp
            + ".zip"
        )
    )
    run_checked(
        [
            str(python),
            str(
                repo_root
                / "tools/"
                  "create_grouped_selected_held_contract_"
                  "backfill_complete_leg_continuity_audit_result_zip.py"
            ),
            "--source-dir",
            str(output_dir),
            "--output-zip",
            str(result_zip),
        ],
        cwd=repo_root,
    )

    install_manifest = {
        "artifact_type":
            "signalforge_grouped_selected_held_contract_"
            "backfill_complete_leg_continuity_audit_install",
        "installed_files": installed,
        "delivery_path": str(delivery_path),
        "delivery_source_type": (
            "directory" if delivery_path.is_dir() else "zip"
        ),
        "delivery_zip_sha256": (
            sha256(delivery_path)
            if delivery_path.is_file()
            else None
        ),
        "output_dir": str(output_dir),
        "result_zip": str(result_zip),
        "result_zip_sha256": sha256(result_zip),
        "canonical_mutation_policy": "none",
        "outcomes_recomputed": False,
        "portfolio_replay_performed": False,
        "expectancy_training_performed": False,
    }
    manifest_path = (
        bundle_dir
        / "source_install_manifest.json"
    )
    manifest_path.write_text(
        json.dumps(
            install_manifest,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )

    print("\n--- result ---")
    print(f"output_dir: {output_dir}")
    print(f"result_zip: {result_zip}")
    print(f"result_zip_sha256: {sha256(result_zip)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
