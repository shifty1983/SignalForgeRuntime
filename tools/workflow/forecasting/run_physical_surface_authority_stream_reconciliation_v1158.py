
from __future__ import annotations

import argparse
import csv
import gzip
import json
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.158"

AUTHORITY_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/"
    "options_data/thetadata_option_normalized_authority_v1576"
)
V157_SCRIPT_REL = Path(
    "tools/workflow/forecasting/run_physical_surface_forecast_feasibility_audit_v1157.py"
)
WORKFLOW_STATUS_REL = Path("workflow/current/signalforge_current_stage_status.json")
OUT_DIR_REL = Path(
    "artifacts/current_run/04_physical_surface_authority_stream_reconciliation_v1158"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

SUPPORTED = (".csv", ".csv.gz", ".jsonl", ".jsonl.gz", ".parquet")

ALIASES = {
    "symbol": ("symbol", "underlying", "root", "ticker", "underlying_symbol"),
    "quote_date": (
        "quote_date", "date", "trade_date", "as_of", "as_of_date",
        "quote_datetime", "timestamp", "datetime"
    ),
    "expiration": (
        "expiration", "expiration_date", "expiry", "exp_date",
        "expirationdate"
    ),
    "right": ("right", "option_type", "put_call", "type", "cp", "option_right"),
    "strike": ("strike", "strike_price", "strikeprice"),
    "bid": ("bid", "bid_price", "bidprice"),
    "ask": ("ask", "ask_price", "askprice"),
    "delta": ("delta",),
    "iv": (
        "implied_volatility", "iv", "impliedvolatility",
        "implied_vol", "impliedvol"
    ),
    "open_interest": ("open_interest", "openinterest", "oi"),
    "volume": ("volume", "vol"),
}

CORE_KEY = ("expiration", "right", "strike")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def norm(v: Any) -> str:
    return str(v).strip().lower().replace(" ", "_").replace("-", "_")


def suffix(path: Path) -> str:
    low = path.name.lower()
    for ext in SUPPORTED:
        if low.endswith(ext):
            return ext
    return path.suffix.lower()


def sample_columns(path: Path) -> list[str]:
    ext = suffix(path)

    if ext in {".csv", ".csv.gz"}:
        opener = gzip.open if ext.endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8-sig", errors="ignore", newline="") as f:
            return next(csv.reader(f), [])

    if ext in {".jsonl", ".jsonl.gz"}:
        opener = gzip.open if ext.endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8-sig", errors="ignore") as f:
            for line in f:
                if not line.strip():
                    continue
                obj = json.loads(line)
                return list(obj.keys()) if isinstance(obj, dict) else []
        return []

    if ext == ".parquet":
        try:
            import pyarrow.parquet as pq
            return list(pq.ParquetFile(path).schema.names)
        except Exception:
            try:
                import pandas as pd
                return list(pd.read_parquet(path).columns)
            except Exception:
                return []

    return []


def alias_map(columns: list[str]) -> dict[str, str]:
    normalized = {norm(c): c for c in columns}
    out = {}
    for semantic, aliases in ALIASES.items():
        for alias in aliases:
            if norm(alias) in normalized:
                out[semantic] = normalized[norm(alias)]
                break
    return out


def stream_type(mapping: dict[str, str]) -> str:
    has_key = all(k in mapping for k in CORE_KEY)
    has_quote = "bid" in mapping or "ask" in mapping
    has_greeks = "delta" in mapping or "iv" in mapping
    has_oi = "open_interest" in mapping

    if has_key and has_quote and has_greeks:
        return "combined_quote_greeks"
    if has_key and has_greeks:
        return "greeks"
    if has_key and has_quote:
        return "quotes"
    if has_key and has_oi:
        return "open_interest"
    return "other"


def infer_symbol_from_path(path: Path) -> str | None:
    # The authority was recovered as one stream per symbol. Favor directory
    # and filename tokens that look like US ticker symbols.
    candidates = []
    for part in list(path.parts[-5:-1]) + [path.stem]:
        for token in re.split(r"[^A-Za-z0-9]+", part):
            if re.fullmatch(r"[A-Za-z]{1,6}", token):
                low = token.lower()
                if low in {
                    "quote", "quotes", "greek", "greeks", "open", "interest",
                    "option", "options", "normalized", "authority", "thetadata",
                    "data", "stream", "q1", "q2", "q3", "q4", "csv", "jsonl"
                }:
                    continue
                candidates.append(token.upper())
    return candidates[-1] if candidates else None


def infer_period(path: Path) -> str | None:
    text = str(path).replace("\\", "/")
    patterns = (
        r"(20\d{2})[-_]?Q([1-4])",
        r"Q([1-4])[-_]?(20\d{2})",
        r"(20\d{2})[-_](0[1-9]|1[0-2])",
    )
    for i, pat in enumerate(patterns):
        m = re.search(pat, text, re.I)
        if not m:
            continue
        if i == 0:
            return f"{m.group(1)}Q{m.group(2)}"
        if i == 1:
            return f"{m.group(2)}Q{m.group(1)}"
        year, month = int(m.group(1)), int(m.group(2))
        q = (month - 1) // 3 + 1
        return f"{year}Q{q}"
    return None


def date_sample(path: Path, column: str | None) -> dict[str, Any]:
    if not column:
        return {"status": "no_date_column"}

    ext = suffix(path)
    try:
        if ext in {".csv", ".csv.gz"}:
            opener = gzip.open if ext.endswith(".gz") else open
            with opener(path, "rt", encoding="utf-8-sig", errors="ignore", newline="") as f:
                reader = csv.DictReader(f)
                vals = []
                for i, row in enumerate(reader):
                    vals.append(row.get(column))
                    if i >= 4:
                        break
            return {"status": "sampled", "values": vals}

        if ext in {".jsonl", ".jsonl.gz"}:
            opener = gzip.open if ext.endswith(".gz") else open
            vals = []
            with opener(path, "rt", encoding="utf-8-sig", errors="ignore") as f:
                for line in f:
                    if not line.strip():
                        continue
                    obj = json.loads(line)
                    vals.append(obj.get(column) if isinstance(obj, dict) else None)
                    if len(vals) >= 5:
                        break
            return {"status": "sampled", "values": vals}

        if ext == ".parquet":
            try:
                import pandas as pd
                vals = pd.read_parquet(path, columns=[column]).head(5)[column].tolist()
                return {"status": "sampled", "values": [str(x) for x in vals]}
            except Exception as exc:
                return {"status": "sample_failed", "error": f"{type(exc).__name__}: {exc}"}
    except Exception as exc:
        return {"status": "sample_failed", "error": f"{type(exc).__name__}: {exc}"}

    return {"status": "unsupported"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    root = repo / AUTHORITY_REL
    if not root.exists():
        raise RuntimeError(f"normalized authority missing: {root}")

    workflow = read_json(repo / WORKFLOW_STATUS_REL)
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j_structure_valuation")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    files = [
        p for p in root.rglob("*")
        if p.is_file() and any(p.name.lower().endswith(ext) for ext in SUPPORTED)
    ]

    print("--- physical-surface option authority stream reconciliation v1.0.158 ---")
    print(f"authority root:               {root}")
    print(f"physical files:               {len(files)}")
    print("v1.0.157 defect:             required quote+Greek fields in one file")
    print("repair model:                discover quote and Greek streams separately")
    print("OI required:                 NO")
    print("data materialization:        NO - schema/key preflight only")
    print("workflow mutation:           NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    inventory = []
    type_counts = Counter()

    for i, path in enumerate(files, 1):
        cols = sample_columns(path)
        mapping = alias_map(cols)
        stype = stream_type(mapping)
        type_counts[stype] += 1

        symbol_from_path = infer_symbol_from_path(path)
        period = infer_period(path)

        rec = {
            "relative": str(path.relative_to(repo)).replace("\\", "/"),
            "size_bytes": path.stat().st_size,
            "columns": cols,
            "mapping": mapping,
            "stream_type": stype,
            "symbol_from_path": symbol_from_path,
            "period_from_path": period,
            "has_symbol_column": "symbol" in mapping,
            "has_quote_date_column": "quote_date" in mapping,
            "core_key_complete": all(k in mapping for k in CORE_KEY),
        }

        # Sample dates only for one representative per schema later; do not
        # read every large file beyond its header.
        inventory.append(rec)

        if i % 100 == 0:
            print(f"headers inspected:            {i}/{len(files)}")

    schema_groups = defaultdict(list)
    for rec in inventory:
        sig = (
            rec["stream_type"],
            tuple(sorted(rec["mapping"].items())),
        )
        schema_groups[sig].append(rec)

    representatives = []
    for (stype, mapping_sig), rows in schema_groups.items():
        first = rows[0]
        p = repo / first["relative"]
        date_col = first["mapping"].get("quote_date")
        representatives.append({
            "stream_type": stype,
            "mapping": dict(mapping_sig),
            "file_count": len(rows),
            "representative": first["relative"],
            "date_sample": date_sample(p, date_col),
        })

    print("--- stream classification ---")
    for stype in sorted(type_counts):
        print(f"{stype:<30} {type_counts[stype]}")
    print()

    print("--- schema groups ---")
    for rep in representatives:
        print(f"type:                         {rep['stream_type']}")
        print(f"files:                        {rep['file_count']}")
        print(f"representative:               {rep['representative']}")
        print(f"mapping:                      {json.dumps(rep['mapping'], sort_keys=True)}")
        print(f"date sample:                  {json.dumps(rep['date_sample'], default=str)}")
        print()

    quotes = [r for r in inventory if r["stream_type"] in {"quotes", "combined_quote_greeks"}]
    greeks = [r for r in inventory if r["stream_type"] in {"greeks", "combined_quote_greeks"}]

    # Pairability is intentionally conservative. A stream is pairable when
    # contract geometry is available and symbol/date can come either from
    # columns or from path/period metadata.
    def pair_identity(rec):
        symbol_identity = bool(rec["has_symbol_column"] or rec["symbol_from_path"])
        date_identity = bool(rec["has_quote_date_column"] or rec["period_from_path"])
        return rec["core_key_complete"] and symbol_identity and date_identity

    quote_pairable = [r for r in quotes if pair_identity(r)]
    greek_pairable = [r for r in greeks if pair_identity(r)]

    quote_by = defaultdict(int)
    greek_by = defaultdict(int)
    for rec in quote_pairable:
        quote_by[(rec["symbol_from_path"], rec["period_from_path"])] += 1
    for rec in greek_pairable:
        greek_by[(rec["symbol_from_path"], rec["period_from_path"])] += 1

    common_path_identities = sorted(
        k for k in set(quote_by) & set(greek_by)
        if k != (None, None)
    )

    combined_ready = any(
        r["stream_type"] == "combined_quote_greeks"
        and r["core_key_complete"]
        and (r["has_symbol_column"] or r["symbol_from_path"])
        and r["has_quote_date_column"]
        for r in inventory
    )

    split_ready = bool(quote_pairable and greek_pairable)

    blockers = []
    warnings = []

    if not quotes:
        blockers.append("quote_stream_not_discovered")
    if not greeks:
        blockers.append("greek_stream_not_discovered")
    if quotes and not quote_pairable:
        blockers.append("quote_stream_contract_or_identity_key_incomplete")
    if greeks and not greek_pairable:
        blockers.append("greek_stream_contract_or_identity_key_incomplete")

    # We do not require common path identity because symbol and quote_date may
    # be physical columns; this statistic is diagnostic only.
    if split_ready and not common_path_identities:
        warnings.append(
            "no_common_symbol_period_path_identity; pairer_must_use_physical_symbol/date_columns"
        )

    ready = not blockers and (combined_ready or split_ready)

    if combined_ready:
        decision = "PHYSICAL_SURFACE_AUTHORITY_COMBINED_STREAM_READY"
        next_gate = "RERUN_PHYSICAL_SURFACE_FEASIBILITY_WITH_RECONCILED_AUTHORITY_ADAPTER"
    elif split_ready and not blockers:
        decision = "PHYSICAL_SURFACE_AUTHORITY_SPLIT_STREAM_JOIN_READY"
        next_gate = "RERUN_PHYSICAL_SURFACE_FEASIBILITY_WITH_SPLIT_QUOTE_GREEK_JOIN"
    else:
        decision = "PHYSICAL_SURFACE_AUTHORITY_STREAM_SCHEMA_BLOCKED"
        next_gate = "REPAIR_EXACT_OPTION_AUTHORITY_KEY_MAPPING"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    inventory_path = out_dir / "option_authority_stream_inventory_v1158.json"
    inventory_path.write_text(
        json.dumps(inventory, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    schema_path = out_dir / "option_authority_schema_groups_v1158.json"
    schema_path.write_text(
        json.dumps(representatives, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_physical_surface_authority_stream_reconciliation",
        "runtime_version": VERSION,
        "authority_root": str(root),
        "v1157_defect": (
            "discover_greek_sources incorrectly required quote-date/symbol/"
            "expiration/right/delta/IV in the same physical authority file"
        ),
        "correct_adapter_contract": {
            "quote_and_greek_streams_may_be_physically_separate": True,
            "join_key_semantics": [
                "symbol",
                "quote_date",
                "expiration",
                "right",
                "strike",
            ],
            "symbol_may_be_derived_from_per_symbol_path_when_not_in_file": True,
            "open_interest_required": False,
        },
        "file_count": len(files),
        "stream_type_counts": dict(type_counts),
        "quote_pairable_count": len(quote_pairable),
        "greek_pairable_count": len(greek_pairable),
        "common_path_identity_count": len(common_path_identities),
        "combined_ready": combined_ready,
        "split_ready": split_ready,
        "is_ready": ready,
        "decision": decision,
        "next_gate": next_gate,
        "workflow_mutated": False,
        "strategy_family_eligibility_used": False,
    }

    contract_path = out_dir / "physical_surface_authority_stream_contract_v1158.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_physical_surface_authority_stream_reconciliation_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "file_count": len(files),
        "stream_type_counts": dict(type_counts),
        "quote_pairable_count": len(quote_pairable),
        "greek_pairable_count": len(greek_pairable),
        "common_path_identity_count": len(common_path_identities),
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "inventory": str(inventory_path),
        "schema_groups": str(schema_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "physical_surface_authority_stream_summary_v1158.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- authority join readiness ---")
    print(f"quote stream files:           {len(quotes)}")
    print(f"Greek stream files:           {len(greeks)}")
    print(f"pairable quote files:         {len(quote_pairable)}")
    print(f"pairable Greek files:         {len(greek_pairable)}")
    print(f"common path identities:       {len(common_path_identities)}")
    print(f"combined stream ready:        {combined_ready}")
    print(f"split stream ready:           {split_ready}")
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                 {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {next_gate}")
    print(f"inventory:                     {inventory_path}")
    print(f"schema groups:                 {schema_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
