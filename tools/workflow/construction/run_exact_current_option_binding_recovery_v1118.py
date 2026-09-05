from __future__ import annotations

import argparse
import ast
import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.118"
TARGET_DATE = "2026-08-27"

EXACT_PACKAGE_DIRS = (
    "signalforge_current_option_chain_adapter_hotfix_v1_5_23a",
    "signalforge_current_option_chain_adapter_hotfix_v1_5_23b",
)

EXACT_RUNNERS = (
    "install_and_validate_current_option_chain_adapter_v1523a.ps1",
    "install_and_validate_current_option_chain_adapter_v1523b.ps1",
)

INSTALLED_ENGINES = (
    Path("src/signalforge/engines/construction/option_chain_adapter_v1523.py"),
    Path("src/signalforge/engines/construction/option_chain_adapter_v1523a.py"),
)

SEARCH_TOKENS = (
    "OPTION_DATASET_INCREMENTAL_READY_FOR_STATE",
    "20939200",
    "20,939,200",
    "thetadata_option_normalized_authority_v1576",
    "option_dataset_incremental_ready_v1020",
    "incremental_normalization_q3_promotion_v1020",
    "2026-08-27",
    "104940",
    "104,940",
)

TEXT_SUFFIXES = {
    ".json", ".txt", ".md", ".ps1", ".py", ".yaml", ".yml", ".toml",
    ".csv", ".log",
}

SKIP_DIR_NAMES = {
    ".git", ".venv", "__pycache__", "node_modules",
}

MAX_TEXT_BYTES = 25_000_000
MAX_METADATA_FILES = 120_000


def sha256_file(path: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def safe_text(path: Path, max_bytes: int = MAX_TEXT_BYTES) -> str | None:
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


def package_roots(repo: Path) -> list[Path]:
    roots = []
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Temp",
        Path.home() / "Downloads",
        repo,
    ]

    for base in candidates:
        if not base.exists():
            continue
        for name in EXACT_PACKAGE_DIRS:
            direct = base / name
            if direct.is_dir():
                roots.append(direct)

        # Bounded exact-name directory discovery.
        try:
            for p in base.iterdir():
                if p.is_dir() and p.name in EXACT_PACKAGE_DIRS:
                    roots.append(p)
        except OSError:
            pass

    seen = set()
    out = []
    for p in roots:
        try:
            k = str(p.resolve())
        except Exception:
            k = str(p)
        if k in seen:
            continue
        seen.add(k)
        out.append(p)
    return out


def inventory_package(root: Path) -> dict[str, Any]:
    files = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        rec = {
            "path": str(p),
            "relative": p.relative_to(root).as_posix(),
            "size": p.stat().st_size,
            "sha256": sha256_file(p),
        }
        text = safe_text(p, 5_000_000) if p.suffix.lower() in TEXT_SUFFIXES else None
        if text is not None:
            rec["relevant_lines"] = []
            for i, line in enumerate(text.splitlines(), 1):
                low = line.lower()
                if any(k in low for k in (
                    "copy-item", "python", "-m ", "source", "input", "output",
                    "normalized", "option", "theta", "jsonl", "decision-date",
                    "decision_date", "adapter", "install", "validate", "artifact"
                )):
                    rec["relevant_lines"].append({"line": i, "text": line})
        files.append(rec)
    return {
        "root": str(root),
        "files": files,
    }


def extract_string_literals_from_py(path: Path) -> dict[str, Any]:
    out = {
        "path": str(path),
        "exists": path.is_file(),
        "sha256": sha256_file(path) if path.is_file() else None,
        "functions": [],
        "classes": [],
        "relevant_literals": [],
        "relevant_lines": [],
    }
    if not path.is_file():
        return out

    text = safe_text(path, 6_000_000)
    if not text:
        return out

    try:
        tree = ast.parse(text)
    except SyntaxError:
        tree = None

    if tree is not None:
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out["functions"].append({
                    "name": node.name,
                    "args": [a.arg for a in node.args.args],
                })
            elif isinstance(node, ast.ClassDef):
                out["classes"].append(node.name)

        lits = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                s = node.value
                low = s.lower()
                if any(t in low for t in (
                    "option", "theta", "normalized", "jsonl", "decision",
                    "source", "contract", "adapter", "delta", "dte", "expiration"
                )):
                    lits.add(s)
        out["relevant_literals"] = sorted(lits)[:1000]

    for i, line in enumerate(text.splitlines(), 1):
        low = line.lower()
        if any(t in low for t in (
            "option", "theta", "normalized", "jsonl", "decision_date",
            "quote_date", "delta", "dte", "expiration", "source_path",
            "input_path", "output_path"
        )):
            out["relevant_lines"].append({"line": i, "text": line})

    return out


