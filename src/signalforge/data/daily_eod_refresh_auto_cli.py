from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from signalforge.data.daily_eod_refresh_cli import (
    DECODER_PATH,
    DEFAULT_CANONICAL_MARKET_PRICE,
    DEFAULT_CANONICAL_OPTIONS,
    DEFAULT_OUTPUT_ROOT,
    load_json,
    prepare as prepare_refresh,
    promote as promote_refresh,
    sha256_path,
    write_json,
)


REPO_ROOT = Path(__file__).resolve().parents[3]

DEFAULT_INBOX = (
    DEFAULT_OUTPUT_ROOT
    / "inbox"
)

DEFAULT_POINTER = (
    DEFAULT_OUTPUT_ROOT
    / "latest_run.json"
)


def utc_now() -> str:
    return datetime.now(
        timezone.utc
    ).isoformat()


def reset_directory(
    path: Path,
) -> None:
    if path.exists():
        shutil.rmtree(path)

    path.mkdir(
        parents=True,
        exist_ok=True,
    )


def find_latest_export(
    *,
    inbox: Path,
    explicit_export: Path | None,
) -> Path:
    if explicit_export is not None:
        export_path = (
            explicit_export.resolve()
        )

        if not export_path.exists():
            raise FileNotFoundError(
                export_path
            )

        return export_path

    inbox.mkdir(
        parents=True,
        exist_ok=True,
    )

    candidates = [
        path
        for path in inbox.rglob("*.txt")
        if path.is_file()
    ]

    if not candidates:
        raise RuntimeError(
            "No chunk export was found in "
            f"{inbox}. Copy the QuantConnect "
            "transport block to the clipboard "
            "and run with -FromClipboard."
        )

    candidates.sort(
        key=lambda path: (
            path.stat().st_mtime_ns,
            path.name,
        ),
        reverse=True,
    )

    return candidates[0].resolve()


