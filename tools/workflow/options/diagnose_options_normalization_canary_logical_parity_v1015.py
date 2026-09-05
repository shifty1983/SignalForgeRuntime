from __future__ import annotations

import argparse
import ast
import hashlib
import json
import sys
from pathlib import Path

VERSION = "1.0.15"
MASK = (1 << 256) - 1

CANARY_DETAIL_REL = Path(
    "artifacts/current_run/00_sources/options/"
    "incremental_normalization_canary_v1014/"
    "signalforge_options_incremental_normalization_canary_v1014_detail.json"
)
V1576C_REL = Path(
    "tools/workflow/options/reconcile_thetadata_conflicting_duplicates_v1576c.py"
)

def load_zstd():
    try:
        import zstandard as zstd
        return zstd
    except Exception as exc:
        raise RuntimeError(
            "Python package 'zstandard' is required in the SignalForge venv."
        ) from exc

def iter_decompressed_lines(path: Path):
    zstd = load_zstd()
    if path.suffix.lower() == ".zst":
        with path.open("rb") as fh:
            dctx = zstd.ZstdDecompressor()
            with dctx.stream_reader(fh) as reader:
                buf = b""
                while True:
                    chunk = reader.read(1024 * 1024)
                    if not chunk:
                        break
                    buf += chunk
                    while True:
                        pos = buf.find(b"\n")
                        if pos < 0:
                            break
                        line = buf[:pos]
                        buf = buf[pos + 1:]
                        if line:
                            yield line
                if buf:
                    yield buf
    else:
        with path.open("rb") as fh:
            for line in fh:
                line = line.rstrip(b"\r\n")
                if line:
                    yield line

