# Stage 41C generated QuantConnect daily EOD delta export template.
#
# Use this in QuantConnect to export only the latest daily delta needed by SignalForge.
# This is intentionally a compact template. Adjust SYMBOLS and EXPORT_DATE in QC.
#
# Expected Object Store / local output files:
# - signalforge/daily/YYYYMMDD/underlying_eod_prices.jsonl.gz
# - signalforge/daily/YYYYMMDD/option_universe_eod.jsonl.gz
# - signalforge/daily/YYYYMMDD/option_quote_eod.jsonl.gz
# - signalforge/daily/YYYYMMDD/manifest.json

from AlgorithmImports import *
import gzip
import json
from datetime import datetime, timedelta


class SignalForgeDailyEodDeltaExportAlgorithm(QCAlgorithm):

    SYMBOLS = [
        # Fill from your active SignalForge universe.
        # Example:
        # "SPY", "QQQ", "IWM"
    ]

    EXPORT_DATE = None  # Optional: "YYYY-MM-DD". If None, uses algorithm end date.
    LOOKBACK_DAYS = 1

    def Initialize(self):
        self.SetCash(100000)

        if self.EXPORT_DATE:
            end_dt = datetime.strptime(self.EXPORT_DATE, "%Y-%m-%d")
        else:
            end_dt = datetime.now()

        start_dt = end_dt - timedelta(days=max(1, int(self.LOOKBACK_DAYS)) + 7)

        self.SetStartDate(start_dt.year, start_dt.month, start_dt.day)
        self.SetEndDate(end_dt.year, end_dt.month, end_dt.day)

        self.underlyings = []

        for ticker in self.SYMBOLS:
            equity = self.AddEquity(ticker, Resolution.Daily)
            self.underlyings.append(equity.Symbol)

            option = self.AddOption(ticker, Resolution.Minute)
            option.SetFilter(lambda universe: universe.IncludeWeeklys().Expiration(1, 90).Strikes(-20, 20))

        self.exported = False

    def OnEndOfAlgorithm(self):
        export_date = self.EndDate.date()
        export_key_date = export_date.strftime("%Y%m%d")
        base_key = f"signalforge/daily/{export_key_date}"

        underlying_rows = self._build_underlying_eod_rows(export_date)
        option_universe_rows, option_quote_rows = self._build_option_rows(export_date)

        self._save_jsonl_gz(f"{base_key}/underlying_eod_prices.jsonl.gz", underlying_rows)
        self._save_jsonl_gz(f"{base_key}/option_universe_eod.jsonl.gz", option_universe_rows)
        self._save_jsonl_gz(f"{base_key}/option_quote_eod.jsonl.gz", option_quote_rows)

        manifest = {
            "artifact_type": "signalforge_quantconnect_daily_eod_delta_manifest",
            "export_date": export_date.isoformat(),
            "symbol_count": len(self.SYMBOLS),
            "underlying_eod_price_row_count": len(underlying_rows),
            "option_universe_row_count": len(option_universe_rows),
            "option_quote_row_count": len(option_quote_rows),
            "object_store_base_key": base_key,
            "warnings": [],
        }

        self.ObjectStore.Save(f"{base_key}/manifest.json", json.dumps(manifest, indent=2, sort_keys=True))
        self.Debug(json.dumps(manifest, sort_keys=True))

    def _build_underlying_eod_rows(self, export_date):
        rows = []

        for symbol in self.underlyings:
            history = self.History(symbol, 10, Resolution.Daily)

            if history.empty:
                continue

            try:
                last = history.loc[symbol].iloc[-1]
            except Exception:
                last = history.iloc[-1]

            rows.append({
                "date": export_date.isoformat(),
                "symbol": str(symbol.Value),
                "open": self._float(last.get("open")),
                "high": self._float(last.get("high")),
                "low": self._float(last.get("low")),
                "close": self._float(last.get("close")),
                "volume": self._float(last.get("volume")),
                "source": "quantconnect_daily_delta",
            })

        return rows

    def _build_option_rows(self, export_date):
        universe_rows = []
        quote_rows = []

        for underlying in self.underlyings:
            try:
                contracts = self.OptionChainProvider.GetOptionContractList(underlying, self.Time)
            except Exception as exc:
                self.Debug(f"Option contract list failed for {underlying}: {exc}")
                continue

            for contract_symbol in contracts:
                sid = contract_symbol.ID

                universe_row = {
                    "date": export_date.isoformat(),
                    "underlying_symbol": str(underlying.Value),
                    "contract_symbol": str(contract_symbol.Value),
                    "expiration": sid.Date.date().isoformat() if hasattr(sid.Date, "date") else str(sid.Date)[:10],
                    "strike": self._float(sid.StrikePrice),
                    "right": str(sid.OptionRight),
                    "source": "quantconnect_daily_delta",
                }

                universe_rows.append(universe_row)

                quote_row = dict(universe_row)
                quote_row.update({
                    "bid": None,
                    "ask": None,
                    "last": None,
                    "volume": None,
                    "open_interest": None,
                    "implied_volatility": None,
                    "delta": None,
                    "gamma": None,
                    "theta": None,
                    "vega": None,
                })

                try:
                    self.AddOptionContract(contract_symbol, Resolution.Minute)
                    hist = self.History(contract_symbol, 1, Resolution.Daily)

                    if not hist.empty:
                        try:
                            last = hist.loc[contract_symbol].iloc[-1]
                        except Exception:
                            last = hist.iloc[-1]

                        quote_row.update({
                            "bid": self._float(last.get("bidclose") or last.get("bid")),
                            "ask": self._float(last.get("askclose") or last.get("ask")),
                            "last": self._float(last.get("close") or last.get("lastprice")),
                            "volume": self._float(last.get("volume")),
                            "open_interest": self._float(last.get("openinterest") or last.get("open_interest")),
                        })

                except Exception:
                    pass

                quote_rows.append(quote_row)

        return universe_rows, quote_rows

    def _save_jsonl_gz(self, key, rows):
        payload = "".join(json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n" for row in rows)
        compressed = gzip.compress(payload.encode("utf-8"))

        # If SaveBytes is unavailable in your QC environment, replace this with
        # ObjectStore.Save(key, compressed.decode("latin1")) and decode accordingly locally.
        try:
            self.ObjectStore.SaveBytes(key, compressed)
        except Exception:
            self.ObjectStore.Save(key, compressed.decode("latin1"))

    def _float(self, value):
        try:
            if value is None:
                return None
            return float(value)
        except Exception:
            return None
