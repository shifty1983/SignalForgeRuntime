from __future__ import annotations

import argparse
import ast
import datetime as dt
import json
import os
import re
import subprocess
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Iterable


VERSION = "1.0.92"

TARGET_MODULE = "signalforge.backtesting.feature_native_historical_leg_selection_replay"
TARGET_BASENAME = "feature_native_historical_leg_selection_replay.py"
TARGET_BUILDER = "build_feature_native_construction_leg_selection_replay"
TARGET_SUMMARY = "signalforge_feature_native_historical_strategy_leg_selection_summary.json"

SOURCE_ROOTS = (
    Path("src"),
    Path("tools"),
)

TEXT_SUFFIXES = {
    ".py", ".ps1", ".txt", ".md", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg"
}

SEARCH_TERMS = (
    TARGET_MODULE,
    TARGET_BASENAME,
    TARGET_BUILDER,
    TARGET_SUMMARY,
    "--option-rows",
    "--option_rows",
)

OPTION_KEY_NAMES = {
    "option_rows_path",
    "option_rows",
    "option_input",
    "raw_option_input",
    "raw_option_rows",
}


def rel(repo: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(repo.resolve()).as_posix()
    except Exception:
        return str(path)


def safe_read(path: Path, max_bytes: int = 20_000_000) -> str | None:
    try:
        if path.stat().st_size > max_bytes:
            return None
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


def run_git(repo: Path, args: list[str], timeout: int = 20) -> str | None:
    try:
        cp = subprocess.run(
            ["git", *args],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return cp.stdout
    except Exception:
        return None


def contexts(source: str, terms: Iterable[str], radius: int = 3) -> list[dict[str, Any]]:
    lines = source.splitlines()
    out = []
    terms_l = [t.lower() for t in terms]
    for i, line in enumerate(lines):
        low = line.lower()
        matched = [t for t, tl in zip(terms, terms_l) if tl in low]
        if not matched:
            continue
        lo = max(0, i - radius)
        hi = min(len(lines), i + radius + 1)
        out.append(
            {
                "lineno": i + 1,
                "matched_terms": matched,
                "context": [
                    {"lineno": j + 1, "line": lines[j]}
                    for j in range(lo, hi)
                ],
            }
        )
    return out


def expr_text(source: str, node: ast.AST | None) -> str | None:
    if node is None:
        return None
    return ast.get_source_segment(source, node)


def ast_option_lineage(path: Path, source: str) -> dict[str, Any]:
    result: dict[str, Any] = {
        "calls_to_target_builder": [],
        "assignments_to_option_names": [],
        "argparse_option_rows": [],
    }
    try:
        tree = ast.parse(source)
    except Exception as exc:
        result["parse_error"] = f"{type(exc).__name__}: {exc}"
        return result

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            call_name = None
            if isinstance(node.func, ast.Name):
                call_name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                call_name = node.func.attr

            if call_name == TARGET_BUILDER:
                kws = {}
                for kw in node.keywords:
                    if kw.arg:
                        kws[kw.arg] = expr_text(source, kw.value)
                result["calls_to_target_builder"].append(
                    {
                        "lineno": getattr(node, "lineno", None),
                        "call_source": expr_text(source, node),
                        "keywords": kws,
                        "option_rows_expression": next(
                            (
                                kws[name]
                                for name in OPTION_KEY_NAMES
                                if name in kws
                            ),
                            None,
                        ),
                    }
                )

            # argparse add_argument("--option-rows", ...)
            if call_name == "add_argument":
                args = [expr_text(source, a) for a in node.args]
                joined = " ".join(x or "" for x in args)
                if "--option-rows" in joined or "--option_rows" in joined:
                    kws = {
                        kw.arg: expr_text(source, kw.value)
                        for kw in node.keywords
                        if kw.arg
                    }
                    result["argparse_option_rows"].append(
                        {
                            "lineno": getattr(node, "lineno", None),
                            "args": args,
                            "keywords": kws,
                            "source": expr_text(source, node),
                        }
                    )

        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets: list[ast.AST] = []
            value = None
            if isinstance(node, ast.Assign):
                targets = list(node.targets)
                value = node.value
            else:
                targets = [node.target]
                value = node.value

            names = []
            for target in targets:
                if isinstance(target, ast.Name):
                    names.append(target.id)
                elif isinstance(target, ast.Attribute):
                    names.append(target.attr)

            if any(name in OPTION_KEY_NAMES for name in names):
                result["assignments_to_option_names"].append(
                    {
                        "lineno": getattr(node, "lineno", None),
                        "names": names,
                        "value_expression": expr_text(source, value),
                        "source": expr_text(source, node),
                    }
                )

    return result


def source_callers(repo: Path) -> list[dict[str, Any]]:
    rows = []
    for root_rel in SOURCE_ROOTS:
        root = repo / root_rel
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
                continue
            # Exclude this audit from caller ranking.
            if path.name == "run_historical_leg_selection_option_input_lineage_v1092.py":
                continue
            source = safe_read(path)
            if source is None:
                continue
            low = source.lower()
            matched = [term for term in SEARCH_TERMS if term.lower() in low]
            if not matched:
                continue
            rec = {
                "path": rel(repo, path),
                "matched_terms": matched,
                "contexts": contexts(source, matched, radius=4),
            }
            if path.suffix.lower() == ".py":
                rec["ast_lineage"] = ast_option_lineage(path, source)
            rows.append(rec)

    def score(rec: dict[str, Any]) -> tuple[int, str]:
        s = 0
        terms = set(rec["matched_terms"])
        if TARGET_MODULE in terms:
            s += 10
        if TARGET_BASENAME in terms:
            s += 10
        if TARGET_BUILDER in terms:
            s += 8
        if "--option-rows" in terms or "--option_rows" in terms:
            s += 8
        if TARGET_SUMMARY in terms:
            s += 4
        if rec["path"].startswith("tools/"):
            s += 2
        return (-s, rec["path"])

    return sorted(rows, key=score)


def json_find_option_paths(obj: Any, path: tuple[str, ...] = ()) -> Iterable[dict[str, Any]]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            kp = path + (str(k),)
            if str(k) in OPTION_KEY_NAMES and isinstance(v, (str, int, float)):
                yield {"json_path": ".".join(kp), "value": v}
            yield from json_find_option_paths(v, kp)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from json_find_option_paths(v, path + (str(i),))


def artifact_json_lineage(repo: Path) -> list[dict[str, Any]]:
    root = repo / "artifacts"
    if not root.exists():
        return []

    rows = []
    for path in root.rglob("*.json"):
        source = safe_read(path, max_bytes=8_000_000)
        if source is None:
            continue
        low = source.lower()
        if (
            "option_rows_path" not in low
            and TARGET_SUMMARY.lower() not in low
            and TARGET_MODULE.lower() not in low
            and TARGET_BASENAME.lower() not in low
        ):
            continue
        try:
            obj = json.loads(source)
        except Exception:
            continue
        values = list(json_find_option_paths(obj))
        if not values and TARGET_SUMMARY.lower() not in low:
            continue
        rows.append(
            {
                "path": rel(repo, path),
                "bytes": path.stat().st_size,
                "artifact_type": obj.get("artifact_type") if isinstance(obj, dict) else None,
                "adapter_type": obj.get("adapter_type") if isinstance(obj, dict) else None,
                "is_ready": obj.get("is_ready") if isinstance(obj, dict) else None,
                "option_path_values": values,
                "references_target_summary": TARGET_SUMMARY.lower() in low,
                "references_target_module": (
                    TARGET_MODULE.lower() in low or TARGET_BASENAME.lower() in low
                ),
            }
        )
    return rows


def zip_lineage(repo: Path) -> list[dict[str, Any]]:
    root = repo / "artifacts"
    if not root.exists():
        return []

    hits = []
    for zpath in root.rglob("*.zip"):
        try:
            with zipfile.ZipFile(zpath, "r") as z:
                for info in z.infolist():
                    name_low = info.filename.lower()
                    candidate = (
                        TARGET_SUMMARY.lower() in name_low
                        or (
                            "historical" in name_low
                            and "leg" in name_low
                            and "summary" in name_low
                            and name_low.endswith(".json")
                        )
                    )
                    if not candidate:
                        continue
                    if info.file_size > 8_000_000:
                        continue
                    try:
                        raw = z.read(info).decode("utf-8", errors="ignore")
                        obj = json.loads(raw)
                    except Exception:
                        continue
                    values = list(json_find_option_paths(obj))
                    hits.append(
                        {
                            "zip_path": rel(repo, zpath),
                            "member": info.filename,
                            "artifact_type": obj.get("artifact_type") if isinstance(obj, dict) else None,
                            "adapter_type": obj.get("adapter_type") if isinstance(obj, dict) else None,
                            "is_ready": obj.get("is_ready") if isinstance(obj, dict) else None,
                            "option_path_values": values,
                            "inputs": (obj.get("inputs") or {}) if isinstance(obj, dict) else {},
                            "paths": (obj.get("paths") or {}) if isinstance(obj, dict) else {},
                        }
                    )
        except (OSError, zipfile.BadZipFile):
            continue
    return hits


def git_history(repo: Path) -> list[dict[str, Any]]:
    if run_git(repo, ["rev-parse", "--is-inside-work-tree"]) is None:
        return []

    terms = (
        TARGET_BASENAME,
        TARGET_BUILDER,
        "--option-rows",
        TARGET_SUMMARY,
    )
    commits: dict[str, set[str]] = {}

    for term in terms:
        out = run_git(
            repo,
            [
                "log",
                "--all",
                "-S",
                term,
                "--format=%H",
                "--",
                "src",
                "tools",
            ],
            timeout=30,
        )
        if not out:
            continue
        for sha in out.splitlines()[:30]:
            sha = sha.strip()
            if sha:
                commits.setdefault(sha, set()).add(term)

    rows = []
    grep_pattern = (
        "feature_native_historical_leg_selection_replay|"
        "build_feature_native_construction_leg_selection_replay|"
        "--option-rows|"
        "signalforge_feature_native_historical_strategy_leg_selection_summary"
    )
    for sha, matched_terms in list(commits.items())[:40]:
        meta = run_git(
            repo,
            ["show", "-s", "--format=%H%n%ci%n%s", sha],
            timeout=10,
        ) or ""
        grep = run_git(
            repo,
            ["grep", "-n", "-E", grep_pattern, sha, "--", "src", "tools"],
            timeout=20,
        )
        rows.append(
            {
                "commit": sha,
                "matched_search_terms": sorted(matched_terms),
                "metadata": meta.splitlines(),
                "grep_hits": (grep or "").splitlines()[:300],
            }
        )
    return rows


def extract_path_candidates(
    source_rows: list[dict[str, Any]],
    artifact_rows: list[dict[str, Any]],
    zip_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    candidates: dict[str, dict[str, Any]] = {}

    def add(value: Any, provenance: str):
        if not isinstance(value, str) or not value.strip():
            return
        text = value.strip()
        # Only file-like values are useful here.
        if not any(
            ext in text.lower()
            for ext in (".jsonl", ".json", ".parquet", ".csv", ".zst", ".ndjson")
        ):
            return
        rec = candidates.setdefault(
            text,
            {"value": text, "provenance": [], "basename": Path(text).name},
        )
        if provenance not in rec["provenance"]:
            rec["provenance"].append(provenance)

    for rec in artifact_rows:
        for item in rec["option_path_values"]:
            add(item["value"], f"artifact:{rec['path']}:{item['json_path']}")

    for rec in zip_rows:
        for item in rec["option_path_values"]:
            add(
                item["value"],
                f"zip:{rec['zip_path']}::{rec['member']}:{item['json_path']}",
            )

    for rec in source_rows:
        ast_rec = rec.get("ast_lineage") or {}
        for call in ast_rec.get("calls_to_target_builder", []):
            expr = call.get("option_rows_expression")
            if isinstance(expr, str):
                # Literal strings are immediately useful.
                m = re.fullmatch(r"""[rubfRUBF]*["'](.+?)["']""", expr.strip())
                if m:
                    add(m.group(1), f"source:{rec['path']}:line{call['lineno']}")

    return sorted(candidates.values(), key=lambda r: (-len(r["provenance"]), r["value"]))


def producer_hits_for_basenames(repo: Path, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    basenames = sorted({c["basename"] for c in candidates if c.get("basename")})
    if not basenames:
        return []

    rows = []
    for root_rel in SOURCE_ROOTS:
        root = repo / root_rel
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in {".py", ".ps1"}:
                continue
            if path.name == "run_historical_leg_selection_option_input_lineage_v1092.py":
                continue
            source = safe_read(path)
            if source is None:
                continue
            matched = [b for b in basenames if b and b in source]
            if not matched:
                continue

            writer_tokens = (
                "write_jsonl",
                "_write_jsonl",
                "write_text",
                "to_parquet",
                "write_parquet",
                "csv.writer",
                "DictWriter",
                "open(",
            )
            writer_like = any(t in source for t in writer_tokens)
            rows.append(
                {
                    "path": rel(repo, path),
                    "matched_basenames": matched,
                    "writer_like": writer_like,
                    "contexts": contexts(source, matched, radius=5),
                }
            )
    return sorted(rows, key=lambda r: (not r["writer_like"], r["path"]))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    target_path = repo / "src/signalforge/backtesting/feature_native_historical_leg_selection_replay.py"
    if not target_path.is_file():
        raise RuntimeError(f"target historical replay source missing: {target_path}")

    target_source = safe_read(target_path)
    if target_source is None:
        raise RuntimeError(f"could not read target source: {target_path}")
    target_ast = ast_option_lineage(target_path, target_source)

    callers = source_callers(repo)
    artifact_rows = artifact_json_lineage(repo)
    zip_rows = zip_lineage(repo)
    git_rows = git_history(repo)
    path_candidates = extract_path_candidates(callers, artifact_rows, zip_rows)
    producer_hits = producer_hits_for_basenames(repo, path_candidates)

    report = {
        "audit": "signalforge_historical_leg_selection_option_input_lineage_audit_v1_0_92",
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "target": {
            "path": rel(repo, target_path),
            "module": TARGET_MODULE,
            "builder": TARGET_BUILDER,
            "summary_basename": TARGET_SUMMARY,
            "option_input_ast": target_ast,
            "target_contexts": contexts(
                target_source,
                (
                    "option_rows_path",
                    "--option-rows",
                    TARGET_SUMMARY,
                    TARGET_BUILDER,
                ),
                radius=5,
            ),
        },
        "source_callers": callers,
        "artifact_json_lineage": artifact_rows,
        "zip_embedded_historical_summaries": zip_rows,
        "git_history_lineage": git_rows,
        "recovered_option_path_candidates": path_candidates,
        "producer_hits_for_recovered_basenames": producer_hits,
        "conclusion": (
            "RECOVER_EXACT_HISTORICAL_LEG_SELECTION_OPTION_INPUT"
            if path_candidates
            else "SOURCE_CALLER_TRACE_REQUIRED"
        ),
        "recommended_next_action": (
            "Use the highest-evidence recovered option_rows path and its producer "
            "to reproduce the historical option population on the current date; "
            "then rerun historical cardinality before changing core Construction."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"historical_leg_selection_option_input_lineage_v1092_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    out_path = out_dir / "signalforge_historical_leg_selection_option_input_lineage_v1092.json"
    out_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print("--- historical leg-selection option-input lineage audit v1.0.92 ---")
    print(f"target:                         {rel(repo, target_path)}")
    print(f"source caller/reference files:  {len(callers)}")
    print(f"artifact JSON lineage hits:     {len(artifact_rows)}")
    print(f"embedded ZIP summary hits:      {len(zip_rows)}")
    print(f"git-history candidate commits:  {len(git_rows)}")
    print(f"recovered option-path values:   {len(path_candidates)}")
    print(f"producer hits for basenames:    {len(producer_hits)}")
    print("mutation:                       none")
    print()

    print("--- target --option-rows contract ---")
    for row in target_ast.get("argparse_option_rows", []):
        print(f"line {row['lineno']}: {row['source']}")
    for row in target_ast.get("assignments_to_option_names", []):
        print(
            f"line {row['lineno']}: names={row['names']} "
            f"value={row['value_expression']}"
        )
    print()

    print("--- direct source callers / launch references ---")
    for rec in callers[:40]:
        ast_rec = rec.get("ast_lineage") or {}
        direct_calls = ast_rec.get("calls_to_target_builder", [])
        print(
            f"{rec['path']} "
            f"terms={','.join(rec['matched_terms'])} "
            f"direct_builder_calls={len(direct_calls)}"
        )
        for call in direct_calls:
            print(
                f"  line {call['lineno']}: "
                f"option_rows={call.get('option_rows_expression')}"
            )
        for ctx in rec["contexts"][:4]:
            for line in ctx["context"]:
                if any(
                    term.lower() in line["line"].lower()
                    for term in (
                        "--option-rows",
                        TARGET_BASENAME,
                        TARGET_MODULE,
                        TARGET_BUILDER,
                    )
                ):
                    print(f"  line {line['lineno']}: {line['line'].strip()}")
    print()

    print("--- recovered option_rows path candidates ---")
    if path_candidates:
        for rec in path_candidates[:40]:
            print(f"value: {rec['value']}")
            print(f"  basename: {rec['basename']}")
            for prov in rec["provenance"][:10]:
                print(f"  via: {prov}")
    else:
        print("NONE")
    print()

    print("--- embedded historical summaries in ZIPs ---")
    if zip_rows:
        for rec in zip_rows[:30]:
            print(
                f"{rec['zip_path']}::{rec['member']} "
                f"ready={rec['is_ready']} "
                f"artifact_type={rec['artifact_type']}"
            )
            for item in rec["option_path_values"]:
                print(f"  {item['json_path']} = {item['value']}")
    else:
        print("NONE")
    print()

    print("--- artifact metadata lineage ---")
    for rec in artifact_rows[:40]:
        print(
            f"{rec['path']} ready={rec['is_ready']} "
            f"artifact_type={rec['artifact_type']}"
        )
        for item in rec["option_path_values"][:10]:
            print(f"  {item['json_path']} = {item['value']}")
    print()

    print("--- producer hits for recovered option basenames ---")
    if producer_hits:
        for rec in producer_hits[:40]:
            print(
                f"{rec['path']} writer_like={rec['writer_like']} "
                f"basenames={','.join(rec['matched_basenames'])}"
            )
            for ctx in rec["contexts"][:3]:
                for line in ctx["context"]:
                    if any(b in line["line"] for b in rec["matched_basenames"]):
                        print(f"  line {line['lineno']}: {line['line'].strip()}")
    else:
        print("NONE")
    print()

    print("--- git-history lineage ---")
    if git_rows:
        for rec in git_rows[:20]:
            meta = " | ".join(rec["metadata"][:3])
            print(
                f"{rec['commit']} terms={','.join(rec['matched_search_terms'])} "
                f"meta={meta}"
            )
            for hit in rec["grep_hits"][:30]:
                print(f"  {hit}")
    else:
        print("NONE")
    print()

    print(f"conclusion: {report['conclusion']}")
    print(f"full report: {out_path}")
    print(
        "next action: bind the recovered option-input producer contract to a "
        "current-date replay, not directly to the full normalized Stage04 chain."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
