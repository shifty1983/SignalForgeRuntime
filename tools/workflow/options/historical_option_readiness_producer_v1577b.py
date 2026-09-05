"""Successor readiness aggregation bound to the retained date-level ledger."""
from __future__ import annotations

from collections.abc import Iterable

def derive_readiness_session_count(rows: Iterable[dict]) -> int:
    ready_dates = {
        str(row['decision_date'])
        for row in rows
        if row.get('readiness_status') == 'READY'
    }
    return len(ready_dates)
