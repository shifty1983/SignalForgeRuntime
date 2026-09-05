
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.405"

V1404_REL = Path(
    "artifacts/current_run/"
    "05_closed_forecast_existing_opportunity_handoff_validation_v1404/"
    "closed_forecast_existing_opportunity_handoff_validation_v1404.json"
)

OPPORTUNITY_REL = Path(
    "artifacts/current_run/03_opportunity/"
    "signalforge_forecast_native_opportunity_v1519.jsonl"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "05_opportunity_strategy_family_field_semantic_reconciliation_v1405"
)

TARGET_PATHS = (
    "features.state.features.matrix_metadata.strategy_family",
    "features.state.features.strategy_family_bias",
    "provenance.strategy_family_logic",
)

DECISION_DATE = "2026-08-27"
EXPECTED_ROWS = 965

AUTHORITY_TERMS = (
    "eligible",
    "eligibility",
    "selected",
    "select",
    "allowed",
    "disallowed",
    "exclude",
    "excluded",
    "include",
    "included",
    "candidate",
    "construct",
    "construction",
    "filter",
    "gate",
    "rank",
    "ranking",
    "permit",
    "prohibit",
    "strategy_map",
)

PASSIVE_TERMS = (
    "metadata",
    "feature",
    "state",
    "context",
    "provenance",
    "bias",
    "descriptor",
    "characterization",
    "diagnostic",
    "legacy",
    "source",
)

SEARCH_ROOTS = (
    Path("tools/workflow/opportunity"),
    Path("src/signalforge"),
    Path("workflow/current"),
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def get_by_dotted(obj: Any, dotted: str) -> Any:
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict):
            return None
        if part not in cur:
            return None
        cur = cur[part]
    return cur


def canonical_value(value: Any) -> str:
    try:
        return json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
    except Exception:
        return repr(value)


def value_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def scalar_strings(value: Any, path: tuple[Any, ...] = ()):
    out = []
    if isinstance(value, dict):
        for k, v in value.items():
            out.extend(scalar_strings(v, path + (k,)))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            out.extend(scalar_strings(v, path + (i,)))
    elif isinstance(value, str):
        out.append({
            "path": ".".join(str(x) for x in path),
            "value": value,
        })
    return out


def inspect_rows(path: Path) -> dict[str, Any]:
    profiles = {
        p: {
            "present_count": 0,
            "null_count": 0,
            "type_counts": Counter(),
            "value_counts": Counter(),
            "samples": [],
            "authority_term_value_hits": [],
            "passive_term_value_hits": [],
        }
        for p in TARGET_PATHS
    }

    row_count = 0
    key_count = 0
    decision_date_count = Counter()
    symbols = set()
    horizons = set()

    cross = defaultdict(Counter)

    with path.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line_number, line in enumerate(fh, 1):
            raw = line.strip()
            if not raw:
                continue

            row = json.loads(raw)
            if not isinstance(row, dict):
                continue

            row_count += 1

            decision_date = row.get("decision_date")
            symbol = row.get("symbol")
            horizon = row.get("horizon_days")

            if isinstance(decision_date, str):
                decision_date_count[decision_date[:10]] += 1
            if isinstance(symbol, str):
                symbols.add(symbol)
            try:
                horizons.add(int(horizon))
            except Exception:
                pass

            if (
                isinstance(decision_date, str)
                and decision_date[:10] == DECISION_DATE
                and isinstance(symbol, str)
            ):
                key_count += 1

            values = {}

            for target in TARGET_PATHS:
                value = get_by_dotted(row, target)
                values[target] = value
                prof = profiles[target]

                if value is None:
                    prof["null_count"] += 1
                    continue

                prof["present_count"] += 1
                prof["type_counts"][value_type(value)] += 1

                cv = canonical_value(value)
                prof["value_counts"][cv] += 1

                if len(prof["samples"]) < 20:
                    prof["samples"].append({
                        "line": line_number,
                        "symbol": symbol,
                        "horizon_days": horizon,
                        "value": value,
                    })

                strings = []
                if isinstance(value, str):
                    strings = [{"path": "$", "value": value}]
                else:
                    strings = scalar_strings(value)

                for s in strings:
                    low = s["value"].lower()

                    if any(term in low for term in AUTHORITY_TERMS):
                        if len(prof["authority_term_value_hits"]) < 50:
                            prof["authority_term_value_hits"].append({
                                "line": line_number,
                                "subpath": s["path"],
                                "value": s["value"],
                            })

                    if any(term in low for term in PASSIVE_TERMS):
                        if len(prof["passive_term_value_hits"]) < 50:
                            prof["passive_term_value_hits"].append({
                                "line": line_number,
                                "subpath": s["path"],
                                "value": s["value"],
                            })

            # Cross-distribution helps determine whether these are static
            # provenance/context fields versus per-row decision outputs.
            a = canonical_value(values[TARGET_PATHS[0]])
            b = canonical_value(values[TARGET_PATHS[1]])
            c = canonical_value(values[TARGET_PATHS[2]])
            cross[(a, b)][c] += 1

    normalized_profiles = {}

    for target, prof in profiles.items():
        normalized_profiles[target] = {
            "present_count": prof["present_count"],
            "null_count": prof["null_count"],
            "type_counts": dict(prof["type_counts"]),
            "unique_value_count": len(prof["value_counts"]),
            "top_values": [
                {
                    "value_json": value,
                    "count": count,
                }
                for value, count in prof["value_counts"].most_common(50)
            ],
            "samples": prof["samples"],
            "authority_term_value_hit_count":
                len(prof["authority_term_value_hits"]),
            "authority_term_value_hits":
                prof["authority_term_value_hits"],
            "passive_term_value_hit_count":
                len(prof["passive_term_value_hits"]),
            "passive_term_value_hits":
                prof["passive_term_value_hits"],
        }

    cross_top = []
    for (a, b), c_counter in sorted(
        cross.items(),
        key=lambda kv: -sum(kv[1].values()),
    )[:50]:
        cross_top.append({
            TARGET_PATHS[0]: a,
            TARGET_PATHS[1]: b,
            "provenance_strategy_family_logic_values": [
                {
                    "value_json": c,
                    "count": n,
                }
                for c, n in c_counter.most_common(20)
            ],
            "row_count": sum(c_counter.values()),
        })

    return {
        "row_count": row_count,
        "current_date_key_count": key_count,
        "decision_date_counts": dict(decision_date_count),
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "field_profiles": normalized_profiles,
        "cross_profile_top": cross_top,
    }