def should_skip(path: Path) -> bool:
    return any(part in SKIP_DIR_NAMES for part in path.parts)


def metadata_roots(repo: Path, pkgs: list[Path]) -> list[Path]:
    roots = [
        repo / "artifacts/current_run",
        repo / "workflow",
        repo / "config",
        repo / "tools/workflow",
        repo / "src/signalforge/engines/construction",
        repo / "data/canonical/signalforge_pipeline/00_qc_source_root",
    ]
    roots.extend(pkgs)
    return [p for p in roots if p.exists()]


def exact_token_metadata_scan(repo: Path, roots: list[Path]) -> list[dict[str, Any]]:
    hits = []
    seen = set()
    inspected = 0

    for root in roots:
        if root.is_file():
            iterator = [root]
        else:
            iterator = root.rglob("*")

        for p in iterator:
            if inspected >= MAX_METADATA_FILES:
                return hits
            if not p.is_file():
                continue
            if should_skip(p):
                continue
            if p.suffix.lower() not in TEXT_SUFFIXES:
                continue
            if p.suffix.lower() in {".jsonl", ".ndjson"}:
                continue
            inspected += 1

            try:
                key = str(p.resolve())
            except Exception:
                key = str(p)
            if key in seen:
                continue
            seen.add(key)

            text = safe_text(p)
            if text is None:
                continue

            found = []
            for token in SEARCH_TOKENS:
                if token.lower() in text.lower():
                    found.append(token)
            if not found:
                continue

            lines = text.splitlines()
            relevant = []
            for i, line in enumerate(lines, 1):
                low = line.lower()
                if any(token.lower() in low for token in found):
                    relevant.append({"line": i, "text": line})

            hits.append({
                "path": str(p),
                "repo_relative": rel(repo, p),
                "size": p.stat().st_size,
                "sha256": sha256_file(p),
                "tokens": found,
                "relevant_lines": relevant[:300],
            })

    return hits


def authority_directory_discovery(repo: Path) -> list[dict[str, Any]]:
    roots = [
        repo / "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized",
        repo / "data/canonical/signalforge_pipeline",
        repo / "artifacts/current_run/00_sources/options",
    ]
    terms = (
        "thetadata", "normalized_authority", "option_normalized", "v1576",
        "options_data", "normalization_q3",
    )

    rows = []
    seen = set()
    for root in roots:
        if not root.exists():
            continue
        count = 0
        for p in root.rglob("*"):
            count += 1
            if count > 250_000:
                break
            low = str(p).lower()
            if not any(t in low for t in terms):
                continue
            try:
                key = str(p.resolve())
            except Exception:
                key = str(p)
            if key in seen:
                continue
            seen.add(key)

            rows.append({
                "path": str(p),
                "repo_relative": rel(repo, p),
                "is_dir": p.is_dir(),
                "is_file": p.is_file(),
                "size": p.stat().st_size if p.is_file() else None,
                "mtime_utc": dt.datetime.fromtimestamp(
                    p.stat().st_mtime, tz=dt.timezone.utc
                ).isoformat(),
            })
    return rows[:5000]


def current_run_option_products(repo: Path) -> list[dict[str, Any]]:
    roots = [
        repo / "artifacts/current_run/00_sources/options",
        repo / "artifacts/current_run/01_state",
        repo / "artifacts/current_run/04_construction",
        repo / "artifacts/current_run/05_construction",
    ]
    rows = []
    for root in roots:
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if not p.is_file():
                continue
            low = p.name.lower()
            if not any(t in low for t in (
                "option", "chain", "contract", "construction"
            )):
                continue
            if p.suffix.lower() not in {".jsonl", ".ndjson", ".json", ".csv", ".parquet"}:
                continue
            rows.append({
                "path": str(p),
                "repo_relative": rel(repo, p),
                "suffix": p.suffix.lower(),
                "size": p.stat().st_size,
                "sha256": sha256_file(p) if p.stat().st_size < 200_000_000 else None,
                "mtime_utc": dt.datetime.fromtimestamp(
                    p.stat().st_mtime, tz=dt.timezone.utc
                ).isoformat(),
            })
    return sorted(rows, key=lambda r: r["mtime_utc"], reverse=True)[:2000]


