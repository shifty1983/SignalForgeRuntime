from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
from pathlib import Path
from typing import Any


DEFAULT_OBJECT_STORE_ROOT = "signalforge_exact_option_quote_v1"

ALGORITHM_TEMPLATE = r'''
from AlgorithmImports import *
from datetime import datetime, timedelta
import base64
import gzip
import hashlib
import json
import math
import traceback

{payload_imports}

BATCH_ID = {batch_id!r}
RUN_ID = {run_id!r}
SOURCE_MODE = {source_mode!r}
OBJECT_STORE_ROOT = {object_store_root!r}
ROWS_PER_PART = {rows_per_part}
BATCH_PAYLOAD_B64 = "".join([
{payload_parts}
])
BATCH = json.loads(
    gzip.decompress(
        base64.b64decode(
            BATCH_PAYLOAD_B64.encode("ascii")
        )
    ).decode("utf-8")
)


class SignalForgeExactOptionQuoteBatch(QCAlgorithm):

    def Initialize(self):
        self.rows = []
        self.processed_contract_count = 0
        self.success_contract_count = 0
        self.missing_contract_count = 0
        self.error_contract_count = 0

        try:
            self._validate_batch()
            anchor = self._batch_anchor_date()
            end = anchor + timedelta(days=1)

            self.SetStartDate(anchor.year, anchor.month, anchor.day)
            self.SetEndDate(end.year, end.month, end.day)
            self.SetCash(100000)

            self.SetRuntimeStatistic("SignalForgeQuoteState", "started")
            self.SetRuntimeStatistic("SignalForgeQuoteRunId", RUN_ID)
            self.SetRuntimeStatistic("SignalForgeQuoteBatchId", BATCH_ID)
            self.SetRuntimeStatistic("SignalForgeQuoteSourceMode", SOURCE_MODE)

            self._run_batch()
            self._write_outputs()

            self.Debug(
                "SignalForge exact option quote batch completed: "
                + BATCH_ID
            )

        except Exception as exc:
            self._write_failure(
                str(exc),
                traceback.format_exc(),
            )
            self.Debug(
                "SignalForge exact option quote batch failed: "
                + str(exc)
            )

        self.Quit()

    def _validate_batch(self):
        if BATCH.get("batch_id") != BATCH_ID:
            raise ValueError(
                "Batch id mismatch. expected="
                + BATCH_ID
                + " actual="
                + str(BATCH.get("batch_id"))
            )

        expected = int(BATCH.get("contract_count") or 0)
        actual = sum(
            len(request.get("contracts") or [])
            for request in BATCH.get("requests") or []
        )

        if expected != actual:
            raise ValueError(
                "Batch contract count mismatch. expected="
                + str(expected)
                + " actual="
                + str(actual)
            )

    def _batch_anchor_date(self):
        dates = []

        for request in BATCH.get("requests") or []:
            value = str(request.get("quote_date") or "")[:10]
            try:
                dates.append(datetime.strptime(value, "%Y-%m-%d"))
            except Exception:
                pass

        if not dates:
            raise ValueError("Batch has no valid quote dates.")

        return max(dates) + timedelta(days=10)

    def _run_batch(self):
        for request in BATCH.get("requests") or []:
            self._run_request(request)

    def _run_request(self, request):
        symbol = str(request.get("symbol") or "").strip().upper()
        quote_date = str(request.get("quote_date") or "")[:10]
        contracts = request.get("contracts") or []

        try:
            quote_dt = datetime.strptime(quote_date, "%Y-%m-%d")
        except Exception:
            for wanted in contracts:
                self.rows.append(
                    self._missing_row(
                        request,
                        wanted,
                        "bad_quote_date",
                    )
                )
                self.processed_contract_count += 1
                self.missing_contract_count += 1
            return

        underlying_symbol = None

        try:
            underlying_security = self.AddEquity(
                symbol,
                Resolution.Minute,
            )
            underlying_symbol = underlying_security.Symbol

            for wanted in contracts:
                self._run_contract(
                    request,
                    wanted,
                    underlying_symbol,
                    quote_dt,
                )

        except Exception:
            stacktrace = traceback.format_exc()

            for wanted in contracts:
                exact_key = str(wanted.get("exact_key") or "")
                if any(
                    row.get("exact_key") == exact_key
                    for row in self.rows[-len(contracts):]
                ):
                    continue

                self.rows.append(
                    self._missing_row(
                        request,
                        wanted,
                        "underlying_request_error",
                        stacktrace,
                    )
                )
                self.processed_contract_count += 1
                self.error_contract_count += 1

        finally:
            if underlying_symbol is not None:
                try:
                    self.RemoveSecurity(underlying_symbol)
                except Exception:
                    pass

    def _run_contract(
        self,
        request,
        wanted,
        underlying_symbol,
        quote_dt,
    ):
        contract_symbol = None

        try:
            contract_symbol = self._make_contract_symbol(
                underlying_symbol,
                wanted,
            )
            quote_bar = self._last_quote_bar(
                contract_symbol,
                quote_dt,
            )

            if quote_bar is None:
                self.rows.append(
                    self._missing_row(
                        request,
                        wanted,
                        "contract_quote_history_empty",
                    )
                )
                self.missing_contract_count += 1
                return

            row = self._quote_row(
                request,
                wanted,
                contract_symbol,
                quote_bar,
            )
            reject_reasons = self._quote_reject_reasons(row)

            if reject_reasons:
                row["quote_resolution_state"] = "invalid_quote_values"
                row["execution_reject_reasons"] = reject_reasons
                self.missing_contract_count += 1
            else:
                self.success_contract_count += 1

            self.rows.append(row)

        except Exception:
            self.rows.append(
                self._missing_row(
                    request,
                    wanted,
                    "contract_history_error",
                    traceback.format_exc(),
                )
            )
            self.error_contract_count += 1

        finally:
            self.processed_contract_count += 1

            if contract_symbol is not None:
                try:
                    self.RemoveSecurity(contract_symbol)
                except Exception:
                    pass

            if self.processed_contract_count % 100 == 0:
                self._collect_runtime_memory()

    def _collect_runtime_memory(self):
        try:
            import gc
            gc.collect()
        except Exception:
            pass

        try:
            import System
            System.GC.Collect()
            System.GC.WaitForPendingFinalizers()
        except Exception:
            pass

    def _make_contract_symbol(self, underlying_symbol, wanted):
        expiration = datetime.strptime(
            str(wanted.get("expiration") or "")[:10],
            "%Y-%m-%d",
        )
        strike = float(wanted.get("strike"))
        right_text = self._normalize_right(
            wanted.get("option_right")
        )
        right = (
            OptionRight.Call
            if right_text == "call"
            else OptionRight.Put
        )

        return Symbol.CreateOption(
            underlying_symbol,
            Market.USA,
            OptionStyle.American,
            right,
            strike,
            expiration,
        )

    def _last_quote_bar(self, contract_symbol, quote_dt):
        start = quote_dt
        end = quote_dt + timedelta(days=1)

        self.AddOptionContract(
            contract_symbol,
            Resolution.Minute,
        )

        candidates = []

        try:
            history = self.History[QuoteBar](
                contract_symbol,
                start,
                end,
                Resolution.Minute,
            )
            candidates = list(history)
        except Exception:
            candidates = []

        if candidates:
            return self._choose_latest_valid_bar(candidates)

        try:
            history = self.History(
                contract_symbol,
                start,
                end,
                Resolution.Minute,
            )

            if hasattr(history, "empty"):
                if history.empty:
                    return None
                return self._latest_proxy_from_dataframe(history)

            fallback = list(history)
            if fallback:
                return self._choose_latest_valid_bar(fallback)

        except Exception:
            return None

        return None

    def _choose_latest_valid_bar(self, bars):
        valid = []
        fallback = []

        for bar in bars:
            bar_time = self._bar_time(bar)
            fallback.append((bar_time, bar))
            bid, ask, _ = self._bar_bid_ask_mid(bar)

            if (
                bid is not None
                and ask is not None
                and bid >= 0
                and ask > 0
                and ask >= bid
            ):
                valid.append((bar_time, bar))

        source = valid or fallback
        if not source:
            return None

        source.sort(key=lambda pair: pair[0])
        return source[-1][1]

    def _latest_proxy_from_dataframe(self, frame):
        proxies = []

        try:
            iterator = frame.iterrows()
        except Exception:
            return None

        for index, row in iterator:
            proxies.append(
                self._quote_bar_proxy_from_row(row, index)
            )

        return self._choose_latest_valid_bar(proxies)

    def _quote_bar_proxy_from_row(self, row, index):
        class Proxy:
            pass

        proxy = Proxy()
        proxy.BidPrice = self._first_row_value(
            row,
            (
                "bidclose",
                "bid_close",
                "bid close",
                "bid",
                "bidprice",
                "bid_price",
            ),
        )
        proxy.AskPrice = self._first_row_value(
            row,
            (
                "askclose",
                "ask_close",
                "ask close",
                "ask",
                "askprice",
                "ask_price",
            ),
        )
        proxy.Close = self._first_row_value(
            row,
            ("close", "price", "value"),
        )

        candidate_time = index[-1] if isinstance(index, tuple) else index
        proxy.EndTime = (
            candidate_time
            if isinstance(candidate_time, datetime)
            else datetime.min
        )
        return proxy

    def _first_row_value(self, row, names):
        for name in names:
            try:
                value = row[name]
            except Exception:
                continue

            result = self._safe_float(value)
            if result is not None:
                return result

        return None

    def _bar_time(self, bar):
        for name in ("EndTime", "Time", "end_time", "time"):
            value = getattr(bar, name, None)
            if value is not None:
                return value
        return datetime.min

    def _bar_component_price(self, component):
        if component is None:
            return None

        for name in ("Close", "Value", "Price", "Open", "High", "Low"):
            value = self._safe_float(
                getattr(component, name, None)
            )
            if value is not None:
                return value

        return self._safe_float(component)

    def _bar_bid_ask_mid(self, quote_bar):
        if quote_bar is None:
            return None, None, None

        bid = self._bar_component_price(
            getattr(quote_bar, "Bid", None)
        )
        ask = self._bar_component_price(
            getattr(quote_bar, "Ask", None)
        )

        if bid is None:
            bid = self._safe_float(
                getattr(quote_bar, "BidPrice", None)
            )

        if ask is None:
            ask = self._safe_float(
                getattr(quote_bar, "AskPrice", None)
            )

        mid = None
        if bid is not None and ask is not None:
            mid = (bid + ask) / 2.0
        else:
            for name in ("Mid", "mid", "Price", "Value", "Close"):
                mid = self._safe_float(
                    getattr(quote_bar, name, None)
                )
                if mid is not None:
                    break

        return bid, ask, mid

    def _quote_row(
        self,
        request,
        wanted,
        contract_symbol,
        quote_bar,
    ):
        quote_date = str(request.get("quote_date") or "")[:10]
        expiration = str(wanted.get("expiration") or "")[:10]
        quote_dt = datetime.strptime(quote_date, "%Y-%m-%d")
        expiration_dt = datetime.strptime(expiration, "%Y-%m-%d")
        bid, ask, mid = self._bar_bid_ask_mid(quote_bar)
        quote_time = self._bar_time(quote_bar)

        row = {
            "adapter_type": "signalforge_exact_option_quote_export",
            "artifact_type": "signalforge_exact_option_quote",
            "schema_version": "1.0",
            "run_id": RUN_ID,
            "source_mode": SOURCE_MODE,
            "batch_id": BATCH_ID,
            "request_id": request.get("request_id"),
            "exact_key": wanted.get("exact_key"),
            "underlying_symbol": str(
                request.get("symbol") or ""
            ).upper(),
            "quote_date": quote_date,
            "option_symbol": str(contract_symbol),
            "requested_option_symbol": wanted.get("option_symbol"),
            "occ_symbol": wanted.get("occ_symbol"),
            "expiration": expiration,
            "dte": (
                expiration_dt.date() - quote_dt.date()
            ).days,
            "strike": self._safe_float(wanted.get("strike")),
            "option_right": self._normalize_right(
                wanted.get("option_right")
            ),
            "bid": bid,
            "ask": ask,
            "mid": mid,
            "spread": (
                ask - bid
                if bid is not None and ask is not None
                else None
            ),
            "spread_pct": (
                (ask - bid) / mid
                if bid is not None
                and ask is not None
                and mid not in (None, 0)
                else None
            ),
            "quote_time": (
                quote_time.isoformat()
                if hasattr(quote_time, "isoformat")
                else str(quote_time)
            ),
            "quote_resolution_state": "quote_found",
            "execution_reject_reasons": [],
            "source": (
                "quantconnect_exact_contract_quote_bar_history"
            ),
        }

        for name in ("quantity", "role", "selected_strategy"):
            if wanted.get(name) not in (None, ""):
                row[name] = wanted[name]

        return row

    def _quote_reject_reasons(self, row):
        reasons = []
        bid = row.get("bid")
        ask = row.get("ask")
        mid = row.get("mid")

        if bid is None:
            reasons.append("missing_bid")
        if ask is None:
            reasons.append("missing_ask")
        if mid is None:
            reasons.append("missing_mid")
        if bid is not None and bid < 0:
            reasons.append("negative_bid")
        if ask is not None and ask <= 0:
            reasons.append("nonpositive_ask")
        if (
            bid is not None
            and ask is not None
            and ask < bid
        ):
            reasons.append("crossed_bid_ask")

        return reasons

    def _missing_row(
        self,
        request,
        wanted,
        state,
        error_message=None,
    ):
        return {
            "adapter_type": "signalforge_exact_option_quote_export",
            "artifact_type": "signalforge_exact_option_quote",
            "schema_version": "1.0",
            "run_id": RUN_ID,
            "source_mode": SOURCE_MODE,
            "batch_id": BATCH_ID,
            "request_id": request.get("request_id"),
            "exact_key": wanted.get("exact_key"),
            "underlying_symbol": str(
                request.get("symbol") or ""
            ).upper(),
            "quote_date": str(
                request.get("quote_date") or ""
            )[:10],
            "option_symbol": wanted.get("option_symbol"),
            "requested_option_symbol": wanted.get("option_symbol"),
            "occ_symbol": wanted.get("occ_symbol"),
            "expiration": str(
                wanted.get("expiration") or ""
            )[:10],
            "strike": wanted.get("strike"),
            "option_right": self._normalize_right(
                wanted.get("option_right")
            ),
            "bid": None,
            "ask": None,
            "mid": None,
            "spread": None,
            "spread_pct": None,
            "quote_time": None,
            "quote_resolution_state": state,
            "execution_reject_reasons": [state],
            "error_message": error_message,
            "source": (
                "quantconnect_exact_contract_quote_bar_history"
            ),
        }

    def _write_outputs(self):
        prefix = "_".join(
            (
                OBJECT_STORE_ROOT,
                self._safe_key_text(RUN_ID),
                BATCH_ID,
            )
        )

        total_parts = max(
            1,
            int(
                math.ceil(
                    len(self.rows) / float(ROWS_PER_PART)
                )
            ),
        )
        part_keys = []

        for index in range(total_parts):
            part_rows = self.rows[
                index * ROWS_PER_PART:
                (index + 1) * ROWS_PER_PART
            ]
            raw = "\n".join(
                json.dumps(
                    row,
                    sort_keys=True,
                    default=str,
                )
                for row in part_rows
            ).encode("utf-8")
            compressed = gzip.compress(raw)
            encoded = base64.b64encode(compressed).decode("ascii")
            part_id = str(index + 1).zfill(6)
            key = (
                prefix
                + "_part_"
                + part_id
                + "_jsonl_gz_b64"
            )

            self.ObjectStore.Save(
                key,
                json.dumps({
                    "artifact_type": (
                        "signalforge_exact_option_quote_part"
                    ),
                    "schema_version": "1.0",
                    "run_id": RUN_ID,
                    "source_mode": SOURCE_MODE,
                    "batch_id": BATCH_ID,
                    "part_id": part_id,
                    "total_parts": total_parts,
                    "encoding": "jsonl+gzip+base64",
                    "compressed_sha256": hashlib.sha256(
                        compressed
                    ).hexdigest(),
                    "row_count": len(part_rows),
                    "payload": encoded,
                }, sort_keys=True),
            )
            part_keys.append(key)

        summary = {
            "artifact_type": (
                "signalforge_exact_option_quote_batch_summary"
            ),
            "schema_version": "1.0",
            "run_id": RUN_ID,
            "source_mode": SOURCE_MODE,
            "batch_id": BATCH_ID,
            "object_store_prefix": prefix,
            "expected_contract_count": int(
                BATCH.get("contract_count") or 0
            ),
            "processed_contract_count": (
                self.processed_contract_count
            ),
            "success_contract_count": (
                self.success_contract_count
            ),
            "missing_contract_count": (
                self.missing_contract_count
            ),
            "error_contract_count": (
                self.error_contract_count
            ),
            "row_count": len(self.rows),
            "part_count": total_parts,
            "part_keys": part_keys,
        }

        manifest_key = prefix + "_manifest_json"
        self.ObjectStore.Save(
            manifest_key,
            json.dumps(summary, sort_keys=True),
        )

        self.SetRuntimeStatistic(
            "SignalForgeQuoteState",
            "object_store_written",
        )
        self.SetRuntimeStatistic(
            "SignalForgeQuoteManifestKey",
            manifest_key,
        )
        self.SetRuntimeStatistic(
            "SignalForgeQuoteProcessed",
            str(self.processed_contract_count),
        )
        self.SetRuntimeStatistic(
            "SignalForgeQuoteSuccess",
            str(self.success_contract_count),
        )
        self.SetRuntimeStatistic(
            "SignalForgeQuoteMissing",
            str(self.missing_contract_count),
        )
        self.SetRuntimeStatistic(
            "SignalForgeQuoteErrors",
            str(self.error_contract_count),
        )

    def _write_failure(self, error_message, stacktrace):
        prefix = "_".join(
            (
                OBJECT_STORE_ROOT,
                self._safe_key_text(RUN_ID),
                BATCH_ID,
            )
        )
        key = prefix + "_failure_json"

        self.ObjectStore.Save(
            key,
            json.dumps({
                "artifact_type": (
                    "signalforge_exact_option_quote_batch_failure"
                ),
                "schema_version": "1.0",
                "run_id": RUN_ID,
                "source_mode": SOURCE_MODE,
                "batch_id": BATCH_ID,
                "error_message": error_message,
                "stacktrace": stacktrace,
                "processed_contract_count": (
                    self.processed_contract_count
                ),
            }, sort_keys=True),
        )

        self.SetRuntimeStatistic(
            "SignalForgeQuoteState",
            "failed",
        )
        self.SetRuntimeStatistic(
            "SignalForgeQuoteFailureKey",
            key,
        )

    def _safe_key_text(self, value):
        return "".join(
            character
            if character.isalnum()
            or character in ("_", "-")
            else "_"
            for character in str(value)
        )

    def _safe_float(self, value):
        try:
            if value is None:
                return None
            result = float(value)
            if math.isnan(result) or math.isinf(result):
                return None
            return result
        except Exception:
            return None

    def _normalize_right(self, value):
        text = str(value or "").strip().lower()
        if text in ("call", "c", "0"):
            return "call"
        if text in ("put", "p", "1"):
            return "put"
        return text
'''


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def split_payload(
    encoded: str,
    *,
    part_characters: int,
) -> list[str]:
    if part_characters <= 0:
        raise ValueError("part_characters must be positive")

    return [
        encoded[start:start + part_characters]
        for start in range(0, len(encoded), part_characters)
    ] or [""]


