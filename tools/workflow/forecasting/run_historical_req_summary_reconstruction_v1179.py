
from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import json
import math
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

VERSION = "1.0.179"
TARGET_DATE = "2026-07-10"
CURRENT_DATE = "2026-08-27"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V171_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_search_request_dependency_recovery_v1171/"
    "historical_search_request_dependency_summary_v1171.json"
)
V178_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_search_request_summary_lineage_recovery_v1178/"
    "historical_search_request_summary_lineage_summary_v1178.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_historical_req_summary_reconstruction_v1179"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def norm_key(v: Any) -> str:
    return str(v).strip().lower().replace("-", "_").replace(" ", "_")


def repo_rel(path: Path, repo: Path) -> str:
    try:
        return str(path.resolve().relative_to(repo.resolve())).replace("\\", "/")
    except Exception:
        return str(path.resolve())


def resolve_path(repo: Path, raw: str) -> Path:
    p = Path(raw)
    if p.is_absolute():
        return p
    return repo / raw


def source_literals(source: str) -> list[dict[str, Any]]:
    tree = ast.parse(source)
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            out.append({
                "value": node.value,
                "line": getattr(node, "lineno", None),
                "end_line": getattr(node, "end_lineno", None),
            })
    return out


def recover_current_request_paths(source: str, repo: Path) -> dict[str, Any]:
    literals = source_literals(source)

    row_candidates = []
    summary_candidates = []

    for rec in literals:
        low = rec["value"].lower().replace("\\", "/")
        if "search_request" not in low:
            continue

        if low.endswith(".jsonl") and "rows" in low:
            p = resolve_path(repo, rec["value"])
            row_candidates.append({
                **rec,
                "resolved": str(p),
                "exists": p.is_file(),
            })

        if low.endswith(".json") and "summary" in low:
            p = resolve_path(repo, rec["value"])
            summary_candidates.append({
                **rec,
                "resolved": str(p),
                "exists": p.is_file(),
            })

    rows_existing = [x for x in row_candidates if x["exists"]]
    summaries_existing = [x for x in summary_candidates if x["exists"]]

    if len(rows_existing) != 1:
        raise RuntimeError(
            "expected exactly one existing current request rows dependency; "
            f"found {len(rows_existing)}: {rows_existing}"
        )

    # Metadata strings such as source_search_requests are excluded by suffix.
    if len(summaries_existing) != 1:
        raise RuntimeError(
            "expected exactly one existing current request summary dependency; "
            f"found {len(summaries_existing)}: {summaries_existing}"
        )

    return {
        "current_rows": rows_existing[0],
        "current_summary": summaries_existing[0],
        "all_row_candidates": row_candidates,
        "all_summary_candidates": summary_candidates,
    }


def req_summary_consumed_keys(source: str) -> dict[str, Any]:
    tree = ast.parse(source)
    keys = set()
    evidence = []

    for node in ast.walk(tree):
        # req_summary.get("field")
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "req_summary"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            key = node.args[0].value
            keys.add(key)
            evidence.append({
                "kind": "get",
                "key": key,
                "line": getattr(node, "lineno", None),
                "source": ast.get_source_segment(source, node),
            })

        # req_summary["field"]
        if (
            isinstance(node, ast.Subscript)
            and isinstance(node.value, ast.Name)
            and node.value.id == "req_summary"
        ):
            sl = node.slice
            if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                key = sl.value
                keys.add(key)
                evidence.append({
                    "kind": "subscript",
                    "key": key,
                    "line": getattr(node, "lineno", None),
                    "source": ast.get_source_segment(source, node),
                })

    return {
        "keys": sorted(keys),
        "evidence": sorted(
            evidence,
            key=lambda x: (x["line"] or 10**9, x["key"]),
        ),
    }


