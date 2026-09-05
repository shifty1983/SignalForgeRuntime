from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

VERSION = "1.0.114"
EXPECTED_ROWS = 615
EXPECTED_SYMBOLS = 123
EXPECTED_HORIZONS = {5, 10, 20, 40, 60}

FORBIDDEN_OUTPUT_KEY_TERMS = (
    "strategy_family",
    "strategy_eligib",
    "family_eligib",
)

REQUIRED_NORMALIZED = (
    "expected_return",
    "expected_absolute_move",
    "realized_volatility",
    "implied_volatility_change",
    "skew_forecast",
    "term_structure_forecast",
    "upside_tail",
    "downside_tail",
    "drawdown_before_upside",
)

OPTIONAL_NORMALIZED = (
    "probability_up",
    "iv_realized_spread",
)

SOURCE_PATHS = {
    "probability_up": (
        "forecast.probability_up",
        "opportunity.features.forecast.probability_up",
    ),
    "expected_return": (
        "forecast.expected_return",
        "opportunity.features.forecast.expected_return",
    ),
    "expected_absolute_move": (
        "forecast.expected_absolute_move",
        "opportunity.features.forecast.expected_absolute_move",
    ),
    "realized_volatility": (
        "forecast.realized_volatility",
        "opportunity.features.forecast.realized_volatility",
    ),
    "implied_volatility_change": (
        "forecast.implied_volatility_change",
        "opportunity.features.forecast.implied_volatility_change",
    ),
    "iv_realized_spread": (
        "forecast.iv_realized_spread",
        "opportunity.features.forecast.iv_realized_spread",
    ),
    "skew_forecast": (
        "forecast.skew_forecast",
        "opportunity.features.forecast.skew_forecast",
    ),
    "term_structure_forecast": (
        "forecast.term_structure_forecast",
        "opportunity.features.forecast.term_structure_forecast",
    ),
    "upside_tail": (
        "forecast.upside_tail",
        "opportunity.features.forecast.upside_tail",
    ),
    "downside_tail": (
        "forecast.downside_tail",
        "opportunity.features.forecast.downside_tail",
    ),
    "drawdown_before_upside": (
        "forecast.drawdown_before_upside",
        "opportunity.features.forecast.drawdown_before_upside",
    ),
}

