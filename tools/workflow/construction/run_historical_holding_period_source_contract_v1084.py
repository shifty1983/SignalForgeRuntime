from __future__ import annotations

import argparse
import ast
import datetime as dt
import json
from collections import Counter
from pathlib import Path
from typing import Any


SIZING_REL = Path(
    "src/signalforge/backtesting/all_rule_compliant_structure_universe_sizing.py"
)
UNIVERSE_REL = Path(
    "src/signalforge/engines/strategy_selection/all_rule_compliant_structure_universe.py"
)
CURRENT_CANDIDATE_REL = Path(
    "artifacts/current_run/04_strategy_family_eligibility/"
    "signalforge_feature_native_strategy_candidate_basis_v1.jsonl"
)

LEG_SUMMARY_BASENAME = "signalforge_feature_native_historical_strategy_leg_selection_summary.json"


def source_and_tree(path: Path) -> tuple[str, ast.Module]:
    if not path.is_file():
        raise RuntimeError(f"required source absent: {path}")
    source = path.read_text(encoding="utf-8", errors="ignore")
    return source, ast.parse(source)


def function_source(source: str, tree: ast.Module, name: str) -> str | None:
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return ast.get_source_segment(source, node)
    return None


def holding_expressions(source: str, tree: ast.Module) -> list[dict[str, Any]]:
    out = []
    for node in ast.walk(tree):
        seg = ast.get_source_segment(source, node)
        if not seg or "holding_period_days" not in seg:
            continue
        if isinstance(
            node,
            (
                ast.Assign, ast.AnnAssign, ast.If, ast.Compare,
                ast.Return, ast.Call, ast.Dict,
            ),
        ):
            out.append(
                {
                    "node": type(node).__name__,
                    "lineno": getattr(node, "lineno", None),
                    "source": seg[:8000],
                }
            )

    seen = set()
    clean = []
    for row in sorted(out, key=lambda x: (x["lineno"] or 0, x["node"])):
        marker = (row["lineno"], row["node"], row["source"])
        if marker not in seen:
            seen.add(marker)
            clean.append(row)
    return clean


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def resolve(repo: Path, value: Any) -> Path | None:
    if value in (None, ""):
        return None
    path = Path(str(value))
    if not path.is_absolute():
        path = repo / path
    return path


def profile_candidate_file(path: Path, max_rows: int | None = None) -> dict[str, Any]:
    types = Counter()
    values = Counter()
    samples = []
    total = 0

    try:
        f = path.open("r", encoding="utf-8", errors="ignore")
    except OSError as exc:
        return {"path": str(path), "read_error": f"{type(exc).__name__}: {exc}"}

    with f:
        for line in f:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except Exception:
                continue
            if not isinstance(row, dict):
                continue

            total += 1
            value = row.get("holding_period_days")
            if value is None:
                typ = "missing"
            elif isinstance(value, bool):
                typ = "bool"
            elif isinstance(value, int):
                typ = "int"
            elif isinstance(value, float):
                typ = "float"
            elif isinstance(value, list):
                typ = "list"
            else:
                typ = type(value).__name__
            types[typ] += 1

            if isinstance(value, (int, float)) and not isinstance(value, bool):
                values[int(value)] += 1

            if len(samples) < 5:
                samples.append(
                    {
                        "symbol": row.get("symbol") or row.get("underlying_symbol"),
                        "strategy": row.get("strategy"),
                        "holding_period_days": value,
                        "candidate_id": (
                            row.get("strategy_candidate_id")
                            or row.get("strategy_candidate_basis_id")
                            or row.get("candidate_id")
                        ),
                    }
                )

            if max_rows is not None and total >= max_rows:
                break

    return {
        "path": str(path),
        "row_count_scanned": total,
        "holding_type_counts": dict(sorted(types.items())),
        "holding_value_counts": dict(sorted(values.items())),
        "samples": samples,
    }


