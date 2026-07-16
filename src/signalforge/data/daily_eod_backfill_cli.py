from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterator

REPO_ROOT = Path(__file__).resolve().parents[3]

DEFAULT_OUTPUT_ROOT = REPO_ROOT / "artifacts" / "daily_eod_refresh"
DEFAULT_INBOX = DEFAULT_OUTPUT_ROOT / "inbox"
DEFAULT_POINTER = DEFAULT_OUTPUT_ROOT / "latest_run.json"
DEFAULT_CANONICAL_OPTIONS = (
    REPO_ROOT
    / "data"
    / "canonical"
    / "signalforge_pipeline"
    / "00_qc_source_root"
    / "source_raw"
    / "options_data"
    / "signalforge_option_contract_execution_features_v21.jsonl"
)
DEFAULT_CANONICAL_MARKET_PRICE = (
    REPO_ROOT
    / "data"
    / "canonical"
    / "signalforge_pipeline"
    / "00_qc_source_root"
    / "source_raw"
    / "market_price"
    / "signalforge_qc_replay_market_price_behavior_input.json"
)

BACKFILL_ROOT = REPO_ROOT / "artifacts" / "daily_eod_backfill"
QUEUE_PATH = BACKFILL_ROOT / "current_backfill.json"
BATCH_EXPORT_ROOT = BACKFILL_ROOT / "batches"

BACKTEST_RESEARCH_GENERATOR = (
    REPO_ROOT
    / "tools"
    / "quantconnect"
    / "generate_signalforge_daily_backtest_research_export.py"
)
EXACT_QUOTE_TEMPLATE = (
    REPO_ROOT
    / "tools"
    / "quantconnect"
    /
    "signalforge_option_quote_backfill_algorithm_template.py"
)

UNIVERSE_YAML = REPO_ROOT / "config" / "universes.yaml"
GENERATED_ROOT = DEFAULT_OUTPUT_ROOT / "generated"
GENERATED_BACKTEST_SCRIPT = GENERATED_ROOT / "latest_backtest_export.py"
GENERATED_EXPANDED_BACKTEST_SCRIPT = (
    GENERATED_ROOT / "latest_backtest_export.expanded.py"
)
GENERATED_RESEARCH_SCRIPT = GENERATED_ROOT / "latest_research_transport.py"
GENERATED_MANIFEST = (
    GENERATED_ROOT / "latest_backtest_research_generation_manifest.json"
)
PRODUCTION_BACKTEST_BATCH_SIZE = 1
PRODUCTION_EXPORT_SCHEMA_VERSION = "signalforge_daily_backtest_export.v3_eod_snapshot"
PRODUCTION_ACQUISITION_PROFILE_VERSION = (
    "eod_hourly_chain_close_window_quotes_v2_structural_surface"
)
PRODUCTION_UNDERLYING_RESOLUTION = "daily"
PRODUCTION_OPTION_CHAIN_RESOLUTION = "hour"
PRODUCTION_EXACT_QUOTE_WINDOW = "15:00-16:01"

BEGIN_MARKER = "SF_CHUNK_JSONL_BEGIN"
END_MARKER = "SF_CHUNK_JSONL_END"
SOURCE_BASE_KEY_PATTERN = re.compile(r"^signalforge/daily/(\d{8})$")

DEFAULT_BATCH_SIZE = 1
MAX_BATCH_SIZE = 1
MAX_DECODED_OPTION_ROWS = 250_000
MAX_DECODED_OPTION_BYTES = 500 * 1024 * 1024
MIN_FREE_DISK_BYTES = 10 * 1024 * 1024 * 1024

