
from __future__ import annotations

import argparse
import csv
import gzip
import json
import math
import shutil
from collections import defaultdict
from datetime import timedelta
from pathlib import Path
from typing import Any, Iterable

VERSION = "1.0.157"
DECISION_DATE = "2026-08-27"

OPTION_AUTHORITY_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/"
    "options_data/thetadata_option_normalized_authority_v1576"
)

FORECAST_SEARCH_ROOTS = (
    Path("artifacts/current_run/02_forecast"),
    Path("data/canonical/signalforge_pipeline"),
    Path("artifacts"),
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_physical_surface_forecast_feasibility_v1157"
)

WORKFLOW_STATUS_REL = Path("workflow/current/signalforge_current_stage_status.json")

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

TARGET_NEAR_DTE = 30
TARGET_FAR_DTE = 60
NEAR_DTE_MIN = 15
NEAR_DTE_MAX = 45
FAR_DTE_MIN = 35
FAR_DTE_MAX = 100
MIN_TERM_DTE_GAP = 10

ATM_CALL_DELTA = 0.50
ATM_PUT_DELTA = -0.50
WING_CALL_DELTA = 0.25
WING_PUT_DELTA = -0.25

ATM_MAX_DELTA_ERROR = 0.15
WING_MAX_DELTA_ERROR = 0.10

TARGET_DATE_FORWARD_TOLERANCE_DAYS = 4
MIN_OOS_ROWS = 200

SUPPORTED_EXTS = (
    ".csv", ".csv.gz", ".jsonl", ".jsonl.gz", ".parquet"
)

SURFACE_REQUIRED_ALIASES = {
    "symbol": ("symbol", "underlying", "root"),
    "quote_date": ("quote_date", "date", "trade_date", "as_of", "as_of_date"),
    "expiration": ("expiration", "expiration_date", "expiry", "exp_date"),
    "right": ("right", "option_type", "put_call", "type"),
    "delta": ("delta",),
    "iv": ("implied_volatility", "iv", "impliedvolatility"),
}

FORECAST_REQUIRED_ALIASES = {
    "symbol": ("symbol", "underlying"),
    "decision_date": ("decision_date", "as_of", "as_of_date", "date"),
    "horizon": ("horizon", "horizon_days", "forecast_horizon", "forecast_horizon_days"),
    "skew_forecast": ("skew_forecast",),
    "term_structure_forecast": ("term_structure_forecast",),
    "implied_volatility_change": ("implied_volatility_change",),
}