def current_allowed_profile(path: Path) -> dict[str, Any]:
    type_counts = Counter()
    sets = Counter()
    rows = 0

    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                continue
            rows += 1
            value = obj.get("allowed_holding_period_days")
            if isinstance(value, list):
                type_counts["list"] += 1
                normalized = tuple(
                    int(x)
                    for x in value
                    if isinstance(x, (int, float)) and not isinstance(x, bool)
                )
                sets[normalized] += 1
            elif isinstance(value, int) and not isinstance(value, bool):
                type_counts["int"] += 1
                sets[(int(value),)] += 1
            elif value is None:
                type_counts["missing"] += 1
            else:
                type_counts[type(value).__name__] += 1

    return {
        "row_count": rows,
        "type_counts": dict(sorted(type_counts.items())),
        "allowed_set_counts": {
            json.dumps(list(k)): v for k, v in sorted(sets.items())
        },
    }


def source_references(repo: Path) -> list[dict[str, Any]]:
    refs = []
    root = repo / "src" / "signalforge"
    if not root.exists():
        return refs

    needles = (
        LEG_SUMMARY_BASENAME,
        "qualified_candidate_rows_path",
        "holding_period_days",
    )
    for path in root.rglob("*.py"):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        hits = [needle for needle in needles if needle in text]
        if not hits:
            continue

        lines = text.splitlines()
        selected = []
        for i, line in enumerate(lines, start=1):
            if any(needle in line for needle in needles):
                selected.append({"lineno": i, "line": line.strip()})
        refs.append(
            {
                "path": str(path.relative_to(repo)),
                "hits": hits,
                "matching_lines": selected[:120],
            }
        )
    return refs


