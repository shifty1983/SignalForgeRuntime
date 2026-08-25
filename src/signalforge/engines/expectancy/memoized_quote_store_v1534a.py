from __future__ import annotations

"""Semantics-preserving memoized QuoteHistoryStore for v1.5.34a.

The complete historical stream reuses the same contracts across very large
numbers of structures.  The frozen v1.5.29 labeler asks the store the same
(contract, horizon-window) questions repeatedly.  This wrapper caches those
answers without changing quote selection or chronology semantics.
"""


class MemoizedQuoteHistoryStore:
    def __init__(self, inner):
        self.inner = inner
        self._exact = {}
        self._future = {}
        self._underlying = {}
        self.exact_hits = 0
        self.exact_misses = 0
        self.future_hits = 0
        self.future_misses = 0
        self.underlying_hits = 0
        self.underlying_misses = 0

    def exact_quote(self, key, quote_date):
        cache_key = (key, quote_date)
        if cache_key in self._exact:
            self.exact_hits += 1
            return self._exact[cache_key]
        self.exact_misses += 1
        value = self.inner.exact_quote(key, quote_date)
        self._exact[cache_key] = value
        return value

    def first_quote_on_or_after(self, key, target_date, latest_date):
        cache_key = (key, target_date, latest_date)
        if cache_key in self._future:
            self.future_hits += 1
            return self._future[cache_key]
        self.future_misses += 1
        value = self.inner.first_quote_on_or_after(
            key, target_date, latest_date
        )
        self._future[cache_key] = value
        return value

    def first_underlying_on_or_after(self, symbol, target_date, latest_date):
        cache_key = (str(symbol).upper(), target_date, latest_date)
        if cache_key in self._underlying:
            self.underlying_hits += 1
            return self._underlying[cache_key]
        self.underlying_misses += 1
        value = self.inner.first_underlying_on_or_after(
            symbol, target_date, latest_date
        )
        self._underlying[cache_key] = value
        return value

    def counters(self):
        return {
            "exact_hits": self.exact_hits,
            "exact_misses": self.exact_misses,
            "future_hits": self.future_hits,
            "future_misses": self.future_misses,
            "underlying_hits": self.underlying_hits,
            "underlying_misses": self.underlying_misses,
            "exact_cache_size": len(self._exact),
            "future_cache_size": len(self._future),
            "underlying_cache_size": len(self._underlying),
        }
