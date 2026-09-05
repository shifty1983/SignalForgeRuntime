"""Thin binding for the accepted synthetic first-date replay seed."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def bind_initial_seed(seed_state_path: Path) -> dict[str, Any]:
    """Read the accepted seed artifact and emit the replay seed contract only."""
    import json
    source = json.loads(seed_state_path.read_text(encoding="utf-8"))
    if source.get("seed_state_mode") != "SYNTHETIC_REPLAY_SEED_INITIALIZATION":
        raise ValueError("unexpected seed mode")
    if int(source.get("incumbent_count", -1)) != 0 or source.get("positions") != []:
        raise ValueError("seed is not the accepted zero-incumbent initializer")
    return {
        "seed_state_mode": "SYNTHETIC_REPLAY_SEED_INITIALIZATION",
        "initial_incumbent_count": 0,
        "incumbents": [],
    }
