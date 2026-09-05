from __future__ import annotations

import argparse
import importlib
import importlib.util
import inspect
import json
import os
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any


DAY = "2026-08-27"

STAGE04_RUNNER_REL = Path(
    "tools/workflow/eligibility/run_stage04_feature_native_eligibility_v1065.py"
)
CANDIDATE_REL = Path(
    "artifacts/current_run/04_strategy_family_eligibility/"
    "signalforge_feature_native_strategy_candidate_basis_v1.jsonl"
)
OPTION_ROOT_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/"
    "options_data/thetadata_option_normalized_authority_v1576"
)

LEG_MODULE = "signalforge.engines.strategy_selection.leg_selection"


def load_stage04(repo: Path):
    path = repo / STAGE04_RUNNER_REL
    name = "_sf_stage04_v1065_for_expiration_group_audit"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not import {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for fn in ("zrows", "chain_rows"):
        if not callable(getattr(mod, fn, None)):
            raise RuntimeError(f"Stage04 runner missing {fn}")
    return mod


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            if isinstance(obj, dict):
                rows.append(obj)
    return rows


def first(row: dict[str, Any], names: tuple[str, ...]):
    for name in names:
        value = row.get(name)
        if value not in (None, ""):
            return value
    return None


def calendar_dte(expiration: Any) -> int | None:
    text = str(expiration or "")[:10]
    if not text:
        return None
    try:
        exp = date.fromisoformat(text)
        dec = date.fromisoformat(DAY)
    except ValueError:
        return None
    return (exp - dec).days


def stream_paths(root: Path, symbol: str) -> dict[str, Path]:
    normalized = root / "normalized"
    return {
        stream: normalized / stream / f"symbol={symbol}" / "year=2026" / "q=3.ndjson.zst"
        for stream in ("at_time_quote", "greeks_eod", "open_interest")
    }


def minimal_adapter(row: dict[str, Any], explicit_dte: bool) -> dict[str, Any]:
    expiration = str(first(row, ("expiration", "expiration_date")) or "")[:10]
    out = {
        "expiration": expiration,
        "expiration_date": expiration,
        "decision_date": DAY,
        "quote_date": DAY,
        "observation_date": DAY,
    }

    # Preserve any physical aliases if present.
    for key in ("dte", "days_to_expiration", "days_until_expiration"):
        if row.get(key) not in (None, ""):
            out[key] = row.get(key)

    if explicit_dte:
        dte = calendar_dte(expiration)
        out["dte"] = dte
        out["days_to_expiration"] = dte

    return out


def call_safe(fn, value):
    try:
        return fn(value), None
    except Exception as exc:
        return None, f"{type(exc).__name__}:{exc}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    src = str(repo / "src")
    if src not in os.sys.path:
        os.sys.path.insert(0, src)

    leg = importlib.import_module(LEG_MODULE)
    stage04 = load_stage04(repo)

    dte_fn = getattr(leg, "_dte", None)
    expiration_dte_fn = getattr(leg, "_expiration_dte", None)
    group_fn = getattr(leg, "_group_by_expiration", None)

    for name, fn in (
        ("_dte", dte_fn),
        ("_expiration_dte", expiration_dte_fn),
        ("_group_by_expiration", group_fn),
    ):
        if not callable(fn):
            raise RuntimeError(f"historical leg_selection.{name} missing")

    candidates = read_jsonl(repo / CANDIDATE_REL)
    symbols = sorted({
        str(r.get("symbol") or "").upper()
        for r in candidates if r.get("symbol")
    })

    totals = Counter()
    samples = []
    per_symbol = []

    for symbol in symbols:
        paths = stream_paths(repo / OPTION_ROOT_REL, symbol)
        q = stage04.zrows(paths["at_time_quote"], DAY)
        g = stage04.zrows(paths["greeks_eod"], DAY)
        oi = stage04.zrows(paths["open_interest"], DAY)
        merged, chain_stats = stage04.chain_rows(symbol, q, g, oi)

        raw_groups = defaultdict(list)
        adapter_groups = defaultdict(list)
        explicit_groups = defaultdict(list)

        row_raw_valid = 0
        row_adapter_valid = 0
        row_explicit_valid = 0

        for row in merged:
            expiration = str(first(row, ("expiration", "expiration_date")) or "")[:10]
            if not expiration:
                continue

            raw_groups[expiration].append(row)
            adapter = minimal_adapter(row, explicit_dte=False)
            explicit = minimal_adapter(row, explicit_dte=True)
            adapter_groups[expiration].append(adapter)
            explicit_groups[expiration].append(explicit)

            raw_dte, raw_err = call_safe(dte_fn, row)
            adapter_dte, adapter_err = call_safe(dte_fn, adapter)
            explicit_dte_value, explicit_err = call_safe(dte_fn, explicit)

            if raw_dte is not None:
                row_raw_valid += 1
            if adapter_dte is not None:
                row_adapter_valid += 1
            if explicit_dte_value is not None:
                row_explicit_valid += 1

            if len(samples) < 20:
                samples.append({
                    "symbol": symbol,
                    "expiration": expiration,
                    "calendar_dte": calendar_dte(expiration),
                    "raw_dte_field": first(row, ("dte", "days_to_expiration", "days_until_expiration")),
                    "_dte_raw": raw_dte,
                    "_dte_raw_error": raw_err,
                    "_dte_adapter_without_explicit": adapter_dte,
                    "_dte_adapter_without_error": adapter_err,
                    "_dte_adapter_with_explicit": explicit_dte_value,
                    "_dte_adapter_with_error": explicit_err,
                    "raw_relevant_fields": {
                        k: row.get(k)
                        for k in (
                            "expiration", "expiration_date", "dte",
                            "days_to_expiration", "days_until_expiration",
                            "decision_date", "quote_date", "observation_date",
                        )
                        if k in row
                    },
                })

        raw_group_valid = 0
        adapter_group_valid = 0
        explicit_group_valid = 0
        group_samples = []

        all_expirations = sorted(set(raw_groups) | set(adapter_groups) | set(explicit_groups))
        for expiration in all_expirations:
            raw_value, raw_err = call_safe(expiration_dte_fn, raw_groups[expiration])
            adapter_value, adapter_err = call_safe(expiration_dte_fn, adapter_groups[expiration])
            explicit_value, explicit_err = call_safe(expiration_dte_fn, explicit_groups[expiration])

            if raw_value is not None:
                raw_group_valid += 1
            if adapter_value is not None:
                adapter_group_valid += 1
            if explicit_value is not None:
                explicit_group_valid += 1

            if len(group_samples) < 8:
                group_samples.append({
                    "expiration": expiration,
                    "calendar_dte": calendar_dte(expiration),
                    "raw_group_count": len(raw_groups[expiration]),
                    "_expiration_dte_raw": raw_value,
                    "_expiration_dte_raw_error": raw_err,
                    "_expiration_dte_adapter_without_explicit": adapter_value,
                    "_expiration_dte_adapter_without_error": adapter_err,
                    "_expiration_dte_adapter_with_explicit": explicit_value,
                    "_expiration_dte_adapter_with_error": explicit_err,
                })

        per_symbol.append({
            "symbol": symbol,
            "merged_rows": len(merged),
            "expiration_group_count": len(all_expirations),
            "row_dte_valid_raw": row_raw_valid,
            "row_dte_valid_adapter_without_explicit": row_adapter_valid,
            "row_dte_valid_adapter_with_explicit": row_explicit_valid,
            "group_dte_valid_raw": raw_group_valid,
            "group_dte_valid_adapter_without_explicit": adapter_group_valid,
            "group_dte_valid_adapter_with_explicit": explicit_group_valid,
            "group_samples": group_samples,
            "chain_stats": chain_stats,
        })

        totals["merged_rows"] += len(merged)
        totals["expiration_groups"] += len(all_expirations)
        totals["row_raw_valid"] += row_raw_valid
        totals["row_adapter_valid"] += row_adapter_valid
        totals["row_explicit_valid"] += row_explicit_valid
        totals["group_raw_valid"] += raw_group_valid
        totals["group_adapter_valid"] += adapter_group_valid
        totals["group_explicit_valid"] += explicit_group_valid

    dte_source = inspect.getsource(dte_fn)
    expiration_dte_source = inspect.getsource(expiration_dte_fn)
    group_source = inspect.getsource(group_fn)

    if totals["group_adapter_valid"] == 0 and totals["group_explicit_valid"] > 0:
        conclusion = "V1085_DTE_ADAPTER_OMISSION_CONFIRMED"
        next_action = (
            "Patch v1.0.85 adapter only to supply scalar dte/days_to_expiration "
            "as calendar days from decision date to expiration, then rerun cardinality."
        )
    elif totals["group_raw_valid"] > 0 and totals["group_adapter_valid"] == 0:
        conclusion = "V1085_DROPPED_RAW_DTE_SEMANTIC_INPUT"
        next_action = (
            "Patch replay adapter to preserve the exact raw field(s) consumed by _dte(), then rerun."
        )
    elif totals["group_adapter_valid"] > 0:
        conclusion = "DTE_GATE_NOT_CAUSED_BY_ADAPTER_DTE_OMISSION"
        next_action = (
            "Inspect historical _eligible_groups minimum-DTE logic and strategy-map entry rules."
        )
    else:
        conclusion = "DTE_SCHEMA_RECONCILIATION_STILL_UNRESOLVED"
        next_action = (
            "Use printed _dte/_group_by_expiration source and samples to identify the missing field."
        )

    report = {
        "audit": "signalforge_historical_replay_expiration_group_parity_audit_v1_0_88",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "decision_date": DAY,
        "mutation": "none",
        "v1086_bug": (
            "_expiration_dte was incorrectly invoked with a single Mapping. "
            "Its contract requires List[Mapping]. v1.0.88 tests _dte per row and "
            "_expiration_dte per correctly grouped expiration bucket."
        ),
        "historical_helpers": {
            "_dte_signature": str(inspect.signature(dte_fn)),
            "_dte_source": dte_source,
            "_expiration_dte_signature": str(inspect.signature(expiration_dte_fn)),
            "_expiration_dte_source": expiration_dte_source,
            "_group_by_expiration_signature": str(inspect.signature(group_fn)),
            "_group_by_expiration_source": group_source,
        },
        "totals": dict(totals),
        "samples": samples,
        "per_symbol": per_symbol,
        "conclusion": conclusion,
        "recommended_next_action": next_action,
    }

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"historical_replay_expiration_group_parity_v1088_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    out_path = out_dir / "signalforge_historical_replay_expiration_group_parity_v1088.json"
    out_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print("--- historical replay expiration-group parity v1.0.88 ---")
    print(f"decision date:                             {DAY}")
    print(f"candidate symbols:                         {len(symbols)}")
    print(f"merged option rows:                        {totals['merged_rows']:,}")
    print(f"expiration groups:                         {totals['expiration_groups']:,}")
    print(f"_dte valid raw rows:                       {totals['row_raw_valid']:,}")
    print(f"_dte valid v1.0.85-style rows:             {totals['row_adapter_valid']:,}")
    print(f"_dte valid rows with explicit calendar DTE:{totals['row_explicit_valid']:,}")
    print(f"_expiration_dte valid raw groups:          {totals['group_raw_valid']:,}")
    print(f"_expiration_dte valid v1.0.85 groups:      {totals['group_adapter_valid']:,}")
    print(f"_expiration_dte valid explicit-DTE groups: {totals['group_explicit_valid']:,}")
    print("mutation:                                  none")
    print()
    print("--- historical _dte source ---")
    print(dte_source)
    print()
    print("--- historical _expiration_dte source ---")
    print(expiration_dte_source)
    print()
    print("--- historical _group_by_expiration source ---")
    print(group_source)
    print()
    print("--- row samples ---")
    for row in samples[:10]:
        print(json.dumps(row, sort_keys=True, default=str))
    print()
    print("--- group samples ---")
    shown = 0
    for symbol_rec in per_symbol:
        for row in symbol_rec["group_samples"]:
            print(json.dumps({"symbol": symbol_rec["symbol"], **row}, sort_keys=True, default=str))
            shown += 1
            if shown >= 12:
                break
        if shown >= 12:
            break
    print()
    print(f"conclusion: {conclusion}")
    print(f"next action: {next_action}")
    print(f"full report: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
