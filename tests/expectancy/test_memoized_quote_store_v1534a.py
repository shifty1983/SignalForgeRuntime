from datetime import date

from signalforge.engines.expectancy.memoized_quote_store_v1534a import (
    MemoizedQuoteHistoryStore,
)


class Inner:
    def __init__(self):
        self.calls = {"exact":0, "future":0, "underlying":0}

    def exact_quote(self, key, d):
        self.calls["exact"] += 1
        return ("exact", key, d)

    def first_quote_on_or_after(self, key, target, latest):
        self.calls["future"] += 1
        return ("future", key, target, latest)

    def first_underlying_on_or_after(self, symbol, target, latest):
        self.calls["underlying"] += 1
        return ("underlying", symbol, target, latest)


def test_repeated_calls_are_semantically_identical_and_cached():
    inner = Inner()
    store = MemoizedQuoteHistoryStore(inner)
    d1=date(2025,1,1); d2=date(2025,1,20); d3=date(2025,1,23)
    key=("SPY","2025-03-21","call",100.0)

    a=store.exact_quote(key,d1)
    b=store.exact_quote(key,d1)
    assert a == b
    assert inner.calls["exact"] == 1

    a=store.first_quote_on_or_after(key,d2,d3)
    b=store.first_quote_on_or_after(key,d2,d3)
    assert a == b
    assert inner.calls["future"] == 1

    a=store.first_underlying_on_or_after("SPY",d2,d3)
    b=store.first_underlying_on_or_after("SPY",d2,d3)
    assert a == b
    assert inner.calls["underlying"] == 1

    c=store.counters()
    assert c["exact_hits"] == 1
    assert c["future_hits"] == 1
    assert c["underlying_hits"] == 1


def test_none_results_are_cached_too():
    class NoneInner:
        def __init__(self): self.calls=0
        def exact_quote(self,*a): return None
        def first_quote_on_or_after(self,*a):
            self.calls += 1
            return None
        def first_underlying_on_or_after(self,*a): return None

    inner=NoneInner()
    store=MemoizedQuoteHistoryStore(inner)
    key=("SPY","x","call",100.0)
    d1=date(2025,1,1); d2=date(2025,1,3)
    assert store.first_quote_on_or_after(key,d1,d2) is None
    assert store.first_quote_on_or_after(key,d1,d2) is None
    assert inner.calls == 1