def inspect_rows(path: Path) -> dict[str, Any]:
    rows = 0
    symbols = set()
    horizons = set()
    date_counts = Counter()
    field_names = None

    with path.open("r", encoding="utf-8-sig", errors="strict") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue

            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"{path}:{line_no}: expected JSON object")

            rows += 1
            if field_names is None:
                field_names = list(obj.keys())

            for key, value in obj.items():
                nk = norm_key(key)

                if nk in {
                    "decision_date",
                    "date",
                    "quote_date",
                    "as_of",
                    "as_of_date",
                    "trade_date",
                } and value is not None:
                    date_counts[str(value)[:10]] += 1

                if nk in {"symbol", "ticker", "underlying"} and value is not None:
                    symbols.add(str(value).upper().strip())

                if nk in {"horizon", "horizon_days", "forecast_horizon"} and value is not None:
                    try:
                        horizons.add(int(float(value)))
                    except Exception:
                        pass

    return {
        "row_count": rows,
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "horizon_count": len(horizons),
        "date_counts": dict(sorted(date_counts.items())),
        "field_names": field_names or [],
        "sha256": sha256_file(path),
        "relative_path": None,
    }


def current_metric_candidates(
    current_rows: dict[str, Any],
    current_rows_rel: str,
) -> dict[str, Any]:
    return {
        "decision_date": CURRENT_DATE,
        "row_count": current_rows["row_count"],
        "symbol_count": current_rows["symbol_count"],
        "horizon_count": current_rows["horizon_count"],
        "horizons": current_rows["horizons"],
        "rows_path": current_rows_rel,
        "rows_sha256": current_rows["sha256"],
    }


def historical_metric_candidates(
    hist_rows: dict[str, Any],
    hist_rows_rel: str,
) -> dict[str, Any]:
    return {
        "decision_date": TARGET_DATE,
        "row_count": hist_rows["row_count"],
        "symbol_count": hist_rows["symbol_count"],
        "horizon_count": hist_rows["horizon_count"],
        "horizons": hist_rows["horizons"],
        "rows_path": hist_rows_rel,
        "rows_sha256": hist_rows["sha256"],
    }


