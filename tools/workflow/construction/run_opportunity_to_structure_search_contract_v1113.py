from __future__ import annotations

import argparse
import ast
import csv
import datetime as dt
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.113"

V1520A_DIR = "current_opportunity_shadow_integration_v1520a_20260822T225756Z"
V1519_DIR = "forecast_native_opportunity_engine_v1519_20260822T224533Z"

CANDIDATE_OUTPUT_NAME_TERMS = (
    "opportunity",
    "shadow",
)

ROW_FILE_SUFFIXES = {".jsonl", ".ndjson", ".json", ".csv"}

SEMANTIC_GROUPS = {
    "identity": (
        "symbol", "decision_date", "date", "as_of", "horizon", "horizon_days",
        "candidate_id", "opportunity_id",
    ),
    "direction": (
        "direction", "bull", "bear", "up_probability", "down_probability",
        "prob_up", "prob_down", "return_probability", "positive_return",
    ),
    "return_magnitude": (
        "expected_return", "return_mean", "return_median", "return_p10",
        "return_p25", "return_p75", "return_p90", "expected_move",
        "move_magnitude", "absolute_move",
    ),
    "volatility": (
        "realized_vol", "realized_volatility", "iv_change", "implied_vol",
        "implied_volatility", "volatility_forecast", "iv_rv", "variance",
    ),
    "skew": (
        "skew", "tail", "right_tail", "left_tail", "asymmetry",
    ),
    "term_structure": (
        "term_structure", "term", "curve", "front", "back",
    ),
    "timing": (
        "time_to_move", "move_before", "drawdown_before", "days_to",
        "timing", "path_probability",
    ),
    "confidence": (
        "confidence", "calibration", "sample_count", "support",
        "uncertainty", "dispersion",
    ),
    "legacy_strategy": (
        "strategy", "family", "eligibility", "eligible_strategy",
        "strategy_family",
    ),
}


def safe_text(path: Path, max_bytes: int = 25_000_000) -> str | None:
    try:
        if path.stat().st_size > max_bytes:
            return None
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


def rel(repo: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(repo.resolve()).as_posix()
    except Exception:
        return str(path)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8", errors="ignore"))


def flatten_dict(obj: Any, prefix: str = "") -> dict[str, Any]:
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            key = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, dict):
                out.update(flatten_dict(v, key))
            else:
                out[key] = v
    else:
        out[prefix or "value"] = obj
    return out


def discover_output_files(repo: Path) -> list[dict[str, Any]]:
    root = repo / "artifacts" / V1520A_DIR
    rows = []
    if not root.is_dir():
        return rows

    for p in root.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in ROW_FILE_SUFFIXES:
            continue
        low = p.name.lower()
        score = 0
        if "opportunity" in low:
            score += 40
        if "row" in low or "shadow" in low:
            score += 20
        if p.suffix.lower() in {".jsonl", ".ndjson", ".csv"}:
            score += 20
        if "summary" in low or "manifest" in low or "detail" in low:
            score -= 30
        rows.append({
            "path": str(p),
            "repo_relative": rel(repo, p),
            "size": p.stat().st_size,
            "score": score,
        })

    return sorted(rows, key=lambda r: (-r["score"], r["repo_relative"]))


