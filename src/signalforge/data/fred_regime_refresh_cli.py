from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import pandas as pd

from signalforge.engines.regime.fred_pipeline import (
    build_signalforge_fred_regime_pipeline,
)


SCHEMA_VERSION = "signalforge_fred_regime_refresh.v1"
FRED_OBSERVATIONS_URL = (
    "https://api.stlouisfed.org/fred/series/observations"
)
DEFAULT_CANONICAL_ROOT = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/"
    "source_support/fred_regime"
)
DEFAULT_CONFIG_PATH = Path("config/regime_fred_series.yaml")
DEFAULT_ARTIFACT_ROOT = Path("artifacts/fred_regime_refresh")
DEFAULT_OVERLAP_DAYS = 10
VALUE_TOLERANCE = 1e-12

EXPLICIT_EXCLUSIONS = [
    "broker_api_calls",
    "order_routing",
    "order_submission",
    "fills",
    "live_execution",
    "slippage_modeling",
    "automatic_close_orders",
    "automatic_roll_orders",
    "automatic_defense_orders",
    "automatic_strategy_changes",
    "automatic_parameter_changes",
    "automatic_pause_actions",
]


@dataclass(frozen=True)
class SeriesMergeResult:
    series_id: str
    fetched_observation_count: int
    numeric_observation_count: int
    existing_row_count: int
    candidate_row_count: int
    exact_match_count: int
    new_observation_count: int
    revision_count: int
    first_fetched_date: str | None
    last_fetched_date: str | None
    first_candidate_date: str | None
    last_candidate_date: str | None
    revisions: tuple[dict[str, Any], ...]
    output_path: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "series_id": self.series_id,
            "fetched_observation_count": self.fetched_observation_count,
            "numeric_observation_count": self.numeric_observation_count,
            "existing_row_count": self.existing_row_count,
            "candidate_row_count": self.candidate_row_count,
            "exact_match_count": self.exact_match_count,
            "new_observation_count": self.new_observation_count,
            "revision_count": self.revision_count,
            "first_fetched_date": self.first_fetched_date,
            "last_fetched_date": self.last_fetched_date,
            "first_candidate_date": self.first_candidate_date,
            "last_candidate_date": self.last_candidate_date,
            "revisions": list(self.revisions),
            "output_path": self.output_path,
        }


def utc_now_text() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_iso_date(value: str, *, field_name: str) -> date:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as error:
        raise ValueError(
            f"{field_name} must use YYYY-MM-DD: {value!r}"
        ) from error


def sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def file_inventory(root: Path) -> list[dict[str, Any]]:
    if not root.exists():
        return []

    output: list[dict[str, Any]] = []
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        output.append(
            {
                "relative_path": path.relative_to(root).as_posix(),
                "size_bytes": path.stat().st_size,
                "sha256": sha256_path(path),
            }
        )
    return output


def inventory_digest(inventory: Sequence[Mapping[str, Any]]) -> str:
    payload = json.dumps(
        [dict(item) for item in inventory],
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def write_json_atomic(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=path.name + ".tmp.", dir=str(path.parent)
    )
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, indent=2, sort_keys=True, default=str)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            temp_path.unlink()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_dotenv_key(repo_root: Path, key_name: str) -> tuple[str, str]:
    existing = os.environ.get(key_name)
    if existing and existing.strip():
        return existing.strip(), "process_environment"

    dotenv_path = repo_root / ".env"
    if not dotenv_path.exists():
        raise RuntimeError(
            f"{key_name} is not present in the process environment and "
            f"the .env path does not exist: {dotenv_path}"
        )

    if dotenv_path.is_file():
        candidates = [dotenv_path]
    else:
        candidates = sorted(
            path for path in dotenv_path.rglob("*") if path.is_file()
        )

    pattern = re.compile(
        rf"^\s*(?:export\s+)?{re.escape(key_name)}\s*=\s*(.*?)\s*$"
    )

    for path in candidates:
        try:
            lines = path.read_text(
                encoding="utf-8-sig", errors="replace"
            ).splitlines()
        except OSError:
            continue

        for line in lines:
            match = pattern.match(line)
            if not match:
                continue
            value = match.group(1).strip()
            if (
                len(value) >= 2
                and value[0] == value[-1]
                and value[0] in {"'", '"'}
            ):
                value = value[1:-1]
            if value:
                os.environ[key_name] = value
                return value, str(path.resolve())

    raise RuntimeError(
        f"{key_name} was not found in any file under: {dotenv_path}"
    )