def scalar_equal(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        try:
            return math.isclose(float(a), float(b), rel_tol=0.0, abs_tol=0.0)
        except Exception:
            pass
    return a == b


def infer_field_derivation(
    key: str,
    current_value: Any,
    current_metrics: dict[str, Any],
    historical_metrics: dict[str, Any],
) -> dict[str, Any]:
    nk = norm_key(key)

    # 1. Exact physical equivalence to a known current metric is strongest.
    for metric_name, current_metric in current_metrics.items():
        if scalar_equal(current_value, current_metric):
            return {
                "status": "derived",
                "method": "exact_current_metric_equivalence",
                "metric": metric_name,
                "current_value": current_value,
                "historical_value": historical_metrics[metric_name],
            }

    # 2. Normalized path equivalence.
    if isinstance(current_value, str):
        cv = current_value.replace("\\", "/")
        cr = str(current_metrics["rows_path"]).replace("\\", "/")
        if cv == cr or cv.endswith(cr) or cr.endswith(cv):
            return {
                "status": "derived",
                "method": "current_rows_path_equivalence",
                "metric": "rows_path",
                "current_value": current_value,
                "historical_value": historical_metrics["rows_path"],
            }

        if current_value.lower() == str(current_metrics["rows_sha256"]).lower():
            return {
                "status": "derived",
                "method": "current_rows_sha256_equivalence",
                "metric": "rows_sha256",
                "current_value": current_value,
                "historical_value": historical_metrics["rows_sha256"],
            }

    # 3. Key semantics, only where the value shape agrees.
    if nk == "decision_date":
        return {
            "status": "derived",
            "method": "semantic_decision_date",
            "metric": "decision_date",
            "current_value": current_value,
            "historical_value": TARGET_DATE,
        }

    if any(tok in nk for tok in ("row_count", "rows_count", "request_count")):
        if isinstance(current_value, int) and not isinstance(current_value, bool):
            return {
                "status": "derived",
                "method": "semantic_row_count",
                "metric": "row_count",
                "current_value": current_value,
                "historical_value": historical_metrics["row_count"],
            }

    if "symbol_count" in nk:
        if isinstance(current_value, int) and not isinstance(current_value, bool):
            return {
                "status": "derived",
                "method": "semantic_symbol_count",
                "metric": "symbol_count",
                "current_value": current_value,
                "historical_value": historical_metrics["symbol_count"],
            }

    if "horizon_count" in nk:
        if isinstance(current_value, int) and not isinstance(current_value, bool):
            return {
                "status": "derived",
                "method": "semantic_horizon_count",
                "metric": "horizon_count",
                "current_value": current_value,
                "historical_value": historical_metrics["horizon_count"],
            }

    if nk in {"horizons", "horizon_days", "forecast_horizons"}:
        if isinstance(current_value, list):
            return {
                "status": "derived",
                "method": "semantic_horizon_list",
                "metric": "horizons",
                "current_value": current_value,
                "historical_value": historical_metrics["horizons"],
            }

    if "sha256" in nk and isinstance(current_value, str):
        if current_value.lower() == current_metrics["rows_sha256"].lower():
            return {
                "status": "derived",
                "method": "semantic_rows_sha256_verified",
                "metric": "rows_sha256",
                "current_value": current_value,
                "historical_value": historical_metrics["rows_sha256"],
            }

    # 4. Readiness/static policy fields may be preserved only if their current
    # meaning is not date/population dependent and Stage04a consumes them.
    if nk in {
        "is_ready",
        "ready",
        "blocker_count",
        "warning_count",
        "version",
        "artifact_type",
    }:
        return {
            "status": "preserved_static",
            "method": "accepted_summary_static_contract",
            "metric": None,
            "current_value": current_value,
            "historical_value": current_value,
        }

    return {
        "status": "unresolved",
        "method": None,
        "metric": None,
        "current_value": current_value,
        "historical_value": None,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "v171_summary": repo / V171_SUMMARY_REL,
        "v178_summary": repo / V178_SUMMARY_REL,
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

    v178 = read_json(required["v178_summary"])
    if v178.get("decision") != "NO_EXISTING_20260710_STAGE_SEARCH_REQUEST_SUMMARY_RECOVERED":
        raise RuntimeError("v1.0.178 did not establish missing historical Stage summary")

    v171 = read_json(required["v171_summary"])
    if v171.get("decision") != "EXACT_20260710_SEARCH_REQUEST_ARTIFACT_RECOVERED":
        raise RuntimeError("v1.0.171 did not recover genuine July 10 request rows")

    hist_selected = v171.get("selected_candidate") or {}
    hist_rel = hist_selected.get("relative")
    if not hist_rel:
        raise RuntimeError("historical request rows path missing from v1.0.171")

    hist_path = repo / hist_rel
    if not hist_path.is_file():
        raise RuntimeError(f"historical request rows missing: {hist_path}")

    source = required["source"].read_text(encoding="utf-8", errors="strict")
    current_paths = recover_current_request_paths(source, repo)

    current_rows_path = Path(current_paths["current_rows"]["resolved"])
    current_summary_path = Path(current_paths["current_summary"]["resolved"])

    current_summary = read_json(current_summary_path)
    if not isinstance(current_summary, dict):
        raise RuntimeError("accepted current request summary is not a JSON object")

    consumed = req_summary_consumed_keys(source)
    if not consumed["keys"]:
        raise RuntimeError("accepted Stage 04a consumes no req_summary keys")

    missing_consumed = [
        key for key in consumed["keys"]
        if key not in current_summary
    ]
    if missing_consumed:
        raise RuntimeError(
            f"accepted current summary missing consumed keys: {missing_consumed}"
        )

    current_rows = inspect_rows(current_rows_path)
    hist_rows = inspect_rows(hist_path)

    current_rows["relative_path"] = repo_rel(current_rows_path, repo)
    hist_rows["relative_path"] = repo_rel(hist_path, repo)

    if CURRENT_DATE not in current_rows["date_counts"]:
        raise RuntimeError(
            "accepted current request rows do not physically show 2026-08-27"
        )
    if TARGET_DATE not in hist_rows["date_counts"]:
        raise RuntimeError(
            "historical request rows do not physically show 2026-07-10"
        )

    current_metrics = current_metric_candidates(
        current_rows,
        current_rows["relative_path"],
    )
    historical_metrics = historical_metric_candidates(
        hist_rows,
        hist_rows["relative_path"],
    )

    derivations = {}
    blockers = []
    warnings = []

    reconstructed = copy.deepcopy(current_summary)

    for key in consumed["keys"]:
        result = infer_field_derivation(
            key,
            current_summary[key],
            current_metrics,
            historical_metrics,
        )
        derivations[key] = result

        if result["status"] == "unresolved":
            blockers.append(f"unresolved_required_req_summary_field:{key}")
            continue

        reconstructed[key] = result["historical_value"]

    # Extra safety: decision_date must be physically reconstructed.
    if "decision_date" in consumed["keys"]:
        if str(reconstructed.get("decision_date"))[:10] != TARGET_DATE:
            blockers.append("reconstructed_decision_date_not_target_date")

    # Do not claim a fully historical summary if non-consumed current-date
    # strings remain. Report them as warnings, since Stage04a does not read them.
    current_date_residuals = []

    def scan_dates(x: Any, path: str = "$"):
        if isinstance(x, dict):
            for k, v in x.items():
                scan_dates(v, f"{path}.{k}")
        elif isinstance(x, list):
            for i, v in enumerate(x):
                scan_dates(v, f"{path}[{i}]")
        elif isinstance(x, str):
            if CURRENT_DATE in x or CURRENT_DATE.replace("-", "") in x:
                current_date_residuals.append({
                    "path": path,
                    "value": x,
                })

    scan_dates(reconstructed)

    # Consumed fields may not retain current-date values.
    consumed_residuals = [
        r for r in current_date_residuals
        if r["path"].split(".")[-1] in set(consumed["keys"])
    ]
    if consumed_residuals:
        blockers.append("consumed_req_summary_fields_retain_current_date")

    if current_date_residuals and not consumed_residuals:
        warnings.append(
            "reconstructed shadow summary retains current-date text only in "
            "fields not consumed by Stage 04a"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    reconstructed_path = out_dir / "structure_search_request_stage_summary_20260710_reconstructed_v1179.json"

    if not blockers:
        write_json(reconstructed_path, reconstructed)

    print("--- historical req_summary reconstruction v1.0.179 ---")
    print(f"target date:                  {TARGET_DATE}")
    print(f"historical request rows:      {hist_rows['relative_path']}")
    print(f"historical rows:              {hist_rows['row_count']}")
    print(f"historical symbols:           {hist_rows['symbol_count']}")
    print(f"historical horizons:          {hist_rows['horizons']}")
    print(f"current request rows:         {current_rows['relative_path']}")
    print(f"current rows:                 {current_rows['row_count']}")
    print(f"current symbols:              {current_rows['symbol_count']}")
    print(f"accepted current summary:     {repo_rel(current_summary_path, repo)}")
    print("new Stage 04a run:            NO")
    print("summary field invention:      FORBIDDEN")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- Stage 04a req_summary consumed fields ---")
    for ev in consumed["evidence"]:
        print(
            f"line={ev['line']} key={ev['key']!r} kind={ev['kind']} "
            f"source={ev['source']}"
        )
    print()

    print("--- required-field reconstruction proof ---")
    for key in consumed["keys"]:
        d = derivations[key]
        print(
            f"{key}: status={d['status']} method={d['method']} "
            f"metric={d['metric']} current={d['current_value']!r} "
            f"historical={d['historical_value']!r}"
        )
    print()

    print("--- current/historical row metrics ---")
    print(f"current:    {json.dumps(current_metrics, sort_keys=True)}")
    print(f"historical: {json.dumps(historical_metrics, sort_keys=True)}")
    print()

    if current_date_residuals:
        print("--- residual accepted-current-date strings in reconstructed object ---")
        for rec in current_date_residuals:
            print(f"{rec['path']}: {rec['value']}")
        print()

    if not blockers:
        decision = "20260710_REQ_SUMMARY_RECONSTRUCTION_PROVEN"
        next_gate = "BIND_RECONSTRUCTED_20260710_REQ_SUMMARY_AND_RERUN_HISTORICAL_CANARY"
        ready = True
    else:
        decision = "20260710_REQ_SUMMARY_RECONSTRUCTION_BLOCKED"
        next_gate = "RECOVER_DERIVATION_FOR_UNRESOLVED_STAGE04A_REQ_SUMMARY_FIELDS"
        ready = False

    evidence = {
        "artifact_type": "signalforge_historical_req_summary_reconstruction_evidence",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "current_request_paths": current_paths,
        "current_rows": current_rows,
        "historical_rows": hist_rows,
        "current_metrics": current_metrics,
        "historical_metrics": historical_metrics,
        "req_summary_consumed": consumed,
        "derivations": derivations,
        "current_date_residuals": current_date_residuals,
        "consumed_current_date_residuals": consumed_residuals,
        "reconstructed_summary_path": (
            str(reconstructed_path) if not blockers else None
        ),
    }

    evidence_path = out_dir / "historical_req_summary_reconstruction_evidence_v1179.json"
    write_json(evidence_path, evidence)

    contract = {
        "artifact_type": "signalforge_historical_req_summary_reconstruction_contract",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "source_rows": hist_rows["relative_path"],
        "accepted_summary_template": repo_rel(current_summary_path, repo),
        "required_fields_source": "Stage04a req_summary AST consumption trace",
        "field_invention_allowed": False,
        "unresolved_required_fields_allowed": False,
        "new_stage04a_run_used": False,
        "mismatch_bypass_allowed": False,
        "forecast_mutated": False,
        "opportunity_mutated": False,
        "construction_mutated": False,
        "strategy_family_eligibility_used": False,
        "workflow_current_mutated": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "historical_req_summary_reconstruction_contract_v1179.json"
    write_json(contract_path, contract)

    summary = {
        "artifact_type": "signalforge_historical_req_summary_reconstruction_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "target_date": TARGET_DATE,
        "current_rows": current_rows["row_count"],
        "current_symbols": current_rows["symbol_count"],
        "historical_rows": hist_rows["row_count"],
        "historical_symbols": hist_rows["symbol_count"],
        "required_field_count": len(consumed["keys"]),
        "derived_required_field_count": sum(
            1 for d in derivations.values()
            if d["status"] == "derived"
        ),
        "preserved_static_required_field_count": sum(
            1 for d in derivations.values()
            if d["status"] == "preserved_static"
        ),
        "unresolved_required_fields": [
            key for key, d in derivations.items()
            if d["status"] == "unresolved"
        ],
        "reconstructed_summary": (
            str(reconstructed_path) if not blockers else None
        ),
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "historical_req_summary_reconstruction_summary_v1179.json"
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"target_date:                  {TARGET_DATE}")
    print(f"current_rows:                 {summary['current_rows']}")
    print(f"current_symbols:              {summary['current_symbols']}")
    print(f"historical_rows:              {summary['historical_rows']}")
    print(f"historical_symbols:           {summary['historical_symbols']}")
    print(f"required_fields:              {summary['required_field_count']}")
    print(f"derived_required_fields:      {summary['derived_required_field_count']}")
    print(f"preserved_static_fields:      {summary['preserved_static_required_field_count']}")
    print(f"unresolved_required_fields:   {summary['unresolved_required_fields']}")
    print(f"reconstructed_summary:        {summary['reconstructed_summary']}")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {next_gate}")
    print(f"evidence:                      {evidence_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