def source_hits(repo: Path) -> dict[str, list[dict[str, Any]]]:
    results = {
        p: []
        for p in TARGET_PATHS
    }

    field_names = {
        p: p.split(".")[-1]
        for p in TARGET_PATHS
    }

    for rel_root in SEARCH_ROOTS:
        root = repo / rel_root
        if not root.exists():
            continue

        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue

            if path.suffix.lower() not in (
                ".py",
                ".ps1",
                ".json",
                ".md",
                ".txt",
                ".yaml",
                ".yml",
            ):
                continue

            if path.stat().st_size > 8 * 1024 * 1024:
                continue

            try:
                lines = path.read_text(
                    encoding="utf-8-sig",
                    errors="ignore",
                ).splitlines()
            except Exception:
                continue

            for target, field_name in field_names.items():
                for line_number, line in enumerate(lines, 1):
                    if field_name not in line:
                        continue

                    low = line.lower()

                    authority_terms = [
                        term for term in AUTHORITY_TERMS
                        if term in low
                    ]
                    passive_terms = [
                        term for term in PASSIVE_TERMS
                        if term in low
                    ]

                    context_start = max(0, line_number - 3)
                    context_end = min(len(lines), line_number + 2)

                    results[target].append({
                        "path": str(path.resolve()),
                        "line": line_number,
                        "text": line.strip()[:1000],
                        "authority_terms_on_line": authority_terms,
                        "passive_terms_on_line": passive_terms,
                        "context": [
                            {
                                "line": i + 1,
                                "text": lines[i].strip()[:1000],
                            }
                            for i in range(context_start, context_end)
                        ],
                    })

    return results


