
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any

VERSION = "1.0.416"

V1415_RESULT_REL = Path(
    "artifacts/current_run/"
    "06_current_option_chain_v1120_schema_binding_reconciliation_v1415/"
    "current_option_chain_v1120_schema_binding_reconciliation_result_v1415.json"
)
V1415_MANIFEST_REL = Path(
    "artifacts/current_run/"
    "06_current_option_chain_v1120_schema_binding_reconciliation_v1415/"
    "current_option_chain_v1120_schema_binding_reconciliation_v1415.json"
)
V1414_DISCOVERY_REL = Path(
    "artifacts/current_run/"
    "06_bind_current_option_contract_universe_v1414/"
    "current_option_contract_universe_discovery_v1414.json"
)
CHAIN_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "06_v1120_contract_count_semantics_attribution_v1416"
)

EXPECTED_RAW_ROWS = 168_416
EXPECTED_UNIQUE_CONTRACTS = 104_940
EXPECTED_DUPLICATE_EXCESS = EXPECTED_RAW_ROWS - EXPECTED_UNIQUE_CONTRACTS

FIELD_GROUPS = {
    "symbol": ("symbol", "underlying_symbol"),
    "decision_date": ("decision_date", "observation_date", "quote_date"),
    "expiration": ("expiration", "expiration_date"),
    "right": ("option_type", "right"),
    "strike": ("strike",),
}

SOURCE_TERMS = (
    "contract_count",
    "unique_contract",
    "contract_id",
    "contracts",
    "dedup",
    "dedupe",
    "duplicate",
    "set(",
    "104940",
    "104,940",
    "168416",
    "168,416",
)

MAX_SOURCE_CONTEXTS = 300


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


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line_number, line in enumerate(fh, 1):
            raw = line.strip()
            if not raw:
                continue
            row = json.loads(raw)
            if not isinstance(row, dict):
                raise RuntimeError(
                    f"non-object JSONL row at {path}:{line_number}"
                )
            rows.append(row)
    return rows


