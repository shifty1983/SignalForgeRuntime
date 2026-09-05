from __future__ import annotations

import argparse
import importlib
import importlib.util
import inspect
import json
import os
from collections import Counter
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
ALIGNMENT_MODULE = "signalforge.engines.strategy_selection.leg_execution_rule_alignment"


def load_stage04(repo: Path):
    path = repo / STAGE04_RUNNER_REL
    name = "_sf_stage04_v1065_for_dte_audit"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not import {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    out = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                obj = json.loads(line)
                if isinstance(obj, dict):
                    out.append(obj)
    return out


def first(row: dict[str, Any], names: tuple[str, ...]):
    for name in names:
        value = row.get(name)
        if value not in (None, ""):
            return value
    return None


def explicit_calendar_dte(expiration: Any) -> int | None:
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
        s: normalized / s / f"symbol={symbol}" / "year=2026" / "q=3.ndjson.zst"
        for s in ("at_time_quote", "greeks_eod", "open_interest")
    }


def adapted_row(raw: dict[str, Any]) -> dict[str, Any]:
    expiration = str(first(raw, ("expiration", "expiration_date")) or "")[:10]
    return {
        "option_symbol": first(
            raw,
            ("option_symbol", "contract_symbol", "occ_symbol", "symbol_id", "contract_id"),
        ),
        "expiration": expiration,
        "expiration_date": expiration,
        "decision_date": DAY,
        "quote_date": DAY,
        "observation_date": DAY,
        "dte": first(raw, ("dte", "days_to_expiration", "days_until_expiration")),
        "days_to_expiration": first(
            raw, ("days_to_expiration", "dte", "days_until_expiration")
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    src = str(repo / "src")
    if src not in os.sys.path:
        os.sys.path.insert(0, src)

    leg = importlib.import_module(LEG_MODULE)
    alignment = importlib.import_module(ALIGNMENT_MODULE)
    stage04 = load_stage04(repo)

    expiry_fn = getattr(leg, "_expiration_dte", None)
    if not callable(expiry_fn):
        raise RuntimeError("historical leg_selection._expiration_dte missing")

    strategy_map = alignment.load_default_base_strategy_map()

    candidates = read_jsonl(repo / CANDIDATE_REL)
    symbols = sorted({str(r.get("symbol") or "").upper() for r in candidates if r.get("symbol")})
    if not symbols:
        raise RuntimeError("no candidate symbols")

    samples = []
    counters = Counter()
    per_symbol = []

    for symbol in symbols:
        paths = stream_paths(repo / OPTION_ROOT_REL, symbol)
        q = stage04.zrows(paths["at_time_quote"], DAY)
        g = stage04.zrows(paths["greeks_eod"], DAY)
        oi = stage04.zrows(paths["open_interest"], DAY)
        merged, stats = stage04.chain_rows(symbol, q, g, oi)

        raw_with_exp = 0
        raw_with_dte = 0
        helper_on_raw = 0
        helper_on_adapter_without_dte = 0
        helper_on_adapter_with_calendar_dte = 0

        for row in merged:
            expiration = first(row, ("expiration", "expiration_date"))
            if expiration in (None, ""):
                continue
            raw_with_exp += 1

            raw_dte = first(row, ("dte", "days_to_expiration", "days_until_expiration"))
            if raw_dte not in (None, ""):
                raw_with_dte += 1

            try:
                h_raw = expiry_fn(row)
            except Exception as exc:
                h_raw = f"ERROR:{type(exc).__name__}:{exc}"
            if isinstance(h_raw, int):
                helper_on_raw += 1

            a = adapted_row(row)

            # Reproduce the v1.0.85 omission: remove both DTE aliases.
            a_without = dict(a)
            a_without.pop("dte", None)
            a_without.pop("days_to_expiration", None)
            try:
                h_without = expiry_fn(a_without)
            except Exception as exc:
                h_without = f"ERROR:{type(exc).__name__}:{exc}"
            if isinstance(h_without, int):
                helper_on_adapter_without_dte += 1

            calendar_dte = explicit_calendar_dte(expiration)
            a_with = dict(a_without)
            a_with["dte"] = calendar_dte
            a_with["days_to_expiration"] = calendar_dte
            try:
                h_with = expiry_fn(a_with)
            except Exception as exc:
                h_with = f"ERROR:{type(exc).__name__}:{exc}"
            if isinstance(h_with, int):
                helper_on_adapter_with_calendar_dte += 1

            if len(samples) < 30:
                samples.append(
                    {
                        "symbol": symbol,
                        "expiration": str(expiration)[:10],
                        "raw_dte_field": raw_dte,
                        "calendar_dte": calendar_dte,
                        "historical_helper_raw": h_raw,
                        "historical_helper_v1085_adapter": h_without,
                        "historical_helper_with_explicit_dte": h_with,
                        "raw_relevant_fields": {
                            k: row.get(k)
                            for k in (
                                "expiration", "expiration_date", "dte",
                                "days_to_expiration", "days_until_expiration",
                                "decision_date", "quote_date", "observation_date",
                            )
                            if k in row
                        },
                    }
                )

        per_symbol.append(
            {
                "symbol": symbol,
                "merged_rows": len(merged),
                "raw_with_expiration": raw_with_exp,
                "raw_with_dte_alias": raw_with_dte,
                "historical_helper_valid_on_raw": helper_on_raw,
                "historical_helper_valid_on_v1085_adapter": helper_on_adapter_without_dte,
                "historical_helper_valid_with_explicit_calendar_dte": helper_on_adapter_with_calendar_dte,
                "chain_stats": stats,
            }
        )
        counters["merged_rows"] += len(merged)
        counters["raw_with_expiration"] += raw_with_exp
        counters["raw_with_dte_alias"] += raw_with_dte
        counters["helper_raw"] += helper_on_raw
        counters["helper_v1085"] += helper_on_adapter_without_dte
        counters["helper_explicit"] += helper_on_adapter_with_calendar_dte

    fn_source = inspect.getsource(expiry_fn)

    # Compact strategy-map evidence for DTE/lifecycle entry constraints.
    strategy_map_dte = {}
    for key, value in strategy_map.items():
        text = json.dumps(value, default=str, sort_keys=True)
        if any(tok in text.lower() for tok in ("dte", "holding", "expiration", "exit_buffer")):
            strategy_map_dte[str(key)] = value

    if counters["helper_v1085"] == 0 and counters["helper_explicit"] > 0:
        conclusion = "V1085_ADAPTER_DTE_OMISSION_CONFIRMED"
        next_action = (
            "Patch replay adapter only: populate historical dte/days_to_expiration "
            "from the accepted current chain field when present, otherwise calculate "
            "calendar days from decision_date to expiration; rerun historical cardinality."
        )
    elif counters["helper_raw"] > 0 and counters["helper_v1085"] == 0:
        conclusion = "V1085_ADAPTER_DROPPED_HISTORICAL_DTE_INPUT"
        next_action = (
            "Patch replay adapter to preserve the raw Stage04-chain DTE field and rerun."
        )
    else:
        conclusion = "DTE_GATE_REQUIRES_FURTHER_SCHEMA_RECONCILIATION"
        next_action = (
            "Inspect sample helper outputs and strategy-map DTE rules before replay."
        )

    report = {
        "audit": "signalforge_historical_replay_dte_adapter_parity_audit_v1_0_86",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "decision_date": DAY,
        "mutation": "none",
        "historical_expiration_dte_source": fn_source,
        "strategy_map_dte_evidence": strategy_map_dte,
        "totals": dict(counters),
        "per_symbol": per_symbol,
        "samples": samples,
        "conclusion": conclusion,
        "recommended_next_action": next_action,
    }

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"historical_replay_dte_adapter_parity_v1086_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    out_path = out_dir / "signalforge_historical_replay_dte_adapter_parity_v1086.json"
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True, default=str), encoding="utf-8")

    print("--- historical replay DTE adapter parity v1.0.86 ---")
    print(f"decision date:                           {DAY}")
    print(f"candidate symbols:                       {len(symbols)}")
    print(f"merged option rows:                      {counters['merged_rows']:,}")
    print(f"rows with expiration:                    {counters['raw_with_expiration']:,}")
    print(f"raw rows with DTE alias:                 {counters['raw_with_dte_alias']:,}")
    print(f"historical helper valid on raw rows:     {counters['helper_raw']:,}")
    print(f"historical helper valid on v1.0.85 rows: {counters['helper_v1085']:,}")
    print(f"helper valid with explicit calendar DTE: {counters['helper_explicit']:,}")
    print("mutation:                                none")
    print()
    print("--- historical _expiration_dte source ---")
    print(fn_source)
    print()
    print("--- sample DTE reconciliation ---")
    for row in samples[:12]:
        print(json.dumps(row, sort_keys=True, default=str))
    print()
    print(f"conclusion: {conclusion}")
    print(f"next action: {next_action}")
    print(f"full report: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
