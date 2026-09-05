
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.417"

V1416_REL = Path(
    "artifacts/current_run/"
    "06_v1120_contract_count_semantics_attribution_v1416/"
    "v1120_contract_count_semantics_attribution_result_v1416.json"
)
V1416_MANIFEST_REL = Path(
    "artifacts/current_run/"
    "06_v1120_contract_count_semantics_attribution_v1416/"
    "v1120_contract_count_semantics_attribution_v1416.json"
)
V1073_SOURCE_REL = Path(
    "tools/workflow/construction/"
    "install_stage05_chain_adapter_semantics_repair_v1073.py"
)
CHAIN_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "06_stage05_v1073_adapted_contract_universe_semantics_v1417"
)

RAW_CHAIN_ROWS = 168_416
OLD_ADAPTED_CONTRACTS = 104_940

FOCUS_TERMS = (
    "_merged",
    "_valid_contracts",
    "adapted_option_contract_count",
    "contract_count",
    "row_count",
    "168416",
    "104940",
)

QUALITY_TERMS = (
    "bid",
    "ask",
    "spread",
    "mid",
    "mark",
    "volume",
    "open_interest",
    "oi",
    "iv",
    "implied_vol",
    "delta",
    "gamma",
    "theta",
    "vega",
    "dte",
    "expiration",
    "strike",
    "right",
    "quote",
    "valid",
    "finite",
    "nan",
    "missing",
)

STRATEGY_AUTHORITY_TERMS = (
    "strategy_family_eligibility",
    "strategy_family_bias",
    "allowed_family_ids",
    "eligible_strategy",
    "strategy_eligibility",
    "select_strategy_family",
    "strategy_family_selector",
    "candidate_strategies",
)

PATH_KEY_TERMS = (
    "path",
    "source",
    "input",
    "output",
    "artifact",
    "file",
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


def source_context(
    lines: list[str],
    line_number: int,
    radius: int = 6,
) -> list[dict[str, Any]]:
    start = max(1, line_number - radius)
    end = min(len(lines), line_number + radius)
    return [
        {
            "line": idx,
            "text": lines[idx - 1].rstrip(),
        }
        for idx in range(start, end + 1)
    ]


def focused_source_hits(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )
    lines = text.splitlines()
    hits = []

    for line_number, line in enumerate(lines, 1):
        low = line.lower()
        matched = [
            term
            for term in FOCUS_TERMS
            if term.lower() in low
        ]

        if matched:
            hits.append({
                "line": line_number,
                "matched_terms": matched,
                "text": line.rstrip(),
                "context": source_context(
                    lines,
                    line_number,
                    radius=8,
                ),
            })

    return hits


def merged_semantic_window(
    path: Path,
) -> dict[str, Any]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )
    lines = text.splitlines()

    focal_lines = [
        idx
        for idx, line in enumerate(lines, 1)
        if (
            "_merged" in line
            or "_valid_contracts" in line
        )
    ]

    if not focal_lines:
        return {
            "focal_lines": [],
            "window_start": None,
            "window_end": None,
            "quality_term_hits": {},
            "strategy_authority_term_hits": {},
            "lines": [],
        }

    start = max(1, min(focal_lines) - 35)
    end = min(len(lines), max(focal_lines) + 35)

    window_lines = [
        {
            "line": idx,
            "text": lines[idx - 1].rstrip(),
        }
        for idx in range(start, end + 1)
    ]

    quality_hits = {}
    strategy_hits = {}

    for rec in window_lines:
        low = rec["text"].lower()

        for term in QUALITY_TERMS:
            if term in low:
                quality_hits.setdefault(term, []).append(
                    rec["line"]
                )

        for term in STRATEGY_AUTHORITY_TERMS:
            if term in low:
                strategy_hits.setdefault(term, []).append(
                    rec["line"]
                )

    return {
        "focal_lines": focal_lines,
        "window_start": start,
        "window_end": end,
        "quality_term_hits": quality_hits,
        "strategy_authority_term_hits": strategy_hits,
        "lines": window_lines,
    }


