from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path
from typing import Any

from signalforge.data import held_contract_quantconnect_refresh_cli as controller


def print_result(result: dict[str, Any]) -> None:
    print("SF_HELD_CONTRACT_QC_OPERATOR_BEGIN")
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    print("SF_HELD_CONTRACT_QC_OPERATOR_END")


def copy_text_to_windows_clipboard(text: str) -> None:
    if os.name != "nt":
        raise RuntimeError("Clipboard transport requires Windows.")
    completed = subprocess.run(
        ["clip.exe"],
        input=text,
        text=True,
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            "clip.exe failed: "
            + (completed.stderr or completed.stdout or "").strip()
        )


def read_windows_clipboard() -> str:
    if os.name != "nt":
        raise RuntimeError("Clipboard transport requires Windows.")
    completed = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
        text=True,
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            "Get-Clipboard failed: "
            + (completed.stderr or completed.stdout or "").strip()
        )
    return completed.stdout


def open_notepad(path: Path) -> None:
    if os.name != "nt":
        raise RuntimeError("Notepad transport requires Windows.")
    subprocess.Popen(["notepad.exe", str(path)])


def run_initialize(
    *,
    repo_root: Path,
    contracts_per_batch: int,
    force: bool,
) -> dict[str, Any]:
    return controller.action_initialize(
        repo_root=repo_root,
        contracts_per_batch=contracts_per_batch,
        force=force,
    )


def run_start(
    *,
    repo_root: Path,
    contracts_per_batch: int,
    no_ui: bool,
) -> dict[str, Any]:
    paths = controller.state_paths(repo_root)
    if not paths["queue"].is_file():
        controller.action_initialize(
            repo_root=repo_root,
            contracts_per_batch=contracts_per_batch,
            force=False,
        )

    result = controller.action_start(repo_root=repo_root)
    if result.get("state") == "all_batches_complete":
        return result

    research_path = Path(result["research_script"])
    if not no_ui:
        copy_text_to_windows_clipboard(
            research_path.read_text(encoding="utf-8")
        )
        open_notepad(research_path)

    return {
        **result,
        "clipboard_populated": not no_ui,
        "research_script_opened": not no_ui,
        "operator_instructions": [
            "Paste the clipboard into one QuantConnect Research cell.",
            "Run the single cell; it processes every pending internal batch.",
            "Copy all completed export blocks from the Research output.",
            (
                r".\tools\run_signalforge_held_contract_"
                r"quantconnect_refresh.ps1 finish"
            ),
        ],
    }


def run_finish(
    *,
    repo_root: Path,
    pasted_export: Path | None,
    no_ui: bool,
) -> dict[str, Any]:
    paths = controller.state_paths(repo_root)
    paths["inbox"].mkdir(parents=True, exist_ok=True)

    if pasted_export is None:
        if no_ui:
            raise ValueError(
                "--pasted-export is required when --no-ui is used."
            )
        clipboard = read_windows_clipboard()
        if not clipboard.strip():
            raise ValueError("Clipboard is empty.")
        pasted_export = paths["inbox"] / "latest_research_export.txt"
        pasted_export.write_text(clipboard, encoding="utf-8")

    return controller.action_finish(
        repo_root=repo_root,
        pasted_export=pasted_export.resolve(),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=("initialize", "start", "finish", "status", "retry"),
    )
    parser.add_argument("--repo-root", required=True)
    parser.add_argument(
        "--contracts-per-batch",
        type=int,
        default=controller.DEFAULT_CONTRACTS_PER_BATCH,
    )
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--pasted-export")
    parser.add_argument("--no-ui", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    repo_root = Path(args.repo_root).resolve()

    if args.action == "initialize":
        result = run_initialize(
            repo_root=repo_root,
            contracts_per_batch=args.contracts_per_batch,
            force=bool(args.force),
        )
    elif args.action == "start":
        result = run_start(
            repo_root=repo_root,
            contracts_per_batch=args.contracts_per_batch,
            no_ui=bool(args.no_ui),
        )
    elif args.action == "finish":
        result = run_finish(
            repo_root=repo_root,
            pasted_export=(
                Path(args.pasted_export)
                if args.pasted_export
                else None
            ),
            no_ui=bool(args.no_ui),
        )
    elif args.action == "retry":
        result = controller.action_retry(repo_root=repo_root)
    else:
        result = controller.action_status(repo_root=repo_root)

    print_result(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
