from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PANEL = ROOT / "artifacts/current_run/04_physical_surface_semantic_closure_v1314/historical_physical_surface_panel_canonical_v1314.jsonl"
OUT = ROOT / "artifacts/current_run/04_full_physical_surface_targets_v1220/surface_partitions"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def materialize(decision_date: str) -> dict:
    rows = []
    for line in PANEL.open("r", encoding="utf-8-sig"):
        if not line.strip():
            continue
        row = json.loads(line)
        if str(row.get("decision_date")) != decision_date:
            continue
        rows.append({
            "decision_date": decision_date,
            "symbol": str(row["symbol"]).upper(),
            "quote_date": row.get("quote_date"),
            "observation_date": row.get("quote_date"),
            "scenario_atm_iv": row.get("atm_iv_30d"),
            "scenario_skew_25delta": row.get("skew_25delta"),
            "scenario_atm_term_slope_per_year": row.get("atm_term_slope"),
            "atm_iv_30d": row.get("atm_iv_30d"),
            "skew_25delta": row.get("skew_25delta"),
            "atm_term_slope": row.get("atm_term_slope"),
            "source_path": str(PANEL.relative_to(ROOT)).replace("\\", "/"),
            "source_sha256": sha(PANEL),
        })
    rows.sort(key=lambda x: x["symbol"])
    if len({r["symbol"] for r in rows}) != len(rows):
        raise RuntimeError("duplicate_surface_key")
    if any(r.get("quote_date") not in (None, decision_date) for r in rows):
        raise RuntimeError("wrong_surface_date")
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{decision_date}.jsonl"
    path.write_text("".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in rows), encoding="utf-8")
    meta = {"decision_date": decision_date, "rows": len(rows), "symbols": len({r["symbol"] for r in rows}), "source_path": str(PANEL.relative_to(ROOT)).replace("\\", "/"), "source_sha256": sha(PANEL), "output_sha256": sha(path), "deterministic": True}
    (OUT / f"{decision_date}.meta.json").write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return meta


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: materialize_registered_historical_surface_partition_v100.py YYYY-MM-DD")
    print(json.dumps(materialize(sys.argv[1]), sort_keys=True))
