from __future__ import annotations
from typing import Any, Mapping, Sequence

def bind_candidate_rows(retained_rows: Sequence[Mapping[str, Any]], construction_index: Mapping[str, Mapping[str, Any]], decision_date: str) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Pure current-owner Stage-14 binding kernel; no file/checkpoint I/O."""
    bound=[]; missing=ambiguous=cross_date=0; seen=set()
    for retained in retained_rows:
        if retained.get('pareto_disposition') != 'RETAINED': continue
        key=str(retained['candidate_key']); source=construction_index.get(key)
        if source is None: missing += 1; continue
        if str(source.get('decision_date')) != decision_date: cross_date += 1
        identity=(key,int(retained['horizon_days']))
        if identity in seen: ambiguous += 1
        seen.add(identity); row=dict(retained); row['construction_source']=dict(source); bound.append(row)
    return bound, {'missing':missing,'ambiguous':ambiguous,'cross_date':cross_date}
