
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.418"

V1417_REL = Path(
    "artifacts/current_run/"
    "06_stage05_v1073_adapted_contract_universe_semantics_v1417/"
    "stage05_v1073_adapted_contract_universe_semantics_result_v1417.json"
)
PREFLIGHT_SUMMARY_REL = Path(
    "artifacts/current_run/05_construction/preflight/"
    "construction_preflight_summary.json"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "06_stage05_104940_reduction_predicate_reconciliation_v1418"
)

RAW_CHAIN_ROWS = 168416
ADAPTED_CONTRACTS = 104940
REDUCTION = RAW_CHAIN_ROWS - ADAPTED_CONTRACTS

PRIMARY_SOURCE_NAMES = (
    "run_stage05_construction_preflight_v1073.py",
    "run_stage05_construction_preflight_v1072.py",
    "run_stage05_construction_preflight_v1071.py",
    "build_stage05_construction_preflight_v1070.py",
    "install_stage05_chain_adapter_semantics_repair_v1073.py",
    "install_stage05_accepted_chain_consumer_repair_v1072.py",
)

FOCUS_TERMS = (
    "adapted_option_contract_count",
    "_valid_contracts",
    "valid_contracts",
    "contract_count",
    "canonical_chain_rows",
    "require_unique_contracts",
    "filter",
    "eligible",
    "valid",
)

STRATEGY_AUTHORITY_TERMS = (
    "strategy_family_eligibility",
    "strategy_family_bias",
    "allowed_family_ids",
    "candidate_strategies",
    "eligible_strategy",
    "strategy_eligibility",
    "select_strategy_family",
    "strategy_family_selector",
)

