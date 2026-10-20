"""Single bounded dynamic shard adapter for current historical stage owners."""
from __future__ import annotations
import concurrent.futures as cf
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Mapping

@dataclass(frozen=True)
class ShardSpec:
    shard_id: str
    payload: Any

def run_dynamic_shards(worker: Callable[[Any], Mapping[str, Any]], shards: Iterable[ShardSpec], *, max_workers: int = 10) -> list[Mapping[str, Any]]:
    """Run fine-grained immutable shards with bounded completion-driven submission."""
    queue = list(shards)
    if max_workers < 1:
        raise ValueError("max_workers must be positive")
    out: dict[str, Mapping[str, Any]] = {}
    pending: dict[cf.Future, ShardSpec] = {}
    next_i = 0
    with cf.ProcessPoolExecutor(max_workers=max_workers) as pool:
        while next_i < len(queue) and len(pending) < max_workers:
            s = queue[next_i]; pending[pool.submit(worker, s.payload)] = s; next_i += 1
        while pending:
            done, _ = cf.wait(pending, return_when=cf.FIRST_COMPLETED)
            for fut in done:
                spec = pending.pop(fut)
                result = dict(fut.result())
                result.setdefault("shard_id", spec.shard_id)
                out[spec.shard_id] = result
                if next_i < len(queue):
                    s = queue[next_i]; pending[pool.submit(worker, s.payload)] = s; next_i += 1
    return [out[k] for k in sorted(out)]