def bounded_jsonl_edge_probe(path: Path) -> dict[str, Any]:
    """
    Read a few head rows and a bounded tail chunk. This does not scan the file.
    """
    rec = {
        "path": str(path),
        "size": path.stat().st_size,
        "head_rows": [],
        "tail_rows": [],
    }

    try:
        with path.open("r", encoding="utf-8", errors="ignore") as f:
            for _ in range(8):
                line = f.readline()
                if not line:
                    break
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if isinstance(obj, dict):
                    rec["head_rows"].append(obj)
    except OSError as exc:
        rec["error"] = f"{type(exc).__name__}:{exc}"
        return rec

    try:
        size = path.stat().st_size
        with path.open("rb") as f:
            seek = max(0, size - 2_000_000)
            f.seek(seek)
            blob = f.read().decode("utf-8", errors="ignore")
        lines = blob.splitlines()
        for line in lines[-20:]:
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if isinstance(obj, dict):
                rec["tail_rows"].append(obj)
    except OSError:
        pass

    return rec


def probe_relevant_products(products: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for rec in products:
        p = Path(rec["path"])
        if p.suffix.lower() not in {".jsonl", ".ndjson"}:
            continue
        low = p.name.lower()
        if not any(t in low for t in (
            "option", "chain", "contract"
        )):
            continue
        out.append(bounded_jsonl_edge_probe(p))
        if len(out) >= 40:
            break
    return out


def extract_path_like_strings(text: str) -> list[str]:
    # Broad Windows/local path and module/file reference capture.
    patterns = [
        r'[A-Za-z]:\\[^"\r\n]+',
        r'(?i)[A-Za-z0-9_./\\-]+\.(?:jsonl|json|parquet|csv|py|ps1)',
        r'(?i)signalforge\.[A-Za-z0-9_.]+',
    ]
    vals = set()
    for pat in patterns:
        for m in re.finditer(pat, text):
            vals.add(m.group(0).strip())
    return sorted(vals)


def runner_contracts(pkgs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for pkg in pkgs:
        for f in pkg["files"]:
            if Path(f["path"]).name.lower() not in {x.lower() for x in EXACT_RUNNERS}:
                continue
            text = safe_text(Path(f["path"]), 5_000_000) or ""
            out.append({
                "runner": f["path"],
                "sha256": f["sha256"],
                "path_and_module_refs": extract_path_like_strings(text),
                "relevant_lines": f.get("relevant_lines", []),
            })
    return out


def classify(
    token_hits: list[dict[str, Any]],
    dirs: list[dict[str, Any]],
    runner_contract: list[dict[str, Any]],
    products: list[dict[str, Any]],
) -> tuple[str, list[str]]:
    blockers = []

    token_set = set()
    for h in token_hits:
        token_set.update(h["tokens"])

    authority_dirs = [
        d for d in dirs
        if d["is_dir"] and any(t in d["path"].lower() for t in (
            "thetadata", "normalized_authority", "options_data"
        ))
    ]

    if not runner_contract:
        blockers.append("exact_v1523a_v1523b_runner_contract_not_recovered")

    if not authority_dirs and "thetadata_option_normalized_authority_v1576" not in token_set:
        blockers.append("normalized_option_authority_not_physically_located")

    if not products:
        blockers.append("no_current_run_option_products_discovered")

    decision = (
        "EXACT_CURRENT_OPTION_BINDING_EVIDENCE_RECOVERED"
        if not blockers
        else "CURRENT_OPTION_BINDING_EVIDENCE_HAS_GAPS"
    )
    return decision, blockers


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    roots = package_roots(repo)
    packages = [inventory_package(p) for p in roots]
    contracts = runner_contracts(packages)

    engines = [
        extract_string_literals_from_py(repo / p)
        for p in INSTALLED_ENGINES
    ]

    scan_roots = metadata_roots(repo, roots)
    token_hits = exact_token_metadata_scan(repo, scan_roots)
    dirs = authority_directory_discovery(repo)
    products = current_run_option_products(repo)
    probes = probe_relevant_products(products)

    decision, blockers = classify(token_hits, dirs, contracts, products)

    out_dir = repo / "artifacts/current_run/04_exact_current_option_binding_recovery"
    out_dir.mkdir(parents=True, exist_ok=True)

    report = {
        "artifact_type": "signalforge_exact_current_option_binding_recovery",
        "runtime_version": VERSION,
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "decision_date": TARGET_DATE,
        "mutation": "none",
        "correction_to_v1117": (
            "v1.0.117 assumed a workflow-contract location/schema and an authority path. "
            "v1.0.118 makes no such assumption; it derives the current binding from exact "
            "retained v1.5.23a/v1.5.23b constructors, installed adapters, metadata tokens, "
            "authority directory discovery, and current_run products."
        ),
        "exact_package_roots": [str(p) for p in roots],
        "package_inventory": packages,
        "exact_runner_contracts": contracts,
        "installed_adapter_engines": engines,
        "exact_token_metadata_hits": token_hits,
        "authority_directory_candidates": dirs,
        "current_run_option_products": products,
        "bounded_current_run_product_probes": probes,
        "blockers": blockers,
        "blocker_count": len(blockers),
        "is_ready": not blockers,
        "decision": decision,
        "policy": {
            "legacy_v21_snapshot_authorized_for_current_construction": False,
            "strategy_family_eligibility_used": False,
            "construction_enumeration_authorized": False,
            "binding_must_be_derived_from_recovered_constructor": True,
        },
        "next_gate": (
            "BUILD_EXACT_2026_08_27_CURRENT_OPTION_CHAIN_MATERIALIZATION"
            if not blockers
            else "RESOLVE_EXACT_CURRENT_OPTION_BINDING_GAPS"
        ),
    }

    path = out_dir / "exact_current_option_binding_recovery_summary_v1118.json"
    path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print("--- exact current Options binding recovery v1.0.118 ---")
    print(f"retained package roots:       {len(roots)}")
    print(f"exact runner contracts:       {len(contracts)}")
    print(f"installed adapter engines:    {len(engines)}")
    print(f"metadata token hits:          {len(token_hits)}")
    print(f"authority path candidates:    {len(dirs)}")
    print(f"current_run option products:  {len(products)}")
    print(f"bounded JSONL probes:         {len(probes)}")
    print("mutation:                     none")
    print()

    print("--- exact retained constructor contracts ---")
    if contracts:
        for rec in contracts:
            print(f"{rec['runner']} sha256={rec['sha256']}")
            for ref in rec["path_and_module_refs"][:100]:
                print(f"  REF {ref}")
            for line in rec["relevant_lines"][:120]:
                print(f"  {line['line']}: {line['text']}")
    else:
        print("NONE")
    print()

    print("--- exact authority / readiness token hits ---")
    if token_hits:
        for rec in token_hits[:120]:
            print(f"{rec['repo_relative']} :: {rec['tokens']}")
            for line in rec["relevant_lines"][:80]:
                print(f"  {line['line']}: {line['text']}")
    else:
        print("NONE")
    print()

    print("--- authority directory candidates ---")
    for rec in dirs[:200]:
        print(
            f"{'DIR ' if rec['is_dir'] else 'FILE'} "
            f"{rec['repo_relative']} "
            f"mtime={rec['mtime_utc']}"
        )
    if not dirs:
        print("NONE")
    print()

    print("--- current_run option products ---")
    for rec in products[:150]:
        print(
            f"{rec['repo_relative']} size={rec['size']} "
            f"mtime={rec['mtime_utc']}"
        )
    if not products:
        print("NONE")
    print()

    print("--- bounded product edge probes ---")
    for rec in probes:
        print(f"[{rec['path']}] size={rec['size']}")
        for row in rec["head_rows"][:3]:
            print(f"  HEAD {json.dumps(row, sort_keys=True, default=str)[:1200]}")
        for row in rec["tail_rows"][-3:]:
            print(f"  TAIL {json.dumps(row, sort_keys=True, default=str)[:1200]}")
    print()

    print("--- installed adapter engines ---")
    for rec in engines:
        print(f"{rec['path']} exists={rec['exists']} sha256={rec['sha256']}")
        for line in rec["relevant_lines"][:120]:
            print(f"  {line['line']}: {line['text']}")
    print()

    print("--- compact result ---")
    print(f"is_ready:                     {not blockers}")
    print(f"decision:                     {decision}")
    print(f"blocker_count:                 {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {report['next_gate']}")
    print(f"summary:                       {path}")

    if blockers:
        raise RuntimeError(
            "Exact current Options binding recovery blocked: " + ",".join(blockers)
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