def get_by_dotted(obj: Any, dotted: str) -> Any:
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def normalized_text(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip().lower()
    return value


def compare_paths(
    rows: list[dict[str, Any]],
    left: str,
    right: str,
) -> dict[str, Any]:
    equal = 0
    unequal = 0
    both_null = 0
    left_null = 0
    right_null = 0
    samples = []

    for index, row in enumerate(rows, 1):
        lv = normalized_text(get_by_dotted(row, left))
        rv = normalized_text(get_by_dotted(row, right))

        if lv is None and rv is None:
            both_null += 1
            equal += 1
            continue

        if lv is None:
            left_null += 1
        if rv is None:
            right_null += 1

        if lv == rv:
            equal += 1
        else:
            unequal += 1
            if len(samples) < 20:
                samples.append({
                    "row": index,
                    "left": lv,
                    "right": rv,
                })

    return {
        "left": left,
        "right": right,
        "row_count": len(rows),
        "equal_count": equal,
        "unequal_count": unequal,
        "both_null_count": both_null,
        "left_null_count": left_null,
        "right_null_count": right_null,
        "normalized_rowwise_equivalent":
            unequal == 0,
        "unequal_samples": samples,
    }


def rank_bindings(
    evaluated: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    return sorted(
        evaluated,
        key=lambda rec: (
            abs(
                int(rec.get("unique_contract_ids") or 0)
                - EXPECTED_UNIQUE_CONTRACTS
            ),
            int(rec.get("duplicate_contract_ids") or 0),
            -int(rec.get("current_rows") or 0),
            json.dumps(
                rec.get("binding") or {},
                sort_keys=True,
            ),
        ),
    )


def recursive_number_hits(
    obj: Any,
    path: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    hits = []

    if isinstance(obj, dict):
        for key, value in obj.items():
            hits.extend(
                recursive_number_hits(
                    value,
                    path + (str(key),),
                )
            )
    elif isinstance(obj, list):
        for idx, value in enumerate(obj):
            hits.extend(
                recursive_number_hits(
                    value,
                    path + (str(idx),),
                )
            )
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        if int(obj) in (
            EXPECTED_RAW_ROWS,
            EXPECTED_UNIQUE_CONTRACTS,
            EXPECTED_DUPLICATE_EXCESS,
        ):
            hits.append({
                "json_path": ".".join(path),
                "value": obj,
            })
    elif isinstance(obj, str):
        compact = obj.replace(",", "")
        for target in (
            str(EXPECTED_RAW_ROWS),
            str(EXPECTED_UNIQUE_CONTRACTS),
            str(EXPECTED_DUPLICATE_EXCESS),
        ):
            if target in compact:
                hits.append({
                    "json_path": ".".join(path),
                    "value": obj[:1000],
                    "matched_number": int(target),
                })

    return hits


def discover_stage05_source_contexts(
    repo: Path,
) -> list[dict[str, Any]]:
    root = repo / "tools" / "workflow" / "construction"
    contexts = []

    if not root.exists():
        return contexts

    for path in sorted(root.glob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() not in {".py", ".ps1"}:
            continue

        low_name = path.name.lower()

        if not (
            "stage05" in low_name
            or "construction_preflight" in low_name
            or "v1073" in low_name
            or "v107" in low_name
        ):
            continue

        try:
            text = path.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )
        except Exception:
            continue

        lines = text.splitlines()

        for line_number, line in enumerate(lines, 1):
            low = line.lower()

            if not any(term in low for term in SOURCE_TERMS):
                continue

            start = max(1, line_number - 3)
            end = min(len(lines), line_number + 3)

            contexts.append({
                "path": str(path.resolve()),
                "sha256": sha256_file(path),
                "line": line_number,
                "text": line.strip(),
                "context": [
                    {
                        "line": idx,
                        "text": lines[idx - 1].strip(),
                    }
                    for idx in range(start, end + 1)
                ],
            })

            if len(contexts) >= MAX_SOURCE_CONTEXTS:
                return contexts

    return contexts


def classify_source_contexts(
    contexts: list[dict[str, Any]],
) -> dict[str, Any]:
    unique_semantic_hits = []
    raw_semantic_hits = []
    dedupe_hits = []

    unique_patterns = (
        "unique_contract",
        "len(set",
        "set(contract",
        "contract_ids",
        "unique(",
    )
    raw_patterns = (
        "row_count",
        "input_row_count",
        "len(rows",
        "len(contracts",
    )
    dedupe_patterns = (
        "dedup",
        "dedupe",
        "duplicate",
        "set(",
    )

    for rec in contexts:
        low = rec["text"].lower()

        if any(p in low for p in unique_patterns):
            unique_semantic_hits.append(rec)
        if any(p in low for p in raw_patterns):
            raw_semantic_hits.append(rec)
        if any(p in low for p in dedupe_patterns):
            dedupe_hits.append(rec)

    return {
        "unique_contract_semantic_hit_count":
            len(unique_semantic_hits),
        "raw_row_semantic_hit_count":
            len(raw_semantic_hits),
        "dedupe_semantic_hit_count":
            len(dedupe_hits),
        "unique_contract_semantic_hits":
            unique_semantic_hits[:100],
        "raw_row_semantic_hits":
            raw_semantic_hits[:100],
        "dedupe_semantic_hits":
            dedupe_hits[:100],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1415_result_path = repo / V1415_RESULT_REL
    v1415_manifest_path = repo / V1415_MANIFEST_REL
    v1414_discovery_path = repo / V1414_DISCOVERY_REL
    chain_path = repo / CHAIN_REL

    for label, path in (
        ("v1415 result", v1415_result_path),
        ("v1415 manifest", v1415_manifest_path),
        ("v1414 discovery", v1414_discovery_path),
        ("v1120 current option chain", chain_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1415_result = read_json(v1415_result_path)
    v1415_manifest = read_json(v1415_manifest_path)
    v1414_discovery = read_json(v1414_discovery_path)

    blockers = []

    if v1415_result.get("is_ready") is not False:
        blockers.append("v1415_not_blocked_as_expected")

    if v1415_result.get("decision") != (
        "CURRENT_OPTION_CHAIN_V1120_SCHEMA_BINDING_RECONCILIATION_BLOCKED"
    ):
        blockers.append("v1415_decision_mismatch")

    if v1415_result.get("blocker_count") != 1:
        blockers.append(
            f"v1415_blocker_count_not_1:"
            f"{v1415_result.get('blocker_count')}"
        )

    if v1415_result.get("blockers") != [
        "exact_v1120_binding_count_not_1:0"
    ]:
        blockers.append("v1415_unexpected_blocker")

    evaluated = v1415_manifest.get(
        "evaluated_bindings"
    ) or []

    if len(evaluated) != 32:
        blockers.append(
            f"v1415_evaluated_binding_count_not_32:{len(evaluated)}"
        )

    if blockers:
        raise RuntimeError(
            "v1416 preflight blocked: " + "; ".join(blockers)
        )

    rows = load_jsonl(chain_path)

    if len(rows) != EXPECTED_RAW_ROWS:
        blockers.append(
            f"v1120_raw_row_count_not_168416:{len(rows)}"
        )

    ranked = rank_bindings(evaluated)

    unique_anchor_bindings = [
        rec
        for rec in evaluated
        if rec.get("unique_contract_ids")
        == EXPECTED_UNIQUE_CONTRACTS
    ]

    raw_anchor_bindings = [
        rec
        for rec in evaluated
        if rec.get("current_rows")
        == EXPECTED_UNIQUE_CONTRACTS
    ]

    raw_168416_bindings = [
        rec
        for rec in evaluated
        if rec.get("current_rows")
        == EXPECTED_RAW_ROWS
    ]

    duplicate_excess_match_bindings = [
        rec
        for rec in evaluated
        if (
            rec.get("current_rows")
            == EXPECTED_RAW_ROWS
            and rec.get("unique_contract_ids")
            == EXPECTED_UNIQUE_CONTRACTS
            and rec.get("duplicate_contract_ids")
            == EXPECTED_DUPLICATE_EXCESS
        )
    ]

    alias_equivalence = {}

    for group, paths in FIELD_GROUPS.items():
        comparisons = []

        for left_index in range(len(paths)):
            for right_index in range(left_index + 1, len(paths)):
                comparisons.append(
                    compare_paths(
                        rows,
                        paths[left_index],
                        paths[right_index],
                    )
                )

        alias_equivalence[group] = comparisons

    all_multi_alias_groups_equivalent = True

    for group, comparisons in alias_equivalence.items():
        for rec in comparisons:
            if not rec["normalized_rowwise_equivalent"]:
                all_multi_alias_groups_equivalent = False

    source_contexts = discover_stage05_source_contexts(repo)
    source_classification = classify_source_contexts(
        source_contexts
    )

    evidence_number_hits = []

    # Search only the already-collected v1414 Stage05 evidence JSON records.
    for item in (
        v1414_discovery.get(
            "stage05_v1073_evidence_files"
        )
        or []
    ):
        path_text = item.get("path")
        if not path_text:
            continue

        path = Path(path_text)

        if not path.is_file():
            continue
        if path.suffix.lower() != ".json":
            continue
        if path.stat().st_size > 25 * 1024 * 1024:
            continue

        try:
            obj = read_json(path)
        except Exception:
            continue

        hits = recursive_number_hits(obj)

        if hits:
            evidence_number_hits.append({
                "path": str(path.resolve()),
                "sha256": sha256_file(path),
                "hits": hits[:200],
            })

    # Strong evidence attribution states.
    unique_anchor_exists = len(
        unique_anchor_bindings
    ) > 0

    duplicate_excess_exact = len(
        duplicate_excess_match_bindings
    ) > 0

    stage05_unique_semantics_present = (
        source_classification[
            "unique_contract_semantic_hit_count"
        ] > 0
        or source_classification[
            "dedupe_semantic_hit_count"
        ] > 0
    )

    raw_vs_unique_distinction_supported = (
        unique_anchor_exists
        and duplicate_excess_exact
        and stage05_unique_semantics_present
    )

    # This is diagnostic. Do not clear v1415 merely from arithmetic.
    ready = not blockers

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest = {
        "artifact_type":
            "signalforge_v1120_contract_count_semantics_attribution",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "V1120_CONTRACT_COUNT_AND_DUPLICATE_SEMANTICS_ATTRIBUTED"
            if ready
            else "V1120_CONTRACT_COUNT_SEMANTICS_ATTRIBUTION_BLOCKED"
        ),
        "v1415_blocker":
            "exact_v1120_binding_count_not_1:0",
        "v1120": {
            "path": str(chain_path.resolve()),
            "sha256": sha256_file(chain_path),
            "raw_row_count": len(rows),
        },
        "anchors": {
            "prior_stage05_contract_count":
                EXPECTED_UNIQUE_CONTRACTS,
            "raw_v1120_row_count":
                EXPECTED_RAW_ROWS,
            "raw_minus_unique":
                EXPECTED_DUPLICATE_EXCESS,
        },
        "binding_attribution": {
            "evaluated_binding_count":
                len(evaluated),
            "unique_104940_binding_count":
                len(unique_anchor_bindings),
            "raw_104940_binding_count":
                len(raw_anchor_bindings),
            "raw_168416_binding_count":
                len(raw_168416_bindings),
            "raw168416_unique104940_duplicate63476_binding_count":
                len(duplicate_excess_match_bindings),
            "unique_104940_bindings":
                unique_anchor_bindings,
            "duplicate_excess_exact_bindings":
                duplicate_excess_match_bindings,
            "top_ranked_bindings":
                ranked[:20],
        },
        "alias_equivalence":
            alias_equivalence,
        "all_multi_alias_groups_rowwise_equivalent":
            all_multi_alias_groups_equivalent,
        "stage05_source_contexts":
            source_contexts,
        "stage05_source_semantic_classification":
            source_classification,
        "stage05_evidence_number_hits":
            evidence_number_hits,
        "interpretation": {
            "unique_104940_anchor_exists":
                unique_anchor_exists,
            "raw168416_minus_unique104940_equals_duplicates63476":
                duplicate_excess_exact,
            "stage05_unique_or_dedupe_semantics_present":
                stage05_unique_semantics_present,
            "raw_vs_unique_distinction_supported":
                raw_vs_unique_distinction_supported,
            "v1415_zero_duplicate_requirement_cleared":
                False,
            "binding_authority_promoted":
                False,
            "old_stage05_cartesian_workflow_authorized":
                False,
        },
        "workflow_mutation":
            False,
        "chain_mutation":
            False,
        "structure_enumeration":
            False,
        "candidate_generation":
            False,
        "search_caps_bound":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate":
            (
                "INTERPRET_V1120_RAW_ROW_VS_UNIQUE_CONTRACT_SEMANTICS"
                if ready
                else "RECONCILE_ONLY_REPORTED_V1416_BLOCKERS"
            ),
    }

    manifest_path = (
        out_dir
        / "v1120_contract_count_semantics_attribution_v1416.json"
    )
    write_json(manifest_path, manifest)

    result = {
        "artifact_type":
            "signalforge_v1120_contract_count_semantics_attribution_result",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            manifest["decision"],
        "v1120_raw_rows":
            len(rows),
        "stage05_contract_anchor":
            EXPECTED_UNIQUE_CONTRACTS,
        "raw_minus_anchor":
            len(rows) - EXPECTED_UNIQUE_CONTRACTS,
        "evaluated_binding_count":
            len(evaluated),
        "unique_104940_binding_count":
            len(unique_anchor_bindings),
        "raw_104940_binding_count":
            len(raw_anchor_bindings),
        "raw_168416_binding_count":
            len(raw_168416_bindings),
        "raw168416_unique104940_duplicate63476_binding_count":
            len(duplicate_excess_match_bindings),
        "all_multi_alias_groups_rowwise_equivalent":
            all_multi_alias_groups_equivalent,
        "stage05_source_context_count":
            len(source_contexts),
        "stage05_unique_contract_semantic_hit_count":
            source_classification[
                "unique_contract_semantic_hit_count"
            ],
        "stage05_dedupe_semantic_hit_count":
            source_classification[
                "dedupe_semantic_hit_count"
            ],
        "stage05_raw_row_semantic_hit_count":
            source_classification[
                "raw_row_semantic_hit_count"
            ],
        "stage05_evidence_number_hit_file_count":
            len(evidence_number_hits),
        "raw_vs_unique_distinction_supported":
            raw_vs_unique_distinction_supported,
        "v1415_zero_duplicate_requirement_cleared":
            False,
        "binding_authority_promoted":
            False,
        "old_stage05_cartesian_workflow_authorized":
            False,
        "structure_enumeration":
            False,
        "candidate_generation":
            False,
        "search_caps_bound":
            False,
        "workflow_mutation":
            False,
        "manifest":
            str(manifest_path),
        "manifest_sha256":
            sha256_file(manifest_path),
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate":
            manifest["next_gate"],
    }

    result_path = (
        out_dir
        / "v1120_contract_count_semantics_attribution_result_v1416.json"
    )
    write_json(result_path, result)

    print(
        "--- v1120 contract-count semantics attribution "
        "v1.0.416 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"v1120_raw_rows:                   {len(rows)}")
    print(
        f"stage05_contract_anchor:          "
        f"{EXPECTED_UNIQUE_CONTRACTS}"
    )
    print(
        f"raw_minus_anchor:                 "
        f"{len(rows) - EXPECTED_UNIQUE_CONTRACTS}"
    )
    print(
        f"evaluated_binding_count:          "
        f"{len(evaluated)}"
    )
    print(
        f"unique_104940_binding_count:      "
        f"{len(unique_anchor_bindings)}"
    )
    print(
        f"raw_104940_binding_count:         "
        f"{len(raw_anchor_bindings)}"
    )
    print(
        f"raw_168416_binding_count:         "
        f"{len(raw_168416_bindings)}"
    )
    print(
        "raw168416_unique104940_duplicate63476_binding_count:"
        f"{len(duplicate_excess_match_bindings)}"
    )
    print(
        "all_multi_alias_groups_rowwise_equivalent:"
        f"{all_multi_alias_groups_equivalent}"
    )
    print(
        f"stage05_source_context_count:     "
        f"{len(source_contexts)}"
    )
    print(
        "stage05_unique_contract_semantic_hit_count:"
        f"{source_classification['unique_contract_semantic_hit_count']}"
    )
    print(
        "stage05_dedupe_semantic_hit_count:"
        f"{source_classification['dedupe_semantic_hit_count']}"
    )
    print(
        "stage05_raw_row_semantic_hit_count:"
        f"{source_classification['raw_row_semantic_hit_count']}"
    )
    print(
        "stage05_evidence_number_hit_file_count:"
        f"{len(evidence_number_hits)}"
    )
    print(
        "raw_vs_unique_distinction_supported:"
        f"{raw_vs_unique_distinction_supported}"
    )
    print(
        "v1415_zero_duplicate_requirement_cleared:False"
    )
    print("binding_authority_promoted:       False")
    print("old_stage05_cartesian_workflow_authorized:False")
    print("structure_enumeration:            False")
    print("candidate_generation:             False")
    print("search_caps_bound:                False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    print()
    print("--- top binding candidates ---")
    for rec in ranked[:10]:
        print(
            f"binding={rec.get('binding')} "
            f"rows={rec.get('current_rows')} "
            f"unique={rec.get('unique_contract_ids')} "
            f"dupes={rec.get('duplicate_contract_ids')} "
            f"symbols={rec.get('symbol_count')} "
            f"coverage={rec.get('request_symbol_coverage_count')} "
            f"missing={rec.get('request_symbol_missing_count')} "
            f"extra={rec.get('request_symbol_extra_count')} "
            f"dte={rec.get('dte_min')}/"
            f"{rec.get('dte_median')}/"
            f"{rec.get('dte_max')} "
            f"rights={rec.get('right_counts')}"
        )

    print()
    print("--- normalized alias equivalence ---")
    for group, comparisons in alias_equivalence.items():
        if not comparisons:
            print(f"{group}: single_path")
            continue
        for rec in comparisons:
            print(
                f"{group}: {rec['left']} == {rec['right']} -> "
                f"{rec['normalized_rowwise_equivalent']} "
                f"(unequal={rec['unequal_count']})"
            )

    print()
    print("--- Stage05 semantic source contexts ---")
    for rec in source_contexts[:40]:
        print(
            f"{rec['path']}:{rec['line']}: {rec['text']}"
        )

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"manifest:                          {manifest_path}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
