from __future__ import annotations

import argparse
import importlib
import importlib.util
import inspect
import json
import math
import os
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DAY = "2026-08-27"

CANDIDATE_REL = Path(
    "artifacts/current_run/04_strategy_family_eligibility/"
    "signalforge_feature_native_strategy_candidate_basis_v1.jsonl"
)
CURRENT_PREFLIGHT_REL = Path(
    "artifacts/current_run/05_construction/preflight/"
    "construction_preflight_summary.json"
)
STAGE04_RUNNER_REL = Path(
    "tools/workflow/eligibility/run_stage04_feature_native_eligibility_v1065.py"
)
OPTION_ROOT_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/"
    "options_data/thetadata_option_normalized_authority_v1576"
)

HISTORICAL_UNIVERSE_MODULE = (
    "signalforge.engines.strategy_selection.all_rule_compliant_structure_universe"
)
LEG_SELECTION_MODULE = "signalforge.engines.strategy_selection.leg_selection"

MAX_SPREAD_PCT = 0.5
EXIT_BUFFER_DAYS = 1
WORKERS_DEFAULT = 10


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def read_json(path: Path) -> dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"expected JSON object: {path}")
    return obj


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for i, line in enumerate(f, start=1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"{path}:{i}: expected JSON object")
            rows.append(obj)
    return rows