def ast_function_inventory(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )
    tree = ast.parse(text, filename=str(path))
    lines = text.splitlines()

    functions = []

    for node in ast.walk(tree):
        if not isinstance(
            node,
            (ast.FunctionDef, ast.AsyncFunctionDef),
        ):
            continue

        name_low = node.name.lower()

        relevant = any(
            token in name_low
            for token in (
                "chain",
                "contract",
                "adapt",
                "merge",
                "valid",
                "stage05",
                "construct",
            )
        )

        if not relevant:
            continue

        start = node.lineno
        end = getattr(node, "end_lineno", node.lineno)

        body_text = "\n".join(
            lines[start - 1:end]
        )

        functions.append({
            "name": node.name,
            "start_line": start,
            "end_line": end,
            "contains_merged":
                "_merged" in body_text,
            "contains_valid_contracts":
                "_valid_contracts" in body_text,
            "contains_104940":
                "104940" in body_text
                or "104,940" in body_text,
            "contains_168416":
                "168416" in body_text
                or "168,416" in body_text,
            "quality_terms": sorted({
                term
                for term in QUALITY_TERMS
                if term in body_text.lower()
            }),
            "strategy_authority_terms": sorted({
                term
                for term in STRATEGY_AUTHORITY_TERMS
                if term in body_text.lower()
            }),
        })

    return sorted(
        functions,
        key=lambda rec: rec["start_line"],
    )


