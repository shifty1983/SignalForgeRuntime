"""Checkpoint-safe coordinator for future in-process Stage 13-18 handoff."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping
import json

@dataclass
class Handoff:
    stage: int
    rows: Any
    source_mode: str

def durable_then_handoff(stage: int, rows: Any, checkpoint: Path, *, validate: Callable[[Any], Mapping[str, Any]]) -> Handoff:
    """Validate and atomically persist a stage result before handing it onward."""
    report = dict(validate(rows))
    if not report.get("valid", False):
        raise ValueError(f"stage_{stage}_validation_failed")
    tmp = checkpoint.with_suffix(checkpoint.suffix + ".tmp")
    tmp.write_text(json.dumps(report, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(checkpoint)
    return Handoff(stage, rows, "IN_PROCESS")

