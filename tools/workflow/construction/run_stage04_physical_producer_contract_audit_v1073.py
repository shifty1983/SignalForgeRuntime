from __future__ import annotations

import argparse
import ast
import datetime as dt
import json
import re
from pathlib import Path


TARGETS = [
    "tools/workflow/eligibility/run_stage04_feature_native_eligibility_v1065.py",
    "tools/workflow/eligibility/accept_stage04_tracker_v1066.py",
    "tools/workflow/eligibility/accept_stage04_tracker_topology_v1067.py",
    "tools/workflow/eligibility/install_stage04_stream_binding_repair_v1062.py",
    "tools/workflow/eligibility/install_stage04_stream_binding_literal_repair_v1062a.py",
    "tools/workflow/eligibility/install_stage04_normalized_authority_binding_repair_v1062b.py",
    "tools/workflow/eligibility/install_stage04_execution_alias_repair_v1063.py",
    "tools/workflow/eligibility/install_stage04_availability_state_repair_v1064.py",
    "tools/workflow/eligibility/install_stage04_availability_count_repair_v1065.py",
    "tools/workflow/construction/run_stage05_construction_preflight_v1069.py",
]

KEYWORDS = [
    "chain", "zst", "zstd", "jsonl", "parquet", "csv",
    "canonical", "normalized", "authority", "option",
    "candidate", "artifact", "tracker", "decision_date",
    "read_", "load_", "open(", "Path(", "glob(", "rglob(",
]


def rel(repo: Path, path: Path) -> str:
    try:
        return str(path.resolve().relative_to(repo.resolve()))
    except Exception:
        return str(path)


def source_context(source: str, line_no: int, radius: int = 4) -> str:
    lines = source.splitlines()
    i = max(0, line_no - 1)
    lo = max(0, i - radius)
    hi = min(len(lines), i + radius + 1)
    return "\n".join(f"{j+1:05d}: {lines[j]}" for j in range(lo, hi))


def all_function_records(source: str):
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return [], None
    records = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            calls = []
            for n in ast.walk(node):
                if isinstance(n, ast.Call):
                    if isinstance(n.func, ast.Name):
                        calls.append(n.func.id)
                    elif isinstance(n.func, ast.Attribute):
                        calls.append(n.func.attr)
            records.append({
                "name": node.name,
                "lineno": node.lineno,
                "end_lineno": getattr(node, "end_lineno", None),
                "args": [a.arg for a in node.args.args],
                "calls": sorted(set(calls)),
            })
    return records, tree


def string_literals(tree):
    if tree is None:
        return []
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value
            low = text.lower()
            if any(k in low for k in (
                "canonical", "chain", "option", "candidate",
                "artifact", "tracker", ".zst", ".jsonl",
                ".parquet", "normalized"
            )):
                out.append({
                    "lineno": getattr(node, "lineno", None),
                    "value": text[:12000],
                })
    return out


def assignments(tree, source):
    if tree is None:
        return []
    out = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            seg = ast.get_source_segment(source, node)
            if not seg:
                continue
            low = seg.lower()
            if any(k in low for k in (
                "stage04", "stage_04", "chain", "canonical",
                "option", "candidate", "artifact", "tracker",
                "normalized", "authority", ".zst", ".jsonl",
                ".parquet"
            )):
                out.append({
                    "lineno": getattr(node, "lineno", None),
                    "source": seg,
                })
    return out


def imports(tree):
    if tree is None:
        return []
    out = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.append({"type": "import", "module": alias.name, "as": alias.asname})
        elif isinstance(node, ast.ImportFrom):
            out.append({
                "type": "from",
                "module": node.module,
                "level": node.level,
                "names": [{"name": a.name, "as": a.asname} for a in node.names],
            })
    return out


def keyword_hits(source: str):
    lines = source.splitlines()
    hits = []
    for i, line in enumerate(lines, start=1):
        low = line.lower()
        matched = [k for k in KEYWORDS if k.lower() in low]
        if matched:
            hits.append({
                "lineno": i,
                "keywords": matched,
                "line": line,
            })
    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    report = {
        "audit": "signalforge_stage04_physical_producer_contract_audit_v1_0_73",
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "targets": {},
        "mutation": "none",
    }

    for rel_path in TARGETS:
        path = repo / rel_path
        entry = {
            "exists": path.exists(),
            "file": rel_path,
        }
        if not path.exists():
            report["targets"][rel_path] = entry
            continue

        source = path.read_text(encoding="utf-8", errors="ignore")
        funcs, tree = all_function_records(source)
        entry.update({
            "bytes": len(source.encode("utf-8")),
            "functions": funcs,
            "imports": imports(tree),
            "assignments_of_interest": assignments(tree, source),
            "string_literals_of_interest": string_literals(tree),
            "keyword_hits": keyword_hits(source),
        })

        # Add focused contexts around high-value physical producer clues.
        focused = []
        for i, line in enumerate(source.splitlines(), start=1):
            low = line.lower()
            if any(token in low for token in (
                "canonical_chain",
                "read_zst",
                ".zst",
                "normalized_authority",
                "option_contract",
                "candidate_rows",
                "stage04_candidate",
                "stage_04_candidate",
                "decision_date",
            )):
                focused.append({
                    "lineno": i,
                    "context": source_context(source, i, radius=5),
                })
        entry["focused_contexts"] = focused
        report["targets"][rel_path] = entry

    # Inventory likely Stage 04 artifacts and tracker files by filename only.
    artifact_inventory = []
    artifacts_root = repo / "artifacts"
    if artifacts_root.exists():
        for path in artifacts_root.iterdir():
            name = path.name.lower()
            if "stage04" in name or "stage_04" in name or "eligib" in name:
                artifact_inventory.append({
                    "name": path.name,
                    "is_dir": path.is_dir(),
                })
    report["stage04_artifact_top_level_inventory"] = sorted(
        artifact_inventory, key=lambda x: x["name"].lower()
    )

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"stage04_physical_producer_contract_audit_v1073_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    out_path = out_dir / "signalforge_stage04_physical_producer_contract_audit_v1073.json"
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")

    print("--- Stage 04 physical producer contract audit v1.0.73 ---")
    print(f"repository: {repo}")
    print("mutation:   none")
    print()

    for rel_path in TARGETS:
        entry = report["targets"][rel_path]
        print(f"--- {rel_path} ---")
        if not entry["exists"]:
            print("ABSENT")
            print()
            continue
        print(f"functions: {len(entry['functions'])}")
        interesting = [
            f for f in entry["functions"]
            if any(tok in f["name"].lower() for tok in (
                "main", "load", "read", "chain", "candidate",
                "artifact", "tracker", "resolve", "canonical",
                "option", "date"
            ))
        ]
        for f in interesting:
            print(
                f"  {f['name']}({', '.join(f['args'])}) "
                f"line={f['lineno']} calls={','.join(f['calls'][:18])}"
            )

        print("focused contexts:")
        if entry["focused_contexts"]:
            for rec in entry["focused_contexts"][:30]:
                print(rec["context"])
                print("-----")
        else:
            print("  NONE")
        print()

    print("--- Stage 04/eligibility artifact top-level inventory ---")
    for rec in report["stage04_artifact_top_level_inventory"][-80:]:
        print(rec["name"])

    print()
    print(f"full report: {out_path}")
    print(
        "recommended next action: use the v1.0.65 physical input/output contract "
        "to remove Stage 05's dependency on nonexistent Stage 04 helper functions."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