def find_old_summaries(repo: Path) -> list[dict[str, Any]]:
    artifacts = repo / "artifacts"
    if not artifacts.exists():
        return []

    rows = []
    for path in artifacts.rglob(LEG_SUMMARY_BASENAME):
        summary = read_json(path)
        if summary is None:
            continue
        inputs = summary.get("inputs") or {}
        candidate_value = inputs.get("qualified_candidate_rows_path")
        candidate_path = resolve(repo, candidate_value)

        rec = {
            "summary_path": str(path),
            "is_ready": summary.get("is_ready"),
            "decision": summary.get("decision"),
            "selected_leg_row_count": summary.get("selected_leg_row_count"),
            "qualified_candidate_rows_path_raw": candidate_value,
            "qualified_candidate_rows_path": str(candidate_path) if candidate_path else None,
            "qualified_candidate_rows_exists": bool(candidate_path and candidate_path.is_file()),
        }

        if candidate_path and candidate_path.is_file():
            rec["candidate_profile"] = profile_candidate_file(candidate_path)
        elif candidate_path:
            # Search for the same basename elsewhere without recursively opening
            # arbitrary candidate JSONLs.
            basename = candidate_path.name
            matches = list(artifacts.rglob(basename))
            rec["same_basename_matches"] = [str(m) for m in matches[:20]]
            live = [m for m in matches if m.is_file()]
            if live:
                rec["fallback_candidate_profile"] = profile_candidate_file(live[0])

        rows.append(rec)

    rows.sort(
        key=lambda r: (
            bool(r["qualified_candidate_rows_exists"]),
            bool(r["is_ready"]),
            int(r.get("selected_leg_row_count") or 0),
            r["summary_path"],
        ),
        reverse=True,
    )
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    sizing_path = repo / SIZING_REL
    universe_path = repo / UNIVERSE_REL
    current_path = repo / CURRENT_CANDIDATE_REL

    sizing_source, sizing_tree = source_and_tree(sizing_path)
    universe_source, universe_tree = source_and_tree(universe_path)

    if not current_path.is_file():
        raise RuntimeError(f"current Stage 04 candidate basis missing: {current_path}")

    candidate_key = function_source(sizing_source, sizing_tree, "_candidate_key")
    run_sizing = function_source(sizing_source, sizing_tree, "run_sizing")
    candidate_id = function_source(universe_source, universe_tree, "candidate_id")
    iter_structures = function_source(
        universe_source, universe_tree, "iter_candidate_structures"
    )
    summarize = function_source(
        universe_source, universe_tree, "summarize_candidate_structures"
    )

    sizing_holding = holding_expressions(sizing_source, sizing_tree)
    universe_holding = holding_expressions(universe_source, universe_tree)

    current_profile = current_allowed_profile(current_path)
    summaries = find_old_summaries(repo)
    source_refs = source_references(repo)

    corroborating_profiles = []
    for summary in summaries:
        for key in ("candidate_profile", "fallback_candidate_profile"):
            profile = summary.get(key)
            if profile:
                corroborating_profiles.append(profile)

    source_requires_scalar = False
    source_evidence = []

    for row in universe_holding:
        text = row["source"]
        if (
            '_integer(candidate.get("holding_period_days"))' in text
            or "_integer(candidate.get('holding_period_days'))" in text
        ):
            source_requires_scalar = True
            source_evidence.append(row)

    if candidate_key and "holding_period_days" in candidate_key:
        source_evidence.append(
            {
                "node": "_candidate_key",
                "lineno": None,
                "source": candidate_key,
            }
        )

    historical_scalar_corroborated = any(
        p.get("row_count_scanned", 0) > 0
        and (
            p.get("holding_type_counts", {}).get("int", 0)
            + p.get("holding_type_counts", {}).get("float", 0)
            == p.get("row_count_scanned", 0)
        )
        for p in corroborating_profiles
    )

    current_is_list = (
        current_profile["row_count"] > 0
        and current_profile["type_counts"].get("list", 0) == current_profile["row_count"]
    )

    if source_requires_scalar and current_is_list:
        recommended_mapping = "EXPAND_EACH_CURRENT_CANDIDATE_TO_ONE_ROW_PER_ALLOWED_HOLDING"
    else:
        recommended_mapping = "REVIEW_BEFORE_REPLAY"

    report = {
        "audit": "signalforge_historical_holding_period_source_contract_audit_v1_0_84",
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "v1083_failure_interpretation": (
            "Historical discover_construction_source requires live old artifact inputs. "
            "Those inputs are no longer present, so source semantics are used as authority "
            "and surviving artifacts are corroboration only."
        ),
        "historical_source_contract": {
            "_candidate_key": candidate_key,
            "candidate_id": candidate_id,
            "run_sizing": run_sizing,
            "iter_candidate_structures": iter_structures,
            "summarize_candidate_structures": summarize,
            "sizing_holding_expressions": sizing_holding,
            "universe_holding_expressions": universe_holding,
            "source_requires_scalar_holding_period_days": source_requires_scalar,
            "source_scalar_evidence": source_evidence,
        },
        "current_allowed_holding_profile": current_profile,
        "historical_leg_selection_summaries_found": summaries,
        "historical_scalar_candidate_corroborated": historical_scalar_corroborated,
        "source_references": source_refs,
        "recommended_replay_mapping": recommended_mapping,
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"historical_holding_period_source_contract_v1084_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    out_path = out_dir / "signalforge_historical_holding_period_source_contract_v1084.json"
    out_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print("--- historical holding-period source contract audit v1.0.84 ---")
    print("live historical artifact required: no")
    print(f"old leg-selection summaries found:  {len(summaries)}")
    print(f"source requires scalar holding:     {source_requires_scalar}")
    print(f"artifact scalar corroboration:      {historical_scalar_corroborated}")
    print(f"current Stage04 rows:               {current_profile['row_count']}")
    print(f"current holding field types:        {current_profile['type_counts']}")
    print("current allowed holding sets:")
    for key, value in current_profile["allowed_set_counts"].items():
        print(f"  {key}: {value}")
    print(f"recommended replay mapping:         {recommended_mapping}")
    print("mutation:                           none")
    print()

    print("--- historical _candidate_key ---")
    print(candidate_key or "ABSENT")
    print()
    print("--- historical candidate_id ---")
    print(candidate_id or "ABSENT")
    print()

    print("--- historical universe holding expressions ---")
    for row in universe_holding:
        print(f"line {row['lineno']} [{row['node']}]: {row['source']}")
    print()

    print("--- surviving historical leg-selection summaries ---")
    if summaries:
        for rec in summaries[:20]:
            print(
                f"ready={rec['is_ready']} live_candidates={rec['qualified_candidate_rows_exists']} "
                f"selected_legs={rec.get('selected_leg_row_count')} "
                f"summary={rec['summary_path']}"
            )
            if rec.get("candidate_profile"):
                print(f"  profile={rec['candidate_profile']}")
            if rec.get("fallback_candidate_profile"):
                print(f"  fallback_profile={rec['fallback_candidate_profile']}")
    else:
        print("NONE")
    print()

    print(f"full report: {out_path}")
    print(
        "next action: build the corrected historical-semantics cardinality replay "
        "using load_default_base_strategy_map() and the proven scalar-holding mapping."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
