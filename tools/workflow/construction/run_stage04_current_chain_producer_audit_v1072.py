from __future__ import annotations

import argparse
import ast
import datetime as dt
import json
from pathlib import Path

EXACT = ("read_zst_date_rows", "canonical_chain_rows")
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "node_modules", "data"}


def rel(repo: Path, path: Path) -> str:
    try:
        return str(path.resolve().relative_to(repo.resolve()))
    except Exception:
        return str(path)


def iter_python(repo: Path):
    for root in (repo / "tools", repo / "src"):
        if not root.exists():
            continue
        for path in root.rglob("*.py"):
            lower_parts = {part.lower() for part in path.parts}
            if any(skip.lower() in lower_parts for skip in SKIP_DIRS):
                continue
            yield path


def contexts(source: str, needle: str, radius: int = 12):
    lines = source.splitlines()
    out = []
    for i, line in enumerate(lines):
        if needle in line:
            lo = max(0, i - radius)
            hi = min(len(lines), i + radius + 1)
            out.append({
                "line": i + 1,
                "context": "\n".join(f"{j+1:05d}: {lines[j]}" for j in range(lo, hi)),
            })
    return out


def named_function_source(path: Path, function_name: str):
    if not path.exists():
        return None
    source = path.read_text(encoding="utf-8", errors="ignore")
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            return ast.get_source_segment(source, node)
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    exact_defs = []
    related_defs = []
    text_refs = []
    embedded = []
    stage04_files = []

    for path in iter_python(repo):
        try:
            source = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        if "stage04" in path.name.lower() or "stage_04" in path.name.lower():
            stage04_files.append(rel(repo, path))

        try:
            tree = ast.parse(source)
        except SyntaxError:
            tree = None

        if tree is not None:
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    rec = {
                        "file": rel(repo, path),
                        "name": node.name,
                        "lineno": node.lineno,
                        "args": [a.arg for a in node.args.args],
                    }
                    if node.name in EXACT:
                        exact_defs.append(rec)
                    elif any(token in node.name.lower() for token in ("chain", "zst", "stage04")):
                        related_defs.append(rec)

            for node in ast.walk(tree):
                if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                    continue
                text = node.value
                contains = [name for name in EXACT if f"def {name}" in text]
                if not contains:
                    continue
                rec = {
                    "container_file": rel(repo, path),
                    "container_lineno": getattr(node, "lineno", None),
                    "contains": contains,
                    "length": len(text),
                    "parsed_required_defs": {},
                }
                try:
                    et = ast.parse(text)
                    for fn in ast.walk(et):
                        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name in EXACT:
                            calls = sorted({
                                c.func.id
                                for c in ast.walk(fn)
                                if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
                            })
                            rec["parsed_required_defs"][fn.name] = {
                                "lineno": fn.lineno,
                                "args": [a.arg for a in fn.args.args],
                                "calls": calls,
                                "source": ast.get_source_segment(text, fn),
                            }
                except SyntaxError as exc:
                    rec["parse_error"] = f"{type(exc).__name__}: {exc}"
                embedded.append(rec)

        if any(name in source for name in EXACT):
            text_refs.append({
                "file": rel(repo, path),
                "read_zst_date_rows_count": source.count("read_zst_date_rows"),
                "canonical_chain_rows_count": source.count("canonical_chain_rows"),
            })

    installer = repo / "tools" / "workflow" / "eligibility" / "install_stage04_stream_binding_repair_v1062.py"
    installer_context = {}
    if installer.exists():
        source = installer.read_text(encoding="utf-8", errors="ignore")
        for key in EXACT + ("write_text", "run_stage04"):
            installer_context[key] = contexts(source, key, 16 if key in EXACT else 10)

    v1069 = repo / "tools" / "workflow" / "construction" / "run_stage05_construction_preflight_v1069.py"

    patterns = (
        "accepted stage 04",
        "accepted_stage04",
        "stage04_runner",
        "stage04 runner",
        "current-chain",
        "current_chain",
    )
    contract_refs = []
    for path in iter_python(repo):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        low = text.lower()
        hits = sorted({p for p in patterns if p in low})
        if hits:
            contract_refs.append({"file": rel(repo, path), "patterns": hits})

    report = {
        "audit": "signalforge_stage04_current_chain_producer_audit_v1_0_72",
        "repository": str(repo),
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "required_helpers": list(EXACT),
        "exact_python_function_defs": exact_defs,
        "related_function_defs": related_defs,
        "files_with_required_helper_text": text_refs,
        "embedded_python_with_required_defs": embedded,
        "stage04_named_python_files": sorted(stage04_files),
        "installer_v1062_context": installer_context,
        "stage05_v1069_load_stage04_helpers": named_function_source(v1069, "load_stage04_helpers"),
        "stage05_v1069_worker": named_function_source(v1069, "worker"),
        "producer_contract_reference_files": contract_refs,
        "mutation": "none",
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"stage04_current_chain_producer_audit_v1072_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    out_path = out_dir / "signalforge_stage04_current_chain_producer_audit_v1072.json"
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")

    print("--- Stage 04 current-chain producer audit v1.0.72 ---")
    print(f"repository:                  {repo}")
    print(f"required helpers:            {', '.join(EXACT)}")
    print(f"exact Python function defs:  {len(exact_defs)}")
    print(f"embedded helper code blocks: {len(embedded)}")
    print(f"files with helper-name text: {len(text_refs)}")
    print(f"Stage 04 named Python files: {len(stage04_files)}")
    print(f"producer contract refs:      {len(contract_refs)}")
    print("mutation:                    none")
    print()

    print("--- exact helper definitions ---")
    if exact_defs:
        for rec in exact_defs:
            print(f"{rec['name']}: {rec['file']}:{rec['lineno']}")
    else:
        print("NONE")

    print()
    print("--- embedded required-helper definitions ---")
    if embedded:
        for rec in embedded:
            parsed = ",".join(sorted(rec.get("parsed_required_defs", {}).keys())) or "none"
            print(f"{rec['container_file']}:{rec.get('container_lineno')} contains={','.join(rec['contains'])} parsed={parsed}")
            for name, detail in rec.get("parsed_required_defs", {}).items():
                print(f"  {name} calls: {', '.join(detail['calls']) or '(none)'}")
    else:
        print("NONE")

    print()
    print("--- Stage 04 named Python files ---")
    for name in sorted(stage04_files):
        print(name)

    print()
    print("--- producer-contract reference files ---")
    for rec in contract_refs:
        print(f"{rec['file']}: {', '.join(rec['patterns'])}")

    print()
    print(f"full report: {out_path}")
    print("recommended next action: identify the physical current-chain producer before changing Stage 05.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
