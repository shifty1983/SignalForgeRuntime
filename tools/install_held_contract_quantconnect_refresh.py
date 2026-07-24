from __future__ import annotations

import argparse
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
    completed = subprocess.run(arguments, cwd=cwd, text=True, check=False)
    if completed.returncode != 0:
        raise RuntimeError(
            "Command failed with exit code "
            f"{completed.returncode}: {arguments}"
        )


OBSOLETE_OBJECT_STORE_RELATIVE_PATHS = (
    Path(
        "tools/quantconnect/"
        "signalforge_held_contract_window_backfill_algorithm_template.py"
    ),
    Path(
        "tools/quantconnect/"
        "signalforge_held_contract_window_backfill_research_transport_template.py"
    ),
)


def obsolete_backup_name(relative_path: Path) -> str:
    return (
        "obsolete__"
        + relative_path.as_posix().replace("/", "_")
    )


def remove_obsolete_object_store_files(
    *,
    repo_root: Path,
    backup_root: Path,
) -> list[dict[str, str]]:
    removed: list[dict[str, str]] = []

    for relative_path in OBSOLETE_OBJECT_STORE_RELATIVE_PATHS:
        target = repo_root / relative_path
        if not target.is_file():
            continue

        backup_name = obsolete_backup_name(relative_path)
        backup = backup_root / backup_name
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, backup)

        original_sha256 = sha256(target)
        backup_sha256 = sha256(backup)
        if original_sha256 != backup_sha256:
            raise RuntimeError(
                f"Obsolete-file backup hash mismatch: {target}"
            )

        target.unlink()
        if target.exists():
            raise RuntimeError(
                f"Obsolete Object Store file could not be removed: {target}"
            )

        removed.append(
            {
                "relative_path": relative_path.as_posix(),
                "backup_path": str(backup),
                "sha256": original_sha256,
            }
        )

    return removed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--contracts-per-batch", type=int, default=60)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    repo_root = Path(args.repo_root).resolve()
    package_root = Path(__file__).resolve().parents[1]
    python = repo_root / ".venv/Scripts/python.exe"

    if not python.is_file():
        raise FileNotFoundError(f"Missing repository Python: {python}")

    install_pairs = [
        (
            package_root
            / "src/signalforge/data/"
              "held_contract_quantconnect_refresh_cli.py",
            repo_root
            / "src/signalforge/data/"
              "held_contract_quantconnect_refresh_cli.py",
        ),
        (
            package_root
            / "src/signalforge/data/"
              "held_contract_quantconnect_refresh_operator.py",
            repo_root
            / "src/signalforge/data/"
              "held_contract_quantconnect_refresh_operator.py",
        ),
        (
            package_root
            / "tests/test_held_contract_quantconnect_refresh_cli.py",
            repo_root
            / "tests/test_held_contract_quantconnect_refresh_cli.py",
        ),
        (
            package_root
            / "tools/run_signalforge_held_contract_quantconnect_refresh.ps1",
            repo_root
            / "tools/run_signalforge_held_contract_quantconnect_refresh.ps1",
        ),
        (
            package_root
            / "install_and_start_signalforge_held_contract_quantconnect_refresh.ps1",
            repo_root
            / "tools/install_and_start_signalforge_held_contract_quantconnect_refresh.ps1",
        ),
        (
            package_root
            / "tools/install_held_contract_quantconnect_refresh.py",
            repo_root
            / "tools/install_held_contract_quantconnect_refresh.py",
        ),
        (
            package_root
            / "tools/quantconnect/"
              "signalforge_held_contract_window_backfill_research_direct_template.py",
            repo_root
            / "tools/quantconnect/"
              "signalforge_held_contract_window_backfill_research_direct_template.py",
        ),
        (
            package_root
            / "tools/quantconnect/"
              "signalforge_held_contract_external_backfill_contract_windows.csv",
            repo_root
            / "tools/quantconnect/"
              "signalforge_held_contract_external_backfill_contract_windows.csv",
        ),
        (
            package_root
            / "tools/quantconnect/"
              "signalforge_held_contract_external_backfill_provider_contract.json",
            repo_root
            / "tools/quantconnect/"
              "signalforge_held_contract_external_backfill_provider_contract.json",
        ),
    ]

    backup_root = (
        repo_root
        / "artifacts/source_backups/held_contract_quantconnect_refresh"
    )
    backup_root.mkdir(parents=True, exist_ok=True)

    removed_obsolete_files = remove_obsolete_object_store_files(
        repo_root=repo_root,
        backup_root=backup_root,
    )

    installed = []
    for source, target in install_pairs:
        if target.is_file():
            safe_name = str(
                target.relative_to(repo_root)
            ).replace("\\", "_").replace("/", "_")
            shutil.copy2(target, backup_root / safe_name)

        copy_verified(source, target)
        installed.append(
            {"target": str(target), "sha256": sha256(target)}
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
            "tests/test_held_contract_quantconnect_refresh_cli.py",
        ],
        cwd=repo_root,
    )

    operator_module = (
        "signalforge.data.held_contract_quantconnect_refresh_operator"
    )

    print("\n--- initialize single-cell Research queue ---")
    run_checked(
        [
            str(python),
            "-m",
            operator_module,
            "initialize",
            "--repo-root",
            str(repo_root),
            "--contracts-per-batch",
            str(args.contracts_per_batch),
            "--force",
        ],
        cwd=repo_root,
    )

    print("\n--- generate all-pending QuantConnect Research script ---")
    run_checked(
        [
            str(python),
            "-m",
            operator_module,
            "start",
            "--repo-root",
            str(repo_root),
            "--contracts-per-batch",
            str(args.contracts_per_batch),
        ],
        cwd=repo_root,
    )

    install_manifest = {
        "artifact_type":
            "signalforge_held_contract_quantconnect_research_direct_install",
        "installed_files": installed,
        "removed_obsolete_object_store_files":
            removed_obsolete_files,
        "transport_mode": "research_direct_no_object_store",
        "object_store_used": False,
        "contracts_per_batch": args.contracts_per_batch,
        "data_acquisition_performed": False,
        "ingestion_performed": False,
        "outcome_fill_authorized": False,
        "canonical_mutation_policy": "none",
    }
    manifest_path = (
        repo_root
        / "artifacts/held_contract_quantconnect_refresh/"
          "signalforge_held_contract_quantconnect_refresh_install.json"
    )
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(install_manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