OPTIONAL_FORECAST_ALIASES = {
    "expected_return": ("expected_return",),
    "expected_absolute_move": ("expected_absolute_move",),
    "realized_volatility": ("realized_volatility",),
    "iv_realized_spread": ("iv_realized_spread",),
    "probability_up": ("probability_up",),
    "upside_tail": ("upside_tail",),
    "downside_tail": ("downside_tail",),
    "drawdown_before_upside": ("drawdown_before_upside",),
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def finite(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def norm_col(v: Any) -> str:
    return str(v).strip().lower().replace(" ", "_").replace("-", "_")


def choose_alias(columns: Iterable[str], aliases: tuple[str, ...]) -> str | None:
    norm_map = {norm_col(c): c for c in columns}
    for alias in aliases:
        if norm_col(alias) in norm_map:
            return norm_map[norm_col(alias)]
    return None


def map_aliases(
    columns: Iterable[str],
    required: dict[str, tuple[str, ...]],
    optional: dict[str, tuple[str, ...]] | None = None,
) -> dict[str, str] | None:
    cols = list(columns)
    out = {}
    for key, aliases in required.items():
        c = choose_alias(cols, aliases)
        if c is None:
            return None
        out[key] = c

    for key, aliases in (optional or {}).items():
        c = choose_alias(cols, aliases)
        if c is not None:
            out[key] = c

    return out


def file_suffix(path: Path) -> str:
    name = path.name.lower()
    for ext in SUPPORTED_EXTS:
        if name.endswith(ext):
            return ext
    return path.suffix.lower()


def sample_columns(path: Path) -> list[str]:
    ext = file_suffix(path)

    if ext in {".csv", ".csv.gz"}:
        opener = gzip.open if ext.endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8-sig", errors="ignore", newline="") as f:
            reader = csv.reader(f)
            return next(reader, [])

    if ext in {".jsonl", ".jsonl.gz"}:
        opener = gzip.open if ext.endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8-sig", errors="ignore") as f:
            for line in f:
                if line.strip():
                    obj = json.loads(line)
                    return list(obj.keys()) if isinstance(obj, dict) else []
        return []

    if ext == ".parquet":
        try:
            import pandas as pd
            return list(pd.read_parquet(path, engine="auto").columns)
        except Exception:
            try:
                import pyarrow.parquet as pq
                return list(pq.ParquetFile(path).schema.names)
            except Exception:
                return []

    return []


def iter_tabular_files(root: Path) -> Iterable[Path]:
    if not root.exists():
        return
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(path.name.lower().endswith(ext) for ext in SUPPORTED_EXTS):
            yield path


def read_frame(path: Path, usecols: list[str] | None = None):
    import pandas as pd

    ext = file_suffix(path)
    if ext in {".csv", ".csv.gz"}:
        return pd.read_csv(path, usecols=usecols, low_memory=False)

    if ext in {".jsonl", ".jsonl.gz"}:
        return pd.read_json(path, lines=True, compression="infer")

    if ext == ".parquet":
        return pd.read_parquet(path, columns=usecols)

    raise RuntimeError(f"unsupported table format: {path}")


def normalize_right(v: Any) -> str | None:
    s = str(v).strip().lower()
    if s in {"c", "call", "calls"}:
        return "call"
    if s in {"p", "put", "puts"}:
        return "put"
    return None


def discover_greek_sources(repo: Path) -> list[dict[str, Any]]:
    root = repo / OPTION_AUTHORITY_REL
    if not root.exists():
        raise RuntimeError(f"normalized option authority missing: {root}")

    rows = []
    for path in iter_tabular_files(root):
        cols = sample_columns(path)
        mapping = map_aliases(cols, SURFACE_REQUIRED_ALIASES)
        if mapping is None:
            continue
        rows.append({
            "path": str(path),
            "relative": str(path.relative_to(repo)).replace("\\", "/"),
            "columns": cols,
            "mapping": mapping,
            "size_bytes": path.stat().st_size,
        })

    if not rows:
        raise RuntimeError(
            "no option authority files contain quote-date/symbol/expiration/right/delta/IV"
        )

    return rows


def nearest_iv(group, option_right: str, target_delta: float):
    sub = group[group["_right"] == option_right]
    if sub.empty:
        return None, None
    idx = (sub["_delta"] - target_delta).abs().idxmin()
    row = sub.loc[idx]
    return float(row["_iv"]), abs(float(row["_delta"]) - target_delta)


def build_expiry_surface(df):
    import pandas as pd

    records = []

    group_cols = ["_symbol", "_quote_date", "_expiration"]
    for (symbol, quote_date, expiration), group in df.groupby(group_cols, sort=False):
        dte = (expiration - quote_date).days
        if dte < 0:
            continue

        call50, call50_err = nearest_iv(group, "call", ATM_CALL_DELTA)
        put50, put50_err = nearest_iv(group, "put", ATM_PUT_DELTA)
        call25, call25_err = nearest_iv(group, "call", WING_CALL_DELTA)
        put25, put25_err = nearest_iv(group, "put", WING_PUT_DELTA)

        atm_ok = (
            call50 is not None and put50 is not None
            and call50_err is not None and put50_err is not None
            and call50_err <= ATM_MAX_DELTA_ERROR
            and put50_err <= ATM_MAX_DELTA_ERROR
        )
        skew_ok = (
            call25 is not None and put25 is not None
            and call25_err is not None and put25_err is not None
            and call25_err <= WING_MAX_DELTA_ERROR
            and put25_err <= WING_MAX_DELTA_ERROR
        )

        records.append({
            "symbol": symbol,
            "quote_date": quote_date,
            "expiration": expiration,
            "dte": dte,
            "atm_iv": (call50 + put50) / 2.0 if atm_ok else None,
            "call50_iv": call50,
            "put50_iv": put50,
            "call50_delta_error": call50_err,
            "put50_delta_error": put50_err,
            "skew_25d": put25 - call25 if skew_ok else None,
            "put25_iv": put25,
            "call25_iv": call25,
            "put25_delta_error": put25_err,
            "call25_delta_error": call25_err,
        })

    return pd.DataFrame.from_records(records)


def materialize_expiry_surfaces(repo: Path, sources: list[dict[str, Any]], out_dir: Path):
    import pandas as pd

    all_parts = []
    source_stats = []

    for i, src in enumerate(sources, 1):
        path = Path(src["path"])
        mapping = src["mapping"]
        cols = sorted(set(mapping.values()))

        try:
            df = read_frame(path, usecols=cols)
        except Exception as exc:
            source_stats.append({
                "relative": src["relative"],
                "status": "read_failed",
                "error": f"{type(exc).__name__}: {exc}",
            })
            continue

        rename = {v: f"_{k}" for k, v in mapping.items()}
        df = df.rename(columns=rename)

        df["_symbol"] = df["_symbol"].astype(str).str.upper().str.strip()
        df["_right"] = df["_right"].map(normalize_right)
        df["_delta"] = pd.to_numeric(df["_delta"], errors="coerce")
        df["_iv"] = pd.to_numeric(df["_iv"], errors="coerce")
        df["_quote_date"] = pd.to_datetime(df["_quote_date"], errors="coerce").dt.normalize()
        df["_expiration"] = pd.to_datetime(df["_expiration"], errors="coerce").dt.normalize()

        raw_rows = len(df)
        df = df.dropna(
            subset=["_symbol", "_right", "_delta", "_iv", "_quote_date", "_expiration"]
        )
        df = df[
            df["_right"].isin(["call", "put"])
            & df["_delta"].between(-1.0, 1.0)
            & (df["_iv"] >= 0)
        ]

        surface = build_expiry_surface(df)
        if not surface.empty:
            all_parts.append(surface)

        source_stats.append({
            "relative": src["relative"],
            "status": "processed",
            "raw_rows": int(raw_rows),
            "usable_rows": int(len(df)),
            "expiry_surface_rows": int(len(surface)),
        })

        if i % 25 == 0:
            print(f"option surface sources:       {i}/{len(sources)}")

    if not all_parts:
        raise RuntimeError("option source processing produced no expiry-level surfaces")

    combined = pd.concat(all_parts, ignore_index=True)

    # If multiple physical sources produced the same key, prefer the row with
    # the most usable physical coordinates.
    combined["_quality"] = (
        combined["atm_iv"].notna().astype(int)
        + combined["skew_25d"].notna().astype(int)
    )
    combined = combined.sort_values(
        ["symbol", "quote_date", "expiration", "_quality"],
        ascending=[True, True, True, False],
    )
    combined = combined.drop_duplicates(
        ["symbol", "quote_date", "expiration"],
        keep="first",
    ).drop(columns=["_quality"])

    expiry_path = out_dir / "historical_expiry_surface_observations_v1157.csv"
    combined.to_csv(expiry_path, index=False)

    source_stats_path = out_dir / "option_surface_source_stats_v1157.json"
    source_stats_path.write_text(
        json.dumps(source_stats, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    return combined, expiry_path, source_stats_path, source_stats


def select_reference_surfaces(expiry_df):
    import pandas as pd
    import numpy as np

    rows = []

    for (symbol, quote_date), g in expiry_df.groupby(["symbol", "quote_date"], sort=False):
        g = g.sort_values("dte")

        near_atm = g[
            g["atm_iv"].notna()
            & g["dte"].between(NEAR_DTE_MIN, NEAR_DTE_MAX)
        ].copy()
        near_skew = g[
            g["skew_25d"].notna()
            & g["dte"].between(NEAR_DTE_MIN, NEAR_DTE_MAX)
        ].copy()
        far_atm = g[
            g["atm_iv"].notna()
            & g["dte"].between(FAR_DTE_MIN, FAR_DTE_MAX)
        ].copy()

        near_atm_row = None
        near_skew_row = None
        far_row = None

        if not near_atm.empty:
            idx = (near_atm["dte"] - TARGET_NEAR_DTE).abs().idxmin()
            near_atm_row = near_atm.loc[idx]

        if not near_skew.empty:
            idx = (near_skew["dte"] - TARGET_NEAR_DTE).abs().idxmin()
            near_skew_row = near_skew.loc[idx]

        if near_atm_row is not None and not far_atm.empty:
            far_atm = far_atm[
                far_atm["dte"] >= int(near_atm_row["dte"]) + MIN_TERM_DTE_GAP
            ]
            if not far_atm.empty:
                idx = (far_atm["dte"] - TARGET_FAR_DTE).abs().idxmin()
                far_row = far_atm.loc[idx]

        term_slope = None
        if near_atm_row is not None and far_row is not None:
            dt_years = (float(far_row["dte"]) - float(near_atm_row["dte"])) / 365.0
            if dt_years > 0:
                term_slope = (
                    float(far_row["atm_iv"]) - float(near_atm_row["atm_iv"])
                ) / dt_years

        rows.append({
            "symbol": symbol,
            "quote_date": quote_date,
            "atm_iv_30d": (
                float(near_atm_row["atm_iv"])
                if near_atm_row is not None else None
            ),
            "atm_iv_30d_actual_dte": (
                int(near_atm_row["dte"])
                if near_atm_row is not None else None
            ),
            "atm_call50_delta_error": (
                float(near_atm_row["call50_delta_error"])
                if near_atm_row is not None else None
            ),
            "atm_put50_delta_error": (
                float(near_atm_row["put50_delta_error"])
                if near_atm_row is not None else None
            ),
            "skew_25d_30d": (
                float(near_skew_row["skew_25d"])
                if near_skew_row is not None else None
            ),
            "skew_30d_actual_dte": (
                int(near_skew_row["dte"])
                if near_skew_row is not None else None
            ),
            "skew_put25_delta_error": (
                float(near_skew_row["put25_delta_error"])
                if near_skew_row is not None else None
            ),
            "skew_call25_delta_error": (
                float(near_skew_row["call25_delta_error"])
                if near_skew_row is not None else None
            ),
            "atm_term_slope_30_60": term_slope,
            "term_near_actual_dte": (
                int(near_atm_row["dte"])
                if near_atm_row is not None else None
            ),
            "term_far_actual_dte": (
                int(far_row["dte"])
                if far_row is not None else None
            ),
            "term_near_atm_iv": (
                float(near_atm_row["atm_iv"])
                if near_atm_row is not None else None
            ),
            "term_far_atm_iv": (
                float(far_row["atm_iv"])
                if far_row is not None else None
            ),
        })

    return pd.DataFrame.from_records(rows)


def inspect_forecast_candidate(path: Path) -> dict[str, Any] | None:
    try:
        cols = sample_columns(path)
    except Exception:
        return None

    mapping = map_aliases(
        cols,
        FORECAST_REQUIRED_ALIASES,
        OPTIONAL_FORECAST_ALIASES,
    )
    if mapping is None:
        return None

    score = 0
    low = str(path).lower()
    if "v148" in low or "v1.4.8" in low:
        score += 50
    if "calibrated" in low:
        score += 30
    if "forecast" in low:
        score += 20
    if "current_run/02_forecast" in low.replace("\\", "/"):
        score += 10

    return {
        "path": str(path),
        "columns": cols,
        "mapping": mapping,
        "score": score,
        "size_bytes": path.stat().st_size,
    }


def discover_forecast_sources(repo: Path) -> list[dict[str, Any]]:
    candidates = []
    seen = set()

    for root_rel in FORECAST_SEARCH_ROOTS:
        root = repo / root_rel
        if not root.exists():
            continue

        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if "forecast" not in path.name.lower():
                continue
            if not any(path.name.lower().endswith(ext) for ext in SUPPORTED_EXTS):
                continue

            key = str(path.resolve()).lower()
            if key in seen:
                continue
            seen.add(key)

            rec = inspect_forecast_candidate(path)
            if rec:
                candidates.append(rec)

    return candidates


def load_forecast_candidate(rec: dict[str, Any]):
    import pandas as pd

    path = Path(rec["path"])
    mapping = rec["mapping"]
    cols = sorted(set(mapping.values()))
    df = read_frame(path, usecols=cols)
    df = df.rename(columns={v: k for k, v in mapping.items()})

    df["symbol"] = df["symbol"].astype(str).str.upper().str.strip()
    df["decision_date"] = pd.to_datetime(
        df["decision_date"], errors="coerce"
    ).dt.normalize()
    df["horizon"] = pd.to_numeric(df["horizon"], errors="coerce")

    numeric_cols = [
        c for c in df.columns
        if c not in {"symbol", "decision_date"}
    ]
    for c in numeric_cols:
        df[c] = pd.to_numeric(df[c], errors="coerce")

    df = df.dropna(
        subset=[
            "symbol", "decision_date", "horizon",
            "skew_forecast", "term_structure_forecast",
            "implied_volatility_change",
        ]
    )
    df["horizon"] = df["horizon"].astype(int)
    df = df[df["horizon"].isin([5, 10, 20, 40, 60])]

    return df


def select_forecast_history(candidates: list[dict[str, Any]]):
    scored = []

    for i, rec in enumerate(candidates, 1):
        try:
            df = load_forecast_candidate(rec)
        except Exception as exc:
            scored.append({
                **rec,
                "load_status": "failed",
                "load_error": f"{type(exc).__name__}: {exc}",
                "row_count": 0,
                "date_count": 0,
            })
            continue

        date_count = int(df["decision_date"].nunique())
        row_count = int(len(df))
        symbol_count = int(df["symbol"].nunique())

        history_score = rec["score"] + min(date_count, 5000) + math.log10(max(row_count, 1)) * 10

        scored.append({
            **rec,
            "load_status": "ok",
            "row_count": row_count,
            "date_count": date_count,
            "symbol_count": symbol_count,
            "history_score": history_score,
        })

    viable = [
        x for x in scored
        if x.get("load_status") == "ok"
    ]
    if not viable:
        return None, scored

    viable.sort(
        key=lambda x: (
            x.get("date_count", 0),
            x.get("row_count", 0),
            x.get("history_score", 0),
        ),
        reverse=True,
    )

    selected = viable[0]
    return selected, scored


def create_forward_targets(forecast, surface):
    import pandas as pd
    import numpy as np

    surface = surface.copy()
    surface["quote_date"] = pd.to_datetime(surface["quote_date"]).dt.normalize()

    by_symbol = {}
    for symbol, g in surface.groupby("symbol"):
        g = g.sort_values("quote_date").reset_index(drop=True)
        by_symbol[symbol] = g

    records = []

    for _, row in forecast.iterrows():
        symbol = row["symbol"]
        if symbol not in by_symbol:
            continue

        g = by_symbol[symbol]
        decision_date = row["decision_date"]

        current_matches = g[g["quote_date"] == decision_date]
        if current_matches.empty:
            continue
        current = current_matches.iloc[-1]

        nominal_target = decision_date + pd.Timedelta(days=int(row["horizon"]))
        future_candidates = g[
            (g["quote_date"] >= nominal_target)
            & (
                g["quote_date"]
                <= nominal_target + pd.Timedelta(days=TARGET_DATE_FORWARD_TOLERANCE_DAYS)
            )
        ]

        if future_candidates.empty:
            continue

        future = future_candidates.iloc[0]

        rec = row.to_dict()
        rec.update({
            "surface_current_date": current["quote_date"],
            "surface_future_date": future["quote_date"],
            "surface_target_nominal_date": nominal_target,
            "surface_target_date_slip_days": int(
                (future["quote_date"] - nominal_target).days
            ),
            "current_atm_iv_30d": current["atm_iv_30d"],
            "future_atm_iv_30d": future["atm_iv_30d"],
            "target_atm_iv_change": (
                finite(future["atm_iv_30d"]) - finite(current["atm_iv_30d"])
                if finite(future["atm_iv_30d"]) is not None
                and finite(current["atm_iv_30d"]) is not None
                else None
            ),
            "current_skew_25d_30d": current["skew_25d_30d"],
            "future_skew_25d_30d": future["skew_25d_30d"],
            "target_skew_25d_change": (
                finite(future["skew_25d_30d"]) - finite(current["skew_25d_30d"])
                if finite(future["skew_25d_30d"]) is not None
                and finite(current["skew_25d_30d"]) is not None
                else None
            ),
            "current_atm_term_slope_30_60": current["atm_term_slope_30_60"],
            "future_atm_term_slope_30_60": future["atm_term_slope_30_60"],
            "target_atm_term_slope_change": (
                finite(future["atm_term_slope_30_60"]) - finite(current["atm_term_slope_30_60"])
                if finite(future["atm_term_slope_30_60"]) is not None
                and finite(current["atm_term_slope_30_60"]) is not None
                else None
            ),
            "current_atm_actual_dte": current["atm_iv_30d_actual_dte"],
            "future_atm_actual_dte": future["atm_iv_30d_actual_dte"],
            "current_skew_actual_dte": current["skew_30d_actual_dte"],
            "future_skew_actual_dte": future["skew_30d_actual_dte"],
            "current_term_near_dte": current["term_near_actual_dte"],
            "current_term_far_dte": current["term_far_actual_dte"],
            "future_term_near_dte": future["term_near_actual_dte"],
            "future_term_far_dte": future["term_far_actual_dte"],
        })
        records.append(rec)

    return pd.DataFrame.from_records(records)


def pearson(x, y) -> float | None:
    import numpy as np
    if len(x) < 3:
        return None
    c = np.corrcoef(x, y)[0, 1]
    return float(c) if math.isfinite(float(c)) else None


def spearman(x, y) -> float | None:
    import pandas as pd
    if len(x) < 3:
        return None
    a = pd.Series(x).rank(method="average")
    b = pd.Series(y).rank(method="average")
    return pearson(a.to_numpy(), b.to_numpy())


def regression_metrics(y, pred) -> dict[str, Any]:
    import numpy as np

    y = np.asarray(y, dtype=float)
    pred = np.asarray(pred, dtype=float)
    err = pred - y

    mae = float(np.mean(np.abs(err)))
    rmse = float(np.sqrt(np.mean(err ** 2)))
    baseline_rmse = float(np.sqrt(np.mean(y ** 2)))

    if baseline_rmse > 0:
        rmse_improvement = 1.0 - rmse / baseline_rmse
    else:
        rmse_improvement = None

    baseline_sse = float(np.sum(y ** 2))
    sse = float(np.sum(err ** 2))
    r2_vs_zero = 1.0 - sse / baseline_sse if baseline_sse > 0 else None

    sign_accuracy = float(np.mean(np.sign(pred) == np.sign(y)))
    correlation = pearson(y, pred)
    rank_correlation = spearman(y, pred)

    return {
        "count": int(len(y)),
        "mae": mae,
        "rmse": rmse,
        "zero_change_baseline_rmse": baseline_rmse,
        "rmse_improvement_vs_zero": rmse_improvement,
        "r2_vs_zero_change_baseline": r2_vs_zero,
        "sign_accuracy": sign_accuracy,
        "pearson_prediction_target": correlation,
        "spearman_prediction_target": rank_correlation,
    }


def fit_ridge(X, y, alpha=1e-3):
    import numpy as np

    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float)

    mu = X.mean(axis=0)
    sd = X.std(axis=0)
    sd[sd == 0] = 1.0

    Xs = (X - mu) / sd
    Xa = np.column_stack([np.ones(len(Xs)), Xs])

    penalty = np.eye(Xa.shape[1]) * alpha
    penalty[0, 0] = 0.0

    beta = np.linalg.pinv(Xa.T @ Xa + penalty) @ Xa.T @ y

    return {
        "beta": beta,
        "mu": mu,
        "sd": sd,
    }


def predict_ridge(model, X):
    import numpy as np

    X = np.asarray(X, dtype=float)
    Xs = (X - model["mu"]) / model["sd"]
    Xa = np.column_stack([np.ones(len(Xs)), Xs])
    return Xa @ model["beta"]


def walk_forward_calibration(df, target_col: str, predictors: list[str]) -> dict[str, Any]:
    import numpy as np
    import pandas as pd

    cols = ["decision_date", target_col] + predictors
    x = df[cols].dropna().copy()
    x = x.sort_values("decision_date")

    if len(x) < MIN_OOS_ROWS:
        return {
            "status": "insufficient_rows",
            "target": target_col,
            "predictors": predictors,
            "total_rows": int(len(x)),
            "oos_rows": 0,
        }

    dates = sorted(x["decision_date"].drop_duplicates())
    if len(dates) < 20:
        return {
            "status": "insufficient_dates",
            "target": target_col,
            "predictors": predictors,
            "total_rows": int(len(x)),
            "date_count": len(dates),
            "oos_rows": 0,
        }

    # Expanding walk-forward: first 50% train, then four sequential test
    # blocks. No future row is ever used to calibrate an earlier prediction.
    n_dates = len(dates)
    cut_points = [
        int(n_dates * 0.50),
        int(n_dates * 0.625),
        int(n_dates * 0.75),
        int(n_dates * 0.875),
        n_dates,
    ]
    cut_points = sorted(set(max(1, min(n_dates, c)) for c in cut_points))

    preds = []
    actuals = []
    fold_rows = []

    previous = cut_points[0]
    for end in cut_points[1:]:
        train_dates = dates[:previous]
        test_dates = dates[previous:end]
        previous = end

        if not train_dates or not test_dates:
            continue

        train = x[x["decision_date"].isin(train_dates)]
        test = x[x["decision_date"].isin(test_dates)]

        if len(train) < 100 or len(test) < 20:
            continue

        model = fit_ridge(
            train[predictors].to_numpy(),
            train[target_col].to_numpy(),
        )
        pred = predict_ridge(model, test[predictors].to_numpy())

        preds.extend(pred.tolist())
        actuals.extend(test[target_col].to_numpy().tolist())

        fold_rows.append({
            "train_start": str(train["decision_date"].min().date()),
            "train_end": str(train["decision_date"].max().date()),
            "test_start": str(test["decision_date"].min().date()),
            "test_end": str(test["decision_date"].max().date()),
            "train_rows": int(len(train)),
            "test_rows": int(len(test)),
            "coefficients_standardized": {
                "intercept": float(model["beta"][0]),
                **{
                    name: float(model["beta"][i + 1])
                    for i, name in enumerate(predictors)
                },
            },
        })

    if len(actuals) < MIN_OOS_ROWS:
        return {
            "status": "insufficient_oos_rows",
            "target": target_col,
            "predictors": predictors,
            "total_rows": int(len(x)),
            "oos_rows": int(len(actuals)),
            "folds": fold_rows,
        }

    metrics = regression_metrics(actuals, preds)

    return {
        "status": "walk_forward_complete",
        "target": target_col,
        "predictors": predictors,
        "total_rows": int(len(x)),
        "date_count": len(dates),
        "oos_rows": int(len(actuals)),
        "metrics": metrics,
        "folds": fold_rows,
    }


def direct_signal_metrics(df, target: str, predictor: str) -> dict[str, Any]:
    x = df[[target, predictor]].dropna()
    if len(x) < 20:
        return {
            "target": target,
            "predictor": predictor,
            "count": int(len(x)),
            "status": "insufficient_rows",
        }

    return {
        "target": target,
        "predictor": predictor,
        "count": int(len(x)),
        "status": "complete",
        "pearson": pearson(x[predictor].to_numpy(), x[target].to_numpy()),
        "spearman": spearman(x[predictor].to_numpy(), x[target].to_numpy()),
        "same_sign_fraction": float(
            (
                x[predictor].apply(lambda v: 1 if v > 0 else (-1 if v < 0 else 0))
                == x[target].apply(lambda v: 1 if v > 0 else (-1 if v < 0 else 0))
            ).mean()
        ),
    }


def calibration_status(result: dict[str, Any]) -> str:
    if result.get("status") != "walk_forward_complete":
        return "insufficient_evidence"

    m = result["metrics"]
    improvement = m.get("rmse_improvement_vs_zero")
    spearman_corr = m.get("spearman_prediction_target")
    sign_acc = m.get("sign_accuracy")

    if (
        improvement is not None and improvement >= 0.03
        and (
            (spearman_corr is not None and abs(spearman_corr) >= 0.10)
            or (sign_acc is not None and sign_acc >= 0.53)
        )
    ):
        return "calibration_layer_promising"

    if improvement is not None and improvement > 0:
        return "weak_positive_oos_evidence"

    return "no_oos_improvement_over_zero_change"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    workflow_path = repo / WORKFLOW_STATUS_REL
    if not workflow_path.is_file():
        raise RuntimeError(f"workflow status missing: {workflow_path}")

    workflow = read_json(workflow_path)
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j_structure_valuation")

    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    print("--- physical surface Forecast feasibility / calibration audit v1.0.157 ---")
    print(f"decision date:               {DECISION_DATE}")
    print("architecture position:       Forecast extension feasibility before closing 04j")
    print("live Forecast mutation:       NONE")
    print("Construction mutation:       NONE")
    print("valuation rerun:             NO")
    print("candidate ranking:           NOT RUN")
    print("Execution adjustment:        NOT RUN")
    print("historical expectancy:       NOT USED AS LIVE FILTER")
    print("Strategy Family Eligibility: NOT USED")
    print()
    print("--- physical target definitions ---")
    print("ATM IV level:                ~30 DTE, mean IV near call +0.50 / put -0.50 delta")
    print("25d skew:                    ~30 DTE, put IV(-0.25) - call IV(+0.25)")
    print("ATM term slope:              annualized near~30D -> far~60D ATM IV slope")
    print("forward target:              future physical coordinate - current coordinate")
    print("horizons:                    5/10/20/40/60 calendar days")
    print(f"future quote tolerance:       +{TARGET_DATE_FORWARD_TOLERANCE_DAYS} days")
    print()

    option_sources = discover_greek_sources(repo)
    print(f"option Greek-capable files:   {len(option_sources)}")

    expiry_df, expiry_path, source_stats_path, source_stats = materialize_expiry_surfaces(
        repo,
        option_sources,
        out_dir,
    )

    surface = select_reference_surfaces(expiry_df)
    surface_path = out_dir / "historical_physical_surface_observations_v1157.csv"
    surface.to_csv(surface_path, index=False)

    print("--- physical surface coverage ---")
    print(f"surface rows:                 {len(surface)}")
    print(f"surface symbols:              {surface['symbol'].nunique()}")
    print(f"surface dates:                {surface['quote_date'].nunique()}")
    print(f"ATM IV available:             {int(surface['atm_iv_30d'].notna().sum())}")
    print(f"25d skew available:           {int(surface['skew_25d_30d'].notna().sum())}")
    print(f"term slope available:         {int(surface['atm_term_slope_30_60'].notna().sum())}")
    print()

    forecast_candidates = discover_forecast_sources(repo)
    selected_forecast, forecast_inventory = select_forecast_history(forecast_candidates)

    forecast_inventory_path = out_dir / "forecast_history_candidate_inventory_v1157.json"
    forecast_inventory_path.write_text(
        json.dumps(forecast_inventory, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    if selected_forecast is None:
        decision = "PHYSICAL_SURFACE_FEASIBILITY_BLOCKED_NO_FORECAST_HISTORY"
        next_gate = "MATERIALIZE_FROZEN_V148_HISTORICAL_FORECAST_OUTPUTS"

        summary = {
            "artifact_type": "signalforge_physical_surface_forecast_feasibility_summary",
            "runtime_version": VERSION,
            "is_ready": False,
            "decision": decision,
            "blocker_count": 1,
            "blockers": ["no_multirow_forecast_candidate_found"],
            "warning_count": 0,
            "warnings": [],
            "physical_surface_rows": int(len(surface)),
            "next_gate": next_gate,
            "surface_observations": str(surface_path),
            "forecast_inventory": str(forecast_inventory_path),
        }

        summary_path = out_dir / "physical_surface_forecast_feasibility_summary_v1157.json"
        summary_path.write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        print("--- compact result ---")
        print("is_ready:                     False")
        print(f"decision:                     {decision}")
        print("blocker_count:                 1")
        print("  BLOCKER: no_multirow_forecast_candidate_found")
        print(f"next_gate:                     {next_gate}")
        print(f"summary:                       {summary_path}")
        return 0

    forecast = load_forecast_candidate(selected_forecast)

    print("--- selected historical Forecast source ---")
    print(f"path:                         {selected_forecast['path']}")
    print(f"rows:                         {len(forecast)}")
    print(f"dates:                        {forecast['decision_date'].nunique()}")
    print(f"symbols:                      {forecast['symbol'].nunique()}")
    print(f"horizons:                     {sorted(forecast['horizon'].unique().tolist())}")
    print()

    joined = create_forward_targets(forecast, surface)
    join_path = out_dir / "forecast_physical_surface_target_join_v1157.csv"
    joined.to_csv(join_path, index=False)

    target_cols = {
        "atm_iv_level": "target_atm_iv_change",
        "skew_25d": "target_skew_25d_change",
        "term_slope": "target_atm_term_slope_change",
    }

    direct_predictors = {
        "atm_iv_level": "implied_volatility_change",
        "skew_25d": "skew_forecast",
        "term_slope": "term_structure_forecast",
    }

    base_predictors = [
        "implied_volatility_change",
        "skew_forecast",
        "term_structure_forecast",
    ]
    optional_predictors = [
        c for c in (
            "expected_return",
            "expected_absolute_move",
            "realized_volatility",
            "iv_realized_spread",
            "probability_up",
        )
        if c in joined.columns
    ]
    multivariate_predictors = base_predictors + optional_predictors

    calibration_results = {}
    direct_results = {}

    print("--- joined target coverage ---")
    print(f"joined rows:                  {len(joined)}")
    for name, col in target_cols.items():
        print(f"{name:<30} {int(joined[col].notna().sum())}")
    print()

    for name, target in target_cols.items():
        direct_results[name] = direct_signal_metrics(
            joined,
            target,
            direct_predictors[name],
        )
        calibration_results[name] = walk_forward_calibration(
            joined,
            target,
            multivariate_predictors,
        )

    calibration_path = out_dir / "physical_surface_calibration_metrics_v1157.json"
    calibration_path.write_text(
        json.dumps(
            {
                "direct_factor_relationships": direct_results,
                "walk_forward_calibration": calibration_results,
                "predictors": multivariate_predictors,
            },
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    statuses = {
        name: calibration_status(result)
        for name, result in calibration_results.items()
    }

    print("--- direct factor relationships ---")
    for name, result in direct_results.items():
        print(f"{name}:")
        print(f"  rows:                       {result.get('count')}")
        print(f"  pearson:                    {result.get('pearson')}")
        print(f"  spearman:                   {result.get('spearman')}")
        print(f"  same-sign fraction:         {result.get('same_sign_fraction')}")
    print()

    print("--- walk-forward physical calibration ---")
    for name, result in calibration_results.items():
        print(f"{name}:")
        print(f"  status:                     {result.get('status')}")
        print(f"  feasibility:                {statuses[name]}")
        metrics = result.get("metrics") or {}
        print(f"  OOS rows:                   {result.get('oos_rows')}")
        print(f"  RMSE improvement vs zero:   {metrics.get('rmse_improvement_vs_zero')}")
        print(f"  sign accuracy:              {metrics.get('sign_accuracy')}")
        print(f"  OOS Pearson:                {metrics.get('pearson_prediction_target')}")
        print(f"  OOS Spearman:               {metrics.get('spearman_prediction_target')}")
    print()

    adequate = [
        name for name, status in statuses.items()
        if status in {"calibration_layer_promising", "weak_positive_oos_evidence"}
    ]
    promising = [
        name for name, status in statuses.items()
        if status == "calibration_layer_promising"
    ]
    insufficient = [
        name for name, status in statuses.items()
        if status == "insufficient_evidence"
    ]

    if insufficient:
        decision = "PHYSICAL_SURFACE_FORECAST_FEASIBILITY_INCOMPLETE_COVERAGE"
        next_gate = "CLOSE_PHYSICAL_SURFACE_OR_FORECAST_HISTORY_COVERAGE_GAPS"
        ready = False
        blockers = [f"insufficient_evidence:{x}" for x in insufficient]
    elif len(promising) >= 2:
        decision = "EXISTING_FORECAST_SUPPORTS_PHYSICAL_SURFACE_CALIBRATION_LAYER"
        next_gate = "DESIGN_CHRONOLOGY_SAFE_PHYSICAL_SURFACE_CALIBRATION_HEADS"
        ready = True
        blockers = []
    elif len(adequate) >= 1:
        decision = "PHYSICAL_SURFACE_SIGNAL_IS_PARTIAL_REBUILD_OR_HYBRID_HEADS_LIKELY"
        next_gate = "COMPARE_CALIBRATION_LAYER_VS_RETRAINED_PHYSICAL_FORECAST_HEADS"
        ready = True
        blockers = []
    else:
        decision = "EXISTING_FORECAST_FACTORS_DO_NOT_SUPPORT_PHYSICAL_SURFACE_CALIBRATION"
        next_gate = "REBUILD_FORECAST_HEADS_ON_PHYSICAL_SURFACE_TARGETS"
        ready = True
        blockers = []

    coverage_by_horizon = {}
    for h, g in joined.groupby("horizon"):
        coverage_by_horizon[str(int(h))] = {
            "rows": int(len(g)),
            "atm_target_rows": int(g["target_atm_iv_change"].notna().sum()),
            "skew_target_rows": int(g["target_skew_25d_change"].notna().sum()),
            "term_target_rows": int(g["target_atm_term_slope_change"].notna().sum()),
        }

    contract = {
        "artifact_type": "signalforge_physical_surface_forecast_feasibility_contract",
        "runtime_version": VERSION,
        "decision_date": DECISION_DATE,
        "physical_target_contract": {
            "atm_iv_level": {
                "reference_dte": TARGET_NEAR_DTE,
                "dte_window": [NEAR_DTE_MIN, NEAR_DTE_MAX],
                "definition": "mean IV of nearest +0.50 call and -0.50 put delta contracts",
                "max_delta_error": ATM_MAX_DELTA_ERROR,
                "forward_target": "future_atm_iv_30d - current_atm_iv_30d",
            },
            "skew_25d": {
                "reference_dte": TARGET_NEAR_DTE,
                "dte_window": [NEAR_DTE_MIN, NEAR_DTE_MAX],
                "definition": "IV_put(delta=-0.25) - IV_call(delta=+0.25)",
                "max_delta_error": WING_MAX_DELTA_ERROR,
                "forward_target": "future_skew_25d_30d - current_skew_25d_30d",
            },
            "atm_term_slope": {
                "near_reference_dte": TARGET_NEAR_DTE,
                "far_reference_dte": TARGET_FAR_DTE,
                "definition": "(far_ATM_IV - near_ATM_IV) / year_fraction(far_dte-near_dte)",
                "forward_target": "future_term_slope - current_term_slope",
            },
        },
        "forecast_horizon_alignment": {
            "mode": "calendar_days",
            "future_quote_selection": "first option-surface quote_date on/after nominal target",
            "forward_tolerance_days": TARGET_DATE_FORWARD_TOLERANCE_DAYS,
        },
        "calibration_contract": {
            "mode": "expanding_walk_forward",
            "first_train_fraction": 0.50,
            "test_blocks": 4,
            "ridge_alpha": 1e-3,
            "zero_change_baseline": True,
            "no_future_rows_in_training_for_earlier_prediction": True,
        },
        "live_forecast_mutated": False,
        "construction_mutated": False,
        "valuation_rerun": False,
        "candidate_retention_run": False,
        "execution_adjustment_applied": False,
        "historical_expectancy_live_filter_applied": False,
        "strategy_family_eligibility_used": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "physical_surface_forecast_feasibility_contract_v1157.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_physical_surface_forecast_feasibility_summary",
        "runtime_version": VERSION,
        "decision_date": DECISION_DATE,
        "is_ready": ready,
        "decision": decision,
        "selected_forecast_source": selected_forecast["path"],
        "forecast_rows": int(len(forecast)),
        "forecast_dates": int(forecast["decision_date"].nunique()),
        "forecast_symbols": int(forecast["symbol"].nunique()),
        "physical_surface_rows": int(len(surface)),
        "physical_surface_dates": int(surface["quote_date"].nunique()),
        "physical_surface_symbols": int(surface["symbol"].nunique()),
        "joined_rows": int(len(joined)),
        "coverage_by_horizon": coverage_by_horizon,
        "target_feasibility_status": statuses,
        "direct_factor_relationships": direct_results,
        "walk_forward_calibration": calibration_results,
        "warning_count": 0,
        "warnings": [],
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "expiry_surface_observations": str(expiry_path),
        "physical_surface_observations": str(surface_path),
        "forecast_inventory": str(forecast_inventory_path),
        "joined_targets": str(join_path),
        "calibration_metrics": str(calibration_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "physical_surface_forecast_feasibility_summary_v1157.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- physical surface feasibility compact ---")
    print(f"ATM IV calibration:           {statuses['atm_iv_level']}")
    print(f"25d skew calibration:         {statuses['skew_25d']}")
    print(f"term slope calibration:       {statuses['term_slope']}")
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print("warning_count:                0")
    print(f"blocker_count:                 {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {next_gate}")
    print(f"surface observations:         {surface_path}")
    print(f"forecast inventory:           {forecast_inventory_path}")
    print(f"joined targets:               {join_path}")
    print(f"calibration metrics:          {calibration_path}")
    print(f"contract:                     {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
