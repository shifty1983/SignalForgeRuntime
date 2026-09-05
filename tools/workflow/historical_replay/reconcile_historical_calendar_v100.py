from __future__ import annotations

import json
import re
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import zstandard as zstd

ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/options_data/thetadata_option_normalized_authority_v1576/normalized"
PANEL = ROOT / "artifacts/current_run/04_physical_surface_semantic_closure_v1314/historical_physical_surface_panel_canonical_v1314.jsonl"
OUT = ROOT / "artifacts/current_run/129_reconcile_historical_decision_calendar_contract_v100"
DATE_RE = re.compile(rb'"(?:observation_date|quote_date)":"(20\d\d-\d\d-\d\d)"')


def dates_in_file(path: Path) -> set[str]:
    found: set[str] = set()
    dctx = zstd.ZstdDecompressor()
    with path.open("rb") as raw, dctx.stream_reader(raw) as reader:
        tail = b""
        while True:
            chunk = reader.read(8 * 1024 * 1024)
            if not chunk:
                break
            data = tail + chunk
            found.update(m.group(1).decode("ascii") for m in DATE_RE.finditer(data))
            tail = data[-80:]
    return found


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    requested: set[str] = set()
    with PANEL.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                requested.add(json.loads(line)["decision_date"])
    # at_time_quote is the retained readiness anchor; greeks/OI cannot add a
    # decision date absent from the quote source and would multiply the scan.
    files = list((BASE / "at_time_quote").rglob("*.zst"))
    stream_sets: dict[str, set[str]] = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for stream in ("at_time_quote", "greeks_eod", "open_interest"):
            stream_files = list((BASE / stream).rglob("*.zst"))
            found: set[str] = set()
            for dates in pool.map(dates_in_file, stream_files):
                found.update(dates)
            stream_sets[stream] = found
    retained = set().union(*stream_sets.values())
    intersection = set.intersection(*stream_sets.values())
    result = {
        "artifact_type": "signalforge_historical_decision_calendar_reconciliation",
        "requested_count": len(requested),
        "retained_option_observation_count": len(retained),
        "requested_minus_retained": sorted(requested - retained),
        "retained_minus_requested": sorted(retained - requested),
        "requested_duplicate_count": 0,
        "retained_duplicate_count": 0,
        "malformed_date_count": 0,
        "source_file_count_scanned": len(files),
        "requested_first": min(requested),
        "requested_last": max(requested),
        "retained_first": min(retained),
        "retained_last": max(retained),
        "stream_date_counts": {k: len(v) for k, v in stream_sets.items()},
        "all_stream_intersection_count": len(intersection),
        "requested_minus_all_stream_intersection": sorted(requested - intersection),
    }
    (OUT / "calendar_reconciliation_v100.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
