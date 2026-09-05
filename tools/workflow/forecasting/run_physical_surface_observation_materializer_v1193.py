
from __future__ import annotations

import argparse
import collections
import json
import math
import shutil
from datetime import date, datetime
from pathlib import Path
from typing import Any

VERSION = "1.0.193"

CURRENT_DATE = "2026-08-27"
HISTORICAL_DATE = "2026-07-10"

CURRENT_CHAIN_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
HISTORICAL_CHAIN_REL = Path(
    "artifacts/current_run/04_standalone_chain_loader_parity_pilot_v1192/"
    "standalone_historical_option_chain_20260710_v1192.jsonl"
)
V192_SUMMARY_REL = Path(
    "artifacts/current_run/04_standalone_chain_loader_parity_pilot_v1192/"
    "standalone_chain_loader_parity_pilot_summary_v1192.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_physical_surface_observation_materializer_v1193"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

TARGET_NEAR_DTE = 30.0
TARGET_FAR_DTE = 60.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def iter_jsonl(path: Path):
    with path.open("r", encoding="utf-8-sig", errors="strict") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"{path}:{line_no}: expected JSON object")
            yield obj


def nk(v: Any) -> str:
    return str(v).strip().lower().replace("-", "_").replace(" ", "_")


def find_field(row: dict[str, Any], aliases: set[str]) -> tuple[str | None, Any]:
    for key, value in row.items():
        if nk(key) in aliases:
            return key, value
    return None, None


def finite_float(v: Any) -> float | None:
    try:
        x = float(v)
    except Exception:
        return None
    if not math.isfinite(x):
        return None
    return x


def parse_date(v: Any) -> date | None:
    if v in (None, ""):
        return None
    s = str(v).strip()
    if len(s) >= 10:
        s = s[:10]
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except Exception:
        pass
    if len(s) == 8 and s.isdigit():
        try:
            return datetime.strptime(s, "%Y%m%d").date()
        except Exception:
            pass
    return None