EXPECTED_PRICE_FIELDS = {
    "close",
    "date",
    "high",
    "low",
    "open",
    "source_request_id",
    "source_result_dir",
    "symbol",
    "volume",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_path(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as handle:
        while True:
            chunk = handle.read(8 * 1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)

    return digest.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))

    if not isinstance(value, dict):
        raise RuntimeError(f"Expected a JSON object: {path}")

    return value


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(
        path.name + f".tmp.{datetime.now().strftime('%Y%m%d%H%M%S%f')}"
    )
    temporary.write_text(
        json.dumps(value, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(
                json.dumps(
                    row,
                    separators=(",", ":"),
                    sort_keys=True,
                    default=str,
                )
                + "\n"
            )


def iter_jsonl(path: Path) -> Iterator[tuple[int, dict[str, Any]]]:
    with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
        for line_number, line in enumerate(handle, start=1):
            text = line.strip()
            if not text:
                continue

            try:
                value = json.loads(text)
            except json.JSONDecodeError as error:
                raise RuntimeError(
                    f"{path}:{line_number}: invalid JSON: {error}"
                ) from error

            if not isinstance(value, dict):
                raise RuntimeError(
                    f"{path}:{line_number}: row is not a JSON object."
                )

            yield line_number, value


def run_command(arguments: list[str]) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        arguments,
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )

    if result.stdout:
        print(result.stdout, end="")

    if result.stderr:
        print(result.stderr, file=sys.stderr, end="")

    return result


def normalize_date_text(value: Any, *, label: str) -> str:
    text = str(value or "").strip()[:10]

    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as error:
        raise RuntimeError(
            f"{label} must be YYYY-MM-DD; received {value!r}."
        ) from error


def observed_fixed_holiday(value: date) -> date:
    if value.weekday() == 5:
        return value - timedelta(days=1)
    if value.weekday() == 6:
        return value + timedelta(days=1)
    return value


def nth_weekday(year: int, month: int, weekday: int, occurrence: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (occurrence - 1))


def last_weekday(year: int, month: int, weekday: int) -> date:
    if month == 12:
        first_next = date(year + 1, 1, 1)
    else:
        first_next = date(year, month + 1, 1)

    last = first_next - timedelta(days=1)
    offset = (last.weekday() - weekday) % 7
    return last - timedelta(days=offset)


def easter_sunday(year: int) -> date:
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def nyse_holidays(first_year: int, last_year: int) -> dict[str, str]:
    holidays: dict[str, str] = {}

    def add(value: date, name: str) -> None:
        holidays[value.isoformat()] = name

    for year in range(first_year, last_year + 1):
        add(observed_fixed_holiday(date(year, 1, 1)), "new_years_day")
        add(nth_weekday(year, 1, 0, 3), "martin_luther_king_jr_day")
        add(nth_weekday(year, 2, 0, 3), "washingtons_birthday")
        add(easter_sunday(year) - timedelta(days=2), "good_friday")
        add(last_weekday(year, 5, 0), "memorial_day")

        if year >= 2022:
            add(observed_fixed_holiday(date(year, 6, 19)), "juneteenth")

        add(observed_fixed_holiday(date(year, 7, 4)), "independence_day")
        add(nth_weekday(year, 9, 0, 1), "labor_day")
        add(nth_weekday(year, 11, 3, 4), "thanksgiving")
        add(observed_fixed_holiday(date(year, 12, 25)), "christmas")

    return holidays


def build_sessions(
    *,
    start_date: str,
    end_date: str,
    excluded_dates: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    start = date.fromisoformat(start_date)
    end = date.fromisoformat(end_date)

    if end < start:
        raise RuntimeError("EndDate must be on or after StartDate.")

    excluded = {
        normalize_date_text(item, label="ExcludeDate")
        for item in excluded_dates
    }
    holiday_map = nyse_holidays(start.year - 1, end.year + 1)
    sessions: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    cursor = start

    while cursor <= end:
        text = cursor.isoformat()

        if cursor.weekday() >= 5:
            skipped.append({"run_date": text, "reason": "weekend"})
        elif text in holiday_map:
            skipped.append({"run_date": text, "reason": holiday_map[text]})
        elif text in excluded:
            skipped.append({"run_date": text, "reason": "explicitly_excluded"})
        else:
            sessions.append(
                {
                    "run_date": text,
                    "state": "pending",
                    "attempts": 0,
                    "batch_id": None,
                    "generated_at_utc": None,
                    "prepare_started_at_utc": None,
                    "promoted_at_utc": None,
                    "closure": None,
                    "last_error": None,
                }
            )

        cursor += timedelta(days=1)

    if not sessions:
        raise RuntimeError("The requested range contains no trading sessions.")

    return sessions, skipped


def upgrade_queue(
    queue: dict[str, Any],
    *,
    batch_size: int | None = None,
) -> dict[str, Any]:
    queue = dict(queue)
    queue["schema_version"] = 3
    queue.setdefault("state", "active")
    queue.setdefault("current_batch", None)
    queue.setdefault("batch_history", [])

    resolved_batch_size = batch_size or int(
        queue.get("batch_size") or DEFAULT_BATCH_SIZE
    )

    if not 1 <= resolved_batch_size <= MAX_BATCH_SIZE:
        raise RuntimeError(
            f"BatchSize must be between 1 and {MAX_BATCH_SIZE}; "
            f"received {resolved_batch_size}."
        )

    queue["batch_size"] = resolved_batch_size
    sessions = queue.get("sessions")

    if not isinstance(sessions, list):
        raise RuntimeError("Backfill queue sessions must be a list.")

    for entry in sessions:
        if not isinstance(entry, dict):
            raise RuntimeError(
                "Backfill queue contains a non-object session entry."
            )

        entry.setdefault("attempts", 0)
        entry.setdefault("batch_id", None)
        entry.setdefault("generated_at_utc", None)
        entry.setdefault("prepare_started_at_utc", None)
        entry.setdefault("promoted_at_utc", None)
        entry.setdefault("closure", None)
        entry.setdefault("last_error", None)

    return queue


def save_queue(queue: dict[str, Any]) -> None:
    queue["updated_at_utc"] = utc_now()
    write_json_atomic(QUEUE_PATH, queue)


def load_queue(*, batch_size: int | None = None) -> dict[str, Any]:
    if not QUEUE_PATH.exists():
        raise RuntimeError("No active backfill queue exists. Run init first.")

    queue = upgrade_queue(load_json(QUEUE_PATH), batch_size=batch_size)
    save_queue(queue)
    return queue


def active_entries(queue: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        entry
        for entry in queue["sessions"]
        if entry.get("state") != "promoted_and_verified"
    ]


def current_batch_dates(queue: dict[str, Any]) -> list[str]:
    current_batch = queue.get("current_batch")

    if not isinstance(current_batch, dict):
        return []

    dates = current_batch.get("run_dates")

    if not isinstance(dates, list):
        return []

    return [str(item) for item in dates]


def clear_replaceable_current_batch(queue: dict[str, Any]) -> None:
    current_batch = queue.get("current_batch")

    if not isinstance(current_batch, dict):
        return

    state = str(current_batch.get("state") or "")

    if state not in {
        "research_script_ready",
        "backtest_research_ready",
        "generation_failed",
        "ingest_failed",
    }:
        raise RuntimeError(
            "The current batch cannot be replaced safely. "
            f"state={state!r}."
        )

    dates = set(current_batch_dates(queue))

    for entry in queue["sessions"]:
        if str(entry.get("run_date")) not in dates:
            continue

        if entry.get("state") == "promoted_and_verified":
            continue

        if int(entry.get("attempts") or 0) > 0 and state != "ingest_failed":
            raise RuntimeError(
                "The current batch contains an attempted date and cannot "
                "be replaced without retrying it."
            )

        entry["state"] = "pending"
        entry["batch_id"] = None
        entry["generated_at_utc"] = None
        entry["last_error"] = None

    queue["current_batch"] = None
    save_queue(queue)


def select_entries(
    queue: dict[str, Any],
    *,
    explicit_dates: list[str] | None,
    through_date: str | None,
    trading_days: int | None,
) -> list[dict[str, Any]]:
    modes = sum(
        value is not None
        for value in (
            explicit_dates if explicit_dates else None,
            through_date,
            trading_days,
        )
    )

    if modes > 1:
        raise RuntimeError(
            "Choose only one date selector: Dates, ThroughDate, or TradingDays."
        )

    pending = active_entries(queue)
    pending_by_date = {
        str(entry["run_date"]): entry
        for entry in pending
    }

    if explicit_dates:
        normalized = [
            normalize_date_text(value, label="Date")
            for value in explicit_dates
        ]

        if len(set(normalized)) != len(normalized):
            raise RuntimeError("Dates contains duplicates.")

        normalized = sorted(normalized)
        missing = [item for item in normalized if item not in pending_by_date]

        if missing:
            raise RuntimeError(
                "Selected dates are not pending in the queue: "
                + ", ".join(missing)
            )

        selected = [pending_by_date[item] for item in normalized]

    elif through_date is not None:
        through = normalize_date_text(through_date, label="ThroughDate")
        selected = [
            entry
            for entry in pending
            if str(entry["run_date"]) <= through
        ]

    elif trading_days is not None:
        if not 1 <= trading_days <= MAX_BATCH_SIZE:
            raise RuntimeError(
                f"TradingDays must be between 1 and {MAX_BATCH_SIZE}."
            )
        selected = pending[:trading_days]

    else:
        selected = pending[: int(queue["batch_size"])]

    if not selected:
        raise RuntimeError("The selected range contains no pending trading dates.")

    if len(selected) > MAX_BATCH_SIZE:
        raise RuntimeError(
            f"A batch may contain at most {MAX_BATCH_SIZE} trading dates; "
            f"selected {len(selected)}."
        )

    return selected


def generate_batch(
    queue: dict[str, Any],
    *,
    explicit_dates: list[str] | None = None,
    through_date: str | None = None,
    trading_days: int | None = None,
    replace_current: bool = False,
) -> dict[str, Any]:
    pending = active_entries(queue)

    if not pending:
        queue["state"] = "backfill_complete"
        queue["current_batch"] = None
        save_queue(queue)
        return queue

    if replace_current:
        clear_replaceable_current_batch(queue)
    elif isinstance(queue.get("current_batch"), dict):
        raise RuntimeError(
            "A generated batch already exists. Ingest or retry the "
            "current backtest/Research package before generating another."
        )

    batch_entries = select_entries(
        queue,
        explicit_dates=explicit_dates,
        through_date=through_date,
        trading_days=trading_days,
    )

    if len(batch_entries) != PRODUCTION_BACKTEST_BATCH_SIZE:
        raise RuntimeError(
            "The production backtest-to-Research workflow processes exactly "
            "one trading date per start/finish cycle. Set BatchSize to 1. "
            f"Selected {len(batch_entries)} dates."
        )

    run_dates = [str(entry["run_date"]) for entry in batch_entries]
    run_date = run_dates[0]
    batch_id = (
        run_date.replace("-", "")
        + "_"
        + hashlib.sha256(run_date.encode("utf-8")).hexdigest()[:10]
    )

    for required_path in (
        BACKTEST_RESEARCH_GENERATOR,
        EXACT_QUOTE_TEMPLATE,
        UNIVERSE_YAML,
    ):
        if not required_path.exists():
            raise FileNotFoundError(required_path)

    GENERATED_ROOT.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        str(BACKTEST_RESEARCH_GENERATOR),
        "--exact-quote-template",
        str(EXACT_QUOTE_TEMPLATE),
        "--run-date",
        run_date,
        "--universe-yaml",
        str(UNIVERSE_YAML),
        "--output-dir",
        str(GENERATED_ROOT),
    ]
    result = run_command(command)

    if result.returncode != 0:
        raise RuntimeError(
            "Backtest/Research generation failed with exit code "
            f"{result.returncode}."
        )

    required_outputs = (
        GENERATED_BACKTEST_SCRIPT,
        GENERATED_EXPANDED_BACKTEST_SCRIPT,
        GENERATED_RESEARCH_SCRIPT,
        GENERATED_MANIFEST,
    )

    for output_path in required_outputs:
        if not output_path.exists():
            raise RuntimeError(
                "Backtest/Research generator did not create: "
                + str(output_path)
            )

    generation_manifest = load_json(GENERATED_MANIFEST)

    if generation_manifest.get("is_ready") is not True:
        raise RuntimeError(
            "Backtest/Research generation manifest is not ready."
        )

    if generation_manifest.get(
        "option_quote_export_mode"
    ) != "exact_contract_quote_bar_history_v2":
        raise RuntimeError(
            "Generated daily export is not using the required "
            "exact option quote mode."
        )

    if not generation_manifest.get(
        "exact_quote_template"
    ):
        raise RuntimeError(
            "Generated manifest is missing exact quote "
            "template provenance."
        )

    if not generation_manifest.get(
        "exact_quote_template_sha256"
    ):
        raise RuntimeError(
            "Generated manifest is missing exact quote "
            "template SHA256 provenance."
        )

    if str(generation_manifest.get("run_date")) != run_date:
        raise RuntimeError(
            "Generated run date mismatch: "
            f"expected={run_date}, "
            f"generated={generation_manifest.get('run_date')}."
        )

    if int(generation_manifest.get("backtest_bytes") or 0) >= 40_000:
        raise RuntimeError(
            "Generated backtest clipboard script exceeds the QuantConnect "
            "cloud editor limit."
        )

    acquisition_profile = generation_manifest.get("acquisition_profile")

    if not isinstance(acquisition_profile, dict):
        raise RuntimeError(
            "Generated package is missing the production acquisition profile."
        )

    expected_profile = {
        "profile_version": PRODUCTION_ACQUISITION_PROFILE_VERSION,
        "underlying_resolution": PRODUCTION_UNDERLYING_RESOLUTION,
        "option_chain_resolution": PRODUCTION_OPTION_CHAIN_RESOLUTION,
        "exact_quote_window": PRODUCTION_EXACT_QUOTE_WINDOW,
    }

    for field, expected_value in expected_profile.items():
        observed_value = acquisition_profile.get(field)

        if observed_value != expected_value:
            raise RuntimeError(
                "Generated package acquisition profile mismatch: "
                f"field={field}, expected={expected_value!r}, "
                f"observed={observed_value!r}."
            )

    backtest_source = GENERATED_BACKTEST_SCRIPT.read_text(
        encoding="utf-8-sig"
    )
    research_source = GENERATED_RESEARCH_SCRIPT.read_text(
        encoding="utf-8-sig"
    )

    if "exec(gzip.decompress(base64.b64decode(" not in backtest_source:
        raise RuntimeError(
            "Generated backtest is missing the compact self-extracting "
            "bootstrap."
        )

    expanded_backtest_source = GENERATED_EXPANDED_BACKTEST_SCRIPT.read_text(
        encoding="utf-8-sig"
    )

    for required_token in (
        PRODUCTION_EXPORT_SCHEMA_VERSION,
        PRODUCTION_ACQUISITION_PROFILE_VERSION,
        "Resolution.Daily",
        "Resolution.Hour",
        "EXACT_QUOTE_LOOKBACK_MINUTES = 61",
    ):
        if required_token not in expanded_backtest_source:
            raise RuntimeError(
                "Generated expanded backtest is missing production token: "
                + required_token
            )

    for marker in (
        "SF_BATCH_JSONL_BEGIN",
        "SF_CHUNK_JSONL_BEGIN",
        "SF_CHUNK_JSONL_END",
        "SF_BATCH_JSONL_END",
    ):
        if marker not in research_source:
            raise RuntimeError(
                "Generated Research transport is missing " + marker + "."
            )

    generated_at = utc_now()

    for entry in batch_entries:
        entry["state"] = "backtest_research_ready"
        entry["batch_id"] = batch_id
        entry["generated_at_utc"] = generated_at
        entry["last_error"] = None

    queue["state"] = "active"
    queue["current_batch"] = {
        "batch_id": batch_id,
        "state": "backtest_research_ready",
        "run_dates": run_dates,
        "batch_size": 1,
        "selection": {
            "dates": explicit_dates,
            "through_date": through_date,
            "trading_days": trading_days,
        },
        "generated_at_utc": generated_at,
        "backtest_script": str(GENERATED_BACKTEST_SCRIPT.resolve()),
        "expanded_backtest_script": str(
            GENERATED_EXPANDED_BACKTEST_SCRIPT.resolve()
        ),
        "research_script": str(GENERATED_RESEARCH_SCRIPT.resolve()),
        # Retained for status/readers that still expect generated_script.
        "generated_script": str(GENERATED_RESEARCH_SCRIPT.resolve()),
        "generation_manifest": str(GENERATED_MANIFEST.resolve()),
        "option_quote_export_mode": generation_manifest[
            "option_quote_export_mode"
        ],
        "exact_quote_template": generation_manifest[
            "exact_quote_template"
        ],
        "exact_quote_template_sha256": generation_manifest[
            "exact_quote_template_sha256"
        ],
        "clipboard_required": True,
        "clipboard_phase": "backtest_then_research_output",
        "export_schema_version": PRODUCTION_EXPORT_SCHEMA_VERSION,
        "acquisition_profile": acquisition_profile,
        "operator_sequence": [
            "paste_and_run_backtest",
            "paste_and_run_opened_research_script",
            "copy_research_transport_output",
            "run_finish",
        ],
        "local_ingestion_policy": (
            "single_prepare_scan_and_single_postverify_scan_per_component"
        ),
        "last_error": None,
    }
    save_queue(queue)
    return queue


def initialize_queue(
    *,
    start_date: str,
    end_date: str,
    batch_size: int,
    excluded_dates: list[str],
    force: bool,
) -> dict[str, Any]:
    if QUEUE_PATH.exists() and not force:
        raise RuntimeError(
            f"An active queue already exists: {QUEUE_PATH}. "
            "Use status to inspect it or init --force to replace it."
        )

    normalized_start = normalize_date_text(start_date, label="StartDate")
    normalized_end = normalize_date_text(end_date, label="EndDate")

    if not 1 <= batch_size <= MAX_BATCH_SIZE:
        raise RuntimeError(
            f"BatchSize must be between 1 and {MAX_BATCH_SIZE}; "
            f"received {batch_size}."
        )

    sessions, skipped = build_sessions(
        start_date=normalized_start,
        end_date=normalized_end,
        excluded_dates=excluded_dates,
    )
    queue: dict[str, Any] = {
        "adapter_type": "signalforge_daily_eod_backfill_queue",
        "artifact_type": "signalforge_daily_eod_backfill_queue",
        "schema_version": 3,
        "state": "active",
        "start_date": normalized_start,
        "end_date": normalized_end,
        "batch_size": batch_size,
        "session_count": len(sessions),
        "created_at_utc": utc_now(),
        "updated_at_utc": utc_now(),
        "queue_path": str(QUEUE_PATH.resolve()),
        "skipped_dates": skipped,
        "sessions": sessions,
        "current_batch": None,
        "batch_history": [],
    }
    save_queue(queue)
    return generate_batch(queue)


def split_transport_blocks(text: str) -> list[str]:
    lines = text.splitlines()
    blocks: list[str] = []
    active: list[str] | None = None

    for line in lines:
        stripped = line.strip()

        if stripped == BEGIN_MARKER:
            if active is not None:
                raise RuntimeError("Nested SF_CHUNK_JSONL_BEGIN marker detected.")
            active = [BEGIN_MARKER]
            continue

        if stripped == END_MARKER:
            if active is None:
                raise RuntimeError(
                    "SF_CHUNK_JSONL_END appeared without a begin marker."
                )
            active.append(END_MARKER)
            blocks.append("\n".join(active) + "\n")
            active = None
            continue

        if active is not None:
            active.append(line)

    if active is not None:
        raise RuntimeError(
            "The final transport block is missing SF_CHUNK_JSONL_END."
        )

    if not blocks:
        raise RuntimeError(
            "The clipboard contains no complete daily transport blocks."
        )

    return blocks


def transport_block_date(block: str) -> str:
    rows: list[dict[str, Any]] = []

    for line in block.splitlines():
        stripped = line.strip()

        if not stripped or stripped in {BEGIN_MARKER, END_MARKER}:
            continue

        try:
            value = json.loads(stripped)
        except json.JSONDecodeError as error:
            raise RuntimeError(
                "A transport chunk row is not valid JSON."
            ) from error

        if not isinstance(value, dict):
            raise RuntimeError("A transport chunk row is not an object.")

        rows.append(value)

    if not rows:
        raise RuntimeError("A daily transport block contains no chunk rows.")

    base_keys = {
        str(row.get("source_base_key") or "")
        for row in rows
    }

    if len(base_keys) != 1:
        raise RuntimeError(
            "Daily transport block source_base_key values are inconsistent."
        )

    base_key = next(iter(base_keys))
    match = SOURCE_BASE_KEY_PATTERN.fullmatch(base_key)

    if not match:
        raise RuntimeError(
            f"Unexpected transport source_base_key: {base_key!r}."
        )

    raw = match.group(1)
    return date(int(raw[:4]), int(raw[4:6]), int(raw[6:8])).isoformat()


def prepare_export_map(
    *,
    clipboard_path: Path,
    expected_dates: list[str],
    batch_id: str,
) -> dict[str, Path]:
    text = clipboard_path.read_text(encoding="utf-8-sig", errors="replace")
    blocks = split_transport_blocks(text)
    exports: dict[str, Path] = {}
    batch_dir = BATCH_EXPORT_ROOT / batch_id / "exports"
    batch_dir.mkdir(parents=True, exist_ok=True)

    for block in blocks:
        run_date = transport_block_date(block)

        if run_date in exports:
            raise RuntimeError(f"Duplicate transport block for {run_date}.")

        output_path = batch_dir / f"signalforge_daily_eod_export_{run_date}.txt"
        output_path.write_text(block, encoding="utf-8")
        exports[run_date] = output_path.resolve()

    observed_dates = list(exports)

    if observed_dates != expected_dates:
        raise RuntimeError(
            "Clipboard batch dates do not match the queued batch. "
            f"expected={expected_dates}, observed={observed_dates}."
        )

    return exports


def symbol_of(row: dict[str, Any]) -> str:
    return str(row.get("symbol") or row.get("underlying_symbol") or "").strip().upper()


def date_of(row: dict[str, Any]) -> str:
    return str(row.get("date") or row.get("quote_date") or "")[:10]


def price_key(row: dict[str, Any]) -> str:
    return date_of(row) + "|" + symbol_of(row)


def values_equal(left: Any, right: Any) -> bool:
    if left is None or right is None:
        return left is right

    try:
        return Decimal(str(left)) == Decimal(str(right))
    except (InvalidOperation, ValueError):
        return str(left) == str(right)


def normalize_price_row(
    *,
    row: dict[str, Any],
    field_order: list[str],
    expected_date: str,
    source_request_id: str,
    source_result_dir: str,
) -> dict[str, Any]:
    symbol = symbol_of(row)
    row_date = date_of(row)

    if not symbol:
        raise RuntimeError("underlying_symbol_missing")

    if row_date != expected_date:
        raise RuntimeError(f"underlying_date_mismatch:{row_date!r}")

    for field in ("open", "high", "low", "close", "volume"):
        if row.get(field) is None:
            raise RuntimeError("underlying_field_missing:" + field)

    values = {
        "close": row.get("close"),
        "date": row_date,
        "high": row.get("high"),
        "low": row.get("low"),
        "open": row.get("open"),
        "source_request_id": source_request_id,
        "source_result_dir": source_result_dir,
        "symbol": symbol,
        "volume": row.get("volume"),
    }
    normalized = {field: values[field] for field in field_order}

    if set(normalized) != EXPECTED_PRICE_FIELDS:
        raise RuntimeError("underlying_field_contract_mismatch")

    return normalized


def manifest_symbol_inventory(
    manifest: dict[str, Any],
) -> list[str]:
    symbols: set[str] = set()

    declared_symbols = manifest.get("symbols")

    if isinstance(declared_symbols, list):
        for value in declared_symbols:
            if isinstance(value, dict):
                text = str(
                    value.get("symbol")
                    or value.get("underlying_symbol")
                    or ""
                ).strip().upper()
            else:
                text = str(value or "").strip().upper()

            if text:
                symbols.add(text)

    symbol_reports = manifest.get("symbol_reports")

    if isinstance(symbol_reports, list):
        for value in symbol_reports:
            if not isinstance(value, dict):
                continue

            text = str(
                value.get("symbol")
                or value.get("underlying_symbol")
                or ""
            ).strip().upper()

            if text:
                symbols.add(text)

    if not symbols:
        per_symbol_counts = manifest.get("per_symbol_retained_counts")

        if isinstance(per_symbol_counts, dict):
            symbols.update(
                str(value or "").strip().upper()
                for value in per_symbol_counts
                if str(value or "").strip()
            )

    return sorted(symbols)


def production_manifest_blockers(
    manifest: dict[str, Any],
) -> list[str]:
    blockers: list[str] = []

    if str(manifest.get("schema_version") or "") != (
        PRODUCTION_EXPORT_SCHEMA_VERSION
    ):
        blockers.append("production_export_schema_version_mismatch")

    profile = manifest.get("acquisition_profile")

    if not isinstance(profile, dict):
        blockers.append("production_acquisition_profile_missing")
    else:
        expected = {
            "profile_version": PRODUCTION_ACQUISITION_PROFILE_VERSION,
            "underlying_resolution": PRODUCTION_UNDERLYING_RESOLUTION,
            "option_chain_resolution": PRODUCTION_OPTION_CHAIN_RESOLUTION,
            "exact_quote_window_start": "15:00",
            "exact_quote_window_end": "16:01",
            "exact_quote_lookback_minutes": 61,
        }

        for field, expected_value in expected.items():
            if profile.get(field) != expected_value:
                blockers.append(
                    "production_acquisition_profile_mismatch:" + field
                )

    if int(manifest.get("duplicate_exact_key_count") or 0) != 0:
        blockers.append("production_duplicate_exact_keys")

    invalid_states = manifest.get("invalid_quote_state_counts")

    if isinstance(invalid_states, dict) and invalid_states:
        blockers.append("production_invalid_quote_states")

    if int(manifest.get("retained_incomplete_quote_count") or 0) != 0:
        blockers.append("production_retained_incomplete_quotes")

    if str(manifest.get("market_price_source") or "") != (
        "backtest_daily_tradebar"
    ):
        blockers.append("production_market_price_source_mismatch")

    if str(manifest.get("quote_source") or "") != (
        "typed_per_contract_quote_bar_history_close_window"
    ):
        blockers.append("production_quote_source_mismatch")

    return blockers


def batch_market_price_preflight(
    *,
    canonical_json: Path,
    date_inputs: list[dict[str, Any]],
    output_dir: Path,
) -> dict[str, Any]:
    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    canonical = load_json(canonical_json)
    price_rows = canonical.get("price_rows")

    if not isinstance(price_rows, list) or not price_rows:
        raise RuntimeError(
            "Canonical market-price artifact does not contain nonempty price_rows."
        )

    first_row = price_rows[0]

    if not isinstance(first_row, dict):
        raise RuntimeError("Canonical market-price row is not an object.")

    field_order = list(first_row.keys())
    blockers: list[str] = []
    warnings: list[str] = []
    failures: list[dict[str, Any]] = []
    per_date: dict[str, dict[str, Any]] = {}

    if set(field_order) != EXPECTED_PRICE_FIELDS:
        blockers.append("canonical_market_price_field_contract_unexpected")

    if canonical.get("row_count") != len(price_rows):
        blockers.append("canonical_market_price_row_count_mismatch")

    canonical_key_counts: Counter[str] = Counter()
    canonical_rows_by_key: dict[str, dict[str, Any]] = {}
    canonical_date_counts: Counter[str] = Counter()

    for row in price_rows:
        if not isinstance(row, dict):
            blockers.append("canonical_market_price_row_not_object")
            continue

        key = price_key(row)
        canonical_key_counts[key] += 1
        canonical_rows_by_key.setdefault(key, row)
        canonical_date_counts[date_of(row)] += 1

    normalized_rows: list[dict[str, Any]] = []
    delta_key_counts: Counter[str] = Counter()

    for date_input in date_inputs:
        expected_date = str(date_input["run_date"])
        manifest_path = Path(date_input["manifest_path"])
        delta_jsonl = Path(date_input["underlying_path"])
        manifest = load_json(manifest_path)
        date_blockers: list[str] = []
        date_warnings: list[str] = []
        date_failures: list[dict[str, Any]] = []

        if manifest.get("is_ready") is not True:
            date_blockers.append("decoded_manifest_not_ready")

        date_blockers.extend(
            production_manifest_blockers(manifest)
        )

        manifest_date = str(manifest.get("export_date") or "")[:10]
        if manifest_date != expected_date:
            date_blockers.append("decoded_manifest_date_mismatch")

        source_request_id = str(
            manifest.get("object_store_base_key") or ""
        ).strip()
        if not source_request_id:
            date_blockers.append("object_store_base_key_missing")

        source_result_dir = str(manifest_path.parent.resolve())
        date_rows: list[dict[str, Any]] = []
        date_key_counts: Counter[str] = Counter()

        for line_number, row in iter_jsonl(delta_jsonl):
            try:
                normalized = normalize_price_row(
                    row=row,
                    field_order=field_order,
                    expected_date=expected_date,
                    source_request_id=source_request_id,
                    source_result_dir=source_result_dir,
                )
                date_rows.append(normalized)
                normalized_rows.append(normalized)
                key = price_key(normalized)
                date_key_counts[key] += 1
                delta_key_counts[key] += 1
            except Exception as error:
                failure = {
                    "run_date": expected_date,
                    "source_line_number": line_number,
                    "error_type": type(error).__name__,
                    "error": str(error),
                    "row": row,
                }
                date_failures.append(failure)
                failures.append(failure)

        duplicate_date_keys = {
            key: count
            for key, count in sorted(date_key_counts.items())
            if count > 1
        }

        if date_failures:
            date_blockers.append("underlying_normalization_failures")
        if not date_rows:
            date_blockers.append("underlying_delta_empty")
        if duplicate_date_keys:
            date_blockers.append("underlying_duplicate_keys")

        delta_symbols = sorted({symbol_of(row) for row in date_rows})
        manifest_symbols = manifest_symbol_inventory(manifest)
        manifest_symbol_count = int(
            manifest.get(
                "symbol_count",
                len(manifest_symbols) if manifest_symbols else len(delta_symbols),
            )
        )
        missing_manifest_symbols = sorted(set(manifest_symbols) - set(delta_symbols))
        unexpected_delta_symbols = sorted(set(delta_symbols) - set(manifest_symbols))

        if not manifest_symbols:
            date_blockers.append("manifest_symbol_inventory_missing")
        elif len(manifest_symbols) != manifest_symbol_count:
            date_blockers.append("manifest_symbol_inventory_count_mismatch")

        if len(delta_symbols) < manifest_symbol_count:
            date_blockers.append("underlying_symbol_count_less_than_manifest")
        elif len(delta_symbols) > manifest_symbol_count:
            date_blockers.append("underlying_symbol_count_greater_than_manifest")

        if missing_manifest_symbols:
            date_blockers.append("underlying_symbols_missing_from_delta")
        if unexpected_delta_symbols:
            date_blockers.append("underlying_symbols_not_in_manifest")

        manifest_underlying_count = manifest.get("underlying_eod_price_row_count")
        if manifest_underlying_count is not None and int(manifest_underlying_count) != len(date_rows):
            date_blockers.append("manifest_underlying_row_count_mismatch")

        if any(row_date > expected_date for row_date in canonical_date_counts):
            date_warnings.append("canonical_contains_later_rows")

        per_date[expected_date] = {
            "is_ready": not date_blockers,
            "blocker_count": len(date_blockers),
            "blockers": date_blockers,
            "warning_count": len(date_warnings),
            "warnings": date_warnings,
            "normalized_row_count": len(date_rows),
            "symbol_count": len(delta_symbols),
            "manifest_symbol_count": manifest_symbol_count,
            "missing_manifest_symbols": missing_manifest_symbols,
            "unexpected_delta_symbols": unexpected_delta_symbols,
            "failure_count": len(date_failures),
            "source_request_id": source_request_id,
            "source_result_dir": source_result_dir,
        }

        blockers.extend(
            f"{expected_date}:{value}"
            for value in date_blockers
        )
        warnings.extend(
            f"{expected_date}:{value}"
            for value in date_warnings
        )

    duplicate_delta_keys = {
        key: count
        for key, count in sorted(delta_key_counts.items())
        if count > 1
    }
    absent_keys: list[str] = []
    present_once_keys: list[str] = []
    duplicate_collision_keys: list[str] = []
    value_mismatches: list[dict[str, Any]] = []

    for row in normalized_rows:
        key = price_key(row)
        canonical_count = canonical_key_counts.get(key, 0)

        if canonical_count == 0:
            absent_keys.append(key)
            continue
        if canonical_count > 1:
            duplicate_collision_keys.append(key)
            continue

        existing = canonical_rows_by_key[key]
        mismatches: dict[str, Any] = {}

        for field in ("open", "high", "low", "close", "volume"):
            if not values_equal(row.get(field), existing.get(field)):
                mismatches[field] = {
                    "delta": row.get(field),
                    "canonical": existing.get(field),
                }

        if mismatches:
            value_mismatches.append({"key": key, "fields": mismatches})
        else:
            present_once_keys.append(key)

    if duplicate_delta_keys:
        blockers.append("batch_underlying_duplicate_keys")
    if duplicate_collision_keys:
        blockers.append("underlying_canonical_duplicate_collisions")
    if value_mismatches:
        blockers.append("underlying_ohlcv_mismatches")
    if absent_keys and present_once_keys:
        warnings.append(
            "underlying_partial_existing_state_reusing_matching_rows"
        )

    collision_state = None

    if not blockers:
        if absent_keys and not present_once_keys:
            collision_state = "all_delta_keys_absent"
        elif present_once_keys and not absent_keys:
            collision_state = "all_delta_keys_present_once"
        elif absent_keys and present_once_keys:
            collision_state = "partial_existing_matching"
        else:
            blockers.append("underlying_collision_state_unresolved")

    combined_delta_path = output_dir / "signalforge_market_price_batch_delta.jsonl"
    write_jsonl(combined_delta_path, normalized_rows)
    candidate_path = output_dir / "signalforge_market_price_batch_candidate.json"
    candidate_sha256 = None
    candidate_row_count = None
    candidate_size_bytes = None

    if not blockers and absent_keys:
        absent_key_set = set(absent_keys)

        missing_rows = [
            row
            for row in normalized_rows
            if price_key(row) in absent_key_set
        ]

        if len(missing_rows) != len(absent_key_set):
            blockers.append(
                "underlying_missing_row_selection_mismatch"
            )
        else:
            candidate_rows = list(price_rows) + missing_rows
            candidate_rows.sort(
                key=lambda row: (
                    date_of(row),
                    symbol_of(row),
                )
            )

            candidate = dict(canonical)
            candidate["price_rows"] = candidate_rows
            candidate["row_count"] = len(candidate_rows)

            write_json_atomic(
                candidate_path,
                candidate,
            )

            candidate_sha256 = sha256_path(
                candidate_path
            )

            candidate_row_count = len(
                candidate_rows
            )

            candidate_size_bytes = (
                candidate_path.stat().st_size
            )

    reject_path = output_dir / "signalforge_market_price_batch_rejects.jsonl"
    write_jsonl(reject_path, failures)

    if blockers:
        readiness_state = "market_price_batch_preflight_failed"
    elif collision_state == "all_delta_keys_present_once":
        readiness_state = "already_applied_ready"
    else:
        readiness_state = "ready_to_promote"

    canonical_sha256 = sha256_path(canonical_json)
    delta_sha256 = sha256_path(combined_delta_path)
    promotion_id = (
        "market-price-batch-"
        + canonical_sha256[:12]
        + "-"
        + delta_sha256[:12]
    )
    report_path = output_dir / "signalforge_market_price_batch_preflight.json"
    report = {
        "adapter_type": "signalforge_market_price_batch_preflight",
        "artifact_type": "signalforge_market_price_batch_preflight",
        "is_ready": not blockers,
        "readiness_state": readiness_state,
        "promotion_id": promotion_id,
        "run_dates": [str(item["run_date"]) for item in date_inputs],
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "per_date": per_date,
        "canonical": {
            "path": str(canonical_json.resolve()),
            "sha256": canonical_sha256,
            "size_bytes": canonical_json.stat().st_size,
            "row_count": len(price_rows),
        },
        "append_delta": {
            "path": str(combined_delta_path.resolve()),
            "sha256": delta_sha256,
            "normalized_row_count": len(normalized_rows),
            "unique_key_count": len(delta_key_counts),
            "duplicate_key_count": len(duplicate_delta_keys),
            "absent_key_count": len(absent_keys),
            "present_once_key_count": len(present_once_keys),
            "failure_count": len(failures),
        },
        "collision_state": {
            "state": collision_state,
            "duplicate_collision_count": len(duplicate_collision_keys),
            "ohlcv_mismatch_count": len(value_mismatches),
        },
        "candidate": {
            "path": str(candidate_path.resolve()) if candidate_path.exists() else None,
            "sha256": candidate_sha256,
            "row_count": candidate_row_count,
            "size_bytes": candidate_size_bytes,
        },
        "predicted_post_promotion": {
            "row_count": candidate_row_count if candidate_row_count is not None else len(price_rows),
        },
        "reject_path": str(reject_path.resolve()),
        "report_path": str(report_path.resolve()),
        "policy_guards": {
            "canonical_loaded_once": True,
            "canonical_mutation": False,
            "all_dates_validated_before_promotion": True,
            "candidate_created_separately": candidate_path.exists(),
        },
    }
    write_json_atomic(report_path, report)
    return report


def concatenate_jsonl(
    *,
    paths: list[Path],
    output_path: Path,
) -> dict[str, Any]:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    row_count = 0

    with output_path.open("wb") as output_handle:
        for path in paths:
            with path.open("rb") as input_handle:
                while True:
                    chunk = input_handle.read(8 * 1024 * 1024)
                    if not chunk:
                        break
                    row_count += chunk.count(b"\n")
                    output_handle.write(chunk)

            if output_handle.tell() > 0:
                output_handle.flush()

        output_handle.flush()
        os.fsync(output_handle.fileno())

    if output_path.stat().st_size > 0:
        with output_path.open("rb") as handle:
            handle.seek(-1, os.SEEK_END)
            if handle.read(1) != b"\n":
                raise RuntimeError("Combined option delta does not end with a newline.")

    return {
        "path": str(output_path.resolve()),
        "row_count": row_count,
        "size_bytes": output_path.stat().st_size,
        "sha256": sha256_path(output_path),
    }


def check_local_capacity(*, estimated_delta_bytes: int) -> dict[str, Any]:
    usage = shutil.disk_usage(DEFAULT_CANONICAL_OPTIONS.parent)
    required = max(MIN_FREE_DISK_BYTES, estimated_delta_bytes * 4)

    if usage.free < required:
        raise RuntimeError(
            "Insufficient free disk space for guarded batch ingestion. "
            f"required_at_least={required}, available={usage.free}."
        )

    return {
        "free_bytes": usage.free,
        "required_free_bytes": required,
        "minimum_free_bytes_policy": MIN_FREE_DISK_BYTES,
    }


def write_daily_prepare_reports(
    *,
    run_dates: list[str],
    date_results: dict[str, dict[str, Any]],
    option_preflight: dict[str, Any],
    market_preflight: dict[str, Any],
    batch_report_path: Path,
) -> dict[str, str]:
    report_paths: dict[str, str] = {}

    for run_date in run_dates:
        result = date_results[run_date]
        date_market = market_preflight.get("per_date", {}).get(run_date, {})
        blockers = list(result.get("blockers", []))

        if option_preflight.get("is_ready") is not True:
            blockers.append("options:batch_preflight_not_ready")
        if date_market.get("is_ready") is not True:
            blockers.extend(
                "market_price:" + value
                for value in date_market.get("blockers", [])
            )
        if market_preflight.get("is_ready") is not True:
            blockers.append("market_price:batch_preflight_not_ready")

        run_dir = DEFAULT_OUTPUT_ROOT / run_date.replace("-", "")
        report_path = run_dir / "signalforge_daily_eod_refresh_report.json"
        report = {
            "adapter_type": "signalforge_daily_eod_batch_prepare",
            "artifact_type": "signalforge_daily_eod_refresh_report",
            "is_ready": not blockers,
            "readiness_state": (
                "daily_eod_refresh_ready_to_promote"
                if not blockers
                else "daily_eod_refresh_prepare_failed"
            ),
            "run_date": run_date,
            "date_key": run_date.replace("-", ""),
            "blocker_count": len(blockers),
            "blockers": blockers,
            "warning_count": len(date_market.get("warnings", [])),
            "warnings": date_market.get("warnings", []),
            "paths": {
                "run_dir": str(run_dir.resolve()),
                "report": str(report_path.resolve()),
                "batch_report": str(batch_report_path.resolve()),
            },
            "decode": result.get("decode"),
            "options": {
                "stage": result.get("option_stage"),
                "preflight": {
                    "shared_batch_preflight": True,
                    "readiness_state": option_preflight.get("readiness_state"),
                    "report_path": option_preflight.get("report_path"),
                },
            },
            "market_price": {
                "preflight": {
                    "shared_batch_preflight": True,
                    "readiness_state": market_preflight.get("readiness_state"),
                    "report_path": market_preflight.get("report_path"),
                    "per_date": date_market,
                }
            },
            "component_states": {
                "options": option_preflight.get("readiness_state"),
                "market_price": market_preflight.get("readiness_state"),
            },
            "policy_guards": {
                "canonical_mutation": False,
                "prepare_only": True,
                "shared_option_canonical_scan": True,
                "shared_market_price_canonical_scan": True,
            },
        }
        write_json_atomic(report_path, report)
        report_paths[run_date] = str(report_path.resolve())

    return report_paths


def prepare_batch(
    *,
    batch_id: str,
    run_dates: list[str],
    exports: dict[str, Path],
) -> dict[str, Any]:
    from signalforge.data.daily_eod_option_date_replace import (
        build_date_replace_preflight,
        resolve_structural_surface_repair_context,
    )
    from signalforge.data.daily_eod_refresh_cli import (
        build_option_delta,
        decode_export,
        run_option_preflight,
    )

    batch_dir = BATCH_EXPORT_ROOT / batch_id
    staging_dir = batch_dir / "staging"
    preflight_dir = batch_dir / "preflight"
    repair_context = resolve_structural_surface_repair_context(
        queue_path=QUEUE_PATH,
        run_dates=run_dates,
    )

    for path in (staging_dir, preflight_dir):
        if path.exists():
            shutil.rmtree(path)
        path.mkdir(parents=True, exist_ok=True)

    date_results: dict[str, dict[str, Any]] = {}
    option_delta_paths: list[Path] = []
    date_inputs: list[dict[str, Any]] = []
    blockers: list[str] = []
    total_option_rows = 0
    total_option_bytes = 0

    for run_date in run_dates:
        run_dir = DEFAULT_OUTPUT_ROOT / run_date.replace("-", "")
        run_dir.mkdir(parents=True, exist_ok=True)
        decode_dir = run_dir / "decoded"
        option_stage_dir = run_dir / "staging" / "options"
        decoded = decode_export(
            chunk_export=exports[run_date],
            decode_dir=decode_dir,
            expected_date=run_date,
        )
        date_blockers: list[str] = []

        if decoded.get("is_ready") is not True:
            date_blockers.extend(
                "decode:" + value
                for value in decoded.get("blockers", [])
            )

        option_source = Path(decoded["required_files"]["option_quotes"])
        option_stage = build_option_delta(
            source_jsonl=option_source,
            canonical_jsonl=DEFAULT_CANONICAL_OPTIONS,
            expected_date=run_date,
            output_dir=option_stage_dir,
        )

        if option_stage.get("is_ready") is not True:
            date_blockers.extend(
                "options:" + value
                for value in option_stage.get("blockers", [])
            )

        option_path = Path(option_stage["output_path"])
        option_delta_paths.append(option_path)
        total_option_rows += int(option_stage.get("output_row_count") or 0)
        total_option_bytes += option_path.stat().st_size
        date_inputs.append(
            {
                "run_date": run_date,
                "manifest_path": decoded["manifest_path"],
                "underlying_path": decoded["required_files"]["underlying"],
            }
        )
        date_results[run_date] = {
            "decode": decoded,
            "option_stage": option_stage,
            "blockers": date_blockers,
        }
        blockers.extend(f"{run_date}:{value}" for value in date_blockers)

    if total_option_rows > MAX_DECODED_OPTION_ROWS:
        blockers.append("batch_option_row_limit_exceeded")
    if total_option_bytes > MAX_DECODED_OPTION_BYTES:
        blockers.append("batch_option_byte_limit_exceeded")

    capacity = check_local_capacity(estimated_delta_bytes=total_option_bytes)
    combined_option_path = (
        staging_dir
        / "options"
        / "signalforge_option_contract_execution_features_v21_batch_delta.jsonl"
    )
    combined_option = concatenate_jsonl(
        paths=option_delta_paths,
        output_path=combined_option_path,
    )

    if combined_option["row_count"] != total_option_rows:
        blockers.append("combined_option_row_count_mismatch")

    if blockers:
        option_preflight = {
            "is_ready": False,
            "readiness_state": "skipped_batch_input_blocked",
            "blockers": list(blockers),
            "report_path": None,
        }
    else:
        append_preflight = run_option_preflight(
            canonical_jsonl=DEFAULT_CANONICAL_OPTIONS,
            delta_jsonl=combined_option_path,
            output_dir=preflight_dir / "options",
        )
        option_preflight = append_preflight

        if (
            append_preflight.get("is_ready") is not True
            and repair_context is not None
        ):
            option_preflight = build_date_replace_preflight(
                append_preflight=append_preflight,
                canonical_jsonl=DEFAULT_CANONICAL_OPTIONS,
                delta_jsonl=combined_option_path,
                target_date=str(repair_context["target_date"]),
                repair_context=repair_context,
                output_dir=preflight_dir / "options_date_replace",
            )

        if option_preflight.get("is_ready") is not True:
            blockers.append("options:batch_preflight_not_ready")

    market_preflight = batch_market_price_preflight(
        canonical_json=DEFAULT_CANONICAL_MARKET_PRICE,
        date_inputs=date_inputs,
        output_dir=preflight_dir / "market_price",
    )

    if market_preflight.get("is_ready") is not True:
        blockers.append("market_price:batch_preflight_not_ready")

    report_path = batch_dir / "signalforge_daily_eod_batch_prepare_report.json"
    report = {
        "adapter_type": "signalforge_daily_eod_batch_prepare",
        "artifact_type": "signalforge_daily_eod_batch_prepare_report",
        "is_ready": not blockers,
        "readiness_state": (
            "daily_eod_batch_ready_to_promote"
            if not blockers
            else "daily_eod_batch_prepare_failed"
        ),
        "batch_id": batch_id,
        "run_dates": run_dates,
        "batch_size": len(run_dates),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "capacity": capacity,
        "limits": {
            "maximum_trading_dates": MAX_BATCH_SIZE,
            "maximum_decoded_option_rows": MAX_DECODED_OPTION_ROWS,
            "maximum_decoded_option_bytes": MAX_DECODED_OPTION_BYTES,
            "minimum_free_disk_bytes": MIN_FREE_DISK_BYTES,
        },
        "combined_option_delta": combined_option,
        "option_repair_context": repair_context,
        "options": {"preflight": option_preflight},
        "market_price": {"preflight": market_preflight},
        "date_results": date_results,
        "report_path": str(report_path.resolve()),
        "policy_guards": {
            "all_dates_decoded_before_promotion": True,
            "option_canonical_scan_count": 1,
            "market_price_canonical_scan_count": 1,
            "canonical_mutation": False,
        },
    }
    write_json_atomic(report_path, report)
    daily_reports = write_daily_prepare_reports(
        run_dates=run_dates,
        date_results=date_results,
        option_preflight=option_preflight,
        market_preflight=market_preflight,
        batch_report_path=report_path,
    )
    report["daily_report_paths"] = daily_reports
    write_json_atomic(report_path, report)

    print("\n--- SignalForge optimized batch prepare ---")
    print(
        json.dumps(
            {
                "is_ready": report["is_ready"],
                "readiness_state": report["readiness_state"],
                "batch_id": batch_id,
                "run_dates": run_dates,
                "option_delta_rows": combined_option["row_count"],
                "option_delta_bytes": combined_option["size_bytes"],
                "option_state": option_preflight.get("readiness_state"),
                "market_price_state": market_preflight.get("readiness_state"),
                "option_canonical_scans": 1,
                "market_price_canonical_scans": 1,
                "report": str(report_path.resolve()),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return report


def rollback_market_price(promotion: dict[str, Any]) -> dict[str, Any]:
    if promotion.get("promotion_action") != "atomic_replace":
        return {
            "performed": False,
            "reason": "market_price_was_not_mutated",
        }

    canonical_path = Path(str(promotion["canonical_path"]))
    rollback_path = Path(str(promotion["rollback_hardlink"]))
    expected_sha256 = str(promotion["pre_sha256"])

    if not rollback_path.exists():
        raise RuntimeError("Market-price rollback hardlink is missing.")

    if sha256_path(rollback_path) != expected_sha256:
        raise RuntimeError("Market-price rollback hardlink SHA-256 mismatch.")

    temporary = canonical_path.with_name(
        canonical_path.name + ".batch-rollback.tmp"
    )

    if temporary.exists():
        temporary.unlink()

    with rollback_path.open("rb") as source, temporary.open("wb") as target:
        shutil.copyfileobj(source, target, length=8 * 1024 * 1024)
        target.flush()
        os.fsync(target.fileno())

    os.replace(temporary, canonical_path)

    if sha256_path(canonical_path) != expected_sha256:
        raise RuntimeError("Market-price rollback verification failed.")

    return {
        "performed": True,
        "canonical_path": str(canonical_path),
        "restored_sha256": expected_sha256,
    }


def promote_batch(*, batch_report: dict[str, Any]) -> dict[str, Any]:
    from signalforge.data.daily_eod_option_date_replace import (
        promote_date_replace,
        rollback_date_replace,
    )
    from signalforge.data.daily_eod_refresh_cli import (
        promote_market_price,
        run_option_preflight,
    )

    if batch_report.get("is_ready") is not True:
        raise RuntimeError("Batch prepare report is not ready for promotion.")

    batch_id = str(batch_report["batch_id"])
    run_dates = [str(item) for item in batch_report["run_dates"]]
    batch_dir = BATCH_EXPORT_ROOT / batch_id
    promotion_dir = batch_dir / "promotion"

    if promotion_dir.exists():
        shutil.rmtree(promotion_dir)
    promotion_dir.mkdir(parents=True, exist_ok=True)

    option_preflight = batch_report["options"]["preflight"]
    market_preflight = batch_report["market_price"]["preflight"]
    market_promotion = promote_market_price(
        preflight=market_preflight,
        output_dir=promotion_dir / "market_price",
    )
    market_postverify = batch_market_price_preflight(
        canonical_json=DEFAULT_CANONICAL_MARKET_PRICE,
        date_inputs=[
            {
                "run_date": run_date,
                "manifest_path": batch_report["date_results"][run_date]["decode"]["manifest_path"],
                "underlying_path": batch_report["date_results"][run_date]["decode"]["required_files"]["underlying"],
            }
            for run_date in run_dates
        ],
        output_dir=promotion_dir / "market_price_postverify",
    )

    if (
        market_postverify.get("is_ready") is not True
        or market_postverify.get("readiness_state") != "already_applied_ready"
    ):
        rollback_market_price(market_promotion)
        raise RuntimeError("Batch market-price post-promotion verification failed.")

    option_state = str(option_preflight.get("readiness_state") or "")
    option_promotion: dict[str, Any] = {}

    try:
        if option_state == "ready_to_promote":
            result = run_command(
                [
                    sys.executable,
                    "-m",
                    "signalforge.data.canonical_jsonl_atomic_append_cli",
                    "promote",
                    "--preflight-report",
                    str(option_preflight["report_path"]),
                    "--output-dir",
                    str(promotion_dir / "options"),
                ]
            )

            if result.returncode != 0:
                raise RuntimeError("Batch option promotion failed.")

            option_promotion = {
                "promotion_action": "atomic_append",
                "exit_code": result.returncode,
            }
        elif option_state == "ready_to_replace_date":
            option_promotion = promote_date_replace(
                preflight=option_preflight,
                output_dir=promotion_dir / "options_date_replace",
            )
        elif option_state == "already_applied_ready":
            option_promotion = {
                "promotion_action": "skipped_already_applied",
                "exit_code": 0,
            }
        else:
            raise RuntimeError(
                f"Batch option preflight is not promotable: {option_state}."
            )

        option_postverify = run_option_preflight(
            canonical_jsonl=DEFAULT_CANONICAL_OPTIONS,
            delta_jsonl=Path(batch_report["combined_option_delta"]["path"]),
            output_dir=promotion_dir / "options_postverify",
        )

        if (
            option_postverify.get("is_ready") is not True
            or option_postverify.get("readiness_state") != "already_applied_ready"
        ):
            raise RuntimeError("Batch option post-promotion verification failed.")

    except Exception:
        option_rollback_result = rollback_date_replace(option_promotion)
        rollback_result = rollback_market_price(market_promotion)
        recovery_path = batch_dir / "signalforge_daily_eod_batch_recovery_required.json"
        write_json_atomic(
            recovery_path,
            {
                "artifact_type": "signalforge_daily_eod_batch_recovery_required",
                "batch_id": batch_id,
                "run_dates": run_dates,
                "option_date_replace_rollback": option_rollback_result,
                "market_price_rollback": rollback_result,
                "note": (
                    "Retry is safe. Option preflight will detect whether the "
                    "combined option delta was already applied."
                ),
            },
        )
        raise

    closure_path = batch_dir / "signalforge_daily_eod_batch_closure.json"
    daily_closures: dict[str, str] = {}

    for run_date in run_dates:
        run_dir = DEFAULT_OUTPUT_ROOT / run_date.replace("-", "")
        daily_closure_path = run_dir / "signalforge_daily_eod_refresh_closure.json"
        daily_closure = {
            "adapter_type": "signalforge_daily_eod_batch_promotion",
            "artifact_type": "signalforge_daily_eod_refresh_closure",
            "is_ready": True,
            "readiness_state": "daily_eod_refresh_promoted_and_verified",
            "run_date": run_date,
            "batch_id": batch_id,
            "batch_size": len(run_dates),
            "option_promotion": option_promotion,
            "option_postverify": {
                "shared_batch_postverify": True,
                "readiness_state": option_postverify.get("readiness_state"),
                "report_path": option_postverify.get("report_path"),
            },
            "market_price_promotion": market_promotion,
            "market_price_postverify": {
                "shared_batch_postverify": True,
                "readiness_state": market_postverify.get("readiness_state"),
                "report_path": market_postverify.get("report_path"),
                "per_date": market_postverify.get("per_date", {}).get(run_date),
            },
            "batch_closure": str(closure_path.resolve()),
            "closure_path": str(daily_closure_path.resolve()),
            "policy_guards": {
                "option_delta_present_once": True,
                "market_price_delta_present_once": True,
                "shared_option_promotion": True,
                "shared_market_price_promotion": True,
            },
        }
        write_json_atomic(daily_closure_path, daily_closure)
        daily_closures[run_date] = str(daily_closure_path.resolve())

    closure = {
        "adapter_type": "signalforge_daily_eod_batch_promotion",
        "artifact_type": "signalforge_daily_eod_batch_closure",
        "is_ready": True,
        "readiness_state": "daily_eod_batch_promoted_and_verified",
        "batch_id": batch_id,
        "run_dates": run_dates,
        "batch_size": len(run_dates),
        "option_promotion": option_promotion,
        "option_postverify": option_postverify,
        "market_price_promotion": market_promotion,
        "market_price_postverify": market_postverify,
        "daily_closures": daily_closures,
        "closure_path": str(closure_path.resolve()),
        "performance_policy": {
            "option_canonical_scan_count_prepare": 1,
            "option_canonical_scan_count_postverify": 1,
            "market_price_canonical_load_count_prepare": 1,
            "market_price_canonical_load_count_postverify": 1,
        },
    }
    write_json_atomic(closure_path, closure)

    last_date = run_dates[-1]
    write_json_atomic(
        DEFAULT_POINTER,
        {
            "adapter_type": "signalforge_daily_eod_refresh_latest_pointer",
            "artifact_type": "signalforge_daily_eod_refresh_latest_pointer",
            "state": "promoted_and_verified",
            "run_date": last_date,
            "date_key": last_date.replace("-", ""),
            "run_report": batch_report["daily_report_paths"][last_date],
            "closure": daily_closures[last_date],
            "prepare_is_ready": True,
            "promotion_is_ready": True,
            "prepare_readiness_state": "daily_eod_refresh_ready_to_promote",
            "promotion_readiness_state": "daily_eod_refresh_promoted_and_verified",
            "component_states": {
                "options": "already_applied_ready",
                "market_price": "already_applied_ready",
            },
            "batch_id": batch_id,
            "batch_run_dates": run_dates,
        },
    )

    print("\n--- SignalForge optimized batch promotion ---")
    print(
        json.dumps(
            {
                "is_ready": True,
                "readiness_state": closure["readiness_state"],
                "batch_id": batch_id,
                "run_dates": run_dates,
                "option_promotion_action": option_promotion["promotion_action"],
                "option_postverify_state": option_postverify["readiness_state"],
                "market_price_promotion_action": market_promotion["promotion_action"],
                "market_price_postverify_state": market_postverify["readiness_state"],
                "closure": str(closure_path.resolve()),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return closure


def ingest_current_batch(
    *,
    clipboard_path: Path,
    batch_size: int | None,
) -> dict[str, Any]:
    queue = load_queue(batch_size=batch_size)
    current_batch = queue.get("current_batch")

    if not isinstance(current_batch, dict):
        raise RuntimeError("No generated batch is waiting for ingest.")

    expected_dates = current_batch_dates(queue)

    if not expected_dates:
        raise RuntimeError("The current batch contains no run dates.")

    if current_batch.get("state") not in {
        "research_script_ready",
        "backtest_research_ready",
        "ingest_failed",
        "recovery_required",
    }:
        raise RuntimeError(
            "The current batch is not ready for ingest. "
            f"state={current_batch.get('state')!r}."
        )

    batch_id = str(current_batch["batch_id"])
    exports = prepare_export_map(
        clipboard_path=clipboard_path.resolve(),
        expected_dates=expected_dates,
        batch_id=batch_id,
    )
    entries_by_date = {
        str(entry["run_date"]): entry
        for entry in queue["sessions"]
    }
    current_batch["state"] = "preparing"
    current_batch["clipboard_export"] = str(clipboard_path.resolve())
    current_batch["ingest_started_at_utc"] = utc_now()
    current_batch["last_error"] = None

    for run_date in expected_dates:
        entry = entries_by_date[run_date]
        entry["attempts"] = int(entry.get("attempts") or 0) + 1
        entry["prepare_started_at_utc"] = utc_now()
        entry["state"] = "preparing_batch"
        entry["last_error"] = None

    save_queue(queue)

    try:
        batch_report = prepare_batch(
            batch_id=batch_id,
            run_dates=expected_dates,
            exports=exports,
        )

        if batch_report.get("is_ready") is not True:
            raise RuntimeError(
                "Optimized batch prepare did not reach ready state."
            )

        current_batch["state"] = "prepared_locally"
        current_batch["batch_report"] = batch_report["report_path"]

        for run_date in expected_dates:
            entries_by_date[run_date]["state"] = "prepared_locally"

        save_queue(queue)
        current_batch["state"] = "promoting"
        save_queue(queue)
        closure = promote_batch(batch_report=batch_report)

    except Exception as error:
        current_batch["state"] = "ingest_failed"
        current_batch["last_error"] = f"{type(error).__name__}: {error}"

        for run_date in expected_dates:
            entry = entries_by_date[run_date]
            if entry.get("state") != "promoted_and_verified":
                entry["state"] = "prepare_failed"
                entry["last_error"] = current_batch["last_error"]

        save_queue(queue)
        raise

    completed_at = utc_now()

    for run_date in expected_dates:
        entry = entries_by_date[run_date]
        entry["state"] = "promoted_and_verified"
        entry["promoted_at_utc"] = completed_at
        entry["closure"] = closure["daily_closures"][run_date]
        entry["last_error"] = None

    current_batch["state"] = "promoted_and_verified"
    current_batch["completed_at_utc"] = completed_at
    current_batch["closure"] = closure["closure_path"]
    current_batch["last_error"] = None
    queue.setdefault("batch_history", []).append(dict(current_batch))
    queue["current_batch"] = None
    queue["state"] = (
        "backfill_complete"
        if not active_entries(queue)
        else "active"
    )
    save_queue(queue)
    return queue


def retry_current_batch(*, batch_size: int | None) -> dict[str, Any]:
    queue = load_queue(batch_size=batch_size)
    current_batch = queue.get("current_batch")

    if not isinstance(current_batch, dict):
        raise RuntimeError("No current batch exists to retry.")

    dates = [
        run_date
        for run_date in current_batch_dates(queue)
        if any(
            str(entry["run_date"]) == run_date
            and entry.get("state") != "promoted_and_verified"
            for entry in queue["sessions"]
        )
    ]

    if not dates:
        raise RuntimeError("The current batch has no unpromoted dates to retry.")

    clear_replaceable_current_batch(queue)
    return generate_batch(
        queue,
        explicit_dates=dates,
        replace_current=False,
    )


def status_payload(queue: dict[str, Any]) -> dict[str, Any]:
    states = Counter(str(entry.get("state")) for entry in queue["sessions"])
    completed_count = states.get("promoted_and_verified", 0)
    remaining_count = len(queue["sessions"]) - completed_count
    pending = active_entries(queue)
    current_batch = queue.get("current_batch")

    return {
        "artifact_type": "signalforge_daily_eod_backfill_status",
        "state": queue.get("state"),
        "start_date": queue.get("start_date"),
        "end_date": queue.get("end_date"),
        "configured_batch_size": queue.get("batch_size"),
        "maximum_batch_size": MAX_BATCH_SIZE,
        "session_count": len(queue["sessions"]),
        "completed_count": completed_count,
        "remaining_count": remaining_count,
        "next_run_date": pending[0].get("run_date") if pending else None,
        "state_counts": dict(sorted(states.items())),
        "current_batch": current_batch,
        "batch_history_count": len(queue.get("batch_history", [])),
        "production_export_contract": {
            "schema_version": PRODUCTION_EXPORT_SCHEMA_VERSION,
            "acquisition_profile_version": (
                PRODUCTION_ACQUISITION_PROFILE_VERSION
            ),
            "underlying_resolution": PRODUCTION_UNDERLYING_RESOLUTION,
            "option_chain_resolution": PRODUCTION_OPTION_CHAIN_RESOLUTION,
            "exact_quote_window": PRODUCTION_EXACT_QUOTE_WINDOW,
        },
        "local_ingestion_policy": {
            "option_canonical_scans_per_batch": 2,
            "market_price_canonical_loads_per_batch": 2,
            "maximum_decoded_option_rows": MAX_DECODED_OPTION_ROWS,
            "maximum_decoded_option_bytes": MAX_DECODED_OPTION_BYTES,
        },
        "queue": str(QUEUE_PATH.resolve()),
        "updated_at_utc": queue.get("updated_at_utc"),
    }


def print_status(queue: dict[str, Any]) -> None:
    print("\n--- daily EOD optimized multi-date backfill status ---")
    print(json.dumps(status_payload(queue), indent=2, sort_keys=True, default=str))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Manage single-date QuantConnect backtest-to-Research EOD packages "
            "with guarded local canonical promotion and daily closure."
        )
    )
    parser.add_argument(
        "action",
        choices=("init", "generate", "next", "ingest", "retry", "status"),
    )
    parser.add_argument("--start-date")
    parser.add_argument("--end-date")
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument("--exclude-date", action="append", default=[])
    parser.add_argument("--date", action="append", dest="dates", default=[])
    parser.add_argument("--through-date")
    parser.add_argument("--trading-days", type=int)
    parser.add_argument("--clipboard-file", type=Path)
    parser.add_argument("--force", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    batch_size = args.batch_size

    if batch_size is not None and not 1 <= batch_size <= MAX_BATCH_SIZE:
        raise RuntimeError(
            f"--batch-size must be between 1 and {MAX_BATCH_SIZE}."
        )

    if args.action == "init":
        if not args.start_date or not args.end_date:
            raise RuntimeError("init requires --start-date and --end-date.")

        queue = initialize_queue(
            start_date=args.start_date,
            end_date=args.end_date,
            batch_size=batch_size or DEFAULT_BATCH_SIZE,
            excluded_dates=args.exclude_date,
            force=args.force,
        )
        print_status(queue)
        return 0

    if args.action == "status":
        queue = load_queue(batch_size=batch_size)
        print_status(queue)
        return 0

    if args.action in {"generate", "next"}:
        queue = load_queue(batch_size=batch_size)
        queue = generate_batch(
            queue,
            explicit_dates=args.dates or None,
            through_date=args.through_date,
            trading_days=args.trading_days,
            replace_current=isinstance(queue.get("current_batch"), dict),
        )
        print_status(queue)
        return 0

    if args.action == "retry":
        queue = retry_current_batch(batch_size=batch_size)
        print_status(queue)
        return 0

    if args.clipboard_file is None:
        raise RuntimeError("ingest requires --clipboard-file.")
    if not args.clipboard_file.exists():
        raise FileNotFoundError(args.clipboard_file)

    queue = ingest_current_batch(
        clipboard_path=args.clipboard_file,
        batch_size=batch_size,
    )
    print_status(queue)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
