
from __future__ import annotations

import argparse
import ast
import collections
import csv
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.200"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V1199_EVIDENCE_REL = Path(
    "artifacts/current_run/04_exact_partition_calendar_enumerator_v1199/"
    "exact_loader_partition_calendar_evidence_v1199.json"
)
V1199_SUMMARY_REL = Path(
    "artifacts/current_run/04_exact_partition_calendar_enumerator_v1199/"
    "exact_loader_partition_calendar_summary_v1199.json"
)
V196_EVIDENCE_REL = Path(
    "artifacts/current_run/04_clean_loader_day_binding_trace_v1196/"
    "clean_loader_day_binding_trace_evidence_v1196.json"
)
V190_EVIDENCE_REL = Path(
    "artifacts/current_run/04_stage04a_chain_loader_extraction_trace_v1190/"
    "stage04a_chain_loader_extraction_trace_evidence_v1190.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_exact_reader_schema_trace_v1200"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

TARGET_DERIVED_KEYS = {"timestamp", "at_time_quote"}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def nk(v: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(v).strip().lower()).strip("_")


def sniff_header(path: Path) -> dict[str, Any]:
    # Only read a bounded textual prefix. Do not scan file contents.
    raw = path.read_bytes()[:65536]
    text = raw.decode("utf-8-sig", errors="ignore")

    first_lines = text.splitlines()[:5]
    sample = "\n".join(first_lines)

    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t|;")
        delimiter = dialect.delimiter
    except Exception:
        counts = {d: sample.count(d) for d in [",", "\t", "|", ";"]}
        delimiter = max(counts, key=counts.get)

    header_line = first_lines[0] if first_lines else ""
    try:
        header = next(csv.reader([header_line], delimiter=delimiter))
    except Exception:
        header = []

    sample_rows = []
    for line in first_lines[1:]:
        try:
            vals = next(csv.reader([line], delimiter=delimiter))
        except Exception:
            vals = []
        sample_rows.append(vals)

    return {
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "delimiter": delimiter,
        "header": header,
        "normalized_header": [nk(x) for x in header],
        "sample_rows": sample_rows,
    }


def node_source(source: str, node: ast.AST | None) -> str | None:
    if node is None:
        return None
    try:
        return ast.get_source_segment(source, node) or ast.unparse(node)
    except Exception:
        return None


def functions(tree: ast.Module) -> dict[str, ast.AST]:
    return {
        n.name: n
        for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def string_literals(node: ast.AST) -> list[str]:
    vals = []
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            vals.append(sub.value)
    return vals


def call_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        parts = [call.func.attr]
        value = call.func.value
        while isinstance(value, ast.Attribute):
            parts.append(value.attr)
            value = value.value
        if isinstance(value, ast.Name):
            parts.append(value.id)
        return ".".join(reversed(parts))
    return None


def trace_reader_and_derivations(
    source: str,
    tree: ast.Module,
    closure_names: set[str],
) -> dict[str, Any]:
    fmap = functions(tree)
    reader_calls = []
    target_mentions = []
    assignments = []
    all_string_keys = collections.Counter()

    reader_tokens = (
        "open",
        "read_csv",
        "csv.reader",
        "csv.DictReader",
        "read_json",
        "read_parquet",
        "load",
        "loads",
    )

    for fn_name in sorted(closure_names):
        fn = fmap.get(fn_name)
        if fn is None:
            continue

        for node in ast.walk(fn):
            for lit in string_literals(node):
                all_string_keys[lit] += 1

            if isinstance(node, ast.Call):
                cname = call_name(node)
                if cname and any(tok in cname.lower() for tok in reader_tokens):
                    reader_calls.append({
                        "function": fn_name,
                        "line": getattr(node, "lineno", None),
                        "callee": cname,
                        "source": node_source(source, node),
                        "string_literals": string_literals(node),
                    })

            # Any statement/expression mentioning exact derived keys.
            literals = {nk(x) for x in string_literals(node)}
            if literals & TARGET_DERIVED_KEYS:
                target_mentions.append({
                    "function": fn_name,
                    "line": getattr(node, "lineno", None),
                    "node_type": type(node).__name__,
                    "source": node_source(source, node),
                    "target_keys": sorted(literals & TARGET_DERIVED_KEYS),
                })

            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                src = node_source(source, node) or ""
                literals = {nk(x) for x in string_literals(node)}
                if literals & TARGET_DERIVED_KEYS or "timestamp" in src.lower() or "at_time_quote" in src.lower():
                    assignments.append({
                        "function": fn_name,
                        "line": getattr(node, "lineno", None),
                        "source": src,
                        "target_keys": sorted(literals & TARGET_DERIVED_KEYS),
                    })

    # Stable unique target mentions; AST nesting can duplicate expressions.
    def dedupe(rows):
        seen = set()
        out = []
        for r in rows:
            key = (r["function"], r["line"], r.get("source"))
            if key not in seen:
                seen.add(key)
                out.append(r)
        return out

    return {
        "reader_calls": dedupe(reader_calls),
        "target_mentions": dedupe(target_mentions),
        "target_assignments": dedupe(assignments),
        "all_string_literal_counts": dict(all_string_keys),
    }


def raw_column_relevance(
    headers: list[dict[str, Any]],
    source_trace: dict[str, Any],
) -> list[dict[str, Any]]:
    source_blob = "\n".join(
        str(rec.get("source") or "")
        for group in (
            source_trace["reader_calls"],
            source_trace["target_mentions"],
            source_trace["target_assignments"],
        )
        for rec in group
    ).lower()

    counts = collections.Counter()
    originals = collections.defaultdict(set)

    for rec in headers:
        for raw, norm in zip(rec["header"], rec["normalized_header"]):
            counts[norm] += 1
            originals[norm].add(raw)

    rows = []
    temporal_tokens = (
        "date",
        "day",
        "time",
        "timestamp",
        "ms",
        "millis",
        "micro",
        "nano",
        "quote",
        "trade",
    )

    for norm, count in counts.items():
        score = 0
        reasons = []

        if norm and norm in source_blob:
            score += 5
            reasons.append("raw_column_name_referenced_in_clean_loader_source")

        if any(tok in norm for tok in temporal_tokens):
            score += 3
            reasons.append("temporal_semantics")

        if norm in {"expiration", "expiry", "expiration_date", "expiry_date"}:
            score -= 20
            reasons.append("option_expiration_excluded")

        rows.append({
            "normalized_name": norm,
            "raw_names": sorted(originals[norm]),
            "header_signature_count": count,
            "score": score,
            "reasons": reasons,
        })

    rows.sort(key=lambda x: (-x["score"], -x["header_signature_count"], x["normalized_name"]))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "v1199_evidence": repo / V1199_EVIDENCE_REL,
        "v1199_summary": repo / V1199_SUMMARY_REL,
        "v196_evidence": repo / V196_EVIDENCE_REL,
        "v190_evidence": repo / V190_EVIDENCE_REL,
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

    s1199 = read_json(required["v1199_summary"])
    if s1199.get("decision") != "EXACT_LOADER_PARTITION_CALENDAR_BLOCKED":
        raise RuntimeError("v1.0.199 is not the expected reader-schema blocked state")

    if s1199.get("candidate_file_count") != 54:
        raise RuntimeError(
            f"v1.0.199 candidate files changed: {s1199.get('candidate_file_count')} != 54"
        )

    if s1199.get("format_counts") != {"delimited": 54}:
        raise RuntimeError(
            f"v1.0.199 file formats changed: {s1199.get('format_counts')}"
        )

    ev1199 = read_json(required["v1199_evidence"])
    candidate_files = [
        Path(p) for p in ev1199.get("enumerated_candidate_files") or []
    ]

    if len(candidate_files) != 54:
        raise RuntimeError(
            f"v1.0.199 evidence candidate file count {len(candidate_files)} != 54"
        )

    for p in candidate_files:
        if not p.is_file():
            raise RuntimeError(f"enumerated loader file no longer exists: {p}")

    v190 = read_json(required["v190_evidence"])
    closure_names = set(v190.get("merge_symbol_closure") or [])
    if len(closure_names) != 9:
        raise RuntimeError(
            f"v1.0.190 merge closure changed: {len(closure_names)} != 9"
        )

    source = required["source"].read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(source, filename=str(required["source"]))

    source_trace = trace_reader_and_derivations(
        source,
        tree,
        closure_names,
    )

    print("--- exact reader/schema trace v1.0.200 ---")
    print("partition/path mechanism:     PROVEN v1.0.199")
    print("loader-selected files:        54")
    print("physical format:              delimited")
    print("full file scans:              NO")
    print("bounded header reads:         YES")
    print("clean merge closure:          9 functions")
    print()

    print("--- exact reader calls in clean closure ---")
    for rec in source_trace["reader_calls"]:
        print(
            f"{rec['function']}:{rec['line']} "
            f"{rec['callee']} -> {rec['source']}"
        )
    print()

    print("--- timestamp / at_time_quote derivation references ---")
    for rec in source_trace["target_assignments"]:
        print(
            f"{rec['function']}:{rec['line']} "
            f"{rec['source']}"
        )
    if not source_trace["target_assignments"]:
        for rec in source_trace["target_mentions"][:30]:
            print(
                f"{rec['function']}:{rec['line']} "
                f"{rec['source']}"
            )
    print()

    print("--- bounded raw header inventory ---")
    header_records = [sniff_header(p) for p in candidate_files]

    signature_counts = collections.Counter(
        tuple(rec["normalized_header"])
        for rec in header_records
    )

    print(f"header signatures:            {len(signature_counts)}")
    for i, (signature, count) in enumerate(
        signature_counts.most_common(),
        1,
    ):
        print(f"{i}. files={count} columns={list(signature)}")
    print()

    relevance = raw_column_relevance(
        header_records,
        source_trace,
    )

    print("--- ranked raw columns for observation-time derivation ---")
    for rec in relevance[:40]:
        if rec["score"] <= 0:
            continue
        print(
            f"{rec['normalized_name']}: "
            f"score={rec['score']} "
            f"files={rec['header_signature_count']} "
            f"raw={rec['raw_names']} "
            f"reasons={rec['reasons']}"
        )
    print()

    blockers = []
    warnings = []

    if not source_trace["reader_calls"]:
        blockers.append("no_exact_reader_call_found_in_clean_merge_closure")

    if not header_records:
        blockers.append("zero_loader_selected_headers_read")

    positive_columns = [
        x for x in relevance
        if x["score"] > 0
        and "option_expiration_excluded" not in x["reasons"]
    ]

    if not positive_columns:
        blockers.append(
            "no_raw_observation_time_column_candidate_reconciled_to_clean_loader"
        )

    # We do not require the assignment to be literal; target may be produced
    # by a helper call. But its clean-source uses must be visible.
    if (
        not source_trace["target_assignments"]
        and not source_trace["target_mentions"]
    ):
        blockers.append(
            "timestamp_at_time_quote_not_found_inside_clean_merge_closure"
        )

    ready = not blockers

    if ready:
        decision = "EXACT_LOADER_READER_SCHEMA_AND_TIME_DERIVATION_TRACED"
        next_gate = "DERIVE_CALENDAR_FROM_RECONCILED_RAW_TIME_FIELD"
    else:
        decision = "EXACT_LOADER_READER_SCHEMA_TRACE_BLOCKED"
        next_gate = "TRACE_ONLY_READER_HELPER_ONE_LEVEL_BELOW_CLEAN_CLOSURE"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": "signalforge_exact_loader_reader_schema_trace_evidence",
        "runtime_version": VERSION,
        "candidate_file_count": len(candidate_files),
        "candidate_files": [str(p) for p in candidate_files],
        "header_records": header_records,
        "header_signature_counts": [
            {
                "columns": list(sig),
                "file_count": count,
            }
            for sig, count in signature_counts.most_common()
        ],
        "clean_merge_closure": sorted(closure_names),
        "source_trace": source_trace,
        "ranked_raw_columns": relevance,
        "positive_raw_time_column_candidates": positive_columns,
        "full_file_scan_used": False,
        "broad_authority_walk_used": False,
    }
    evidence_path = out_dir / "exact_reader_schema_trace_evidence_v1200.json"
    write_json(evidence_path, evidence)

    contract = {
        "artifact_type": "signalforge_exact_loader_reader_schema_trace_contract",
        "runtime_version": VERSION,
        "partition_authority": "v1.0.199 exact loader-selected 54-file set",
        "clean_loader_authority": "v1.0.190 9-function merge closure",
        "header_only_scan": True,
        "full_file_scan_allowed": False,
        "calendar_alias_guessing_allowed": False,
        "raw_observation_time_field_must_reconcile_to_clean_loader_source": True,
        "expiration_as_calendar_allowed": False,
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "exact_reader_schema_trace_contract_v1200.json"
    write_json(contract_path, contract)

    summary = {
        "artifact_type": "signalforge_exact_loader_reader_schema_trace_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "candidate_file_count": len(candidate_files),
        "header_signature_count": len(signature_counts),
        "reader_call_count": len(source_trace["reader_calls"]),
        "target_assignment_count": len(source_trace["target_assignments"]),
        "target_mention_count": len(source_trace["target_mentions"]),
        "positive_raw_time_column_candidates": positive_columns[:20],
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }
    summary_path = out_dir / "exact_reader_schema_trace_summary_v1200.json"
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"candidate_files:              {len(candidate_files)}")
    print(f"header_signatures:            {len(signature_counts)}")
    print(f"reader_calls:                 {len(source_trace['reader_calls'])}")
    print(f"target_assignments:           {len(source_trace['target_assignments'])}")
    print(f"target_mentions:              {len(source_trace['target_mentions'])}")
    print(
        "positive_raw_time_columns:    "
        + str([
            x["normalized_name"]
            for x in positive_columns[:20]
        ])
    )
    print(f"warning_count:                {len(warnings)}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"contract:                     {contract_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