def sha256_file(path: Path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def logical_fingerprint(path: Path):
    raw_h = hashlib.sha256()
    canon_ordered_h = hashlib.sha256()
    count = 0
    canon_sum = 0
    canon_xor = 0
    parse_failures = 0
    first_parse_failure = None

    for line in iter_decompressed_lines(path):
        count += 1
        raw_h.update(line)
        raw_h.update(b"\n")
        try:
            obj = json.loads(line)
            canon = json.dumps(
                obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True
            ).encode("utf-8")
        except Exception as exc:
            parse_failures += 1
            if first_parse_failure is None:
                first_parse_failure = f"{type(exc).__name__}: {exc}"
            canon = line

        canon_ordered_h.update(canon)
        canon_ordered_h.update(b"\n")
        d = hashlib.sha256(canon).digest()
        n = int.from_bytes(d, "big")
        canon_sum = (canon_sum + n) & MASK
        canon_xor ^= n

    return {
        "row_count": count,
        "parse_failures": parse_failures,
        "first_parse_failure": first_parse_failure,
        "decompressed_ordered_sha256": raw_h.hexdigest(),
        "canonical_ordered_sha256": canon_ordered_h.hexdigest(),
        "canonical_multiset_sum256": f"{canon_sum:064x}",
        "canonical_multiset_xor256": f"{canon_xor:064x}",
    }

def inspect_v1576c(repo: Path):
    path = repo / V1576C_REL
    if not path.exists():
        return {"exists": False, "relative_path": str(V1576C_REL)}
    src = path.read_text(encoding="utf-8-sig")
    tree = ast.parse(src)
    funcs = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs.append({
                "name": node.name,
                "line_start": node.lineno,
                "line_end": getattr(node, "end_lineno", node.lineno),
                "args": [a.arg for a in node.args.args],
            })
    return {
        "exists": True,
        "relative_path": str(V1576C_REL),
        "sha256": sha256_file(path),
        "functions": funcs,
    }

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    a = ap.parse_args()
    repo = Path(a.repository_root).resolve()

    detail_path = repo / CANARY_DETAIL_REL

    print("\n--- Options normalization canary logical parity v1.0.15 ---", flush=True)
    print(f"repository root:      {repo}", flush=True)
    print(f"v1.0.14 detail:       {detail_path}", flush=True)
    print("authority mutation:   NONE", flush=True)
    print("comparison policy:    compressed + decompressed + canonical row multiset", flush=True)

    blockers = []
    if not detail_path.exists():
        blockers.append(f"missing_v1014_detail:{detail_path}")
        detail = {}
    else:
        detail = json.loads(detail_path.read_text(encoding="utf-8-sig"))

    pairs = detail.get("comparisons") or []
    if not pairs:
        blockers.append("v1014_has_no_comparison_pairs")

    results = []
    for i, pair in enumerate(pairs, 1):
        staged_s = pair.get("staged")
        certified_s = pair.get("certified")
        print(f"\n[{i}/{len(pairs)}] logical comparison", flush=True)
        print(f"  staged:     {staged_s}", flush=True)
        print(f"  certified:  {certified_s}", flush=True)

        if not staged_s or not certified_s:
            results.append({
                "index": i,
                "status": "unresolved_pair",
                "pair": pair,
            })
            blockers.append(f"unresolved_pair:{i}")
            continue

        staged = Path(staged_s)
        certified = Path(certified_s)
        if not staged.exists() or not certified.exists():
            results.append({
                "index": i,
                "status": "missing_file",
                "staged_exists": staged.exists(),
                "certified_exists": certified.exists(),
            })
            blockers.append(f"missing_comparison_file:{i}")
            continue

        print("  fingerprinting staged...", flush=True)
        sf = logical_fingerprint(staged)
        print(f"    rows: {sf['row_count']:,}", flush=True)

        print("  fingerprinting certified...", flush=True)
        cf = logical_fingerprint(certified)
        print(f"    rows: {cf['row_count']:,}", flush=True)

        compressed_match = sha256_file(staged) == sha256_file(certified)
        decompressed_ordered_match = (
            sf["decompressed_ordered_sha256"] ==
            cf["decompressed_ordered_sha256"]
        )
        canonical_ordered_match = (
            sf["canonical_ordered_sha256"] ==
            cf["canonical_ordered_sha256"]
        )
        canonical_multiset_match = (
            sf["row_count"] == cf["row_count"] and
            sf["parse_failures"] == 0 and
            cf["parse_failures"] == 0 and
            sf["canonical_multiset_sum256"] == cf["canonical_multiset_sum256"] and
            sf["canonical_multiset_xor256"] == cf["canonical_multiset_xor256"]
        )

        if compressed_match:
            classification = "PHYSICAL_SHA_MATCH"
        elif decompressed_ordered_match:
            classification = "COMPRESSED_BYTES_DIFFER_LOGICAL_BYTES_IDENTICAL"
        elif canonical_ordered_match:
            classification = "SERIALIZATION_DIFF_CANONICAL_ORDER_IDENTICAL"
        elif canonical_multiset_match:
            classification = "ROW_ORDER_DIFF_CANONICAL_MULTISET_IDENTICAL"
        else:
            classification = "LOGICAL_CONTENT_MISMATCH"

        print(f"  classification: {classification}", flush=True)

        results.append({
            "index": i,
            "staged": str(staged),
            "certified": str(certified),
            "compressed_sha_match": compressed_match,
            "decompressed_ordered_match": decompressed_ordered_match,
            "canonical_ordered_match": canonical_ordered_match,
            "canonical_multiset_match": canonical_multiset_match,
            "classification": classification,
            "staged_fingerprint": sf,
            "certified_fingerprint": cf,
        })

    logical_match_count = sum(
        1 for r in results
        if r.get("classification") in {
            "PHYSICAL_SHA_MATCH",
            "COMPRESSED_BYTES_DIFFER_LOGICAL_BYTES_IDENTICAL",
            "SERIALIZATION_DIFF_CANONICAL_ORDER_IDENTICAL",
            "ROW_ORDER_DIFF_CANONICAL_MULTISET_IDENTICAL",
        }
    )
    logical_mismatch_count = sum(
        1 for r in results
        if r.get("classification") == "LOGICAL_CONTENT_MISMATCH"
    )

    v1576c = inspect_v1576c(repo)

    if logical_mismatch_count:
        blockers.append(f"logical_content_mismatch_count:{logical_mismatch_count}")

    ready = (
        not blockers and
        len(results) == len(pairs) and
        logical_match_count == len(results)
    )

    out_dir = (
        repo / "artifacts/current_run/00_sources/options/"
        "normalization_canary_logical_parity_v1015"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "signalforge_options_normalization_canary_logical_parity_v1015_summary.json"
    detail_out = out_dir / "signalforge_options_normalization_canary_logical_parity_v1015_detail.json"

    out_detail = {
        "artifact_type": "signalforge_options_normalization_canary_logical_parity_detail",
        "version": VERSION,
        "pair_results": results,
        "v1576c_interface": v1576c,
    }
    detail_out.write_text(
        json.dumps(out_detail, indent=2, sort_keys=True),
        encoding="utf-8"
    )

    if ready:
        decision = "INCREMENTAL_NORMALIZATION_LOGICAL_PARITY_READY"
        next_gate = "BUILD_BOUNDED_2026Q3_INCREMENTAL_APPLY"
    else:
        decision = "INCREMENTAL_NORMALIZATION_LOGICAL_PARITY_BLOCKED"
        next_gate = (
            "ATTRIBUTE_ONLY_LOGICAL_MISMATCH_TO_V1576C_OR_V1576D"
            if logical_mismatch_count
            else
            "REPAIR_ONLY_REPORTED_PARITY_BLOCKER"
        )

    summary = {
        "artifact_type": "signalforge_options_normalization_canary_logical_parity",
        "version": VERSION,
        "is_ready": ready,
        "pair_count": len(results),
        "logical_match_count": logical_match_count,
        "logical_mismatch_count": logical_mismatch_count,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "authority_mutation": "NONE",
        "decision": decision,
        "next_gate": next_gate,
        "detail": str(detail_out),
    }
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8"
    )

    print("\n--- logical parity compact ---", flush=True)
    print(f"comparison pairs:        {len(results)}", flush=True)
    print(f"logical matches:         {logical_match_count} / {len(results)}", flush=True)
    print(f"logical mismatches:      {logical_mismatch_count}", flush=True)
    print(f"blocker count:           {len(blockers)}", flush=True)
    print("authority mutation:      NONE", flush=True)
    print(f"decision:                {decision}", flush=True)
    print(f"summary:                 {summary_path}", flush=True)
    print(f"detail:                  {detail_out}", flush=True)
    print(f"next gate:               {next_gate}", flush=True)

    if blockers:
        print("\n--- blockers ---", flush=True)
        for b in blockers:
            print(f"- {b}", flush=True)

    if v1576c.get("exists"):
        print("\n--- v1.5.76c interface held for mismatch attribution ---", flush=True)
        for f in v1576c["functions"]:
            if any(k in f["name"].lower() for k in ("conflict","reconcil","rebuild","write","load","key")):
                print(
                    f"  {f['name']}({', '.join(f['args'])}) "
                    f"lines {f['line_start']}-{f['line_end']}",
                    flush=True
                )

    return 0 if ready else 2

if __name__ == "__main__":
    raise SystemExit(main())