IDENTITY_PATHS = {
    "symbol": (
        "symbol",
        "opportunity.symbol",
    ),
    "as_of": (
        "opportunity.as_of",
        "as_of",
        "decision_date",
    ),
    "horizon_days": (
        "horizon_days",
        "forecast.timing.horizon_days",
        "opportunity.features.forecast.timing.horizon_days",
    ),
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def get_path(row: dict[str, Any], dotted: str) -> Any:
    cur: Any = row
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def first_present(row: dict[str, Any], candidates: tuple[str, ...]) -> tuple[Any, str | None]:
    for path in candidates:
        value = get_path(row, path)
        if value is not None:
            return value, path
    return None, None


def read_rows(path: Path) -> list[dict[str, Any]]:
    suffix = path.suffix.lower()
    rows: list[dict[str, Any]] = []

    if suffix in {".jsonl", ".ndjson"}:
        with path.open("r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                if isinstance(obj, dict):
                    rows.append(obj)

    elif suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", errors="ignore", newline="") as f:
            for row in csv.DictReader(f):
                rows.append(dict(row))

    elif suffix == ".json":
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        if isinstance(obj, list):
            rows = [x for x in obj if isinstance(x, dict)]
        elif isinstance(obj, dict):
            for key in ("rows", "opportunities", "items", "data"):
                value = obj.get(key)
                if isinstance(value, list):
                    rows = [x for x in value if isinstance(x, dict)]
                    break

    return rows


def locate_v1520a_artifact(repo: Path) -> Path:
    exact = repo / "artifacts" / "current_opportunity_shadow_integration_v1520a_20260822T225756Z"
    if exact.is_dir():
        return exact

    matches = sorted(
        (repo / "artifacts").glob("current_opportunity_shadow_integration_v1520a_*"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not matches:
        raise RuntimeError("No v1.5.20a Opportunity shadow artifact found.")
    return matches[0]


def choose_physical_opportunity_product(artifact_dir: Path) -> tuple[Path, list[dict[str, Any]]]:
    candidates = []
    for path in artifact_dir.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in {".jsonl", ".ndjson", ".json", ".csv"}:
            continue

        low = path.name.lower()
        if "summary" in low or "manifest" in low or "detail" in low or "contract" in low:
            continue

        try:
            rows = read_rows(path)
        except Exception:
            continue

        if not rows:
            continue

        score = 0
        if len(rows) == EXPECTED_ROWS:
            score += 1000
        if "opportunity" in low:
            score += 100
        if "shadow" in low:
            score += 50
        if path.suffix.lower() in {".jsonl", ".ndjson"}:
            score += 20

        candidates.append({
            "path": path,
            "row_count": len(rows),
            "score": score,
        })

    if not candidates:
        raise RuntimeError("No physical Opportunity row product found in v1.5.20a artifact.")

    candidates.sort(key=lambda x: (-x["score"], str(x["path"])))
    return candidates[0]["path"], [
        {"path": str(x["path"]), "row_count": x["row_count"], "score": x["score"]}
        for x in candidates
    ]


def scalar_projection(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return None


def source_evidence_projection(row: dict[str, Any]) -> dict[str, Any]:
    """
    Preserve actual upstream evidence needed by downstream search while excluding
    strategy/family provenance from the emitted request contract.
    """
    opportunity = row.get("opportunity")
    forecast = row.get("forecast")

    state = None
    if isinstance(opportunity, dict):
        features = opportunity.get("features")
        if isinstance(features, dict):
            state = features.get("state")

    return {
        "forecast": forecast if isinstance(forecast, dict) else (
            opportunity.get("features", {}).get("forecast")
            if isinstance(opportunity, dict) and isinstance(opportunity.get("features"), dict)
            else None
        ),
        "state": state if isinstance(state, dict) else None,
        "opportunity_metrics": {
            k: v
            for k, v in (opportunity.items() if isinstance(opportunity, dict) else [])
            if (
                scalar_projection(v) is not None
                and "strategy" not in k.lower()
                and "family" not in k.lower()
                and "eligib" not in k.lower()
                and k.lower() not in {"symbol", "as_of", "provenance"}
            )
        },
    }


def normalized_forecast(row: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str | None]]:
    values = {}
    provenance = {}
    for name, paths in SOURCE_PATHS.items():
        value, source = first_present(row, paths)
        values[name] = value
        provenance[name] = source
    return values, provenance


def identity(row: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str | None]]:
    values = {}
    provenance = {}
    for name, paths in IDENTITY_PATHS.items():
        value, source = first_present(row, paths)
        values[name] = value
        provenance[name] = source

    if values["horizon_days"] is not None:
        values["horizon_days"] = int(values["horizon_days"])

    return values, provenance


def build_request(row: dict[str, Any]) -> dict[str, Any]:
    ident, ident_source = identity(row)
    forecast, forecast_source = normalized_forecast(row)

    request_id = f"{ident['symbol']}|{ident['as_of']}|{ident['horizon_days']}"

    return {
        "contract": "signalforge_structure_search_request",
        "version": "1.0.114",
        "request_id": request_id,
        "symbol": ident["symbol"],
        "as_of": ident["as_of"],
        "horizon_days": ident["horizon_days"],
        "forecast": forecast,
        "evidence": source_evidence_projection(row),
        "source_mapping": {
            "identity": ident_source,
            "forecast": forecast_source,
        },
        "search_policy": {
            "chronology_safe": True,
            "structure_choice_deferred_to_construction_search": True,
            "execution_feasibility_deferred": True,
            "portfolio_allocation_deferred": True,
            "no_historical_expectancy_filter": True,
        },
    }


def find_forbidden_key_paths(obj: Any, prefix: str = "") -> list[str]:
    rows = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            key = f"{prefix}.{k}" if prefix else str(k)
            low = k.lower()
            if any(term in low for term in FORBIDDEN_OUTPUT_KEY_TERMS):
                rows.append(key)
            rows.extend(find_forbidden_key_paths(v, key))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            rows.extend(find_forbidden_key_paths(v, f"{prefix}[{i}]"))
    return rows


def validation(requests: list[dict[str, Any]]) -> dict[str, Any]:
    symbols = Counter(str(r["symbol"]) for r in requests)
    horizons = Counter(int(r["horizon_days"]) for r in requests)
    ids = Counter(r["request_id"] for r in requests)

    required_coverage = {}
    optional_coverage = {}

    for field in REQUIRED_NORMALIZED:
        n = sum(1 for r in requests if r["forecast"].get(field) is not None)
        required_coverage[field] = {
            "nonnull_rows": n,
            "coverage_fraction": n / len(requests) if requests else 0.0,
        }

    for field in OPTIONAL_NORMALIZED:
        n = sum(1 for r in requests if r["forecast"].get(field) is not None)
        optional_coverage[field] = {
            "nonnull_rows": n,
            "coverage_fraction": n / len(requests) if requests else 0.0,
        }

    forbidden = []
    for i, request in enumerate(requests):
        hits = find_forbidden_key_paths(request)
        for hit in hits:
            forbidden.append({"row_index": i, "key_path": hit})

    missing_identity = [
        i for i, r in enumerate(requests)
        if r["symbol"] in (None, "")
        or r["as_of"] in (None, "")
        or r["horizon_days"] is None
    ]

    return {
        "row_count": len(requests),
        "expected_row_count_615": len(requests) == EXPECTED_ROWS,
        "symbol_count": len(symbols),
        "expected_symbol_count_123": len(symbols) == EXPECTED_SYMBOLS,
        "horizon_counts": dict(sorted(horizons.items())),
        "expected_horizons": sorted(EXPECTED_HORIZONS),
        "horizon_set_matches": set(horizons) == EXPECTED_HORIZONS,
        "duplicate_request_id_count": sum(v - 1 for v in ids.values() if v > 1),
        "missing_identity_row_count": len(missing_identity),
        "required_forecast_coverage": required_coverage,
        "optional_forecast_coverage": optional_coverage,
        "forbidden_strategy_or_eligibility_key_count": len(forbidden),
        "forbidden_strategy_or_eligibility_keys": forbidden[:100],
        "strategy_family_eligibility_introduced": len(forbidden) > 0,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    artifact_dir = locate_v1520a_artifact(repo)
    input_path, candidates = choose_physical_opportunity_product(artifact_dir)
    input_rows = read_rows(input_path)

    requests = [build_request(row) for row in input_rows]
    checks = validation(requests)

    blockers = []

    if not checks["expected_row_count_615"]:
        blockers.append("request_row_count_not_615")
    if not checks["expected_symbol_count_123"]:
        blockers.append("request_symbol_count_not_123")
    if not checks["horizon_set_matches"]:
        blockers.append("request_horizon_set_mismatch")
    if checks["duplicate_request_id_count"] != 0:
        blockers.append("duplicate_request_ids")
    if checks["missing_identity_row_count"] != 0:
        blockers.append("missing_request_identity")
    if checks["strategy_family_eligibility_introduced"]:
        blockers.append("strategy_family_or_eligibility_fields_introduced")

    # The v1.0.113 audit proved these are physical 100%-coverage fields.
    for field, rec in checks["required_forecast_coverage"].items():
        if rec["coverage_fraction"] != 1.0:
            blockers.append(f"required_forecast_field_not_full_coverage:{field}")

    is_ready = not blockers

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"opportunity_structure_search_request_v1114_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)

    rows_path = out_dir / "signalforge_structure_search_request_rows_v1114.jsonl"
    with rows_path.open("w", encoding="utf-8", newline="\n") as f:
        for request in requests:
            f.write(json.dumps(request, sort_keys=True, separators=(",", ":")) + "\n")

    contract = {
        "contract": "signalforge_structure_search_request",
        "version": "1.0.114",
        "architectural_position": "Opportunity -> Construction/Search",
        "input_contract": "v1.5.20a physical Opportunity product",
        "policy": {
            "strategy_family_eligibility_layer_present": False,
            "strategy_family_hard_gate_present": False,
            "historical_expectancy_filter_present": False,
            "execution_feasibility_applied_here": False,
            "portfolio_allocation_applied_here": False,
            "construction_search_scope": "deferred_to_registered_construction_grammar_and_search_logic",
        },
        "normalized_forecast_fields": list(SOURCE_PATHS),
        "required_full_coverage_fields": list(REQUIRED_NORMALIZED),
        "optional_fields": list(OPTIONAL_NORMALIZED),
        "identity_fields": list(IDENTITY_PATHS),
        "source_opportunity_product_sha256": sha256_file(input_path),
    }

    contract_path = out_dir / "signalforge_structure_search_request_contract_v1114.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_opportunity_structure_search_request_adapter",
        "version": VERSION,
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "source_artifact_dir": str(artifact_dir),
        "source_opportunity_product": str(input_path),
        "source_opportunity_product_sha256": sha256_file(input_path),
        "candidate_input_files": candidates,
        "output_rows_path": str(rows_path),
        "output_contract_path": str(contract_path),
        "validation": checks,
        "blockers": blockers,
        "blocker_count": len(blockers),
        "is_ready": is_ready,
        "next_action": (
            "If ready, bind this request contract directly to Construction/Search in shadow mode. "
            "Do not insert strategy-family eligibility between Opportunity and Construction."
        ),
    }

    summary_path = out_dir / "signalforge_opportunity_structure_search_request_adapter_summary_v1114.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("--- Opportunity -> Structure Search Request adapter v1.0.114 ---")
    print(f"source product:              {input_path}")
    print(f"source rows:                 {len(input_rows)}")
    print(f"output requests:             {len(requests)}")
    print(f"symbols:                     {checks['symbol_count']}")
    print(f"horizons:                    {json.dumps(checks['horizon_counts'], sort_keys=True)}")
    print(f"duplicate request ids:       {checks['duplicate_request_id_count']}")
    print(f"missing identity rows:       {checks['missing_identity_row_count']}")
    print(
        "strategy/family/eligibility "
        f"output keys:                 {checks['forbidden_strategy_or_eligibility_key_count']}"
    )
    print("mutation:                    none")
    print()

    print("--- required normalized forecast coverage ---")
    for field, rec in checks["required_forecast_coverage"].items():
        print(
            f"{field:30} "
            f"{rec['nonnull_rows']:>4}/{len(requests)} "
            f"coverage={rec['coverage_fraction']:.6f}"
        )
    print()

    print("--- optional normalized forecast coverage ---")
    for field, rec in checks["optional_forecast_coverage"].items():
        print(
            f"{field:30} "
            f"{rec['nonnull_rows']:>4}/{len(requests)} "
            f"coverage={rec['coverage_fraction']:.6f}"
        )
    print()

    print("--- contract policy ---")
    for k, v in contract["policy"].items():
        print(f"{k}: {v}")
    print()

    print("--- compact result ---")
    print(f"is_ready:                    {is_ready}")
    print(f"blocker_count:                {len(blockers)}")
    if blockers:
        for b in blockers:
            print(f"  BLOCKER: {b}")
    print(f"rows:                         {rows_path}")
    print(f"contract:                     {contract_path}")
    print(f"summary:                      {summary_path}")

    if not is_ready:
        raise RuntimeError(
            "Opportunity -> Structure Search Request adapter failed bounded acceptance: "
            + ",".join(blockers)
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