def generate_project(
    *,
    batch_path: Path,
    project_dir: Path,
    run_id: str,
    object_store_root: str,
    payload_part_characters: int,
    rows_per_part: int,
) -> dict[str, Any]:
    batch = load_json(batch_path)
    batch_id = str(batch.get("batch_id") or "")
    source_mode = str(batch.get("source_mode") or "")

    if not batch_id:
        raise ValueError(f"Batch has no batch_id: {batch_path}")

    if source_mode not in {"repair", "daily_refresh"}:
        raise ValueError(
            f"Unsupported source_mode for {batch_id}: {source_mode!r}"
        )

    canonical_raw = json.dumps(
        batch,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    compressed = gzip.compress(canonical_raw, compresslevel=9)
    encoded = base64.b64encode(compressed).decode("ascii")
    payload_parts = split_payload(
        encoded,
        part_characters=payload_part_characters,
    )

    project_dir.mkdir(parents=True, exist_ok=True)
    imports = []
    references = []
    payload_files = []

    for index, part in enumerate(payload_parts):
        module_name = (
            "sf_option_quote_payload_"
            + str(index).zfill(4)
        )
        variable_name = (
            "_SF_PAYLOAD_PART_"
            + str(index).zfill(4)
        )
        payload_path = project_dir / f"{module_name}.py"
        payload_path.write_text(
            "PART = " + repr(part) + "\n",
            encoding="utf-8",
        )

        imports.append(
            f"from {module_name} import PART as {variable_name}"
        )
        references.append(f"    {variable_name},")
        payload_files.append(str(payload_path))

    algorithm_source = ALGORITHM_TEMPLATE

    template_replacements = {
        "{payload_imports}": "\n".join(imports),
        "{batch_id!r}": repr(batch_id),
        "{run_id!r}": repr(run_id),
        "{source_mode!r}": repr(source_mode),
        "{object_store_root!r}": repr(object_store_root),
        "{rows_per_part}": str(rows_per_part),
        "{payload_parts}": "\n".join(references),
    }

    for token, value in template_replacements.items():
        if token not in algorithm_source:
            raise RuntimeError(
                "Missing algorithm template token: "
                + token
            )

        algorithm_source = algorithm_source.replace(
            token,
            value,
        )

    unresolved_tokens = [
        token
        for token in template_replacements
        if token in algorithm_source
    ]

    if unresolved_tokens:
        raise RuntimeError(
            "Unresolved algorithm template tokens: "
            + ", ".join(unresolved_tokens)
        )

    algorithm_source = algorithm_source.lstrip()

    compile(
        algorithm_source,
        str(project_dir / "main.py"),
        "exec",
    )

    main_path = project_dir / "main.py"
    main_path.write_text(
        algorithm_source,
        encoding="utf-8",
    )

    decoded = gzip.decompress(
        base64.b64decode("".join(payload_parts))
    )

    if decoded != canonical_raw:
        raise RuntimeError(
            f"Payload round trip failed: {batch_id}"
        )

    return {
        "batch_id": batch_id,
        "source_mode": source_mode,
        "request_count": int(
            batch.get("request_count") or 0
        ),
        "contract_count": int(
            batch.get("contract_count") or 0
        ),
        "project_dir": str(project_dir),
        "main_path": str(main_path),
        "payload_file_count": len(payload_files),
        "payload_files": payload_files,
        "compressed_bytes": len(compressed),
        "compressed_sha256": hashlib.sha256(
            compressed
        ).hexdigest(),
        "encoded_characters": len(encoded),
        "remove_security_present": (
            "RemoveSecurity" in algorithm_source
        ),
        "typed_quote_history_present": (
            "History[QuoteBar]" in algorithm_source
        ),
    }


def generate_all(
    *,
    batch_manifest_path: Path,
    output_dir: Path,
    run_id: str,
    object_store_root: str,
    payload_part_characters: int,
    rows_per_part: int,
    only_batch_ids: set[str],
) -> dict[str, Any]:
    manifest = load_json(batch_manifest_path)

    if not manifest.get("is_ready"):
        raise ValueError("Input batch manifest is not ready.")

    inventory = manifest.get("batch_inventory") or []
    projects_dir = output_dir / "projects"
    projects_dir.mkdir(parents=True, exist_ok=True)
    generated = []

    for item in inventory:
        batch_id = str(item.get("batch_id") or "")

        if only_batch_ids and batch_id not in only_batch_ids:
            continue

        batch_path = Path(str(item.get("json_path") or ""))
        if not batch_path.exists():
            raise FileNotFoundError(
                f"Missing batch JSON: {batch_path}"
            )

        generated.append(
            generate_project(
                batch_path=batch_path,
                project_dir=projects_dir / batch_id,
                run_id=run_id,
                object_store_root=object_store_root,
                payload_part_characters=(
                    payload_part_characters
                ),
                rows_per_part=rows_per_part,
            )
        )

    expected_batch_count = (
        len(only_batch_ids)
        if only_batch_ids
        else int(manifest.get("batch_count") or 0)
    )

    summary = {
        "adapter_type": (
            "signalforge_option_quote_backfill_algorithm_generator"
        ),
        "artifact_type": (
            "signalforge_option_quote_backfill_algorithm_"
            "generation_manifest"
        ),
        "is_ready": (
            len(generated) == expected_batch_count
            and all(
                row["remove_security_present"]
                and row["typed_quote_history_present"]
                for row in generated
            )
        ),
        "run_id": run_id,
        "object_store_root": object_store_root,
        "source_batch_manifest": str(batch_manifest_path),
        "source_contract_count": int(
            manifest.get("contract_count") or 0
        ),
        "expected_batch_count": expected_batch_count,
        "generated_batch_count": len(generated),
        "payload_part_characters": payload_part_characters,
        "rows_per_object_store_part": rows_per_part,
        "projects": generated,
        "canonical_mutation_policy": (
            "no_local_canonical_mutation"
        ),
    }

    summary_path = (
        output_dir
        / "signalforge_option_quote_backfill_algorithm_"
        "generation_manifest.json"
    )
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    summary["summary_path"] = str(summary_path)
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--batch-manifest",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--run-id",
        required=True,
    )
    parser.add_argument(
        "--object-store-root",
        default=DEFAULT_OBJECT_STORE_ROOT,
    )
    parser.add_argument(
        "--payload-part-characters",
        type=int,
        default=60000,
    )
    parser.add_argument(
        "--rows-per-part",
        type=int,
        default=500,
    )
    parser.add_argument(
        "--only-batch",
        action="append",
        default=[],
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()

    summary = generate_all(
        batch_manifest_path=args.batch_manifest,
        output_dir=args.output_dir,
        run_id=args.run_id,
        object_store_root=args.object_store_root,
        payload_part_characters=(
            args.payload_part_characters
        ),
        rows_per_part=args.rows_per_part,
        only_batch_ids=set(args.only_batch),
    )

    print(json.dumps(summary, indent=2, sort_keys=True))

    if not summary["is_ready"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
