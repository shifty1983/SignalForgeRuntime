from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

SOURCE_NAMES = ("fred", "market_price", "options")

def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def atomic_write_json(path: Path, payload: Any):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".partial")
    temp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(temp, path)

def parse_date(s: str) -> dt.date:
    return dt.date.fromisoformat(str(s))

def validate_range(start: str, end: str):
    a, b = parse_date(start), parse_date(end)
    if b < a:
        raise ValueError(f"EndDate {end} precedes StartDate {start}")
    return a, b

def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()

def read_text_safe(path: Path, max_bytes: int = 2_000_000) -> str:
    try:
        if path.stat().st_size > max_bytes:
            return ""
        return path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""

def normalize_rel(repo: Path, path: Path) -> str:
    try:
        return str(path.resolve().relative_to(repo.resolve())).replace("\\", "/")
    except Exception:
        return str(path.resolve())

def invocation_capabilities(path: Path, text: str):
    lower = text.lower()
    suffix = path.suffix.lower()
    caps = {
        "repository_root": False,
        "start_date": False,
        "end_date": False,
        "symbols": False,
        "force": False,
        "workers": False,
        "source_specific": [],
    }
    for token, key in (
        ("repositoryroot", "repository_root"),
        ("repository-root", "repository_root"),
        ("startdate", "start_date"),
        ("start-date", "start_date"),
        ("enddate", "end_date"),
        ("end-date", "end_date"),
        ("symbols", "symbols"),
        ("force", "force"),
        ("workers", "workers"),
    ):
        if token in lower:
            caps[key] = True
    return caps
