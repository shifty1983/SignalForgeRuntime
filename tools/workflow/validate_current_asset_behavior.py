from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Mapping

REPO = Path(r"C:\Users\02011715\Documents\SignalForgeRuntime")
SOURCE = REPO / "artifacts" / "current_run" / "00_sources" / "market_price" / "signalforge_qc_replay_market_price_behavior_input.json"
OUT_DIR = REPO / "artifacts" / "current_run" / "01_state" / "asset_behavior"
RESULT = OUT_DIR / "signalforge_asset_behavior_from_market_price_history.json"
SUMMARY = OUT_DIR / "signalforge_asset_behavior_from_market_price_history_summary.json"
VALIDATION = OUT_DIR / "refresh_summary.json"
MANIFEST = REPO / "artifacts" / "current_run" / "workflow_manifest.json"
TARGET_DATE = "2026-08-24"

DATE_KEYS = {
    "date", "quote_date", "feature_date", "market_date", "trade_date",
    "observation_date", "as_of_date", "asof_date"
}

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def date10(v: Any) -> str | None:
    if not isinstance(v, str):
        return None
    s = v.strip()
    if len(s) < 10:
        return None
    d = s[:10]
    if len(d) == 10 and d[4] == "-" and d[7] == "-":
        return d
    return None

def scan_dates(obj: Any) -> tuple[str | None, str | None, int]:
    lo = None
    hi = None
    count = 0
    stack = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, Mapping):
            for k, v in cur.items():
                if str(k).lower() in DATE_KEYS:
                    d = date10(v)
                    if d:
                        count += 1
                        lo = d if lo is None or d < lo else lo
                        hi = d if hi is None or d > hi else hi
                if isinstance(v, (dict, list)):
                    stack.append(v)
        elif isinstance(cur, list):
            stack.extend(cur)
    return lo, hi, count

def main() -> int:
    required = [SOURCE, RESULT, SUMMARY]
    for path in required:
        if not path.exists():
            raise FileNotFoundError(path)

    source_obj = json.loads(SOURCE.read_text(encoding="utf-8-sig"))
    result_obj = json.loads(RESULT.read_text(encoding="utf-8-sig"))
    summary_obj = json.loads(SUMMARY.read_text(encoding="utf-8-sig"))

    source_min, source_max, source_date_fields = scan_dates(source_obj)

    behaviors = result_obj.get("asset_behaviors")
    if not isinstance(behaviors, list):
        # Some file writers may nest the engine result.
        nested = result_obj.get("result")
        if isinstance(nested, Mapping):
            behaviors = nested.get("asset_behaviors")
    if not isinstance(behaviors, list):
        behaviors = []

    ready = bool(summary_obj.get("is_ready")) and int(summary_obj.get("blocker_count") or 0) == 0
    target_current = source_max == TARGET_DATE
    behavior_count = len(behaviors)
    observed = int(summary_obj.get("observed_symbol_count") or 0)
    summary_ready_count = int(
        ((summary_obj.get("asset_behavior_summary") or {}).get("ready_symbol_count")) or 0
    )

    gates = {
        "engine_is_ready": ready,
        "source_max_date_matches_target": target_current,
        "nonzero_asset_behavior_count": behavior_count > 0,
        "result_count_matches_observed_symbol_count": (
            observed == 0 or behavior_count == observed
        ),
        "result_count_matches_ready_symbol_count": (
            summary_ready_count == 0 or behavior_count == summary_ready_count
        ),
    }
    is_ready = all(gates.values())

    payload = {
        "artifact_type": "signalforge_current_asset_behavior_refresh",
        "version": "1.0.0",
        "is_ready": is_ready,
        "target_date": TARGET_DATE,
        "engine": "signalforge.engines.behavior.market_price_behavior_cli",
        "parameters": {
            "short_window": 20,
            "long_window": 50,
            "annualization_factor": 252,
        },
        "source": str(SOURCE),
        "source_sha256": sha256(SOURCE),
        "source_date_range": [source_min, source_max],
        "source_date_field_count": source_date_fields,
        "result": str(RESULT),
        "result_sha256": sha256(RESULT),
        "engine_summary": str(SUMMARY),
        "engine_summary_sha256": sha256(SUMMARY),
        "asset_behavior_count": behavior_count,
        "observed_symbol_count": observed,
        "ready_symbol_count": summary_ready_count,
        "gates": gates,
    }

    VALIDATION.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    if MANIFEST.exists():
        try:
            manifest = json.loads(MANIFEST.read_text(encoding="utf-8-sig"))
        except Exception:
            manifest = {}
    else:
        manifest = {}

    manifest.setdefault("artifact_type", "signalforge_current_run_manifest")
    stages = manifest.setdefault("stages", {})
    stages["01B_asset_behavior"] = {
        "state": "ready" if is_ready else "blocked",
        "target_date": TARGET_DATE,
        "source": str(SOURCE.relative_to(REPO)),
        "output": str(RESULT.relative_to(REPO)),
        "summary": str(VALIDATION.relative_to(REPO)),
        "asset_behavior_count": behavior_count,
        "source_max_date": source_max,
        "result_sha256": payload["result_sha256"],
    }
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    print("\n--- current Asset Behavior refresh compact ---")
    print(f"is_ready:                  {is_ready}")
    print(f"source date range:         {source_min} .. {source_max}")
    print(f"target date:               {TARGET_DATE}")
    print(f"asset behavior count:      {behavior_count:,}")
    print(f"observed symbol count:     {observed:,}")
    print(f"ready symbol count:        {summary_ready_count:,}")
    print(f"engine blockers:           {int(summary_obj.get('blocker_count') or 0):,}")
    print(f"result sha256:             {payload['result_sha256']}")
    print(f"summary:                   {VALIDATION}")

    if is_ready:
        print("\nSTATUS: READY_FOR_DOWNSTREAM_USE")
        return 0

    print("\nSTATUS: BLOCKED")
    print(json.dumps(gates, indent=2))
    return 2

if __name__ == "__main__":
    raise SystemExit(main())