def summarize_source_hits(
    hits: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    out = {}

    for target, records in hits.items():
        authority = []
        passive = []

        for rec in records:
            if rec["authority_terms_on_line"]:
                authority.append(rec)
            if rec["passive_terms_on_line"]:
                passive.append(rec)

        out[target] = {
            "total_reference_count": len(records),
            "authority_term_same_line_count": len(authority),
            "passive_term_same_line_count": len(passive),
            "authority_term_same_line_hits": authority[:100],
            "passive_term_same_line_hits": passive[:100],
            "all_hits": records[:200],
        }

    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    v1404_path = repo / V1404_REL
    opportunity_path = repo / OPPORTUNITY_REL

    for label, path in (
        ("v1404 blocked evidence", v1404_path),
        ("Opportunity artifact", opportunity_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1404 = read_json(v1404_path)

    blockers = []

    if v1404.get("is_ready") is not False:
        blockers.append("v1404_not_blocked_as_expected")

    if v1404.get("decision") != (
        "CLOSED_FORECAST_EXISTING_OPPORTUNITY_HANDOFF_BLOCKED"
    ):
        blockers.append("v1404_decision_mismatch")

    if v1404.get("workflow_mutation") is not False:
        blockers.append("v1404_unexpected_workflow_mutation")

    expected_blocker_prefix = (
        "opportunity_contains_strategy_or_construction_authority_keys:"
    )

    v1404_blockers = v1404.get("blockers") or []

    matching_blockers = [
        x for x in v1404_blockers
        if str(x).startswith(expected_blocker_prefix)
    ]

    if len(matching_blockers) != 1:
        blockers.append(
            f"v1404_expected_semantic_blocker_count_not_1:{len(matching_blockers)}"
        )

    if v1404.get("forecast_join_matched") != EXPECTED_ROWS:
        blockers.append("v1404_forecast_join_not_965")
    if v1404.get("forecast_join_missing") != 0:
        blockers.append("v1404_forecast_join_missing_nonzero")
    if v1404.get("forecast_join_extra") != 0:
        blockers.append("v1404_forecast_join_extra_nonzero")
    if v1404.get("physical_sidecar_join_matched") != EXPECTED_ROWS:
        blockers.append("v1404_physical_join_not_965")
    if v1404.get("physical_sidecar_join_missing") != 0:
        blockers.append("v1404_physical_join_missing_nonzero")
    if v1404.get("physical_sidecar_join_extra") != 0:
        blockers.append("v1404_physical_join_extra_nonzero")

    before_sha = sha256_file(opportunity_path)

    row_profile = inspect_rows(opportunity_path)
    raw_hits = source_hits(repo)
    source_profile = summarize_source_hits(raw_hits)

    after_sha = sha256_file(opportunity_path)

    if before_sha != after_sha:
        blockers.append("opportunity_artifact_changed_during_profile")

    if row_profile["row_count"] != EXPECTED_ROWS:
        blockers.append(
            f"opportunity_row_count_mismatch:{row_profile['row_count']}"
        )

    for target in TARGET_PATHS:
        prof = row_profile["field_profiles"][target]

        if (
            prof["present_count"] + prof["null_count"]
            != EXPECTED_ROWS
        ):
            blockers.append(
                f"field_profile_row_coverage_mismatch:{target}"
            )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_opportunity_strategy_family_field_semantic_reconciliation",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "V1404_STRATEGY_FAMILY_FLAGGED_PATHS_SEMANTICALLY_PROFILED"
            if ready
            else "V1404_STRATEGY_FAMILY_FIELD_PROFILE_BLOCKED"
        ),
        "source_v1404":
            str(v1404_path),
        "source_v1404_sha256":
            sha256_file(v1404_path),
        "opportunity":
            {
                "path": str(opportunity_path.resolve()),
                "sha256_before": before_sha,
                "sha256_after": after_sha,
                "unchanged": before_sha == after_sha,
            },
        "target_paths":
            list(TARGET_PATHS),
        "row_profile":
            row_profile,
        "source_reference_profile":
            source_profile,
        "interpretation_status":
            "PROFILE_ONLY_NOT_YET_CLEARED_OR_REJECTED",
        "strategy_family_eligibility_authority_cleared":
            False,
        "opportunity_rebuild_authorized":
            False,
        "workflow_mutation":
            False,
        "opportunity_mutation":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "INTERPRET_THREE_FLAGGED_OPPORTUNITY_STRATEGY_FAMILY_PATHS"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1405_BLOCKERS"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    result_path = (
        out_dir
        / "opportunity_strategy_family_field_semantic_reconciliation_v1405.json"
    )
    write_json(result_path, result)

    print(
        "--- Opportunity strategy-family field semantic reconciliation "
        "v1.0.405 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"opportunity_rows:                 {row_profile['row_count']}")
    print(f"opportunity_unchanged:            {before_sha == after_sha}")

    print()
    print("--- flagged path profiles ---")

    for target in TARGET_PATHS:
        prof = row_profile["field_profiles"][target]
        src = source_profile[target]

        print(f"path: {target}")
        print(f"  present_count:                  {prof['present_count']}")
        print(f"  null_count:                     {prof['null_count']}")
        print(f"  type_counts:                    {prof['type_counts']}")
        print(f"  unique_value_count:             {prof['unique_value_count']}")
        print(
            f"  authority_term_value_hit_count: "
            f"{prof['authority_term_value_hit_count']}"
        )
        print(
            f"  passive_term_value_hit_count:   "
            f"{prof['passive_term_value_hit_count']}"
        )
        print(
            f"  source_reference_count:         "
            f"{src['total_reference_count']}"
        )
        print(
            f"  source_authority_same_line:     "
            f"{src['authority_term_same_line_count']}"
        )
        print(
            f"  source_passive_same_line:       "
            f"{src['passive_term_same_line_count']}"
        )

        print("  top_values:")
        for rec in prof["top_values"][:10]:
            print(
                f"    {rec['count']:4d}  "
                f"{rec['value_json'][:300]}"
            )

        print("  source_hits:")
        for rec in src["all_hits"][:10]:
            print(
                f"    {rec['path']}:{rec['line']}: "
                f"{rec['text'][:300]}"
            )

    print()
    print(
        "interpretation_status:            "
        "PROFILE_ONLY_NOT_YET_CLEARED_OR_REJECTED"
    )
    print("strategy_family_eligibility_authority_cleared:False")
    print("opportunity_rebuild_authorized:   False")
    print("workflow_mutation:                False")
    print("opportunity_mutation:             False")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