def recursive_hits(
    obj: Any,
    *,
    path: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    hits = []

    if isinstance(obj, dict):
        for key, value in obj.items():
            hits.extend(
                recursive_hits(
                    value,
                    path=path + (str(key),),
                )
            )
    elif isinstance(obj, list):
        for idx, value in enumerate(obj):
            hits.extend(
                recursive_hits(
                    value,
                    path=path + (str(idx),),
                )
            )
    else:
        matched = False

        if isinstance(obj, (int, float)) and not isinstance(obj, bool):
            matched = int(obj) in (
                RAW_CHAIN_ROWS,
                OLD_ADAPTED_CONTRACTS,
            )
        elif isinstance(obj, str):
            compact = obj.replace(",", "")
            matched = (
                str(RAW_CHAIN_ROWS) in compact
                or str(OLD_ADAPTED_CONTRACTS) in compact
                or "adapted_option_contract_count" in obj
            )

        if matched:
            hits.append({
                "json_path": ".".join(path),
                "value": obj,
            })

    return hits


def extract_existing_paths(
    obj: Any,
    repo: Path,
    *,
    parent_key: str | None = None,
) -> list[dict[str, Any]]:
    found = []

    if isinstance(obj, dict):
        for key, value in obj.items():
            found.extend(
                extract_existing_paths(
                    value,
                    repo,
                    parent_key=str(key),
                )
            )
        return found

    if isinstance(obj, list):
        for value in obj:
            found.extend(
                extract_existing_paths(
                    value,
                    repo,
                    parent_key=parent_key,
                )
            )
        return found

    if not isinstance(obj, str):
        return found

    key_low = (parent_key or "").lower()
    value = obj.strip().strip('"').strip("'")

    looks_pathy_key = any(
        term in key_low
        for term in PATH_KEY_TERMS
    )

    looks_pathy_value = (
        ":\\" in value
        or value.startswith("artifacts/")
        or value.startswith("artifacts\\")
        or value.startswith("data/")
        or value.startswith("data\\")
        or value.startswith("tools/")
        or value.startswith("tools\\")
    )

    if not (
        looks_pathy_key
        or looks_pathy_value
    ):
        return found

    try:
        path = Path(value)
        if not path.is_absolute():
            path = repo / path
        path = path.resolve()
    except Exception:
        return found

    if path.exists():
        found.append({
            "parent_key": parent_key,
            "path": str(path),
            "is_file": path.is_file(),
            "is_dir": path.is_dir(),
            "suffix": path.suffix.lower(),
            "size_bytes":
                path.stat().st_size
                if path.is_file()
                else None,
        })

    return found


def evidence_files(repo: Path) -> list[Path]:
    roots = [
        repo / "artifacts" / "current_run",
        repo / "artifacts",
    ]

    out = []
    seen = set()

    for root in roots:
        if not root.exists():
            continue

        for dirpath, dirnames, filenames in os.walk(root):
            rel_depth = len(
                Path(dirpath).relative_to(root).parts
            )

            if root.name == "artifacts" and rel_depth > 3:
                dirnames[:] = []
                continue

            for name in filenames:
                low = name.lower()

                if not (
                    "stage05" in low
                    or "construction_preflight" in low
                    or "v1073" in low
                    or "construction" in low
                ):
                    continue

                path = Path(dirpath) / name

                if path in seen:
                    continue
                seen.add(path)

                if path.suffix.lower() != ".json":
                    continue

                try:
                    if path.stat().st_size > 25 * 1024 * 1024:
                        continue
                except Exception:
                    continue

                out.append(path)

    return sorted(out)[:3000]


def scan_evidence(
    files: list[Path],
    repo: Path,
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
]:
    count_records = []
    existing_paths = []

    for path in files:
        try:
            obj = read_json(path)
        except Exception:
            continue

        hits = recursive_hits(obj)

        if hits:
            count_records.append({
                "path": str(path.resolve()),
                "sha256": sha256_file(path),
                "hits": hits[:300],
            })

            existing_paths.extend(
                {
                    **rec,
                    "evidence_path":
                        str(path.resolve()),
                }
                for rec in extract_existing_paths(
                    obj,
                    repo,
                )
            )

    # dedupe paths
    dedup = {}
    for rec in existing_paths:
        key = rec["path"]
        dedup[key] = rec

    return (
        count_records,
        sorted(
            dedup.values(),
            key=lambda rec: rec["path"],
        ),
    )


def inspect_jsonl_shape(path: Path) -> dict[str, Any]:
    rows = 0
    sample_keys = None

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="strict",
    ) as fh:
        for line in fh:
            raw = line.strip()
            if not raw:
                continue

            row = json.loads(raw)

            if not isinstance(row, dict):
                continue

            rows += 1

            if sample_keys is None:
                sample_keys = sorted(row.keys())

    return {
        "path": str(path.resolve()),
        "row_count": rows,
        "sample_top_level_keys": sample_keys or [],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1416_path = repo / V1416_REL
    v1416_manifest_path = repo / V1416_MANIFEST_REL
    source_path = repo / V1073_SOURCE_REL
    chain_path = repo / CHAIN_REL

    for label, path in (
        ("v1416 result", v1416_path),
        ("v1416 manifest", v1416_manifest_path),
        ("v1073 adapter installer source", source_path),
        ("v1120 current option chain", chain_path),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    v1416 = read_json(v1416_path)
    v1416_manifest = read_json(
        v1416_manifest_path
    )

    blockers = []

    if v1416.get("is_ready") is not True:
        blockers.append("v1416_not_ready")

    if v1416.get("decision") != (
        "V1120_CONTRACT_COUNT_AND_DUPLICATE_SEMANTICS_ATTRIBUTED"
    ):
        blockers.append("v1416_decision_mismatch")

    if v1416.get("v1120_raw_rows") != RAW_CHAIN_ROWS:
        blockers.append(
            "v1416_raw_rows_not_168416"
        )

    if v1416.get(
        "unique_104940_binding_count"
    ) != 0:
        blockers.append(
            "v1416_unique_104940_binding_count_not_0"
        )

    if v1416.get(
        "raw_168416_binding_count"
    ) != 32:
        blockers.append(
            "v1416_raw_168416_binding_count_not_32"
        )

    if v1416.get(
        "raw_vs_unique_distinction_supported"
    ) is not False:
        blockers.append(
            "v1416_raw_vs_unique_distinction_not_false"
        )

    if v1416.get(
        "v1415_zero_duplicate_requirement_cleared"
    ) is not False:
        blockers.append(
            "v1416_duplicate_requirement_unexpectedly_cleared"
        )

    source_hits = focused_source_hits(
        source_path
    )
    semantic_window = merged_semantic_window(
        source_path
    )
    functions = ast_function_inventory(
        source_path
    )

    source_text = source_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    if "_merged" not in source_text:
        blockers.append(
            "v1073_source_missing__merged"
        )

    if '"contract_count": len(_merged)' not in source_text:
        blockers.append(
            "v1073_source_missing_contract_count_len_merged"
        )

    if "168416" not in source_text:
        blockers.append(
            "v1073_source_missing_168416_guard"
        )

    files = evidence_files(repo)
    count_records, referenced_paths = (
        scan_evidence(
            files,
            repo,
        )
    )

    adapted_count_evidence = []

    for rec in count_records:
        for hit in rec["hits"]:
            value = hit.get("value")

            if (
                value == OLD_ADAPTED_CONTRACTS
                or (
                    isinstance(value, str)
                    and str(OLD_ADAPTED_CONTRACTS)
                    in value.replace(",", "")
                )
            ):
                adapted_count_evidence.append({
                    "evidence_path":
                        rec["path"],
                    "json_path":
                        hit["json_path"],
                    "value":
                        value,
                })

    if not adapted_count_evidence:
        blockers.append(
            "no_stage05_104940_evidence_record_found"
        )

    candidate_persisted_jsonl = []

    for rec in referenced_paths:
        if not rec["is_file"]:
            continue
        if rec["suffix"] != ".jsonl":
            continue

        path = Path(rec["path"])

        if path.resolve() == chain_path.resolve():
            continue

        try:
            shape = inspect_jsonl_shape(path)
        except Exception:
            continue

        if shape["row_count"] in (
            OLD_ADAPTED_CONTRACTS,
            RAW_CHAIN_ROWS,
        ):
            candidate_persisted_jsonl.append(
                shape
            )

    strategy_hits_in_merged_window = (
        semantic_window[
            "strategy_authority_term_hits"
        ]
    )

    quality_hits_in_merged_window = (
        semantic_window[
            "quality_term_hits"
        ]
    )

    # This gate attributes the boundary but does not yet declare the
    # 104,940 adaptation reusable. That requires inspecting the exact
    # predicates / generated consumer semantics next.
    ready = not blockers

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    manifest = {
        "artifact_type":
            "signalforge_stage05_v1073_adapted_contract_universe_semantics",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "STAGE05_V1073_168416_RAW_TO_104940_ADAPTED_BOUNDARY_ATTRIBUTED"
            if ready
            else "STAGE05_V1073_ADAPTED_CONTRACT_BOUNDARY_ATTRIBUTION_BLOCKED"
        ),
        "v1120_raw_chain": {
            "path":
                str(chain_path.resolve()),
            "sha256":
                sha256_file(chain_path),
            "row_count":
                RAW_CHAIN_ROWS,
            "canonical_contract_count":
                RAW_CHAIN_ROWS,
            "duplicate_canonical_contract_ids":
                0,
        },
        "prior_stage05": {
            "adapted_contract_count":
                OLD_ADAPTED_CONTRACTS,
            "raw_chain_row_guard":
                RAW_CHAIN_ROWS,
            "contract_count_expression":
                'len(_merged)',
        },
        "interpretation": {
            "104940_is_raw_v1120_row_count":
                False,
            "104940_is_v1120_unique_contract_count":
                False,
            "104940_is_v1120_deduplicated_contract_count":
                False,
            "104940_is_downstream_v1073_adapted_or_filtered_count":
                True if ready else None,
            "duplicate_rule_should_be_relaxed":
                False,
            "raw_v1120_should_be_bound_as_104940_universe":
                False,
            "old_stage05_cartesian_workflow_authorized":
                False,
        },
        "v1073_source": {
            "path":
                str(source_path.resolve()),
            "sha256":
                sha256_file(source_path),
            "focused_source_hits":
                source_hits,
            "merged_semantic_window":
                semantic_window,
            "relevant_function_inventory":
                functions,
        },
        "semantic_classification": {
            "quality_terms_in_merged_window":
                quality_hits_in_merged_window,
            "strategy_authority_terms_in_merged_window":
                strategy_hits_in_merged_window,
            "strategy_neutrality_proven":
                False,
            "reuse_of_104940_adapted_universe_authorized":
                False,
        },
        "stage05_evidence": {
            "json_evidence_file_count":
                len(files),
            "count_evidence_record_count":
                len(count_records),
            "adapted_104940_evidence_count":
                len(adapted_count_evidence),
            "adapted_104940_evidence":
                adapted_count_evidence[:300],
            "referenced_existing_path_count":
                len(referenced_paths),
            "referenced_existing_paths":
                referenced_paths[:500],
            "candidate_persisted_jsonl":
                candidate_persisted_jsonl,
        },
        "execution_state": {
            "binding_authority_promoted":
                False,
            "search_caps_bound":
                False,
            "structure_enumeration":
                False,
            "candidate_generation":
                False,
            "workflow_mutation":
                False,
        },
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "RECONCILE_V1073_ADAPTER_PREDICATES_AND_PERSISTED_104940_UNIVERSE"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1417_BLOCKERS"
        ),
    }

    manifest_path = (
        out_dir
        / "stage05_v1073_adapted_contract_universe_semantics_v1417.json"
    )
    write_json(
        manifest_path,
        manifest,
    )

    result = {
        "artifact_type":
            "signalforge_stage05_v1073_adapted_contract_universe_semantics_result",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            manifest["decision"],
        "v1120_raw_rows":
            RAW_CHAIN_ROWS,
        "v1120_unique_canonical_contracts":
            RAW_CHAIN_ROWS,
        "v1120_duplicate_canonical_contract_ids":
            0,
        "stage05_adapted_contract_count":
            OLD_ADAPTED_CONTRACTS,
        "stage05_contract_count_expression":
            "len(_merged)",
        "raw_to_adapted_reduction":
            RAW_CHAIN_ROWS - OLD_ADAPTED_CONTRACTS,
        "stage05_104940_evidence_count":
            len(adapted_count_evidence),
        "candidate_persisted_jsonl_count":
            len(candidate_persisted_jsonl),
        "quality_term_count_in_merged_window":
            len(quality_hits_in_merged_window),
        "strategy_authority_term_count_in_merged_window":
            len(strategy_hits_in_merged_window),
        "duplicate_rule_should_be_relaxed":
            False,
        "v1120_bind_as_104940_authorized":
            False,
        "strategy_neutrality_proven":
            False,
        "reuse_of_104940_adapted_universe_authorized":
            False,
        "binding_authority_promoted":
            False,
        "search_caps_bound":
            False,
        "structure_enumeration":
            False,
        "candidate_generation":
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
        / "stage05_v1073_adapted_contract_universe_semantics_result_v1417.json"
    )
    write_json(
        result_path,
        result,
    )

    print(
        "--- Stage05 v1073 adapted-contract universe semantics "
        "v1.0.417 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"v1120_raw_rows:                   {RAW_CHAIN_ROWS}")
    print(
        f"v1120_unique_canonical_contracts: "
        f"{RAW_CHAIN_ROWS}"
    )
    print(
        "v1120_duplicate_canonical_contract_ids:0"
    )
    print(
        f"stage05_adapted_contract_count:   "
        f"{OLD_ADAPTED_CONTRACTS}"
    )
    print(
        "stage05_contract_count_expression:"
        "len(_merged)"
    )
    print(
        f"raw_to_adapted_reduction:         "
        f"{RAW_CHAIN_ROWS - OLD_ADAPTED_CONTRACTS}"
    )
    print(
        f"stage05_104940_evidence_count:    "
        f"{len(adapted_count_evidence)}"
    )
    print(
        f"candidate_persisted_jsonl_count:  "
        f"{len(candidate_persisted_jsonl)}"
    )
    print(
        "quality_term_count_in_merged_window:"
        f"{len(quality_hits_in_merged_window)}"
    )
    print(
        "strategy_authority_term_count_in_merged_window:"
        f"{len(strategy_hits_in_merged_window)}"
    )
    print(
        "duplicate_rule_should_be_relaxed: False"
    )
    print(
        "v1120_bind_as_104940_authorized:  False"
    )
    print(
        "strategy_neutrality_proven:       False"
    )
    print(
        "reuse_of_104940_adapted_universe_authorized:False"
    )
    print(
        "binding_authority_promoted:       False"
    )
    print(
        "search_caps_bound:                False"
    )
    print(
        "structure_enumeration:            False"
    )
    print(
        "candidate_generation:             False"
    )
    print(
        "workflow_mutation:                False"
    )
    print(
        f"blocker_count:                     "
        f"{len(blockers)}"
    )

    print()
    print("--- v1073 _merged / _valid_contracts source window ---")
    for rec in semantic_window["lines"]:
        print(
            f"{rec['line']}: {rec['text']}"
        )

    if candidate_persisted_jsonl:
        print()
        print("--- candidate persisted JSONL authorities ---")
        for rec in candidate_persisted_jsonl:
            print(
                f"{rec['path']} :: "
                f"rows={rec['row_count']}"
            )

    print()
    print("--- 104940 Stage05 evidence ---")
    for rec in adapted_count_evidence[:50]:
        print(
            f"{rec['evidence_path']} :: "
            f"{rec['json_path']} = {rec['value']}"
        )

    for blocker in blockers:
        print(
            f"  BLOCKER: {blocker}"
        )

    print(
        f"manifest:                          "
        f"{manifest_path}"
    )
    print(
        f"next_gate:                         "
        f"{result['next_gate']}"
    )
    print(
        f"evidence:                          "
        f"{result_path}"
    )

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