def read_rows(path: Path, max_rows: int = 200_000) -> list[dict[str, Any]]:
    suffix = path.suffix.lower()
    rows = []

    if suffix in {".jsonl", ".ndjson"}:
        with path.open("r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                if isinstance(obj, dict):
                    rows.append(obj)
                if len(rows) >= max_rows:
                    break

    elif suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", errors="ignore", newline="") as f:
            for row in csv.DictReader(f):
                rows.append(dict(row))
                if len(rows) >= max_rows:
                    break

    elif suffix == ".json":
        obj = read_json(path)
        if isinstance(obj, list):
            for item in obj[:max_rows]:
                if isinstance(item, dict):
                    rows.append(item)
        elif isinstance(obj, dict):
            for key in ("rows", "opportunities", "items", "data"):
                value = obj.get(key)
                if isinstance(value, list):
                    for item in value[:max_rows]:
                        if isinstance(item, dict):
                            rows.append(item)
                    break

    return rows


def choose_physical_product(repo: Path) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    files = discover_output_files(repo)
    best = None

    for rec in files:
        p = Path(rec["path"])
        try:
            rows = read_rows(p, max_rows=2000)
        except Exception:
            continue
        if not rows:
            continue

        # Prefer the file that looks like the 615-row product.
        full_count = None
        try:
            full_rows = read_rows(p)
            full_count = len(full_rows)
        except Exception:
            pass

        bonus = 100 if full_count == 615 else 0
        candidate = {**rec, "row_count": full_count, "selection_score": rec["score"] + bonus}
        if best is None or candidate["selection_score"] > best["selection_score"]:
            best = candidate

    return best, files


def field_inventory(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts = Counter()
    nonnull = Counter()
    types = defaultdict(Counter)
    numeric_values = defaultdict(list)
    examples = defaultdict(list)

    for row in rows:
        flat = flatten_dict(row)
        for k, v in flat.items():
            counts[k] += 1
            if v is not None and v != "":
                nonnull[k] += 1
                t = type(v).__name__
                types[k][t] += 1

                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    if math.isfinite(float(v)):
                        numeric_values[k].append(float(v))

                if len(examples[k]) < 5 and v not in examples[k]:
                    examples[k].append(v)

    n = len(rows)
    out = []
    for field in sorted(counts):
        vals = numeric_values.get(field, [])
        rec = {
            "field": field,
            "present_rows": counts[field],
            "nonnull_rows": nonnull[field],
            "coverage_fraction": nonnull[field] / n if n else None,
            "types": dict(types[field]),
            "examples": examples[field],
            "numeric_min": min(vals) if vals else None,
            "numeric_max": max(vals) if vals else None,
            "numeric_mean": sum(vals) / len(vals) if vals else None,
        }
        out.append(rec)
    return out


def classify_fields(fields: list[dict[str, Any]]) -> dict[str, list[str]]:
    result = {k: [] for k in SEMANTIC_GROUPS}
    result["unclassified"] = []

    for rec in fields:
        f = rec["field"].lower()
        hits = []
        for group, terms in SEMANTIC_GROUPS.items():
            if any(t in f for t in terms):
                hits.append(group)
        if not hits:
            result["unclassified"].append(rec["field"])
        else:
            for g in hits:
                result[g].append(rec["field"])

    return result


def horizon_analysis(rows: list[dict[str, Any]]) -> dict[str, Any]:
    candidate_fields = [
        "horizon_days", "horizon", "forecast_horizon_days",
        "opportunity_horizon_days",
    ]
    found = None
    for f in candidate_fields:
        if any(f in flatten_dict(r) for r in rows):
            found = f
            break

    if not found:
        # fuzzy
        all_fields = sorted({k for r in rows for k in flatten_dict(r)})
        for f in all_fields:
            if "horizon" in f.lower():
                found = f
                break

    if not found:
        return {"field": None, "counts": {}}

    counts = Counter()
    for row in rows:
        v = flatten_dict(row).get(found)
        counts[str(v)] += 1

    return {"field": found, "counts": dict(sorted(counts.items()))}


def symbol_analysis(rows: list[dict[str, Any]]) -> dict[str, Any]:
    candidate_fields = ["symbol", "ticker", "underlying_symbol"]
    found = None
    for f in candidate_fields:
        if any(f in flatten_dict(r) for r in rows):
            found = f
            break

    if not found:
        all_fields = sorted({k for r in rows for k in flatten_dict(r)})
        for f in all_fields:
            if "symbol" in f.lower():
                found = f
                break

    if not found:
        return {"field": None, "unique_count": 0, "top_counts": {}}

    c = Counter(str(flatten_dict(r).get(found)) for r in rows)
    return {
        "field": found,
        "unique_count": len(c),
        "top_counts": dict(c.most_common(25)),
    }


def source_contract(repo: Path) -> dict[str, Any]:
    engine = repo / "src/signalforge/engines/opportunity/forecast_native.py"
    contracts = repo / "src/signalforge/decision_architecture/contracts.py"
    install_summary = repo / "artifacts" / V1519_DIR / "forecast_native_opportunity_engine_install_summary.json"
    integration_summary = repo / "artifacts" / V1520A_DIR / "current_opportunity_shadow_integration_v1520a_summary.json"

    result = {
        "engine_path": rel(repo, engine),
        "engine_exists": engine.is_file(),
        "contract_path": rel(repo, contracts),
        "contract_exists": contracts.is_file(),
        "engine_functions": [],
        "engine_literals": [],
        "contract_classes": [],
        "install_summary": None,
        "integration_summary": None,
    }

    if engine.is_file():
        text = safe_text(engine)
        if text:
            try:
                tree = ast.parse(text)
                for node in tree.body:
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        result["engine_functions"].append({
                            "name": node.name,
                            "args": [a.arg for a in node.args.args],
                        })
                    elif isinstance(node, ast.ClassDef):
                        result["engine_functions"].append({"class": node.name})
                literals = []
                for node in ast.walk(tree):
                    if isinstance(node, ast.Constant) and isinstance(node.value, str):
                        val = node.value
                        low = val.lower()
                        if any(t in low for t in (
                            "opportunity", "forecast", "horizon", "return", "vol",
                            "skew", "term", "confidence", "direction", "probability"
                        )):
                            literals.append(val)
                result["engine_literals"] = sorted(set(literals))[:300]
            except SyntaxError:
                pass

    if contracts.is_file():
        text = safe_text(contracts)
        if text:
            try:
                tree = ast.parse(text)
                for node in tree.body:
                    if isinstance(node, ast.ClassDef):
                        fields = []
                        for item in node.body:
                            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                                fields.append(item.target.id)
                        result["contract_classes"].append({
                            "name": node.name,
                            "fields": fields,
                        })
            except SyntaxError:
                pass

    if install_summary.is_file():
        try:
            result["install_summary"] = read_json(install_summary)
        except Exception:
            pass

    if integration_summary.is_file():
        try:
            result["integration_summary"] = read_json(integration_summary)
        except Exception:
            pass

    return result


def derive_search_request_candidate(
    fields_by_semantics: dict[str, list[str]],
    field_stats: list[dict[str, Any]],
) -> dict[str, Any]:
    stat_map = {r["field"]: r for r in field_stats}

    keep_groups = [
        "identity",
        "direction",
        "return_magnitude",
        "volatility",
        "skew",
        "term_structure",
        "timing",
        "confidence",
    ]

    schema = {}
    for group in keep_groups:
        members = fields_by_semantics.get(group, [])
        schema[group] = [
            {
                "source_field": f,
                "coverage_fraction": stat_map[f]["coverage_fraction"],
                "types": stat_map[f]["types"],
            }
            for f in members
        ]

    legacy = fields_by_semantics.get("legacy_strategy", [])

    return {
        "contract_name": "signalforge_structure_search_request_candidate_v1",
        "purpose": (
            "Preserve the forecast-conditioned opportunity description and provide "
            "soft search guidance to Construction without hard strategy-family eligibility."
        ),
        "source_semantic_groups": schema,
        "legacy_strategy_fields_detected": legacy,
        "hard_gates_authorized_at_this_boundary": [
            "identity completeness",
            "decision-date chronology",
            "forecast horizon validity",
            "forecast/opportunity confidence semantics already defined upstream",
        ],
        "hard_gates_not_authorized_at_this_boundary": [
            "strategy family exclusion based on expected profitability",
            "positive/negative historical expectancy filtering",
            "option volume hard gate",
            "construction geometry hard gate beyond structural validity",
        ],
        "construction_search_outputs_expected_next": [
            "candidate structure family",
            "exact legs",
            "expiration/DTE geometry",
            "strike/delta geometry",
            "forecast-conditioned expected PnL",
            "forecast-conditioned median PnL",
            "P(profit)",
            "tail loss",
            "tail upside capture",
            "capital requirement",
            "forecast fit / utility score",
        ],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    selected, discovered = choose_physical_product(repo)

    if selected is None:
        raise RuntimeError(
            "Could not identify a physical Opportunity row product inside the v1.5.20a artifact."
        )

    product_path = Path(selected["path"])
    rows = read_rows(product_path)

    fields = field_inventory(rows)
    semantic = classify_fields(fields)
    horizons = horizon_analysis(rows)
    symbols = symbol_analysis(rows)
    contract = source_contract(repo)
    search_request = derive_search_request_candidate(semantic, fields)

    legacy_strategy_fields = semantic.get("legacy_strategy", [])

    acceptance = {
        "physical_opportunity_product_found": True,
        "row_count": len(rows),
        "expected_row_count_615": len(rows) == 615,
        "horizon_field": horizons["field"],
        "horizon_counts": horizons["counts"],
        "symbol_field": symbols["field"],
        "symbol_count": symbols["unique_count"],
        "strategy_family_fields_present": legacy_strategy_fields,
        "strategy_family_logic_required_for_search_request": False,
        "safe_to_design_search_request_from_physical_product": len(rows) > 0,
    }

    report = {
        "audit": "signalforge_opportunity_to_structure_search_contract_audit_v1_0_113",
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "architectural_boundary": "Opportunity -> Structure Search Request -> Construction/Search",
        "selected_physical_opportunity_product": selected,
        "discovered_candidate_files": discovered,
        "acceptance": acceptance,
        "field_inventory": fields,
        "fields_by_semantic_group": semantic,
        "horizon_analysis": horizons,
        "symbol_analysis": symbols,
        "source_contract_evidence": contract,
        "structure_search_request_candidate": search_request,
        "design_decision": {
            "strategy_family_eligibility": "not_a_required_independent_decision_layer",
            "construction_role": (
                "generate/search structurally valid option expressions and evaluate them "
                "against the forecast-conditioned Opportunity distribution"
            ),
            "execution_role": (
                "separate downstream estimation of fill probability, execution cost, "
                "capacity, and confidence"
            ),
        },
        "next_action": (
            "Freeze this Opportunity field contract. Then implement a bounded Structure "
            "Search Request adapter that carries forecast distributions/uncertainty into "
            "Construction while leaving strategy-family choice soft and endogenous to search."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"opportunity_structure_search_contract_v1113_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)

    report_path = out_dir / "signalforge_opportunity_to_structure_search_contract_audit_v1113.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    schema_path = out_dir / "signalforge_structure_search_request_contract_candidate_v1113.json"
    schema_path.write_text(
        json.dumps(search_request, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print("--- Opportunity -> Structure Search contract audit v1.0.113 ---")
    print(f"physical product:          {selected['repo_relative']}")
    print(f"opportunity rows:          {len(rows)}")
    print(f"expected 615 rows:         {len(rows) == 615}")
    print(f"fields:                    {len(fields)}")
    print(f"symbols:                   {symbols['unique_count']}")
    print(f"horizon field:             {horizons['field']}")
    print(f"horizon counts:            {json.dumps(horizons['counts'], sort_keys=True)}")
    print(f"strategy/family fields:    {len(legacy_strategy_fields)}")
    print("mutation:                  none")
    print()

    print("--- semantic field groups ---")
    for group in (
        "identity",
        "direction",
        "return_magnitude",
        "volatility",
        "skew",
        "term_structure",
        "timing",
        "confidence",
        "legacy_strategy",
        "unclassified",
    ):
        vals = semantic.get(group, [])
        print(f"[{group}] count={len(vals)}")
        for f in vals[:80]:
            stat = next((x for x in fields if x["field"] == f), None)
            if stat:
                print(
                    f"  {f} coverage={stat['coverage_fraction']:.6f} "
                    f"types={stat['types']} examples={stat['examples'][:3]}"
                )
            else:
                print(f"  {f}")
        print()

    print("--- Opportunity engine contract evidence ---")
    print(f"engine: {contract['engine_path']} exists={contract['engine_exists']}")
    for fn in contract["engine_functions"][:80]:
        print(f"  {fn}")
    print(f"contracts: {contract['contract_path']} exists={contract['contract_exists']}")
    for cls in contract["contract_classes"][:80]:
        if "opportunity" in cls["name"].lower() or "forecast" in cls["name"].lower():
            print(f"  {cls['name']}: {cls['fields']}")
    print()

    print("--- candidate Structure Search Request ---")
    print(json.dumps(search_request, indent=2, sort_keys=True, default=str))
    print()

    print("--- acceptance ---")
    print(json.dumps(acceptance, indent=2, sort_keys=True, default=str))
    print()

    print(f"contract candidate: {schema_path}")
    print(f"full report:        {report_path}")
    print(
        "next action: implement the thin Opportunity -> Structure Search Request adapter "
        "against this physical field contract, without strategy-family hard eligibility."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