def load_series_ids(config_path: Path) -> list[str]:
    if not config_path.exists():
        raise FileNotFoundError(config_path)

    text = config_path.read_text(encoding="utf-8-sig")
    ids = []
    for match in re.finditer(
        r"^\s*-\s*([A-Z][A-Z0-9_]+)\s*(?:#.*)?$",
        text,
        flags=re.MULTILINE,
    ):
        ids.append(match.group(1).strip().upper())

    unique = sorted(set(ids))
    if not unique:
        raise RuntimeError(
            f"No FRED series IDs were found in config: {config_path}"
        )
    return unique


def fetch_fred_observations(
    *,
    api_key: str,
    series_id: str,
    start_date: date,
    end_date: date,
    timeout_seconds: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    query = urllib.parse.urlencode(
        {
            "series_id": series_id,
            "api_key": api_key,
            "file_type": "json",
            "observation_start": start_date.isoformat(),
            "observation_end": end_date.isoformat(),
            "sort_order": "asc",
            "limit": 100000,
        }
    )
    request = urllib.request.Request(
        FRED_OBSERVATIONS_URL + "?" + query,
        headers={
            "User-Agent": "SignalForge-FRED-Regime-Refresh/1.0",
            "Accept": "application/json",
        },
        method="GET",
    )

    try:
        with urllib.request.urlopen(
            request, timeout=timeout_seconds
        ) as response:
            raw = response.read()
    except urllib.error.HTTPError as error:
        raise RuntimeError(
            f"FRED request failed for {series_id}: HTTP {error.code}"
        ) from error
    except urllib.error.URLError as error:
        reason = type(error.reason).__name__
        raise RuntimeError(
            f"FRED request failed for {series_id}: {reason}"
        ) from error

    try:
        payload = json.loads(raw.decode("utf-8"))
    except Exception as error:
        raise RuntimeError(
            f"FRED response was not valid JSON for {series_id}: "
            f"{type(error).__name__}"
        ) from error

    if isinstance(payload, Mapping) and payload.get("error_code"):
        raise RuntimeError(
            f"FRED returned error {payload.get('error_code')} for {series_id}: "
            f"{payload.get('error_message')}"
        )

    observations = payload.get("observations") if isinstance(payload, Mapping) else None
    if not isinstance(observations, list):
        raise RuntimeError(
            f"FRED response for {series_id} does not contain observations."
        )

    numeric_rows: list[dict[str, Any]] = []
    for item in observations:
        if not isinstance(item, Mapping):
            continue
        date_text = str(item.get("date") or "")[:10]
        value_text = str(item.get("value") or "").strip()
        if not date_text or value_text in {"", "."}:
            continue
        try:
            numeric_value = float(value_text)
        except ValueError:
            continue
        if not math.isfinite(numeric_value):
            continue
        numeric_rows.append(
            {
                "date": date_text,
                "series_id": series_id,
                "value": numeric_value,
                "source": "fred",
                "realtime_start": item.get("realtime_start"),
                "realtime_end": item.get("realtime_end"),
            }
        )

    metadata = {
        "series_id": series_id,
        "response_observation_count": len(observations),
        "numeric_observation_count": len(numeric_rows),
        "realtime_start": payload.get("realtime_start")
        if isinstance(payload, Mapping)
        else None,
        "realtime_end": payload.get("realtime_end")
        if isinstance(payload, Mapping)
        else None,
        "observation_start": payload.get("observation_start")
        if isinstance(payload, Mapping)
        else None,
        "observation_end": payload.get("observation_end")
        if isinstance(payload, Mapping)
        else None,
    }
    return numeric_rows, metadata


def detect_column(columns: Iterable[Any], aliases: Sequence[str]) -> str | None:
    lookup = {str(column).strip().lower(): str(column) for column in columns}
    for alias in aliases:
        value = lookup.get(alias.lower())
        if value is not None:
            return value
    return None


def normalize_date_series(values: pd.Series) -> pd.Series:
    parsed = pd.to_datetime(values, errors="coerce")
    return parsed.dt.strftime("%Y-%m-%d")


def values_equal(left: float, right: float) -> bool:
    return math.isclose(
        float(left), float(right), rel_tol=VALUE_TOLERANCE, abs_tol=VALUE_TOLERANCE
    )


def merge_series_parquet(
    *,
    canonical_path: Path,
    candidate_path: Path,
    series_id: str,
    fetched_rows: Sequence[Mapping[str, Any]],
    allow_revisions: bool,
) -> SeriesMergeResult:
    if not canonical_path.exists():
        raise FileNotFoundError(canonical_path)

    frame = pd.read_parquet(canonical_path)
    original_columns = [str(column) for column in frame.columns]

    date_column = detect_column(
        original_columns,
        ("date", "observation_date", "timestamp", "index"),
    )
    value_column = detect_column(
        original_columns,
        ("value", "close", "level"),
    )
    series_column = detect_column(
        original_columns,
        ("series_id", "series", "symbol"),
    )
    source_column = detect_column(
        original_columns,
        ("source", "provider"),
    )

    if date_column is None or value_column is None:
        raise RuntimeError(
            f"Parquet schema for {series_id} must contain date and value columns. "
            f"Columns: {original_columns}"
        )

    working = frame.copy()
    working["__sf_date"] = normalize_date_series(working[date_column])
    working["__sf_value"] = pd.to_numeric(
        working[value_column], errors="coerce"
    )
    working = working[
        working["__sf_date"].notna() & working["__sf_value"].notna()
    ].copy()
    working = working.sort_values("__sf_date")
    working = working.drop_duplicates("__sf_date", keep="last")

    existing_by_date = {
        str(row["__sf_date"]): float(row["__sf_value"])
        for _, row in working.iterrows()
    }

    fetched_by_date = {
        str(row["date"]): float(row["value"])
        for row in fetched_rows
        if row.get("date") is not None and row.get("value") is not None
    }

    exact_matches: list[str] = []
    revisions: list[dict[str, Any]] = []
    new_dates: list[str] = []

    for date_key, fetched_value in sorted(fetched_by_date.items()):
        existing_value = existing_by_date.get(date_key)
        if existing_value is None:
            new_dates.append(date_key)
        elif values_equal(existing_value, fetched_value):
            exact_matches.append(date_key)
        else:
            revisions.append(
                {
                    "date": date_key,
                    "existing_value": existing_value,
                    "fetched_value": fetched_value,
                }
            )

    if revisions and not allow_revisions:
        revision_sample = json.dumps(
            revisions[:5],
            separators=(",", ":"),
            sort_keys=True,
        )
        raise RuntimeError(
            f"FRED revisions detected for {series_id}: {len(revisions)}; "
            f"sample={revision_sample}. Rerun prepare with "
            "--allow-revisions after review."
        )

    candidate = frame.copy()
    candidate["__sf_date"] = normalize_date_series(candidate[date_column])

    if revisions:
        revision_lookup = {
            item["date"]: item["fetched_value"] for item in revisions
        }
        for date_key, value in revision_lookup.items():
            mask = candidate["__sf_date"] == date_key
            candidate.loc[mask, value_column] = value

    rows_to_append: list[dict[str, Any]] = []
    fetched_lookup = {str(row["date"]): dict(row) for row in fetched_rows}
    for date_key in new_dates:
        fetched = fetched_lookup[date_key]
        new_row = {column: None for column in original_columns}

        original_date_dtype = frame[date_column].dtype
        existing_date_sample = next(
            (
                value
                for value in frame[date_column].tolist()
                if not pd.isna(value)
            ),
            None,
        )
        if pd.api.types.is_datetime64_any_dtype(original_date_dtype):
            new_row[date_column] = pd.Timestamp(date_key)
        elif isinstance(existing_date_sample, datetime):
            new_row[date_column] = datetime.fromisoformat(date_key)
        elif isinstance(existing_date_sample, date):
            new_row[date_column] = date.fromisoformat(date_key)
        else:
            new_row[date_column] = date_key

        new_row[value_column] = float(fetched["value"])
        if series_column is not None:
            new_row[series_column] = series_id
        if source_column is not None:
            new_row[source_column] = "fred"

        for metadata_name in ("realtime_start", "realtime_end"):
            metadata_column = detect_column(original_columns, (metadata_name,))
            if metadata_column is not None:
                new_row[metadata_column] = fetched.get(metadata_name)

        rows_to_append.append(new_row)

    if rows_to_append:
        candidate = pd.concat(
            [candidate[original_columns], pd.DataFrame(rows_to_append)],
            ignore_index=True,
        )
    else:
        candidate = candidate[original_columns]

    candidate["__sf_date"] = normalize_date_series(candidate[date_column])
    candidate = candidate.sort_values("__sf_date")
    candidate = candidate.drop_duplicates("__sf_date", keep="last")
    candidate = candidate.drop(columns=["__sf_date"])

    candidate_path.parent.mkdir(parents=True, exist_ok=True)
    candidate.to_parquet(candidate_path, index=False)

    candidate_dates = normalize_date_series(candidate[date_column]).dropna().tolist()
    fetched_dates = sorted(fetched_by_date)

    return SeriesMergeResult(
        series_id=series_id,
        fetched_observation_count=len(fetched_rows),
        numeric_observation_count=len(fetched_by_date),
        existing_row_count=len(frame),
        candidate_row_count=len(candidate),
        exact_match_count=len(exact_matches),
        new_observation_count=len(new_dates),
        revision_count=len(revisions),
        first_fetched_date=fetched_dates[0] if fetched_dates else None,
        last_fetched_date=fetched_dates[-1] if fetched_dates else None,
        first_candidate_date=min(candidate_dates) if candidate_dates else None,
        last_candidate_date=max(candidate_dates) if candidate_dates else None,
        revisions=tuple(revisions),
        output_path=str(candidate_path),
    )


def read_macro_parquet_rows(root: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in sorted(root.glob("*.parquet")):
        frame = pd.read_parquet(path)
        date_column = detect_column(
            frame.columns,
            ("date", "observation_date", "timestamp", "index"),
        )
        value_column = detect_column(frame.columns, ("value", "close", "level"))
        series_column = detect_column(
            frame.columns, ("series_id", "series", "symbol")
        )
        source_column = detect_column(frame.columns, ("source", "provider"))
        if date_column is None or value_column is None:
            continue

        date_values = normalize_date_series(frame[date_column])
        numeric_values = pd.to_numeric(frame[value_column], errors="coerce")
        for index in range(len(frame)):
            date_value = date_values.iloc[index]
            numeric_value = numeric_values.iloc[index]
            if pd.isna(date_value) or pd.isna(numeric_value):
                continue
            row_series = (
                str(frame[series_column].iloc[index]).strip().upper()
                if series_column is not None
                and not pd.isna(frame[series_column].iloc[index])
                else path.stem.upper()
            )
            source = (
                str(frame[source_column].iloc[index]).strip()
                if source_column is not None
                and not pd.isna(frame[source_column].iloc[index])
                else "fred"
            )
            rows.append(
                {
                    "date": str(date_value),
                    "series_id": row_series,
                    "value": float(numeric_value),
                    "source": source,
                }
            )

    if not rows:
        raise RuntimeError(f"No numeric FRED parquet rows found under: {root}")
    return rows


def summarize_pipeline(
    *, result: Mapping[str, Any], result_path: Path, summary_path: Path
) -> dict[str, Any]:
    latest = result.get("latest_ready_regime_row") or {}
    policy = result.get("latest_regime_options_policy") or {}
    return {
        "schema_version": "signalforge_fred_regime_pipeline_cli.v1",
        "operation_type": "signalforge_fred_regime_pipeline_cli",
        "status": result.get("status"),
        "result_path": str(result_path),
        "summary_path": str(summary_path),
        "regime_row_count": result.get("regime_row_count", 0),
        "latest_date": result.get("latest_date"),
        "latest_ready_date": latest.get("date"),
        "latest_regime_label": latest.get("regime_label"),
        "latest_risk_environment": latest.get("risk_environment"),
        "latest_regime_risk_bias": latest.get("regime_risk_bias"),
        "latest_policy_status": policy.get("status"),
        "warning_count": len(result.get("warnings", [])),
        "blocked_reason_count": len(result.get("blocked_reasons", [])),
        "explicit_exclusions": list(
            result.get("explicit_exclusions", EXPLICIT_EXCLUSIONS)
        ),
    }


def summarize_raw_candidate(
    raw_root: Path, *, start_date: date, end_date: date, config_path: Path
) -> dict[str, Any]:
    series_ids: set[str] = set()
    row_count = 0
    dates: list[str] = []
    for path in sorted(raw_root.glob("*.parquet")):
        frame = pd.read_parquet(path)
        date_column = detect_column(
            frame.columns,
            ("date", "observation_date", "timestamp", "index"),
        )
        value_column = detect_column(frame.columns, ("value", "close", "level"))
        series_column = detect_column(
            frame.columns, ("series_id", "series", "symbol")
        )
        if date_column is None or value_column is None:
            continue
        parsed_dates = normalize_date_series(frame[date_column])
        numeric = pd.to_numeric(frame[value_column], errors="coerce")
        valid = parsed_dates.notna() & numeric.notna()
        row_count += int(valid.sum())
        dates.extend(parsed_dates[valid].tolist())
        if series_column is not None:
            series_ids.update(
                str(value).strip().upper()
                for value in frame.loc[valid, series_column].dropna().tolist()
            )
        else:
            series_ids.add(path.stem.upper())

    return {
        "schema_version": "signalforge_fred_series_import_cli.v1",
        "operation_type": "signalforge_fred_series_import_cli",
        "status": "ready",
        "is_ready": True,
        "source": "fred",
        "source_name": "fred",
        "config_path": str(config_path),
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "fetch_start_date": start_date.isoformat(),
        "warmup_start_date": start_date.isoformat(),
        "first_observation_date": min(dates) if dates else None,
        "last_observation_date": max(dates) if dates else None,
        "macro_row_count": row_count,
        "series_requested_count": len(series_ids),
        "unique_series_count": len(series_ids),
        "series_success_count": len(series_ids),
        "series_needs_review_count": 0,
        "series_blocked_count": 0,
        "blocker_count": 0,
        "warning_count": 0,
        "output_dir": str(raw_root),
        "next_step": "fred_regime_pipeline_cli",
        "explicit_exclusions": list(EXPLICIT_EXCLUSIONS),
    }


def build_source_manifest(
    *,
    candidate_root: Path,
    raw_summary: Mapping[str, Any],
    pipeline_summary: Mapping[str, Any],
    historical_map_preserved: bool,
) -> dict[str, Any]:
    manifest_path = candidate_root / "fred_regime_source_manifest.json"
    existing = read_json(manifest_path) if manifest_path.exists() else {}
    if not isinstance(existing, Mapping):
        existing = {}

    support_root_text = str(DEFAULT_CANONICAL_ROOT).replace("/", "\\")
    historical_section = dict(existing.get("historical_regime_date_map") or {})
    historical_section["refresh_action"] = (
        "preserved_not_rebuilt" if historical_map_preserved else "not_present"
    )

    return {
        **dict(existing),
        "canonical_dataset_id": "signalforge_pipeline",
        "stage": "00_qc_source_root",
        "support_source": "fred_regime",
        "support_root": support_root_text,
        "storage_policy": (
            "FRED/regime support files are kept outside source_raw so Stage 01 "
            "inventory remains limited to market_price, contract_outcomes, and "
            "corrected v21 options data."
        ),
        "raw_fred_parquet_root": support_root_text
        + "\\raw_fred_parquet",
        "fred_series_import_summary": support_root_text
        + "\\fred_series_import\\signalforge_fred_series_import_summary.json",
        "fred_series_import": {
            "last_observation_date": raw_summary.get("last_observation_date"),
            "unique_series_count": raw_summary.get("unique_series_count"),
            "series_success_count": raw_summary.get("series_success_count"),
            "raw_output_dir": support_root_text + "\\raw_fred_parquet",
            "macro_row_count": raw_summary.get("macro_row_count"),
        },
        "fred_regime_pipeline": {
            "canonical_json": support_root_text
            + "\\fred_regime_pipeline\\signalforge_fred_regime_pipeline.json",
            "canonical_summary": support_root_text
            + "\\fred_regime_pipeline\\signalforge_fred_regime_pipeline_summary.json",
            "source_root": "fred_regime_refresh_candidate",
            "regime_row_count": pipeline_summary.get("regime_row_count"),
            "latest_date": pipeline_summary.get("latest_date"),
            "latest_ready_date": pipeline_summary.get("latest_ready_date"),
            "latest_regime_label": pipeline_summary.get("latest_regime_label"),
            "latest_regime_risk_bias": pipeline_summary.get(
                "latest_regime_risk_bias"
            ),
            "warning_count": pipeline_summary.get("warning_count"),
        },
        "historical_regime_date_map": historical_section,
        "refresh_metadata": {
            "schema_version": SCHEMA_VERSION,
            "prepared_at_utc": utc_now_text(),
            "revision_policy": "explicit_authorization_required",
        },
    }


def resolve_default_start(canonical_root: Path, end_date: date) -> date:
    summary_path = (
        canonical_root
        / "fred_series_import"
        / "signalforge_fred_series_import_summary.json"
    )
    if summary_path.exists():
        summary = read_json(summary_path)
        last_date = summary.get("last_observation_date") if isinstance(summary, Mapping) else None
        if last_date:
            parsed = parse_iso_date(str(last_date), field_name="last_observation_date")
            return min(parsed, end_date) - timedelta(days=DEFAULT_OVERLAP_DAYS)
    return end_date - timedelta(days=DEFAULT_OVERLAP_DAYS)


def prepare_refresh(args: argparse.Namespace) -> dict[str, Any]:
    repo_root = Path.cwd().resolve()
    canonical_root = Path(args.canonical_root).resolve()
    config_path = Path(args.config).resolve()
    artifact_root = Path(args.artifact_root).resolve()

    end_date = parse_iso_date(
        args.end_date or date.today().isoformat(), field_name="EndDate"
    )
    start_date = (
        parse_iso_date(args.start_date, field_name="StartDate")
        if args.start_date
        else resolve_default_start(canonical_root, end_date)
    )
    if start_date > end_date:
        raise ValueError("StartDate must be on or before EndDate.")

    api_key, key_source = load_dotenv_key(repo_root, "FRED_API_KEY")
    series_ids = load_series_ids(config_path)

    run_id = (
        start_date.strftime("%Y%m%d")
        + "_"
        + end_date.strftime("%Y%m%d")
        + "_"
        + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    )
    run_dir = artifact_root / run_id
    candidate_root = run_dir / "candidate" / "fred_regime"
    report_path = run_dir / "signalforge_fred_regime_refresh_report.json"
    pointer_path = artifact_root / "latest_run.json"

    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)

    pre_inventory = file_inventory(canonical_root)
    pre_digest = inventory_digest(pre_inventory)

    shutil.copytree(canonical_root, candidate_root)
    candidate_raw_root = candidate_root / "raw_fred_parquet"
    candidate_raw_root.mkdir(parents=True, exist_ok=True)

    blockers: list[str] = []
    warnings: list[str] = []
    series_results: list[dict[str, Any]] = []
    api_metadata: list[dict[str, Any]] = []

    for series_id in series_ids:
        canonical_path = canonical_root / "raw_fred_parquet" / f"{series_id}.parquet"
        candidate_path = candidate_raw_root / f"{series_id}.parquet"
        try:
            fetched_rows, metadata = fetch_fred_observations(
                api_key=api_key,
                series_id=series_id,
                start_date=start_date,
                end_date=end_date,
                timeout_seconds=args.timeout_seconds,
            )
            api_metadata.append(metadata)
            result = merge_series_parquet(
                canonical_path=canonical_path,
                candidate_path=candidate_path,
                series_id=series_id,
                fetched_rows=fetched_rows,
                allow_revisions=args.allow_revisions,
            )
            series_results.append(result.to_dict())
            if not fetched_rows:
                warnings.append(f"{series_id}:no_numeric_observations_in_requested_range")
        except Exception as error:
            blockers.append(f"{series_id}:{type(error).__name__}:{error}")

    pipeline_result: dict[str, Any] | None = None
    pipeline_summary: dict[str, Any] | None = None
    raw_summary: dict[str, Any] | None = None

    if not blockers:
        raw_summary = summarize_raw_candidate(
            candidate_raw_root,
            start_date=start_date,
            end_date=end_date,
            config_path=config_path,
        )
        raw_summary_path = (
            candidate_root
            / "fred_series_import"
            / "signalforge_fred_series_import_summary.json"
        )
        write_json_atomic(raw_summary_path, raw_summary)

        macro_rows = read_macro_parquet_rows(candidate_raw_root)
        pipeline_result = build_signalforge_fred_regime_pipeline(
            {"macro_rows": macro_rows}, periods=3, inflation_yoy_periods=12
        )
        pipeline_dir = candidate_root / "fred_regime_pipeline"
        pipeline_result_path = pipeline_dir / "signalforge_fred_regime_pipeline.json"
        pipeline_summary_path = (
            pipeline_dir / "signalforge_fred_regime_pipeline_summary.json"
        )
        pipeline_summary = summarize_pipeline(
            result=pipeline_result,
            result_path=DEFAULT_CANONICAL_ROOT
            / "fred_regime_pipeline"
            / "signalforge_fred_regime_pipeline.json",
            summary_path=DEFAULT_CANONICAL_ROOT
            / "fred_regime_pipeline"
            / "signalforge_fred_regime_pipeline_summary.json",
        )
        write_json_atomic(pipeline_result_path, pipeline_result)
        write_json_atomic(pipeline_summary_path, pipeline_summary)

        if pipeline_result.get("status") == "blocked":
            blockers.append("fred_regime_pipeline_blocked")
        if not pipeline_result.get("latest_ready_regime_row"):
            blockers.append("fred_regime_pipeline_latest_ready_row_missing")

        manifest = build_source_manifest(
            candidate_root=candidate_root,
            raw_summary=raw_summary,
            pipeline_summary=pipeline_summary,
            historical_map_preserved=(
                candidate_root / "historical_regime_date_map"
            ).exists(),
        )
        write_json_atomic(candidate_root / "fred_regime_source_manifest.json", manifest)

    candidate_inventory = file_inventory(candidate_root) if candidate_root.exists() else []
    candidate_digest = inventory_digest(candidate_inventory)

    report = {
        "artifact_type": "signalforge_fred_regime_refresh_report",
        "schema_version": SCHEMA_VERSION,
        "operation": "prepare",
        "status": "ready_to_promote" if not blockers else "blocked",
        "is_ready": not blockers,
        "readiness_state": (
            "fred_regime_refresh_ready_to_promote"
            if not blockers
            else "fred_regime_refresh_prepare_failed"
        ),
        "run_id": run_id,
        "requested_start_date": start_date.isoformat(),
        "requested_end_date": end_date.isoformat(),
        "allow_revisions": bool(args.allow_revisions),
        "api_key_source": key_source,
        "api_key_present": True,
        "series_requested_count": len(series_ids),
        "series_ids": series_ids,
        "series_results": series_results,
        "api_metadata": api_metadata,
        "new_observation_count": sum(
            int(item.get("new_observation_count", 0)) for item in series_results
        ),
        "revision_count": sum(
            int(item.get("revision_count", 0)) for item in series_results
        ),
        "exact_match_count": sum(
            int(item.get("exact_match_count", 0)) for item in series_results
        ),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "raw_summary": raw_summary,
        "pipeline_summary": pipeline_summary,
        "canonical_prestate": {
            "root": str(canonical_root),
            "file_count": len(pre_inventory),
            "inventory_digest": pre_digest,
            "inventory": pre_inventory,
        },
        "candidate": {
            "root": str(candidate_root),
            "file_count": len(candidate_inventory),
            "inventory_digest": candidate_digest,
            "inventory": candidate_inventory,
        },
        "paths": {
            "run_dir": str(run_dir),
            "report": str(report_path),
            "latest_pointer": str(pointer_path),
        },
        "prepared_at_utc": utc_now_text(),
        "explicit_exclusions": list(EXPLICIT_EXCLUSIONS),
    }
    write_json_atomic(report_path, report)

    pointer = {
        "artifact_type": "signalforge_fred_regime_refresh_latest_pointer",
        "schema_version": SCHEMA_VERSION,
        "state": "prepared" if report["is_ready"] else "prepare_failed",
        "run_id": run_id,
        "requested_start_date": start_date.isoformat(),
        "requested_end_date": end_date.isoformat(),
        "report": str(report_path),
        "candidate_root": str(candidate_root),
        "canonical_root": str(canonical_root),
        "prepare_is_ready": report["is_ready"],
        "prepare_readiness_state": report["readiness_state"],
        "updated_at_utc": utc_now_text(),
    }
    write_json_atomic(pointer_path, pointer)

    compact = {
        "is_ready": report["is_ready"],
        "readiness_state": report["readiness_state"],
        "run_id": run_id,
        "requested_start_date": start_date.isoformat(),
        "requested_end_date": end_date.isoformat(),
        "series_requested_count": len(series_ids),
        "new_observation_count": report["new_observation_count"],
        "revision_count": report["revision_count"],
        "exact_match_count": report["exact_match_count"],
        "latest_observation_date": (
            raw_summary.get("last_observation_date") if raw_summary else None
        ),
        "latest_regime_date": (
            pipeline_summary.get("latest_ready_date") if pipeline_summary else None
        ),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "report": str(report_path),
    }
    print("\n--- SignalForge FRED regime refresh prepare ---")
    print(json.dumps(compact, indent=2, sort_keys=True))
    return report


def promote_refresh(args: argparse.Namespace) -> dict[str, Any]:
    artifact_root = Path(args.artifact_root).resolve()
    pointer_path = artifact_root / "latest_run.json"
    if not pointer_path.exists():
        raise RuntimeError("No prepared FRED regime refresh exists.")

    pointer = read_json(pointer_path)
    report_path = Path(str(pointer.get("report")))
    report = read_json(report_path)
    if report.get("is_ready") is not True:
        raise RuntimeError("The prepared FRED regime refresh is not ready to promote.")

    canonical_root = Path(str(pointer["canonical_root"]))
    candidate_root = Path(str(pointer["candidate_root"]))
    run_dir = Path(str(report["paths"]["run_dir"]))
    closure_path = run_dir / "signalforge_fred_regime_refresh_closure.json"
    rollback_root = run_dir / "rollback" / "fred_regime_prestate"

    expected_pre_digest = report["canonical_prestate"]["inventory_digest"]
    current_inventory = file_inventory(canonical_root)
    current_digest = inventory_digest(current_inventory)
    candidate_digest = report["candidate"]["inventory_digest"]

    if current_digest == candidate_digest:
        action = "already_applied"
    else:
        if current_digest != expected_pre_digest:
            raise RuntimeError(
                "Canonical FRED regime root changed after prepare. "
                "Run prepare again before promotion."
            )
        if not candidate_root.exists():
            raise FileNotFoundError(candidate_root)

        rollback_root.parent.mkdir(parents=True, exist_ok=True)
        if rollback_root.exists():
            shutil.rmtree(rollback_root)

        os.replace(canonical_root, rollback_root)
        try:
            os.replace(candidate_root, canonical_root)
        except Exception:
            if canonical_root.exists():
                shutil.rmtree(canonical_root)
            os.replace(rollback_root, canonical_root)
            raise
        action = "atomic_directory_swap"

    post_inventory = file_inventory(canonical_root)
    post_digest = inventory_digest(post_inventory)
    if post_digest != candidate_digest:
        raise RuntimeError(
            "FRED regime canonical post-verification digest does not match candidate."
        )

    closure = {
        "artifact_type": "signalforge_fred_regime_refresh_closure",
        "schema_version": SCHEMA_VERSION,
        "is_ready": True,
        "readiness_state": "fred_regime_refresh_promoted_and_verified",
        "run_id": report["run_id"],
        "requested_start_date": report["requested_start_date"],
        "requested_end_date": report["requested_end_date"],
        "promotion_action": action,
        "canonical_root": str(canonical_root),
        "canonical_inventory_digest": post_digest,
        "canonical_file_count": len(post_inventory),
        "rollback_root": str(rollback_root) if rollback_root.exists() else None,
        "report": str(report_path),
        "closure_path": str(closure_path),
        "promoted_at_utc": utc_now_text(),
    }
    write_json_atomic(closure_path, closure)

    pointer.update(
        {
            "state": "promoted_and_verified",
            "promotion_is_ready": True,
            "promotion_readiness_state": closure["readiness_state"],
            "closure": str(closure_path),
            "updated_at_utc": utc_now_text(),
        }
    )
    write_json_atomic(pointer_path, pointer)

    print("\n--- SignalForge FRED regime refresh promotion ---")
    print(json.dumps(closure, indent=2, sort_keys=True))
    return closure


def show_status(args: argparse.Namespace) -> dict[str, Any]:
    artifact_root = Path(args.artifact_root).resolve()
    pointer_path = artifact_root / "latest_run.json"
    if not pointer_path.exists():
        status = {
            "state": "no_prepared_run",
            "latest_pointer": str(pointer_path),
        }
    else:
        pointer = read_json(pointer_path)
        status = {
            "state": pointer.get("state"),
            "run_id": pointer.get("run_id"),
            "requested_start_date": pointer.get("requested_start_date"),
            "requested_end_date": pointer.get("requested_end_date"),
            "prepare_is_ready": pointer.get("prepare_is_ready"),
            "prepare_readiness_state": pointer.get("prepare_readiness_state"),
            "promotion_is_ready": pointer.get("promotion_is_ready"),
            "promotion_readiness_state": pointer.get(
                "promotion_readiness_state"
            ),
            "report": pointer.get("report"),
            "closure": pointer.get("closure"),
            "canonical_root": pointer.get("canonical_root"),
            "latest_pointer": str(pointer_path),
        }
    print("\n--- SignalForge FRED regime refresh status ---")
    print(json.dumps(status, indent=2, sort_keys=True))
    return status


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Fetch configured FRED observations into a guarded candidate, rebuild "
            "the existing SignalForge FRED regime pipeline, and atomically promote "
            "the canonical fred_regime support root."
        )
    )
    subparsers = parser.add_subparsers(dest="action", required=True)

    def add_common(subparser: argparse.ArgumentParser) -> None:
        subparser.add_argument(
            "--canonical-root", default=str(DEFAULT_CANONICAL_ROOT)
        )
        subparser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH))
        subparser.add_argument(
            "--artifact-root", default=str(DEFAULT_ARTIFACT_ROOT)
        )

    prepare = subparsers.add_parser("prepare")
    add_common(prepare)
    prepare.add_argument("--start-date")
    prepare.add_argument("--end-date")
    prepare.add_argument("--allow-revisions", action="store_true")
    prepare.add_argument("--timeout-seconds", type=int, default=60)

    promote = subparsers.add_parser("promote")
    add_common(promote)

    status = subparsers.add_parser("status")
    add_common(status)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.action == "prepare":
            report = prepare_refresh(args)
            return 0 if report.get("is_ready") else 1
        if args.action == "promote":
            closure = promote_refresh(args)
            return 0 if closure.get("is_ready") else 1
        if args.action == "status":
            show_status(args)
            return 0
        parser.error(f"Unsupported action: {args.action}")
    except Exception as error:
        print(
            json.dumps(
                {
                    "is_ready": False,
                    "readiness_state": "fred_regime_refresh_action_failed",
                    "action": args.action,
                    "error_type": type(error).__name__,
                    "error": str(error),
                },
                indent=2,
                sort_keys=True,
            ),
            file=sys.stderr,
        )
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