def discover_export_date(
    *,
    chunk_export: Path,
    output_root: Path,
) -> dict[str, Any]:
    export_sha256 = sha256_path(
        chunk_export
    )

    discovery_dir = (
        output_root
        / "_discovery"
        / export_sha256[:16]
    )

    reset_directory(
        discovery_dir
    )

    result = subprocess.run(
        [
            sys.executable,
            str(DECODER_PATH),
            "--chunk-export",
            str(chunk_export),
            "--output-dir",
            str(discovery_dir),
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )

    if result.stdout:
        print(
            result.stdout,
            end="",
        )

    if result.stderr:
        print(
            result.stderr,
            file=sys.stderr,
            end="",
        )

    manifest_path = (
        discovery_dir
        / "decoded"
        / "manifest.json"
    )

    summary_path = (
        discovery_dir
        / "signalforge_daily_eod_chunk_decode_summary.json"
    )

    if not manifest_path.exists():
        raise RuntimeError(
            "Could not discover the export date. "
            "The decoder did not create a manifest."
        )

    if not summary_path.exists():
        raise RuntimeError(
            "Could not discover the export date. "
            "The decoder did not create a summary."
        )

    manifest = load_json(
        manifest_path
    )

    summary = load_json(
        summary_path
    )

    run_date = str(
        manifest.get(
            "export_date",
            "",
        )
    )[:10]

    if len(run_date) != 10:
        raise RuntimeError(
            "The decoded export did not contain "
            "a valid export_date."
        )

    if result.returncode != 0:
        raise RuntimeError(
            "The selected chunk export did not "
            "pass decode validation."
        )

    if manifest.get("is_ready") is not True:
        raise RuntimeError(
            "The decoded export manifest is not ready."
        )

    if summary.get("is_ready") is not True:
        raise RuntimeError(
            "The decoded export summary is not ready."
        )

    return {
        "run_date": run_date,
        "chunk_export": str(
            chunk_export.resolve()
        ),
        "chunk_export_sha256": (
            export_sha256
        ),
        "discovery_directory": str(
            discovery_dir.resolve()
        ),
        "manifest_path": str(
            manifest_path.resolve()
        ),
        "summary_path": str(
            summary_path.resolve()
        ),
    }


def write_pointer(
    *,
    pointer_path: Path,
    value: dict[str, Any],
) -> None:
    value = dict(value)

    value[
        "pointer_updated_at_utc"
    ] = utc_now()

    write_json(
        pointer_path,
        value,
    )


def prepare_latest(
    *,
    inbox: Path,
    explicit_export: Path | None,
    output_root: Path,
    pointer_path: Path,
    canonical_options: Path,
    canonical_market_price: Path,
) -> dict[str, Any]:
    chunk_export = find_latest_export(
        inbox=inbox,
        explicit_export=(
            explicit_export
        ),
    )

    discovery = discover_export_date(
        chunk_export=(
            chunk_export
        ),
        output_root=(
            output_root
        ),
    )

    run_date = discovery[
        "run_date"
    ]

    report = prepare_refresh(
        run_date=run_date,
        chunk_export=(
            chunk_export
        ),
        output_root=(
            output_root
        ),
        canonical_options=(
            canonical_options
        ),
        canonical_market_price=(
            canonical_market_price
        ),
    )

    run_report_path = Path(
        report[
            "paths"
        ][
            "report"
        ]
    )

    pointer = {
        "adapter_type": (
            "signalforge_daily_eod_refresh_latest_pointer"
        ),
        "artifact_type": (
            "signalforge_daily_eod_refresh_latest_pointer"
        ),
        "state": (
            "prepared"
            if report["is_ready"]
            else "prepare_failed"
        ),
        "run_date": run_date,
        "date_key": run_date.replace(
            "-",
            "",
        ),
        "chunk_export": str(
            chunk_export
        ),
        "chunk_export_sha256": (
            discovery[
                "chunk_export_sha256"
            ]
        ),
        "run_report": str(
            run_report_path.resolve()
        ),
        "run_directory": (
            report[
                "paths"
            ][
                "run_dir"
            ]
        ),
        "prepare_is_ready": (
            report["is_ready"]
        ),
        "prepare_readiness_state": (
            report[
                "readiness_state"
            ]
        ),
        "component_states": (
            report[
                "component_states"
            ]
        ),
        "discovery": discovery,
    }

    write_pointer(
        pointer_path=(
            pointer_path
        ),
        value=pointer,
    )

    compact = {
        "is_ready": (
            report["is_ready"]
        ),
        "readiness_state": (
            report[
                "readiness_state"
            ]
        ),
        "run_date": run_date,
        "selected_export": str(
            chunk_export
        ),
        "option_state": (
            report[
                "component_states"
            ][
                "options"
            ]
        ),
        "market_price_state": (
            report[
                "component_states"
            ][
                "market_price"
            ]
        ),
        "run_report": str(
            run_report_path.resolve()
        ),
        "latest_pointer": str(
            pointer_path.resolve()
        ),
    }

    print(
        "\n--- automatic daily EOD prepare ---"
    )

    print(
        json.dumps(
            compact,
            indent=2,
            sort_keys=True,
        )
    )

    return report


def promote_latest(
    *,
    pointer_path: Path,
) -> dict[str, Any]:
    if not pointer_path.exists():
        raise RuntimeError(
            "No latest prepared run exists. "
            "Run prepare first."
        )

    pointer = load_json(
        pointer_path
    )

    run_report_value = pointer.get(
        "run_report"
    )

    if not run_report_value:
        raise RuntimeError(
            "The latest pointer does not contain "
            "a run report."
        )

    run_report_path = Path(
        str(run_report_value)
    )

    if not run_report_path.exists():
        raise FileNotFoundError(
            run_report_path
        )

    run_report = load_json(
        run_report_path
    )

    if run_report.get(
        "is_ready"
    ) is not True:
        raise RuntimeError(
            "The latest run report is not ready "
            "for promotion."
        )

    closure = promote_refresh(
        run_report_path=(
            run_report_path
        ),
    )

    pointer[
        "state"
    ] = "promoted_and_verified"

    pointer[
        "closure"
    ] = closure.get(
        "closure_path"
    )

    pointer[
        "promotion_is_ready"
    ] = closure.get(
        "is_ready"
    )

    pointer[
        "promotion_readiness_state"
    ] = closure.get(
        "readiness_state"
    )

    market_price_postverify = closure.get(
        "market_price_postverify",
        {},
    )

    option_postverify = closure.get(
        "option_postverify",
        {},
    )

    postpromotion_component_states = {
        "market_price": (
            market_price_postverify.get(
                "readiness_state"
            )
        ),
        "options": (
            option_postverify.get(
                "readiness_state"
            )
        ),
    }

    if not all(
        postpromotion_component_states.values()
    ):
        raise RuntimeError(
            "Promotion closure does not contain "
            "both post-verification component states."
        )

    pointer[
        "component_states"
    ] = postpromotion_component_states

    write_pointer(
        pointer_path=(
            pointer_path
        ),
        value=pointer,
    )

    compact = {
        "is_ready": (
            closure["is_ready"]
        ),
        "readiness_state": (
            closure[
                "readiness_state"
            ]
        ),
        "run_date": (
            closure[
                "run_date"
            ]
        ),
        "closure": (
            closure[
                "closure_path"
            ]
        ),
        "latest_pointer": str(
            pointer_path.resolve()
        ),
    }

    print(
        "\n--- automatic daily EOD promotion ---"
    )

    print(
        json.dumps(
            compact,
            indent=2,
            sort_keys=True,
        )
    )

    return closure


def show_status(
    *,
    pointer_path: Path,
) -> dict[str, Any]:
    if not pointer_path.exists():
        status = {
            "state": "no_prepared_run",
            "latest_pointer": str(
                pointer_path.resolve()
            ),
        }

        print(
            json.dumps(
                status,
                indent=2,
                sort_keys=True,
            )
        )

        return status

    pointer = load_json(
        pointer_path
    )

    run_report_path = pointer.get(
        "run_report"
    )

    run_report = None

    if (
        run_report_path
        and Path(
            str(run_report_path)
        ).exists()
    ):
        run_report = load_json(
            Path(
                str(run_report_path)
            )
        )

    closure_path = pointer.get(
        "closure"
    )

    closure = None

    if (
        closure_path
        and Path(
            str(closure_path)
        ).exists()
    ):
        closure = load_json(
            Path(
                str(closure_path)
            )
        )

    component_states = pointer.get(
        "component_states"
    )

    current_readiness_state = (
        run_report.get(
            "readiness_state"
        )
        if run_report
        else None
    )

    if closure:
        market_price_postverify = closure.get(
            "market_price_postverify",
            {},
        )

        option_postverify = closure.get(
            "option_postverify",
            {},
        )

        closure_component_states = {
            "market_price": (
                market_price_postverify.get(
                    "readiness_state"
                )
            ),
            "options": (
                option_postverify.get(
                    "readiness_state"
                )
            ),
        }

        if all(
            closure_component_states.values()
        ):
            component_states = (
                closure_component_states
            )

        current_readiness_state = closure.get(
            "readiness_state",
            current_readiness_state,
        )

    status = {
        "state": pointer.get(
            "state"
        ),
        "run_date": pointer.get(
            "run_date"
        ),
        "selected_export": pointer.get(
            "chunk_export"
        ),
        "component_states": component_states,
        "prepare_is_ready": pointer.get(
            "prepare_is_ready"
        ),
        "promotion_is_ready": pointer.get(
            "promotion_is_ready"
        ),
        "run_report": run_report_path,
        "closure": closure_path,
        "prepare_report_readiness_state": (
            run_report.get(
                "readiness_state"
            )
            if run_report
            else None
        ),
        "current_report_readiness_state": (
            current_readiness_state
        ),
        "latest_pointer": str(
            pointer_path.resolve()
        ),
    }

    print(
        "\n--- automatic daily EOD status ---"
    )

    print(
        json.dumps(
            status,
            indent=2,
            sort_keys=True,
        )
    )

    return status


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Automatically select, date, prepare, "
            "promote, and verify the latest "
            "SignalForge daily EOD export."
        )
    )

    parser.add_argument(
        "command",
        choices=(
            "prepare",
            "promote",
            "run",
            "status",
        ),
    )

    parser.add_argument(
        "--export",
        type=Path,
        default=None,
    )

    parser.add_argument(
        "--inbox",
        type=Path,
        default=(
            DEFAULT_INBOX
        ),
    )

    parser.add_argument(
        "--output-root",
        type=Path,
        default=(
            DEFAULT_OUTPUT_ROOT
        ),
    )

    parser.add_argument(
        "--pointer",
        type=Path,
        default=(
            DEFAULT_POINTER
        ),
    )

    parser.add_argument(
        "--canonical-options",
        type=Path,
        default=(
            DEFAULT_CANONICAL_OPTIONS
        ),
    )

    parser.add_argument(
        "--canonical-market-price",
        type=Path,
        default=(
            DEFAULT_CANONICAL_MARKET_PRICE
        ),
    )

    return parser


def main() -> int:
    args = build_parser().parse_args()

    output_root = (
        args.output_root.resolve()
    )

    pointer_path = (
        args.pointer.resolve()
    )

    if args.command == "status":
        show_status(
            pointer_path=(
                pointer_path
            )
        )

        return 0

    if args.command == "promote":
        closure = promote_latest(
            pointer_path=(
                pointer_path
            )
        )

        return (
            0
            if closure["is_ready"]
            else 1
        )

    report = prepare_latest(
        inbox=(
            args.inbox.resolve()
        ),
        explicit_export=(
            args.export
        ),
        output_root=(
            output_root
        ),
        pointer_path=(
            pointer_path
        ),
        canonical_options=(
            args.canonical_options.resolve()
        ),
        canonical_market_price=(
            args.canonical_market_price.resolve()
        ),
    )

    if not report["is_ready"]:
        return 1

    if args.command == "prepare":
        return 0

    closure = promote_latest(
        pointer_path=(
            pointer_path
        )
    )

    return (
        0
        if closure["is_ready"]
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
