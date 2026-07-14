from AlgorithmImports import *

import base64
import gzip
import json
import math
from collections import defaultdict
from datetime import date


class SignalForgeDailyEodCompleteOptionsSpySmokeAlgorithm(QCAlgorithm):

    EXPORTER_VERSION = "complete_options_v5_historical_filters_20260710"

    SYMBOL = "SPY"
    RUN_DATE = date(2026, 7, 9)

    MIN_DTE = 7
    MAX_DTE = 90

    MIN_MONEYNESS = 0.80
    MAX_MONEYNESS = 1.20

    MAX_SPREAD_PCT = 0.15
    MIN_OPEN_INTEREST = 100
    MIN_VOLUME = 1

    # QuantConnect strike offsets relative to the current ATM strike.
    UNIVERSE_STRIKES_BELOW = -100
    UNIVERSE_STRIKES_ABOVE = 100

    # Preserve contiguous strikes around ATM for spreads,
    # calendars, diagonals, butterflies, and condors.
    ATM_STRIKES_EACH_SIDE = 10

    # Preserve a broader volatility surface without calculating
    # Greeks for every contract in the subscribed chain.
    TARGET_MONEYNESS = [
        0.80,
        0.85,
        0.90,
        0.95,
        0.97,
        0.98,
        0.99,
        1.00,
        1.01,
        1.02,
        1.03,
        1.05,
        1.10,
        1.15,
        1.20,
    ]

    SNAPSHOT_HOUR = 15
    SNAPSHOT_MINUTE = 55

    PAYLOAD_FILE_NAMES = [
        "underlying_eod_prices.json",
        "option_universe_eod.json",
        "option_quote_eod.json",
        "manifest.json",
    ]

    def initialize(self) -> None:
        self.set_start_date(
            self.RUN_DATE.year,
            self.RUN_DATE.month,
            self.RUN_DATE.day,
        )
        self.set_end_date(
            self.RUN_DATE.year,
            self.RUN_DATE.month,
            self.RUN_DATE.day,
        )
        self.set_cash(100000)
        self.set_time_zone(TimeZones.NEW_YORK)

        self._export_date = self.RUN_DATE.isoformat()
        self._date_key = self._export_date.replace("-", "")
        self._base_key = (
            f"signalforge/daily/{self._date_key}"
        )

        # Runtime state
        self._outputs_saved = False
        self._snapshot_captured = False
        self._snapshot_payloads_saved = False

        self._capture_error = None
        self._snapshot_time = None

        self._latest_chain_contract_count = 0
        self._preselected_contract_count = 0

        self._filter_counts = {
            "observed_chain_count": 0,
            "dte_pass_count": 0,
            "moneyness_pass_count": 0,
            "quote_complete_count": 0,
            "spread_pass_count": 0,
            "open_interest_pass_count": 0,
            "volume_pass_count": 0,
            "final_export_count": 0,
        }

        self._daily_bar = None
        self._option_snapshot_rows = []
        self._observed_expirations = []

        # Remove stale output for this smoke-test date.
        self._delete_existing_export_keys()

        # Canary write. This proves that the current algorithm started
        # and has Object Store write access even if subscription setup
        # or option processing later fails.
        self._write_status_manifest(
            status="initialization_started",
            blockers=[],
        )

        self.log(
            "SIGNALFORGE_EXPORTER_INITIALIZATION_STARTED "
            f"version={self.EXPORTER_VERSION} "
            f"base_key={self._base_key}"
        )

        # Warm up the underlying volatility/model inputs.
        self.set_warm_up(
            30,
            Resolution.DAILY,
        )

        self.universe_settings.asynchronous = True

        equity = self.add_equity(
            self.SYMBOL,
            Resolution.MINUTE,
            data_normalization_mode=(
                DataNormalizationMode.RAW
            ),
        )
        self._equity_symbol = equity.symbol

        option = self.add_option(
            self.SYMBOL,
            Resolution.MINUTE,
        )

        option.price_model = (
            OptionPriceModels
            .binomial_cox_ross_rubinstein()
        )

        option.set_filter(
            lambda universe: (
                universe
                .include_weeklys()
                .strikes(
                    self.UNIVERSE_STRIKES_BELOW,
                    self.UNIVERSE_STRIKES_ABOVE,
                )
                .expiration(
                    self.MIN_DTE,
                    self.MAX_DTE,
                )
            )
        )

        self._option_symbol = option.symbol

        self._write_status_manifest(
            status="initialized_waiting_for_option_snapshot",
            blockers=[],
        )

        self.log(
            "SIGNALFORGE_EXPORTER_INITIALIZED "
            f"version={self.EXPORTER_VERSION} "
            f"base_key={self._base_key}"
        )

    def on_data(self, slice_: Slice) -> None:
        if self.is_warming_up:
            return

        # Continue updating the underlying bar even after the option
        # snapshot has been captured. This gives the final export the
        # complete daily OHLCV observation.
        self._update_underlying_bar(slice_)

        if self._snapshot_captured:
            return

        if not self._is_snapshot_time():
            return

        chain = slice_.option_chains.get(
            self._option_symbol
        )

        if chain is None:
            return

        underlying_price = self._safe_float(
            self.securities[
                self._equity_symbol
            ].price
        )

        if (
            underlying_price is None
            or underlying_price <= 0
        ):
            return

        try:
            chain_contracts = list(chain)

            self._latest_chain_contract_count = len(
                chain_contracts
            )

            if not chain_contracts:
                return

            self._write_status_manifest(
                status="option_chain_received_preselecting",
                blockers=[],
                extra={
                    "latest_chain_contract_count": (
                        self._latest_chain_contract_count
                    ),
                },
            )

            preselected_contracts = (
                self._preselect_contracts(
                    contracts=chain_contracts,
                    underlying_price=underlying_price,
                )
            )

            self._preselected_contract_count = len(
                preselected_contracts
            )

            if not preselected_contracts:
                self._write_status_manifest(
                    status="option_chain_preselection_empty",
                    blockers=[
                        "no_contracts_survived_preselection"
                    ],
                )
                return

            selected_rows = []

            # IV and Greek properties are evaluated only after the
            # cheaper strike/moneyness preselection.
            for contract in preselected_contracts:
                row = self._build_contract_row(
                    contract=contract,
                    underlying_price=underlying_price,
                )

                if row is not None:
                    selected_rows.append(row)

            if not selected_rows:
                self._write_status_manifest(
                    status="option_feature_rows_empty",
                    blockers=[
                        "no_option_feature_rows_built"
                    ],
                )
                return

            observed_expirations = sorted(
                {
                    contract.expiry.date().isoformat()
                    for contract in chain_contracts
                    if self._contract_is_in_dte_range(
                        contract
                    )
                }
            )

            self._option_snapshot_rows = sorted(
                selected_rows,
                key=lambda row: (
                    row["expiration"],
                    row["right"],
                    row["strike"],
                ),
            )
            self._observed_expirations = (
                observed_expirations
            )
            self._snapshot_time = (
                self.time.isoformat()
            )
            self._capture_error = None

            # Save the option snapshot immediately. The final manifest
            # and complete underlying OHLCV are written at algorithm end.
            universe_rows = (
                self._build_option_universe_rows()
            )

            self._save_payload(
                key=(
                    f"{self._base_key}/"
                    "option_universe_eod.json"
                ),
                name="option_universe_eod",
                rows=universe_rows,
            )

            self._save_payload(
                key=(
                    f"{self._base_key}/"
                    "option_quote_eod.json"
                ),
                name="option_quote_eod",
                rows=self._option_snapshot_rows,
            )

            self._snapshot_payloads_saved = True
            self._snapshot_captured = True

            selected_expirations = sorted(
                {
                    row["expiration"]
                    for row in self._option_snapshot_rows
                }
            )

            self._write_status_manifest(
                status=(
                    "option_snapshot_saved_"
                    "waiting_for_close"
                ),
                blockers=[],
                extra={
                    "option_snapshot_time": (
                        self._snapshot_time
                    ),
                    "latest_chain_contract_count": (
                        self._latest_chain_contract_count
                    ),
                    "preselected_contract_count": (
                        self._preselected_contract_count
                    ),
                    "option_universe_row_count": len(
                        universe_rows
                    ),
                    "option_quote_row_count": len(
                        self._option_snapshot_rows
                    ),
                    "observed_expiration_count": len(
                        self._observed_expirations
                    ),
                    "selected_expiration_count": len(
                        selected_expirations
                    ),
                    "observed_expirations": (
                        self._observed_expirations
                    ),
                    "selected_expirations": (
                        selected_expirations
                    ),
                },
            )

            self.log(
                "SIGNALFORGE_OPTION_SNAPSHOT_SAVED "
                f"chain_rows="
                f"{len(chain_contracts)} "
                f"preselected_rows="
                f"{len(preselected_contracts)} "
                f"selected_rows="
                f"{len(self._option_snapshot_rows)} "
                f"observed_expirations="
                f"{len(self._observed_expirations)} "
                f"selected_expirations="
                f"{len(selected_expirations)}"
            )

        except Exception as exc:
            self._capture_error = repr(exc)

            try:
                self._write_status_manifest(
                    status="option_snapshot_capture_failed",
                    blockers=[
                        "option_snapshot_capture_exception"
                    ],
                    error=self._capture_error,
                )
            except Exception as manifest_exc:
                self.error(
                    "SIGNALFORGE_CAPTURE_FAILURE_"
                    "MANIFEST_FAILED "
                    + repr(manifest_exc)
                )

            self.error(
                "SIGNALFORGE_OPTION_CAPTURE_FAILED "
                + self._capture_error
            )

    def on_end_of_algorithm(self) -> None:
        if self._outputs_saved:
            return

        try:
            self._write_complete_export()

        except Exception as exc:
            self._capture_error = repr(exc)

            try:
                self._write_status_manifest(
                    status="end_of_algorithm_export_failed",
                    blockers=[
                        "end_of_algorithm_export_exception"
                    ],
                    error=self._capture_error,
                )
            except Exception as manifest_exc:
                self.error(
                    "SIGNALFORGE_FAILURE_MANIFEST_FAILED "
                    + repr(manifest_exc)
                )

            self.error(
                "SIGNALFORGE_END_EXPORT_FAILED "
                + self._capture_error
            )

    def _delete_existing_export_keys(self) -> None:
        for file_name in self.PAYLOAD_FILE_NAMES:
            key = (
                f"{self._base_key}/{file_name}"
            )

            try:
                if self.object_store.contains_key(key):
                    self.object_store.delete(key)

                    self.log(
                        "SIGNALFORGE_DELETED_STALE_KEY "
                        f"key={key}"
                    )

            except Exception as exc:
                self.error(
                    "SIGNALFORGE_STALE_KEY_DELETE_WARNING "
                    f"key={key} "
                    f"error={repr(exc)}"
                )

    def _write_status_manifest(
        self,
        status,
        blockers,
        error=None,
        extra=None,
    ) -> None:
        manifest = {
            "adapter_type": (
                "signalforge_quantconnect_daily_eod_"
                "complete_options_exporter"
            ),
            "artifact_type": (
                "signalforge_quantconnect_daily_eod_"
                "delta_manifest"
            ),
            "exporter_version": (
                self.EXPORTER_VERSION
            ),
            "export_date": self._export_date,
            "object_store_base_key": (
                self._base_key
            ),
            "status": status,
            "is_ready": status == "complete",
            "blocker_count": len(blockers),
            "blockers": list(blockers),
            "warning_count": 0,
            "warnings": [],
            "error": error,
            "latest_chain_contract_count": (
                self._latest_chain_contract_count
            ),
            "preselected_contract_count": (
                self._preselected_contract_count
            ),
            "snapshot_captured": (
                self._snapshot_captured
            ),
            "snapshot_payloads_saved": (
                self._snapshot_payloads_saved
            ),
            "option_snapshot_time": (
                self._snapshot_time
            ),
            "underlying_eod_price_row_count": (
                1 if self._daily_bar is not None else 0
            ),
            "option_universe_row_count": (
                len(self._option_snapshot_rows)
            ),
            "option_quote_row_count": (
                len(self._option_snapshot_rows)
            ),
        }

        if extra:
            manifest.update(extra)

        key = f"{self._base_key}/manifest.json"

        self._save_json_text(
            key=key,
            value=manifest,
        )

        self.log(
            "SIGNALFORGE_STATUS_MANIFEST_SAVED "
            f"status={status} "
            f"key={key}"
        )

    def _is_snapshot_time(self) -> bool:
        if self.time.hour > self.SNAPSHOT_HOUR:
            return True

        return (
            self.time.hour == self.SNAPSHOT_HOUR
            and self.time.minute
            >= self.SNAPSHOT_MINUTE
        )

    def _contract_is_in_dte_range(
        self,
        contract,
    ) -> bool:
        dte = (
            contract.expiry.date()
            - self.time.date()
        ).days

        return self.MIN_DTE <= dte <= self.MAX_DTE

    def _update_underlying_bar(
        self,
        slice_: Slice,
    ) -> None:
        bar = slice_.bars.get(
            self._equity_symbol
        )

        if bar is None:
            return

        if self._daily_bar is None:
            self._daily_bar = {
                "open": float(bar.open),
                "high": float(bar.high),
                "low": float(bar.low),
                "close": float(bar.close),
                "volume": float(bar.volume),
            }
            return

        self._daily_bar["high"] = max(
            self._daily_bar["high"],
            float(bar.high),
        )

        self._daily_bar["low"] = min(
            self._daily_bar["low"],
            float(bar.low),
        )

        self._daily_bar["close"] = float(
            bar.close
        )

        self._daily_bar["volume"] += float(
            bar.volume
        )

    def _preselect_contracts(
        self,
        contracts,
        underlying_price: float,
    ):
        """
        Apply the recovered historical broad option filter.

        No fixed row or contract cap is applied.
        """

        counts = {
            "observed_chain_count": len(contracts),
            "dte_pass_count": 0,
            "moneyness_pass_count": 0,
            "quote_complete_count": 0,
            "spread_pass_count": 0,
            "open_interest_pass_count": 0,
            "volume_pass_count": 0,
            "final_export_count": 0,
        }

        selected = {}

        for contract in contracts:
            expiration = (
                contract.expiry.date()
            )

            dte = (
                expiration
                - self.time.date()
            ).days

            if not (
                self.MIN_DTE
                <= dte
                <= self.MAX_DTE
            ):
                continue

            counts[
                "dte_pass_count"
            ] += 1

            strike = self._safe_float(
                contract.strike
            )

            if (
                strike is None
                or underlying_price is None
                or underlying_price <= 0
            ):
                continue

            moneyness = (
                strike
                / underlying_price
            )

            if not (
                self.MIN_MONEYNESS
                <= moneyness
                <= self.MAX_MONEYNESS
            ):
                continue

            counts[
                "moneyness_pass_count"
            ] += 1

            bid = self._safe_float(
                contract.bid_price
            )

            ask = self._safe_float(
                contract.ask_price
            )

            quote_complete = (
                bid is not None
                and ask is not None
                and bid >= 0
                and ask > 0
                and ask >= bid
            )

            if not quote_complete:
                continue

            counts[
                "quote_complete_count"
            ] += 1

            mid = (
                bid + ask
            ) / 2.0

            spread_pct = (
                (ask - bid) / mid
                if mid > 0
                else None
            )

            if (
                spread_pct is None
                or spread_pct
                > self.MAX_SPREAD_PCT
            ):
                continue

            counts[
                "spread_pass_count"
            ] += 1

            open_interest = (
                self._safe_float(
                    contract.open_interest
                )
            )

            if open_interest is None:
                open_interest = 0.0

            if (
                open_interest
                < self.MIN_OPEN_INTEREST
            ):
                continue

            counts[
                "open_interest_pass_count"
            ] += 1

            volume = self._safe_float(
                contract.volume
            )

            if volume is None:
                volume = 0.0

            if volume < self.MIN_VOLUME:
                continue

            counts[
                "volume_pass_count"
            ] += 1

            selected[
                contract.symbol
            ] = contract

        selected_contracts = sorted(
            selected.values(),
            key=lambda contract: (
                contract.expiry,
                str(contract.right),
                float(contract.strike),
            ),
        )

        counts[
            "final_export_count"
        ] = len(
            selected_contracts
        )

        self._filter_counts = counts

        self.log(
            "SIGNALFORGE_HISTORICAL_FILTER_COUNTS "
            + json.dumps(
                counts,
                sort_keys=True,
            )
        )

        return selected_contracts


    def _build_contract_row(
        self,
        contract,
        underlying_price,
    ):
        expiration_date = (
            contract.expiry.date()
        )
        quote_date = self.RUN_DATE

        dte = (
            expiration_date
            - quote_date
        ).days

        if not self.MIN_DTE <= dte <= self.MAX_DTE:
            return None

        right = (
            "call"
            if contract.right == OptionRight.CALL
            else "put"
        )

        strike = self._safe_float(
            contract.strike
        )

        if strike is None or strike <= 0:
            return None

        bid = self._safe_float(
            contract.bid_price
        )
        ask = self._safe_float(
            contract.ask_price
        )
        last = self._safe_float(
            contract.last_price
        )
        volume = self._safe_float(
            contract.volume
        )
        open_interest = self._safe_float(
            contract.open_interest
        )
        implied_volatility = self._safe_float(
            contract.implied_volatility
        )

        delta = None
        gamma = None
        theta = None
        vega = None

        try:
            greeks = contract.greeks

            delta = self._safe_float(
                greeks.delta
            )
            gamma = self._safe_float(
                greeks.gamma
            )
            theta = self._safe_float(
                greeks.theta
            )
            vega = self._safe_float(
                greeks.vega
            )

        except Exception as exc:
            self.debug(
                "SIGNALFORGE_GREEKS_READ_WARNING "
                f"contract={contract.symbol.value} "
                f"error={repr(exc)}"
            )

        quote_complete = (
            bid is not None
            and ask is not None
            and bid >= 0
            and ask >= bid
            and ask > 0
        )

        mid_price = None
        spread = None
        spread_pct = None

        if quote_complete:
            mid_price = (
                bid + ask
            ) / 2.0

            spread = ask - bid

            if mid_price > 0:
                spread_pct = (
                    spread / mid_price
                )

        greeks_complete = all(
            value is not None
            for value in [
                implied_volatility,
                delta,
                gamma,
                theta,
                vega,
            ]
        )

        moneyness = (
            strike / underlying_price
        )

        log_moneyness = math.log(
            moneyness
        )

        option_symbol = (
            contract.symbol.value
        )

        return {
            "date": quote_date.isoformat(),
            "quote_date": quote_date.isoformat(),
            "underlying_symbol": self.SYMBOL,
            "contract_symbol": option_symbol,
            "option_symbol": option_symbol,
            "expiration": (
                expiration_date.isoformat()
            ),
            "dte": dte,
            "right": right,
            "strike": strike,
            "underlying_price": (
                underlying_price
            ),
            "bid": bid,
            "ask": ask,
            "last": last,
            "mid_price": mid_price,
            "spread": spread,
            "spread_pct": spread_pct,
            "volume": volume,
            "open_interest": open_interest,
            "implied_volatility": (
                implied_volatility
            ),
            "delta": delta,
            "abs_delta": (
                abs(delta)
                if delta is not None
                else None
            ),
            "gamma": gamma,
            "theta": theta,
            "vega": vega,
            "is_call": right == "call",
            "is_put": right == "put",
            "moneyness": moneyness,
            "log_moneyness": (
                log_moneyness
            ),
            "quote_complete": (
                quote_complete
            ),
            "greeks_complete": (
                greeks_complete
            ),
            "open_interest_available": (
                open_interest is not None
            ),
            "volume_available": (
                volume is not None
            ),
            "source": (
                "quantconnect_option_chain_eod"
            ),
            "snapshot_time": (
                self.time.isoformat()
            ),
        }

    def _build_option_universe_rows(self):
        return [
            {
                "date": row["date"],
                "quote_date": row["quote_date"],
                "underlying_symbol": (
                    row["underlying_symbol"]
                ),
                "contract_symbol": (
                    row["contract_symbol"]
                ),
                "option_symbol": (
                    row["option_symbol"]
                ),
                "expiration": (
                    row["expiration"]
                ),
                "dte": row["dte"],
                "right": row["right"],
                "strike": row["strike"],
                "underlying_price": (
                    row["underlying_price"]
                ),
                "source": row["source"],
            }
            for row in self._option_snapshot_rows
        ]

    def _write_complete_export(self) -> None:
        if self._outputs_saved:
            return

        blockers = []
        warnings = []

        if self._daily_bar is None:
            blockers.append(
                "underlying_daily_bar_not_captured"
            )

        if not self._snapshot_captured:
            blockers.append(
                "complete_option_snapshot_not_captured"
            )

        if not self._option_snapshot_rows:
            blockers.append(
                "option_snapshot_rows_empty"
            )

        if not self._snapshot_payloads_saved:
            blockers.append(
                "option_snapshot_payloads_not_saved"
            )

        if self._capture_error is not None:
            warnings.append(
                "option_capture_error_was_recorded"
            )

        underlying_rows = []

        if self._daily_bar is not None:
            underlying_rows.append({
                "date": self._export_date,
                "symbol": self.SYMBOL,
                "open": self._daily_bar["open"],
                "high": self._daily_bar["high"],
                "low": self._daily_bar["low"],
                "close": self._daily_bar["close"],
                "volume": self._daily_bar["volume"],
                "source": (
                    "quantconnect_daily_delta"
                ),
            })

        option_universe_rows = (
            self._build_option_universe_rows()
        )

        option_quote_rows = list(
            self._option_snapshot_rows
        )

        selected_expirations = sorted(
            {
                row["expiration"]
                for row in option_quote_rows
            }
        )

        if len(selected_expirations) < 2:
            blockers.append(
                "term_structure_requires_at_least_"
                "two_expirations"
            )

        missing_observed_expirations = sorted(
            set(self._observed_expirations)
            - set(selected_expirations)
        )

        if missing_observed_expirations:
            blockers.append(
                "selected_rows_missing_observed_"
                "expirations"
            )

        row_count = len(
            option_quote_rows
        )

        quote_complete_count = sum(
            bool(row["quote_complete"])
            for row in option_quote_rows
        )

        greeks_complete_count = sum(
            bool(row["greeks_complete"])
            for row in option_quote_rows
        )

        open_interest_available_count = sum(
            bool(
                row["open_interest_available"]
            )
            for row in option_quote_rows
        )

        if (
            row_count > 0
            and quote_complete_count != row_count
        ):
            blockers.append(
                "selected_rows_have_incomplete_quotes"
            )

        if (
            row_count > 0
            and greeks_complete_count != row_count
        ):
            blockers.append(
                "selected_rows_have_incomplete_"
                "greeks_or_iv"
            )

        if (
            row_count > 0
            and open_interest_available_count
            != row_count
        ):
            blockers.append(
                "selected_rows_have_missing_"
                "open_interest"
            )

        rows_by_expiration = defaultdict(int)
        rows_by_dte_bucket = defaultdict(int)

        for row in option_quote_rows:
            rows_by_expiration[
                row["expiration"]
            ] += 1

            rows_by_dte_bucket[
                self._dte_bucket(
                    row["dte"]
                )
            ] += 1

        front_expiration = (
            selected_expirations[0]
            if selected_expirations
            else None
        )

        back_expiration = (
            selected_expirations[1]
            if len(selected_expirations) >= 2
            else None
        )

        front_rows = [
            row
            for row in option_quote_rows
            if row["expiration"]
            == front_expiration
        ]

        back_rows = [
            row
            for row in option_quote_rows
            if row["expiration"]
            == back_expiration
        ]

        front_dte = (
            front_rows[0]["dte"]
            if front_rows
            else None
        )

        back_dte = (
            back_rows[0]["dte"]
            if back_rows
            else None
        )

        payload_reports = []

        payload_reports.append(
            self._save_payload(
                key=(
                    f"{self._base_key}/"
                    "underlying_eod_prices.json"
                ),
                name="underlying_eod_prices",
                rows=underlying_rows,
            )
        )

        payload_reports.append(
            self._save_payload(
                key=(
                    f"{self._base_key}/"
                    "option_universe_eod.json"
                ),
                name="option_universe_eod",
                rows=option_universe_rows,
            )
        )

        payload_reports.append(
            self._save_payload(
                key=(
                    f"{self._base_key}/"
                    "option_quote_eod.json"
                ),
                name="option_quote_eod",
                rows=option_quote_rows,
            )
        )

        is_ready = len(blockers) == 0

        manifest = {
            "adapter_type": (
                "signalforge_quantconnect_daily_eod_"
                "complete_options_exporter"
            ),
            "artifact_type": (
                "signalforge_quantconnect_daily_eod_"
                "delta_manifest"
            ),
            "exporter_version": (
                self.EXPORTER_VERSION
            ),
            "export_date": self._export_date,
            "object_store_base_key": (
                self._base_key
            ),
            "status": (
                "complete"
                if is_ready
                else "blocked"
            ),
            "is_ready": is_ready,
            "blocker_count": len(blockers),
            "blockers": blockers,
            "warning_count": len(warnings),
            "warnings": warnings,
            "capture_error": (
                self._capture_error
            ),
            "symbol_count": 1,
            "symbols": [self.SYMBOL],
            "latest_chain_contract_count": (
                self._latest_chain_contract_count
            ),
            "preselected_contract_count": (
                self._preselected_contract_count
            ),
            "snapshot_captured": (
                self._snapshot_captured
            ),
            "snapshot_payloads_saved": (
                self._snapshot_payloads_saved
            ),
            "option_snapshot_time": (
                self._snapshot_time
            ),
            "underlying_eod_price_row_count": len(
                underlying_rows
            ),
            "option_universe_row_count": len(
                option_universe_rows
            ),
            "option_quote_row_count": len(
                option_quote_rows
            ),
            "term_structure": {
                "minimum_required_expiration_count": 2,
                "observed_expiration_count": len(
                    self._observed_expirations
                ),
                "selected_expiration_count": len(
                    selected_expirations
                ),
                "observed_expirations": (
                    self._observed_expirations
                ),
                "selected_expirations": (
                    selected_expirations
                ),
                "missing_observed_expirations": (
                    missing_observed_expirations
                ),
                "front_expiration": (
                    front_expiration
                ),
                "front_dte": front_dte,
                "front_contract_count": len(
                    front_rows
                ),
                "back_expiration": (
                    back_expiration
                ),
                "back_dte": back_dte,
                "back_contract_count": len(
                    back_rows
                ),
                "rows_by_expiration": dict(
                    sorted(
                        rows_by_expiration.items()
                    )
                ),
                "rows_by_dte_bucket": dict(
                    sorted(
                        rows_by_dte_bucket.items()
                    )
                ),
                "term_structure_ready": (
                    len(selected_expirations) >= 2
                    and not missing_observed_expirations
                ),
            },
            "feature_coverage": {
                "row_count": row_count,
                "quote_complete_count": (
                    quote_complete_count
                ),
                "quote_complete_coverage": (
                    quote_complete_count / row_count
                    if row_count
                    else 0.0
                ),
                "greeks_complete_count": (
                    greeks_complete_count
                ),
                "greeks_complete_coverage": (
                    greeks_complete_count / row_count
                    if row_count
                    else 0.0
                ),
                "open_interest_available_count": (
                    open_interest_available_count
                ),
                "open_interest_coverage": (
                    open_interest_available_count
                    / row_count
                    if row_count
                    else 0.0
                ),
            },
            "selection_policy": {
                "minimum_dte": self.MIN_DTE,
                "maximum_dte": self.MAX_DTE,
                "historical_broad_filter_active": True,
                "minimum_moneyness": self.MIN_MONEYNESS,
                "maximum_moneyness": self.MAX_MONEYNESS,
                "maximum_spread_pct": self.MAX_SPREAD_PCT,
                "minimum_open_interest": self.MIN_OPEN_INTEREST,
                "minimum_volume": self.MIN_VOLUME,
                "fixed_contract_cap": None,
                "universe_strikes_below": (
                    self.UNIVERSE_STRIKES_BELOW
                ),
                "universe_strikes_above": (
                    self.UNIVERSE_STRIKES_ABOVE
                ),
                "atm_strikes_each_side": (
                    self.ATM_STRIKES_EACH_SIDE
                ),
                "target_moneyness": (
                    self.TARGET_MONEYNESS
                ),
                "global_contract_cap": None,
                "expiration_policy": (
                    "preserve_every_observed_"
                    "expiration"
                ),
                "purpose": (
                    "term_structure_skew_and_"
                    "strategy_construction"
                ),
            },
            "payload_reports": (
                payload_reports
            ),
        }

        manifest_key = (
            f"{self._base_key}/manifest.json"
        )

        self._save_json_text(
            key=manifest_key,
            value=manifest,
        )

        # Set only after all payloads and the final manifest have
        # successfully been written.
        self._outputs_saved = True

        self.log(
            "SIGNALFORGE_COMPLETE_EXPORT_SAVED "
            f"version={self.EXPORTER_VERSION} "
            f"base_key={self._base_key} "
            f"is_ready={manifest['is_ready']} "
            f"blocker_count="
            f"{manifest['blocker_count']} "
            f"option_rows={row_count} "
            f"expiration_count="
            f"{len(selected_expirations)}"
        )

        self.log(
            "SIGNALFORGE_COMPLETE_EXPORT_SUMMARY "
            + json.dumps(
                {
                    "is_ready": (
                        manifest["is_ready"]
                    ),
                    "blocker_count": (
                        manifest["blocker_count"]
                    ),
                    "option_row_count": (
                        row_count
                    ),
                    "expiration_count": len(
                        selected_expirations
                    ),
                    "front_dte": front_dte,
                    "back_dte": back_dte,
                    "quote_coverage": (
                        manifest[
                            "feature_coverage"
                        ][
                            "quote_complete_coverage"
                        ]
                    ),
                    "greeks_coverage": (
                        manifest[
                            "feature_coverage"
                        ][
                            "greeks_complete_coverage"
                        ]
                    ),
                    "open_interest_coverage": (
                        manifest[
                            "feature_coverage"
                        ][
                            "open_interest_coverage"
                        ]
                    ),
                },
                sort_keys=True,
            )
        )

    def _save_payload(
        self,
        key,
        name,
        rows,
    ):
        raw_text = "".join(
            json.dumps(
                row,
                separators=(",", ":"),
                sort_keys=True,
            )
            + "\n"
            for row in rows
        )

        raw_bytes = raw_text.encode(
            "utf-8"
        )

        compressed = gzip.compress(
            raw_bytes
        )

        payload_b64 = base64.b64encode(
            compressed
        ).decode("ascii")

        wrapper = {
            "artifact_type": (
                "signalforge_daily_eod_delta_payload"
            ),
            "encoding": (
                "jsonl+gzip+base64"
            ),
            "name": name,
            "key": key,
            "row_count": len(rows),
            "raw_bytes": len(raw_bytes),
            "gzip_bytes": len(compressed),
            "payload_b64": payload_b64,
        }

        encoded_wrapper = json.dumps(
            wrapper,
            separators=(",", ":"),
            sort_keys=True,
        )

        result = self.object_store.save(
            key,
            encoded_wrapper,
        )

        if result is False:
            raise RuntimeError(
                "Object Store save returned False "
                f"for {key}"
            )

        self.log(
            "SIGNALFORGE_PAYLOAD_SAVED "
            f"name={name} "
            f"key={key} "
            f"rows={len(rows)} "
            f"wrapper_bytes="
            f"{len(encoded_wrapper.encode('utf-8'))}"
        )

        return {
            "name": name,
            "key": key,
            "row_count": len(rows),
            "raw_bytes": len(raw_bytes),
            "gzip_bytes": len(compressed),
            "wrapper_bytes": len(
                encoded_wrapper.encode(
                    "utf-8"
                )
            ),
        }

    def _save_json_text(
        self,
        key,
        value,
    ) -> None:
        encoded = json.dumps(
            value,
            separators=(",", ":"),
            sort_keys=True,
        )

        result = self.object_store.save(
            key,
            encoded,
        )

        if result is False:
            raise RuntimeError(
                "Object Store save returned False "
                f"for {key}"
            )

    @staticmethod
    def _safe_float(value):
        if value is None:
            return None

        try:
            result = float(value)
        except Exception:
            return None

        if not math.isfinite(result):
            return None

        return result

    @staticmethod
    def _dte_bucket(dte):
        if dte <= 7:
            return "000_007"

        if dte <= 21:
            return "008_021"

        if dte <= 45:
            return "022_045"

        if dte <= 75:
            return "046_075"

        if dte <= 120:
            return "076_120"

        return "121_plus"