def classify_right(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip().lower()
    if s in {"c", "call", "calls"} or "call" in s:
        return "call"
    if s in {"p", "put", "puts"} or "put" in s:
        return "put"
    return None


def first_schema(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        raise RuntimeError("empty chain")

    all_keys = collections.Counter()
    for row in rows[: min(10000, len(rows))]:
        all_keys.update(row.keys())

    aliases = {
        "symbol": {"symbol", "ticker", "underlying"},
        "expiration": {"expiration", "expiry", "expiration_date"},
        "dte": {"dte", "days_to_expiration", "days_to_expiry"},
        "right": {"right", "option_type", "put_call", "type"},
        "strike": {"strike"},
        "delta": {"delta"},
        "iv": {"implied_volatility", "iv"},
        "contract_id": {
            "contract_id",
            "contract",
            "option_symbol",
            "osi_symbol",
            "occ_symbol",
        },
    }

    mapping = {}
    for logical, names in aliases.items():
        matches = [
            key for key, count in all_keys.items()
            if nk(key) in names
        ]
        mapping[logical] = matches

    required = ("symbol", "expiration", "right", "strike", "delta", "iv")
    missing = [x for x in required if not mapping[x]]
    if missing:
        raise RuntimeError(
            f"chain schema missing required physical surface fields: {missing}; "
            f"keys={sorted(all_keys)}"
        )

    return {
        "sampled_rows": min(10000, len(rows)),
        "logical_field_candidates": mapping,
        "observed_keys": dict(all_keys),
    }


def normalize_contract(
    row: dict[str, Any],
    decision_date: str,
) -> dict[str, Any] | None:
    _, symbol = find_field(row, {"symbol", "ticker", "underlying"})
    _, exp = find_field(row, {"expiration", "expiry", "expiration_date"})
    _, right = find_field(row, {"right", "option_type", "put_call", "type"})
    _, strike = find_field(row, {"strike"})
    _, delta = find_field(row, {"delta"})
    _, iv = find_field(row, {"implied_volatility", "iv"})
    _, dte = find_field(row, {"dte", "days_to_expiration", "days_to_expiry"})
    _, cid = find_field(
        row,
        {
            "contract_id",
            "contract",
            "option_symbol",
            "osi_symbol",
            "occ_symbol",
        },
    )

    if symbol in (None, ""):
        return None

    exp_date = parse_date(exp)
    if exp_date is None:
        return None

    r = classify_right(right)
    if r is None:
        return None

    strike_f = finite_float(strike)
    delta_f = finite_float(delta)
    iv_f = finite_float(iv)

    if strike_f is None or strike_f <= 0:
        return None
    if delta_f is None:
        return None
    if iv_f is None or iv_f <= 0:
        return None

    decision = parse_date(decision_date)
    if decision is None:
        raise RuntimeError(f"invalid decision date {decision_date}")

    dte_f = finite_float(dte)
    if dte_f is None:
        dte_f = float((exp_date - decision).days)

    if dte_f <= 0:
        return None

    return {
        "symbol": str(symbol).upper().strip(),
        "expiration": exp_date.isoformat(),
        "dte": float(dte_f),
        "right": r,
        "strike": strike_f,
        "delta": delta_f,
        "implied_volatility": iv_f,
        "contract_id": None if cid in (None, "") else str(cid),
    }


def group_contracts_by_symbol_expiration(
    contracts: list[dict[str, Any]]
) -> dict[str, dict[str, list[dict[str, Any]]]]:
    out: dict[str, dict[str, list[dict[str, Any]]]] = collections.defaultdict(
        lambda: collections.defaultdict(list)
    )
    for rec in contracts:
        out[rec["symbol"]][rec["expiration"]].append(rec)
    return out


def nearest_delta(
    rows: list[dict[str, Any]],
    right: str,
    target_delta: float,
) -> dict[str, Any] | None:
    candidates = [x for x in rows if x["right"] == right]
    if not candidates:
        return None

    candidates.sort(
        key=lambda x: (
            abs(x["delta"] - target_delta),
            abs(x["delta"]),
            x["strike"],
            x["contract_id"] or "",
        )
    )
    best = candidates[0]

    return {
        "contract_id": best["contract_id"],
        "strike": best["strike"],
        "delta": best["delta"],
        "implied_volatility": best["implied_volatility"],
        "delta_target": target_delta,
        "delta_error": abs(best["delta"] - target_delta),
    }


def expiry_candidate(
    expiration: str,
    rows: list[dict[str, Any]],
    target_dte: float,
    require_25d: bool,
) -> dict[str, Any] | None:
    dtes = [x["dte"] for x in rows]
    if not dtes:
        return None
    dte_value = sum(dtes) / len(dtes)

    atm_call = nearest_delta(rows, "call", +0.50)
    atm_put = nearest_delta(rows, "put", -0.50)
    if atm_call is None or atm_put is None:
        return None

    c25 = nearest_delta(rows, "call", +0.25)
    p25 = nearest_delta(rows, "put", -0.25)

    if require_25d and (c25 is None or p25 is None):
        return None

    return {
        "expiration": expiration,
        "dte": dte_value,
        "dte_target": target_dte,
        "dte_error": abs(dte_value - target_dte),
        "atm_call": atm_call,
        "atm_put": atm_put,
        "call_25d": c25,
        "put_25d": p25,
        "atm_iv": (
            atm_call["implied_volatility"]
            + atm_put["implied_volatility"]
        ) / 2.0,
    }


def choose_near_surface(
    by_expiration: dict[str, list[dict[str, Any]]]
) -> dict[str, Any] | None:
    candidates = []
    for expiration, rows in by_expiration.items():
        rec = expiry_candidate(
            expiration,
            rows,
            TARGET_NEAR_DTE,
            require_25d=True,
        )
        if rec:
            candidates.append(rec)

    if not candidates:
        return None

    candidates.sort(
        key=lambda x: (
            x["dte_error"],
            x["expiration"],
        )
    )
    return candidates[0]


def choose_far_surface(
    by_expiration: dict[str, list[dict[str, Any]]],
    near_dte: float,
) -> dict[str, Any] | None:
    candidates = []
    for expiration, rows in by_expiration.items():
        rec = expiry_candidate(
            expiration,
            rows,
            TARGET_FAR_DTE,
            require_25d=False,
        )
        if rec and rec["dte"] > near_dte:
            candidates.append(rec)

    if not candidates:
        return None

    candidates.sort(
        key=lambda x: (
            x["dte_error"],
            x["expiration"],
        )
    )
    return candidates[0]


def materialize_symbol_surface(
    symbol: str,
    by_expiration: dict[str, list[dict[str, Any]]],
    decision_date: str,
) -> dict[str, Any]:
    near = choose_near_surface(by_expiration)

    row: dict[str, Any] = {
        "decision_date": decision_date,
        "symbol": symbol,
        "surface_ready": False,
        "surface_blockers": [],
        "target_near_dte": TARGET_NEAR_DTE,
        "target_far_dte": TARGET_FAR_DTE,
    }

    if near is None:
        row["surface_blockers"].append("no_near_expiry_with_atm_and_25d_both_rights")
        return row

    far = choose_far_surface(by_expiration, near["dte"])

    row.update({
        "near_expiration": near["expiration"],
        "near_dte": near["dte"],
        "near_dte_error": near["dte_error"],
        "atm_iv_30d": near["atm_iv"],
        "atm_call_contract_id_30d": near["atm_call"]["contract_id"],
        "atm_call_strike_30d": near["atm_call"]["strike"],
        "atm_call_delta_30d": near["atm_call"]["delta"],
        "atm_call_delta_error_30d": near["atm_call"]["delta_error"],
        "atm_call_iv_30d": near["atm_call"]["implied_volatility"],
        "atm_put_contract_id_30d": near["atm_put"]["contract_id"],
        "atm_put_strike_30d": near["atm_put"]["strike"],
        "atm_put_delta_30d": near["atm_put"]["delta"],
        "atm_put_delta_error_30d": near["atm_put"]["delta_error"],
        "atm_put_iv_30d": near["atm_put"]["implied_volatility"],
        "call_25d_contract_id_30d": near["call_25d"]["contract_id"],
        "call_25d_strike_30d": near["call_25d"]["strike"],
        "call_25d_delta_30d": near["call_25d"]["delta"],
        "call_25d_delta_error_30d": near["call_25d"]["delta_error"],
        "call_25d_iv_30d": near["call_25d"]["implied_volatility"],
        "put_25d_contract_id_30d": near["put_25d"]["contract_id"],
        "put_25d_strike_30d": near["put_25d"]["strike"],
        "put_25d_delta_30d": near["put_25d"]["delta"],
        "put_25d_delta_error_30d": near["put_25d"]["delta_error"],
        "put_25d_iv_30d": near["put_25d"]["implied_volatility"],
        "skew_25delta_iv_30d": (
            near["put_25d"]["implied_volatility"]
            - near["call_25d"]["implied_volatility"]
        ),
    })

    if far is None:
        row["surface_blockers"].append("no_far_expiry_after_near_with_atm_both_rights")
        return row

    dte_gap = far["dte"] - near["dte"]
    if dte_gap <= 0:
        row["surface_blockers"].append("nonpositive_near_far_dte_gap")
        return row

    raw_term_change = far["atm_iv"] - near["atm_iv"]
    annualized_term_slope = raw_term_change / (dte_gap / 365.0)

    row.update({
        "far_expiration": far["expiration"],
        "far_dte": far["dte"],
        "far_dte_error": far["dte_error"],
        "atm_iv_60d": far["atm_iv"],
        "atm_call_contract_id_60d": far["atm_call"]["contract_id"],
        "atm_call_strike_60d": far["atm_call"]["strike"],
        "atm_call_delta_60d": far["atm_call"]["delta"],
        "atm_call_delta_error_60d": far["atm_call"]["delta_error"],
        "atm_call_iv_60d": far["atm_call"]["implied_volatility"],
        "atm_put_contract_id_60d": far["atm_put"]["contract_id"],
        "atm_put_strike_60d": far["atm_put"]["strike"],
        "atm_put_delta_60d": far["atm_put"]["delta"],
        "atm_put_delta_error_60d": far["atm_put"]["delta_error"],
        "atm_put_iv_60d": far["atm_put"]["implied_volatility"],
        "term_iv_change_30d_to_60d": raw_term_change,
        "term_dte_gap_days": dte_gap,
        "atm_term_slope_annualized": annualized_term_slope,
        "surface_ready": True,
    })

    return row


def distribution(values: list[float]) -> dict[str, Any]:
    xs = sorted(x for x in values if math.isfinite(x))
    if not xs:
        return {
            "count": 0,
            "min": None,
            "median": None,
            "p95": None,
            "max": None,
        }

    def q(p: float) -> float:
        if len(xs) == 1:
            return xs[0]
        idx = p * (len(xs) - 1)
        lo = int(math.floor(idx))
        hi = int(math.ceil(idx))
        if lo == hi:
            return xs[lo]
        w = idx - lo
        return xs[lo] * (1.0 - w) + xs[hi] * w

    return {
        "count": len(xs),
        "min": xs[0],
        "median": q(0.50),
        "p95": q(0.95),
        "max": xs[-1],
    }


def materialize_chain(
    chain_path: Path,
    decision_date: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    raw_rows = list(iter_jsonl(chain_path))
    schema = first_schema(raw_rows)

    contracts = []
    invalid_rows = 0

    for row in raw_rows:
        rec = normalize_contract(row, decision_date)
        if rec is None:
            invalid_rows += 1
            continue
        contracts.append(rec)

    by_symbol = group_contracts_by_symbol_expiration(contracts)
    surfaces = [
        materialize_symbol_surface(symbol, by_exp, decision_date)
        for symbol, by_exp in sorted(by_symbol.items())
    ]

    blocker_counts = collections.Counter()
    for row in surfaces:
        blocker_counts.update(row.get("surface_blockers") or [])

    ready = [x for x in surfaces if x["surface_ready"]]

    quality = {
        "near_dte_error": distribution([
            x["near_dte_error"] for x in surfaces
            if finite_float(x.get("near_dte_error")) is not None
        ]),
        "far_dte_error": distribution([
            x["far_dte_error"] for x in surfaces
            if finite_float(x.get("far_dte_error")) is not None
        ]),
        "atm_call_delta_error_30d": distribution([
            x["atm_call_delta_error_30d"] for x in surfaces
            if finite_float(x.get("atm_call_delta_error_30d")) is not None
        ]),
        "atm_put_delta_error_30d": distribution([
            x["atm_put_delta_error_30d"] for x in surfaces
            if finite_float(x.get("atm_put_delta_error_30d")) is not None
        ]),
        "call_25d_delta_error_30d": distribution([
            x["call_25d_delta_error_30d"] for x in surfaces
            if finite_float(x.get("call_25d_delta_error_30d")) is not None
        ]),
        "put_25d_delta_error_30d": distribution([
            x["put_25d_delta_error_30d"] for x in surfaces
            if finite_float(x.get("put_25d_delta_error_30d")) is not None
        ]),
        "atm_call_delta_error_60d": distribution([
            x["atm_call_delta_error_60d"] for x in surfaces
            if finite_float(x.get("atm_call_delta_error_60d")) is not None
        ]),
        "atm_put_delta_error_60d": distribution([
            x["atm_put_delta_error_60d"] for x in surfaces
            if finite_float(x.get("atm_put_delta_error_60d")) is not None
        ]),
    }

    stats = {
        "decision_date": decision_date,
        "source_chain": str(chain_path),
        "raw_row_count": len(raw_rows),
        "normalized_contract_count": len(contracts),
        "invalid_or_nonphysical_row_count": invalid_rows,
        "symbol_count": len(by_symbol),
        "surface_row_count": len(surfaces),
        "surface_ready_count": len(ready),
        "surface_ready_fraction": (
            len(ready) / len(surfaces) if surfaces else 0.0
        ),
        "surface_blocker_counts": dict(blocker_counts),
        "quality_error_distributions": quality,
        "schema": schema,
    }

    return surfaces, stats


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "current_chain": repo / CURRENT_CHAIN_REL,
        "historical_chain": repo / HISTORICAL_CHAIN_REL,
        "v192_summary": repo / V192_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    v192 = read_json(required["v192_summary"])
    if (
        v192.get("decision")
        != "DATE_PARAMETERIZED_STANDALONE_CHAIN_LOADER_PARITY_PILOT_PROVEN"
    ):
        raise RuntimeError("v1.0.192 standalone chain-loader parity is not proven")

    if not v192.get("exact_current_row_multiset_parity"):
        raise RuntimeError("v1.0.192 accepted-date exact parity is false")

    if v192.get("historical_standalone_symbols") != 193:
        raise RuntimeError(
            "v1.0.192 no longer proves unrestricted July 10 chain over 193 symbols"
        )

    print("--- physical surface observation materializer v1.0.193 ---")
    print("historical loader parity:     PROVEN v1.0.192")
    print("Search Request:               NOT USED")
    print("Opportunity restriction:      NOT USED")
    print("Strategy Family Eligibility: NOT USED")
    print("historical expected symbols:  NOT FORCED")
    print("near target DTE:              30")
    print("far target DTE:               60")
    print("25d skew definition:          put IV(-0.25) - call IV(+0.25)")
    print("term slope definition:        (ATM_IV_far - ATM_IV_near) / (DTE_gap/365)")
    print("hard DTE/delta filters:       NONE")
    print()

    current_surfaces, current_stats = materialize_chain(
        required["current_chain"],
        CURRENT_DATE,
    )
    historical_surfaces, historical_stats = materialize_chain(
        required["historical_chain"],
        HISTORICAL_DATE,
    )

    print("--- current-date physical surface compact ---")
    print(f"symbols:                      {current_stats['symbol_count']}")
    print(f"surface_ready:                {current_stats['surface_ready_count']}")
    print(f"surface_ready_fraction:       {current_stats['surface_ready_fraction']:.6f}")
    print(
        "near DTE error median/p95:    "
        f"{current_stats['quality_error_distributions']['near_dte_error']['median']} / "
        f"{current_stats['quality_error_distributions']['near_dte_error']['p95']}"
    )
    print(
        "far DTE error median/p95:     "
        f"{current_stats['quality_error_distributions']['far_dte_error']['median']} / "
        f"{current_stats['quality_error_distributions']['far_dte_error']['p95']}"
    )
    print()

    print("--- July 10 physical surface compact ---")
    print(f"symbols:                      {historical_stats['symbol_count']}")
    print(f"surface_ready:                {historical_stats['surface_ready_count']}")
    print(f"surface_ready_fraction:       {historical_stats['surface_ready_fraction']:.6f}")
    print(f"blockers:                     {historical_stats['surface_blocker_counts']}")
    print(
        "near DTE error median/p95:    "
        f"{historical_stats['quality_error_distributions']['near_dte_error']['median']} / "
        f"{historical_stats['quality_error_distributions']['near_dte_error']['p95']}"
    )
    print(
        "far DTE error median/p95:     "
        f"{historical_stats['quality_error_distributions']['far_dte_error']['median']} / "
        f"{historical_stats['quality_error_distributions']['far_dte_error']['p95']}"
    )
    print(
        "25d call delta err med/p95:   "
        f"{historical_stats['quality_error_distributions']['call_25d_delta_error_30d']['median']} / "
        f"{historical_stats['quality_error_distributions']['call_25d_delta_error_30d']['p95']}"
    )
    print(
        "25d put delta err med/p95:    "
        f"{historical_stats['quality_error_distributions']['put_25d_delta_error_30d']['median']} / "
        f"{historical_stats['quality_error_distributions']['put_25d_delta_error_30d']['p95']}"
    )
    print()

    blockers = []
    warnings = []

    for label, stats in (
        ("current", current_stats),
        ("historical", historical_stats),
    ):
        if stats["symbol_count"] <= 0:
            blockers.append(f"{label}_surface_has_zero_symbols")
        if stats["surface_ready_count"] <= 0:
            blockers.append(f"{label}_surface_has_zero_ready_symbols")
        if stats["surface_ready_fraction"] < 0.50:
            warnings.append(
                f"{label}_surface_ready_fraction_below_0.50:"
                f"{stats['surface_ready_fraction']:.6f}"
            )

    # Historical July 10 rough v1.0.192 canary found 188 symbols with any
    # ATM/25d call/put coverage. The exact 30/60-DTE materializer can be lower
    # because it additionally requires a later far ATM expiry; do not force 188.
    if historical_stats["surface_ready_count"] < 100:
        blockers.append(
            "historical_exact_30_60_surface_ready_count_below_100"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    combined = current_surfaces + historical_surfaces

    combined_path = out_dir / "physical_surface_observations_two_date_canary_v1193.jsonl"
    with combined_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in combined:
            f.write(json.dumps(row, sort_keys=True) + "\n")

    current_path = out_dir / "physical_surface_observations_20260827_v1193.jsonl"
    with current_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in current_surfaces:
            f.write(json.dumps(row, sort_keys=True) + "\n")

    historical_path = out_dir / "physical_surface_observations_20260710_v1193.jsonl"
    with historical_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in historical_surfaces:
            f.write(json.dumps(row, sort_keys=True) + "\n")

    ready = not blockers

    if ready:
        decision = "PHYSICAL_SURFACE_OBSERVATION_MATERIALIZER_PROVEN"
        next_gate = "BUILD_DATE_RANGE_HISTORICAL_CHAIN_AND_SURFACE_PANEL"
    else:
        decision = "PHYSICAL_SURFACE_OBSERVATION_MATERIALIZER_BLOCKED"
        next_gate = "RECONCILE_ONLY_EXACT_SURFACE_COORDINATE_COVERAGE_BLOCKER"

    evidence = {
        "artifact_type": "signalforge_physical_surface_observation_materializer_evidence",
        "runtime_version": VERSION,
        "definitions": {
            "near_target_dte": TARGET_NEAR_DTE,
            "far_target_dte": TARGET_FAR_DTE,
            "atm_iv": (
                "mean IV of nearest-delta call +0.50 and put -0.50 "
                "on selected expiry"
            ),
            "skew_25delta_iv_30d": (
                "put IV nearest delta -0.25 minus call IV nearest delta +0.25 "
                "on selected near expiry"
            ),
            "term_iv_change_30d_to_60d": (
                "far ATM IV minus near ATM IV"
            ),
            "atm_term_slope_annualized": (
                "(far ATM IV - near ATM IV) / ((far DTE - near DTE) / 365)"
            ),
            "selection_policy": (
                "nearest eligible expiry to target DTE; nearest delta contracts; "
                "no hard DTE or delta error threshold; all errors retained"
            ),
        },
        "current": current_stats,
        "historical": historical_stats,
        "output_paths": {
            "combined": str(combined_path),
            "current": str(current_path),
            "historical": str(historical_path),
        },
        "search_request_used": False,
        "opportunity_restriction_used": False,
        "historical_expected_symbol_count_forced": False,
        "strategy_family_eligibility_used": False,
    }
    evidence_path = out_dir / "physical_surface_observation_materializer_evidence_v1193.json"
    write_json(evidence_path, evidence)

    contract = {
        "artifact_type": "signalforge_physical_surface_observation_materializer_contract",
        "runtime_version": VERSION,
        "source_chain_authority": "v1.0.192 standalone chain-loader parity",
        "physical_surface_fields": [
            "atm_iv_30d",
            "skew_25delta_iv_30d",
            "atm_iv_60d",
            "term_iv_change_30d_to_60d",
            "atm_term_slope_annualized",
        ],
        "quality_fields_required": [
            "near_dte_error",
            "far_dte_error",
            "atm_call_delta_error_30d",
            "atm_put_delta_error_30d",
            "call_25d_delta_error_30d",
            "put_25d_delta_error_30d",
            "atm_call_delta_error_60d",
            "atm_put_delta_error_60d",
        ],
        "hard_dte_filter_allowed": False,
        "hard_delta_filter_allowed": False,
        "search_request_allowed": False,
        "opportunity_population_restriction_allowed": False,
        "historical_expected_symbol_count_forced": False,
        "strategy_family_eligibility_allowed": False,
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "physical_surface_observation_materializer_contract_v1193.json"
    write_json(contract_path, contract)

    summary = {
        "artifact_type": "signalforge_physical_surface_observation_materializer_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "current_symbols": current_stats["symbol_count"],
        "current_surface_ready": current_stats["surface_ready_count"],
        "current_surface_ready_fraction": current_stats["surface_ready_fraction"],
        "historical_symbols": historical_stats["symbol_count"],
        "historical_surface_ready": historical_stats["surface_ready_count"],
        "historical_surface_ready_fraction": historical_stats["surface_ready_fraction"],
        "historical_surface_blocker_counts": historical_stats[
            "surface_blocker_counts"
        ],
        "historical_near_dte_error": historical_stats[
            "quality_error_distributions"
        ]["near_dte_error"],
        "historical_far_dte_error": historical_stats[
            "quality_error_distributions"
        ]["far_dte_error"],
        "historical_call_25d_delta_error": historical_stats[
            "quality_error_distributions"
        ]["call_25d_delta_error_30d"],
        "historical_put_25d_delta_error": historical_stats[
            "quality_error_distributions"
        ]["put_25d_delta_error_30d"],
        "combined_output": str(combined_path),
        "historical_output": str(historical_path),
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }
    summary_path = out_dir / "physical_surface_observation_materializer_summary_v1193.json"
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"current_symbols:              {summary['current_symbols']}")
    print(f"current_surface_ready:        {summary['current_surface_ready']}")
    print(f"historical_symbols:           {summary['historical_symbols']}")
    print(f"historical_surface_ready:     {summary['historical_surface_ready']}")
    print(
        "historical_ready_fraction:    "
        f"{summary['historical_surface_ready_fraction']:.6f}"
    )
    print(
        "historical_blockers:          "
        f"{summary['historical_surface_blocker_counts']}"
    )
    print(
        "near_dte_error_med_p95:       "
        f"{summary['historical_near_dte_error']['median']} / "
        f"{summary['historical_near_dte_error']['p95']}"
    )
    print(
        "far_dte_error_med_p95:        "
        f"{summary['historical_far_dte_error']['median']} / "
        f"{summary['historical_far_dte_error']['p95']}"
    )
    print(
        "call25_delta_error_med_p95:   "
        f"{summary['historical_call_25d_delta_error']['median']} / "
        f"{summary['historical_call_25d_delta_error']['p95']}"
    )
    print(
        "put25_delta_error_med_p95:    "
        f"{summary['historical_put_25d_delta_error']['median']} / "
        f"{summary['historical_put_25d_delta_error']['p95']}"
    )
    print("search_request_used:           False")
    print("opportunity_restriction_used: False")
    print("historical_symbols_forced:    False")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                    {next_gate}")
    print(f"historical_output:            {historical_path}")
    print(f"evidence:                     {evidence_path}")
    print(f"contract:                     {contract_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