def load_stage04(repo: Path):
    path = repo / STAGE04_RUNNER_REL
    if not path.is_file():
        raise RuntimeError(f"Stage 04 runner missing: {path}")
    name = "_sf_stage04_v1065_for_historical_replay"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not import Stage 04 runner: {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for fn in ("zrows", "chain_rows"):
        if not callable(getattr(mod, fn, None)):
            raise RuntimeError(f"Stage 04 runner missing callable {fn}")
    return mod


def stream_paths(option_root: Path, symbol: str) -> dict[str, Path]:
    normalized = option_root / "normalized"
    out = {
        stream: normalized / stream / f"symbol={symbol}" / "year=2026" / "q=3.ndjson.zst"
        for stream in ("at_time_quote", "greeks_eod", "open_interest")
    }
    missing = [str(p) for p in out.values() if not p.is_file()]
    if missing:
        raise RuntimeError(f"{symbol}: missing normalized option streams: {missing}")
    return out


def first(row: dict[str, Any], names: tuple[str, ...]):
    for name in names:
        value = row.get(name)
        if value not in (None, ""):
            return value
    return None


def finite(value: Any):
    if value is None or isinstance(value, bool):
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def canonical_right(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in {"c", "call"}:
        return "call"
    if text in {"p", "put"}:
        return "put"
    return text


def historical_option_rows(symbol: str, merged: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    seen = set()

    for row in merged:
        expiration = str(first(row, ("expiration", "expiration_date")) or "")[:10]
        strike_raw = first(row, ("strike", "strike_price"))
        strike = finite(strike_raw)
        right = canonical_right(first(row, ("right", "option_right", "put_call", "call_put")))
        if not expiration or strike is None or right not in {"call", "put"}:
            continue

        option_symbol = str(
            first(
                row,
                (
                    "option_symbol",
                    "contract_symbol",
                    "occ_symbol",
                    "symbol_id",
                    "contract_id",
                ),
            )
            or f"{symbol}|{expiration}|{strike:.8f}|{right}"
        )

        key = (option_symbol, expiration, strike, right)
        if key in seen:
            continue
        seen.add(key)

        bid = finite(first(row, ("bid", "bid_price")))
        ask = finite(first(row, ("ask", "ask_price")))
        mid = None
        if bid is not None and ask is not None:
            mid = (bid + ask) / 2.0

        d = {
            "option_symbol": option_symbol,
            "contract_id": option_symbol,
            "symbol": symbol,
            "underlying_symbol": symbol,
            "decision_date": DAY,
            "quote_date": DAY,
            "observation_date": DAY,
            "expiration": expiration,
            "expiration_date": expiration,
            "strike": strike,
            "right": right,
            "option_right": right,
            "bid": bid,
            "ask": ask,
            "mid": mid,
            "mid_price": mid,
            "delta": finite(first(row, ("delta",))),
            "gamma": finite(first(row, ("gamma",))),
            "theta": finite(first(row, ("theta",))),
            "vega": finite(first(row, ("vega",))),
            "implied_volatility": finite(first(row, ("implied_volatility", "implied_vol", "iv"))),
            "open_interest": finite(first(row, ("open_interest", "oi"))),
            "volume": finite(first(row, ("volume",))),
        }

        if bid is not None and ask is not None and ask > 0 and ask >= bid:
            d["spread_pct"] = (ask - bid) / ask
            d["quote_complete"] = True
        else:
            d["spread_pct"] = None
            d["quote_complete"] = False

        out.append(d)

    return out


def normalized_candidate(row: dict[str, Any]) -> dict[str, Any]:
    c = dict(row)

    if not c.get("holding_period_days"):
        c["holding_period_days"] = (
            c.get("allowed_holding_period_days")
            or c.get("horizon_days")
        )

    if not c.get("strategy_candidate_id"):
        c["strategy_candidate_id"] = (
            c.get("strategy_candidate_basis_id")
            or c.get("row_id")
            or f"{c.get('symbol')}|{DAY}|{c.get('strategy')}"
        )

    c.setdefault("date", DAY)
    c.setdefault("decision_date", DAY)

    # Preserve current Stage 04 execution policy fields without inventing
    # historical values. Historical _entry_rules() will either accept the
    # current candidate schema or classify it as lacking an entry rule.
    return c


def resolve_alignment_module(repo: Path):
    # The historical engine accepts this module explicitly. Locate the physical
    # owner of validate_selected_structure_against_execution_rules rather than
    # guessing a module name.
    wanted = "validate_selected_structure_against_execution_rules"
    roots = [repo / "src" / "signalforge"]
    candidates = []

    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*.py"):
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if f"def {wanted}" in text:
                score = 0
                low = str(path).lower()
                if "execution" in low:
                    score += 10
                if "strategy_selection" in low:
                    score += 5
                candidates.append((score, path))

    if not candidates:
        raise RuntimeError(
            f"could not locate physical owner of {wanted}"
        )

    candidates.sort(key=lambda x: (-x[0], str(x[1])))
    path = candidates[0][1]
    name = "_sf_historical_execution_alignment"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not import alignment source: {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    if not callable(getattr(mod, wanted, None)):
        raise RuntimeError(
            f"located alignment source does not export {wanted}: {path}"
        )
    return mod, path


def summary_count(obj: Any) -> int:
    for name in (
        "structure_count",
        "candidate_count",
        "total_structure_count",
        "estimated_structure_count",
        "count",
    ):
        value = getattr(obj, name, None)
        if value is None and isinstance(obj, dict):
            value = obj.get(name)
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)

    if hasattr(obj, "_asdict"):
        return summary_count(obj._asdict())

    if hasattr(obj, "__dict__"):
        return summary_count(vars(obj))

    raise RuntimeError(
        f"unable to locate structure count in summary type={type(obj).__name__} repr={obj!r}"
    )


def summary_state(obj: Any) -> str:
    for name in (
        "enumeration_state",
        "state",
        "status",
        "reason",
    ):
        value = getattr(obj, name, None)
        if value is None and isinstance(obj, dict):
            value = obj.get(name)
        if value not in (None, ""):
            return str(value)

    if hasattr(obj, "_asdict"):
        return summary_state(obj._asdict())
    if hasattr(obj, "__dict__"):
        return summary_state(vars(obj))
    return "unknown"


def call_historical_summary(
    fn,
    candidate: dict[str, Any],
    options: list[dict[str, Any]],
    leg_module,
    alignment_module,
):
    sig = inspect.signature(fn)
    kwargs = {}

    for name, param in sig.parameters.items():
        low = name.lower()

        if name in {"candidate", "candidate_row", "row"}:
            kwargs[name] = candidate
        elif name in {"options", "option_rows", "contracts", "contract_rows"}:
            kwargs[name] = options
        elif name == "max_spread_pct":
            kwargs[name] = MAX_SPREAD_PCT
        elif name == "exit_buffer_days":
            kwargs[name] = EXIT_BUFFER_DAYS
        elif name in {"leg_selection_module", "leg_module"}:
            kwargs[name] = leg_module
        elif name in {"alignment_module", "execution_alignment_module"}:
            kwargs[name] = alignment_module
        elif name == "sample_limit":
            kwargs[name] = 0
        elif param.default is not inspect._empty:
            continue
        else:
            raise RuntimeError(
                f"unresolved required summarize_candidate_structures parameter: {name}; "
                f"signature={sig}"
            )

    return fn(**kwargs)


def worker(repo_text: str, symbol: str, candidate_rows: list[dict[str, Any]]) -> dict[str, Any]:
    repo = Path(repo_text)

    src_path = str(repo / "src")
    if src_path not in os.sys.path:
        os.sys.path.insert(0, src_path)

    hist = importlib.import_module(HISTORICAL_UNIVERSE_MODULE)
    leg = importlib.import_module(LEG_SELECTION_MODULE)
    alignment, alignment_path = resolve_alignment_module(repo)

    summarize = getattr(hist, "summarize_candidate_structures", None)
    if not callable(summarize):
        raise RuntimeError(
            f"historical authority lacks summarize_candidate_structures: {HISTORICAL_UNIVERSE_MODULE}"
        )

    stage04 = load_stage04(repo)
    paths = stream_paths(repo / OPTION_ROOT_REL, symbol)

    q = stage04.zrows(paths["at_time_quote"], DAY)
    g = stage04.zrows(paths["greeks_eod"], DAY)
    oi = stage04.zrows(paths["open_interest"], DAY)
    merged, chain_stats = stage04.chain_rows(symbol, q, g, oi)
    options = historical_option_rows(symbol, merged)

    counts = Counter()
    states = Counter()
    rows = []

    for raw in candidate_rows:
        candidate = normalized_candidate(raw)
        result = call_historical_summary(
            summarize,
            candidate,
            options,
            leg,
            alignment,
        )
        count = summary_count(result)
        state = summary_state(result)

        strategy = str(candidate.get("strategy") or "")
        counts[strategy] += count
        states[state] += 1

        rows.append({
            "candidate_id": candidate.get("strategy_candidate_id"),
            "symbol": symbol,
            "strategy": strategy,
            "holding_period_days": candidate.get("holding_period_days"),
            "historical_structure_count": count,
            "historical_enumeration_state": state,
        })

    return {
        "symbol": symbol,
        "candidate_count": len(candidate_rows),
        "historical_option_row_count": len(options),
        "stage04_chain_stats": chain_stats,
        "strategy_counts": dict(counts),
        "state_counts": dict(states),
        "candidate_rows": rows,
        "alignment_source": str(alignment_path),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--workers", type=int, default=WORKERS_DEFAULT)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    workers = max(1, args.workers)

    src_path = str(repo / "src")
    if src_path not in os.sys.path:
        os.sys.path.insert(0, src_path)

    candidate_path = repo / CANDIDATE_REL
    current_preflight_path = repo / CURRENT_PREFLIGHT_REL

    if not candidate_path.is_file():
        raise RuntimeError(f"current Stage 04 candidate basis missing: {candidate_path}")
    if not current_preflight_path.is_file():
        raise RuntimeError(f"current Stage 05 preflight summary missing: {current_preflight_path}")

    rows = read_jsonl(candidate_path)
    if len(rows) != 360:
        raise RuntimeError(f"expected 360 current Stage 04 candidates, found {len(rows)}")

    bad_dates = sorted({
        str(r.get("decision_date") or "")[:10]
        for r in rows
        if str(r.get("decision_date") or "")[:10] != DAY
    })
    if bad_dates:
        raise RuntimeError(f"non-current candidate dates: {bad_dates}")

    by_symbol = defaultdict(list)
    for row in rows:
        by_symbol[str(row.get("symbol") or "").upper()].append(row)
    if len(by_symbol) != 36:
        raise RuntimeError(f"expected 36 candidate symbols, found {len(by_symbol)}")

    current = read_json(current_preflight_path)
    current_total = int(current.get("total_rule_compliant_structure_count") or 0)
    current_adapted = int(current.get("adapted_option_contract_count") or 0)

    # Fail early if historical authority/imports cannot load.
    hist = importlib.import_module(HISTORICAL_UNIVERSE_MODULE)
    leg = importlib.import_module(LEG_SELECTION_MODULE)
    alignment, alignment_path = resolve_alignment_module(repo)
    summarize = getattr(hist, "summarize_candidate_structures", None)
    if not callable(summarize):
        raise RuntimeError("historical summarize_candidate_structures unavailable")

    print("--- historical semantics -> current cardinality replay v1.0.81 ---")
    print(f"decision date:             {DAY}")
    print(f"current candidate rows:    {len(rows)}")
    print(f"current candidate symbols: {len(by_symbol)}")
    print(f"current Stage05 structures:{current_total:,}")
    print(f"current adapted contracts: {current_adapted:,}")
    print(f"historical authority:      {HISTORICAL_UNIVERSE_MODULE}")
    print(f"historical max spread pct: {MAX_SPREAD_PCT}")
    print(f"historical exit buffer:    {EXIT_BUFFER_DAYS}")
    print(f"alignment source:          {alignment_path}")
    print(f"workers:                   {workers}")
    print("materialization:           none")
    print("future outcomes:           none")
    print("expectancy/ranking:        none")
    print("source mutation:           none")
    print()

    results = []
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futures = {
            ex.submit(worker, str(repo), sym, sym_rows): sym
            for sym, sym_rows in sorted(by_symbol.items())
        }
        done = 0
        for fut in as_completed(futures):
            result = fut.result()
            results.append(result)
            done += 1
            if done % 5 == 0 or done == len(futures):
                print(f"historical cardinality replay symbols: {done}/{len(futures)}")

    strategy_counts = Counter()
    state_counts = Counter()
    candidate_results = []
    option_rows_total = 0

    for result in results:
        option_rows_total += int(result["historical_option_row_count"])
        strategy_counts.update(result["strategy_counts"])
        state_counts.update(result["state_counts"])
        candidate_results.extend(result["candidate_rows"])

    historical_total = sum(strategy_counts.values())
    reduction = current_total - historical_total
    ratio = (current_total / historical_total) if historical_total > 0 else None

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"historical_semantics_current_cardinality_replay_v1081_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)

    report = {
        "audit": "signalforge_historical_semantics_current_cardinality_replay_v1_0_81",
        "created_utc": utcnow(),
        "decision_date": DAY,
        "source_current_candidate_basis": str(candidate_path),
        "source_current_preflight": str(current_preflight_path),
        "historical_authority_module": HISTORICAL_UNIVERSE_MODULE,
        "historical_leg_selection_module": LEG_SELECTION_MODULE,
        "historical_alignment_source": str(alignment_path),
        "historical_parameters": {
            "max_spread_pct": MAX_SPREAD_PCT,
            "exit_buffer_days": EXIT_BUFFER_DAYS,
            "sample_limit": 0,
        },
        "current_stage05": {
            "candidate_count": len(rows),
            "symbol_count": len(by_symbol),
            "adapted_option_contract_count": current_adapted,
            "total_rule_compliant_structure_count": current_total,
        },
        "historical_semantic_replay": {
            "historical_option_rows_after_schema_adapter": option_rows_total,
            "total_rule_compliant_structure_count": historical_total,
            "strategy_structure_counts": dict(sorted(strategy_counts.items())),
            "enumeration_state_counts": dict(sorted(state_counts.items())),
            "candidate_with_structure_count": sum(
                1 for r in candidate_results if r["historical_structure_count"] > 0
            ),
            "candidate_without_structure_count": sum(
                1 for r in candidate_results if r["historical_structure_count"] <= 0
            ),
        },
        "comparison": {
            "absolute_structure_reduction": reduction,
            "current_to_historical_structure_ratio": ratio,
            "historical_share_of_current": (
                historical_total / current_total if current_total else None
            ),
        },
        "per_symbol": sorted(results, key=lambda r: r["symbol"]),
        "per_candidate": sorted(
            candidate_results,
            key=lambda r: (r["symbol"], r["strategy"], str(r["candidate_id"])),
        ),
        "mutation": "none",
        "materialization": "none",
        "expectancy_used": False,
        "outcomes_used": False,
    }

    report_path = out_dir / "signalforge_historical_semantics_current_cardinality_replay_v1081.json"
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")

    print()
    print("--- historical semantics current-cardinality compact ---")
    print(f"current Stage05 structures:       {current_total:,}")
    print(f"historical-semantic structures:   {historical_total:,}")
    print(f"absolute reduction:               {reduction:,}")
    if ratio is not None:
        print(f"current / historical ratio:       {ratio:,.3f}x")
    print(f"historical adapted option rows:   {option_rows_total:,}")
    print(f"candidate with structures:        {report['historical_semantic_replay']['candidate_with_structure_count']}")
    print(f"candidate without structures:     {report['historical_semantic_replay']['candidate_without_structure_count']}")
    print()

    print("--- historical-semantic structures by strategy ---")
    for strategy, count in sorted(strategy_counts.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"{strategy:<28} {count:>15,}")

    print()
    print("--- enumeration states ---")
    for state, count in sorted(state_counts.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"{state:<36} {count:>8,}")

    print()
    print(f"full report: {report_path}")
    print(
        "next action: if historical semantics materially collapse current cardinality, "
        "promote those proven enumeration bounds into core Construction and rerun Stage 05 parity."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