CONTRACT_QUALITY_TERMS = (
    "bid", "ask", "spread", "mid", "mark", "quote", "volume",
    "open_interest", "oi", "iv", "implied_vol", "delta", "gamma",
    "theta", "vega", "strike", "expiration", "dte", "right",
    "finite", "nan", "positive", "zero", "missing", "duplicate", "unique",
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


def context(lines: list[str], line_number: int, radius: int = 10):
    start = max(1, line_number - radius)
    end = min(len(lines), line_number + radius)
    return [
        {"line": i, "text": lines[i - 1].rstrip()}
        for i in range(start, end + 1)
    ]


def discover_sources(repo: Path) -> list[Path]:
    root = repo / "tools" / "workflow" / "construction"
    found = []
    for name in PRIMARY_SOURCE_NAMES:
        path = root / name
        if path.is_file():
            found.append(path)

    for path in sorted(root.glob("*stage05*preflight*.py")):
        if path not in found:
            found.append(path)

    return found


def focused_hits(path: Path):
    text = path.read_text(encoding="utf-8-sig", errors="strict")
    lines = text.splitlines()
    hits = []

    for line_number, line in enumerate(lines, 1):
        low = line.lower()
        matched = [term for term in FOCUS_TERMS if term.lower() in low]
        if matched:
            hits.append({
                "path": str(path.resolve()),
                "line": line_number,
                "matched_terms": matched,
                "text": line.rstrip(),
                "context": context(lines, line_number, 12),
            })
    return hits


def function_inventory(path: Path):
    text = path.read_text(encoding="utf-8-sig", errors="strict")
    lines = text.splitlines()
    tree = ast.parse(text, filename=str(path))
    out = []

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue

        start = node.lineno
        end = getattr(node, "end_lineno", start)
        body = "\n".join(lines[start - 1:end])
        low = body.lower()

        relevant = (
            "adapted_option_contract_count" in low
            or "valid_contract" in low
            or "canonical_chain_rows" in low
            or "contract_count" in low
        )
        if not relevant:
            continue

        out.append({
            "path": str(path.resolve()),
            "name": node.name,
            "start_line": start,
            "end_line": end,
            "contains_adapted_option_contract_count":
                "adapted_option_contract_count" in low,
            "contains_valid_contract":
                "valid_contract" in low,
            "contains_canonical_chain_rows":
                "canonical_chain_rows" in low,
            "contains_contract_count":
                "contract_count" in low,
            "strategy_authority_terms": sorted({
                term for term in STRATEGY_AUTHORITY_TERMS if term in low
            }),
            "contract_quality_terms": sorted({
                term for term in CONTRACT_QUALITY_TERMS if term in low
            }),
        })

    return sorted(out, key=lambda rec: (rec["path"], rec["start_line"]))


def extract_summary_semantics(summary: dict[str, Any]):
    interesting = {}

    def walk(obj: Any, path: tuple[str, ...] = ()):
        if isinstance(obj, dict):
            for key, value in obj.items():
                next_path = path + (str(key),)
                key_low = str(key).lower()
                if any(term in key_low for term in (
                    "contract", "valid", "adapt", "chain",
                    "filter", "skip", "reject", "strategy",
                )):
                    interesting[".".join(next_path)] = value
                walk(value, next_path)
        elif isinstance(obj, list):
            for idx, value in enumerate(obj):
                walk(value, path + (str(idx),))

    walk(summary)
    return interesting


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    v1417_path = repo / V1417_REL
    summary_path = repo / PREFLIGHT_SUMMARY_REL

    for label, path in (
        ("v1417 result", v1417_path),
        ("Stage05 preflight summary", summary_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1417 = read_json(v1417_path)
    summary = read_json(summary_path)

    blockers = []

    if v1417.get("is_ready") is not True:
        blockers.append("v1417_not_ready")
    if v1417.get("decision") != (
        "STAGE05_V1073_168416_RAW_TO_104940_ADAPTED_BOUNDARY_ATTRIBUTED"
    ):
        blockers.append("v1417_decision_mismatch")
    if v1417.get("v1120_raw_rows") != RAW_CHAIN_ROWS:
        blockers.append("v1417_raw_rows_not_168416")
    if v1417.get("stage05_adapted_contract_count") != ADAPTED_CONTRACTS:
        blockers.append("v1417_adapted_contract_count_not_104940")
    if v1417.get("v1120_bind_as_104940_authorized") is not False:
        blockers.append("v1417_v1120_104940_binding_unexpectedly_authorized")

    if blockers:
        raise RuntimeError("v1418 preflight blocked: " + "; ".join(blockers))

    sources = discover_sources(repo)
    if not sources:
        raise RuntimeError("no Stage05 preflight sources found")

    source_hits = []
    functions = []

    for path in sources:
        source_hits.extend(focused_hits(path))
        functions.extend(function_inventory(path))

    adapted_hits = [
        rec for rec in source_hits
        if "adapted_option_contract_count" in rec["text"].lower()
    ]
    valid_hits = [
        rec for rec in source_hits
        if "valid_contract" in rec["text"].lower()
    ]
    owners = [
        rec for rec in functions
        if rec["contains_adapted_option_contract_count"]
    ]

    strategy_hits = []
    quality_hits = []

    for rec in adapted_hits + valid_hits:
        ctx_text = "\n".join(x["text"] for x in rec["context"]).lower()

        s_terms = sorted({
            term for term in STRATEGY_AUTHORITY_TERMS if term in ctx_text
        })
        q_terms = sorted({
            term for term in CONTRACT_QUALITY_TERMS if term in ctx_text
        })

        if s_terms:
            strategy_hits.append({
                "path": rec["path"],
                "line": rec["line"],
                "matched_terms": s_terms,
                "focus_text": rec["text"],
            })
        if q_terms:
            quality_hits.append({
                "path": rec["path"],
                "line": rec["line"],
                "matched_terms": q_terms,
                "focus_text": rec["text"],
            })

    summary_fields = extract_summary_semantics(summary)

    blockers = []
    if not adapted_hits:
        blockers.append("adapted_option_contract_count_source_assignment_not_found")
    if not owners:
        blockers.append("adapted_option_contract_count_owning_function_not_found")

    ready = not blockers

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest = {
        "artifact_type":
            "signalforge_stage05_104940_reduction_predicate_reconciliation",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "STAGE05_104940_REDUCTION_OWNER_AND_PREDICATE_CONTEXT_RECONCILED"
            if ready
            else "STAGE05_104940_REDUCTION_PREDICATE_RECONCILIATION_BLOCKED"
        ),
        "known_counts": {
            "raw_v1120_contracts": RAW_CHAIN_ROWS,
            "adapted_stage05_contracts": ADAPTED_CONTRACTS,
            "reduction": REDUCTION,
        },
        "source_inventory": [
            {
                "path": str(path.resolve()),
                "sha256": sha256_file(path),
                "size_bytes": path.stat().st_size,
            }
            for path in sources
        ],
        "adapted_count_source_hits": adapted_hits,
        "valid_contract_source_hits": valid_hits,
        "owning_functions": owners,
        "relevant_function_inventory": functions,
        "stage05_preflight_summary_contract_fields": summary_fields,
        "semantic_classification": {
            "strategy_authority_context_hit_count": len(strategy_hits),
            "strategy_authority_context_hits": strategy_hits,
            "contract_quality_context_hit_count": len(quality_hits),
            "contract_quality_context_hits": quality_hits,
            "strategy_neutrality_proven": False,
            "reducer_predicate_reuse_authorized": False,
        },
        "interpretation": {
            "v1073_chain_adapter_performs_104940_reduction": False,
            "104940_reduction_occurs_downstream_of_chain_adapter": True,
            "duplicate_rule_should_be_relaxed": False,
            "raw_v1120_contracts_should_be_forced_to_104940": False,
        },
        "execution_state": {
            "contract_universe_binding_promoted": False,
            "search_caps_bound": False,
            "structure_enumeration": False,
            "candidate_generation": False,
            "workflow_mutation": False,
        },
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "REPRODUCE_AND_CLASSIFY_STAGE05_104940_REDUCTION_PREDICATE"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1418_BLOCKERS"
        ),
    }

    manifest_path = (
        out_dir
        / "stage05_104940_reduction_predicate_reconciliation_v1418.json"
    )
    write_json(manifest_path, manifest)

    result = {
        "artifact_type":
            "signalforge_stage05_104940_reduction_predicate_reconciliation_result",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": manifest["decision"],
        "raw_v1120_contracts": RAW_CHAIN_ROWS,
        "adapted_stage05_contracts": ADAPTED_CONTRACTS,
        "reduction": REDUCTION,
        "source_file_count": len(sources),
        "adapted_count_source_hit_count": len(adapted_hits),
        "valid_contract_source_hit_count": len(valid_hits),
        "adapted_count_owning_function_count": len(owners),
        "strategy_authority_context_hit_count": len(strategy_hits),
        "contract_quality_context_hit_count": len(quality_hits),
        "v1073_chain_adapter_performs_104940_reduction": False,
        "104940_reduction_occurs_downstream_of_chain_adapter": True,
        "strategy_neutrality_proven": False,
        "reducer_predicate_reuse_authorized": False,
        "contract_universe_binding_promoted": False,
        "search_caps_bound": False,
        "structure_enumeration": False,
        "candidate_generation": False,
        "workflow_mutation": False,
        "manifest": str(manifest_path),
        "manifest_sha256": sha256_file(manifest_path),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": manifest["next_gate"],
    }

    result_path = (
        out_dir
        / "stage05_104940_reduction_predicate_reconciliation_result_v1418.json"
    )
    write_json(result_path, result)

    print("--- Stage05 104,940 reduction predicate reconciliation v1.0.418 ---")
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"raw_v1120_contracts:              {RAW_CHAIN_ROWS}")
    print(f"adapted_stage05_contracts:        {ADAPTED_CONTRACTS}")
    print(f"reduction:                        {REDUCTION}")
    print(f"source_file_count:                {len(sources)}")
    print(f"adapted_count_source_hit_count:   {len(adapted_hits)}")
    print(f"valid_contract_source_hit_count:  {len(valid_hits)}")
    print(f"adapted_count_owning_function_count:{len(owners)}")
    print(f"strategy_authority_context_hit_count:{len(strategy_hits)}")
    print(f"contract_quality_context_hit_count:{len(quality_hits)}")
    print("v1073_chain_adapter_performs_104940_reduction:False")
    print("104940_reduction_occurs_downstream_of_chain_adapter:True")
    print("strategy_neutrality_proven:       False")
    print("reducer_predicate_reuse_authorized:False")
    print("contract_universe_binding_promoted:False")
    print("search_caps_bound:                False")
    print("structure_enumeration:            False")
    print("candidate_generation:             False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    print()
    print("--- adapted_option_contract_count source contexts ---")
    for rec in adapted_hits:
        print(f"\n{rec['path']}:{rec['line']} :: {rec['text']}")
        for ctx in rec["context"]:
            marker = ">>" if ctx["line"] == rec["line"] else "  "
            print(f"{marker} {ctx['line']}: {ctx['text']}")

    print()
    print("--- valid-contract source contexts ---")
    for rec in valid_hits[:40]:
        print(f"\n{rec['path']}:{rec['line']} :: {rec['text']}")
        for ctx in rec["context"]:
            marker = ">>" if ctx["line"] == rec["line"] else "  "
            print(f"{marker} {ctx['line']}: {ctx['text']}")

    print()
    print("--- adapted-count owning functions ---")
    for rec in owners:
        print(
            f"{rec['path']} :: {rec['name']} "
            f"lines={rec['start_line']}-{rec['end_line']} "
            f"strategy_terms={rec['strategy_authority_terms']} "
            f"quality_terms={rec['contract_quality_terms']}"
        )

    print()
    print("--- Stage05 preflight summary contract-related fields ---")
    for key, value in sorted(summary_fields.items()):
        rendered = json.dumps(value, sort_keys=True, default=str)
        if len(rendered) > 1000:
            rendered = rendered[:1000] + "..."
        print(f"{key} = {rendered}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"manifest:                          {manifest_path}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
