from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

VERSION = "1.0.16"
MASK = (1 << 256) - 1

NORM_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/"
    "options_data/thetadata_option_normalized_authority_v1576"
)
CANARY_STAGE_REL = Path(
    "artifacts/current_run/00_sources/options/"
    "incremental_normalization_canary_v1014/staging"
)

def zstd_module():
    try:
        import zstandard as zstd
        return zstd
    except Exception as exc:
        raise RuntimeError("zstandard package is required in the SignalForge venv") from exc

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def iter_lines(path: Path):
    if path.suffix.lower() == ".zst":
        zstd = zstd_module()
        with path.open("rb") as fh:
            with zstd.ZstdDecompressor().stream_reader(fh) as reader:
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
        with path.open("rb") as f:
            for line in f:
                line = line.rstrip(b"\r\n")
                if line:
                    yield line

def logical_fingerprint(path: Path):
    decompressed_ordered = hashlib.sha256()
    canonical_ordered = hashlib.sha256()
    count = 0
    parse_failures = 0
    sum256 = 0
    xor256 = 0

    for line in iter_lines(path):
        count += 1
        decompressed_ordered.update(line)
        decompressed_ordered.update(b"\n")

        try:
            obj = json.loads(line)
            canon = json.dumps(
                obj,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
            ).encode("utf-8")
        except Exception:
            parse_failures += 1
            canon = line

        canonical_ordered.update(canon)
        canonical_ordered.update(b"\n")

        n = int.from_bytes(hashlib.sha256(canon).digest(), "big")
        sum256 = (sum256 + n) & MASK
        xor256 ^= n

    return {
        "row_count": count,
        "parse_failures": parse_failures,
        "decompressed_ordered_sha256": decompressed_ordered.hexdigest(),
        "canonical_ordered_sha256": canonical_ordered.hexdigest(),
        "canonical_multiset_sum256": f"{sum256:064x}",
        "canonical_multiset_xor256": f"{xor256:064x}",
    }

def resolve_certified(norm_root: Path, stage_root: Path, staged: Path):
    rel = staged.relative_to(stage_root)

    # The frozen v1.5.76b process_ledger staging layout mirrors the normalized
    # authority categories. Prefer the exact same relative path under authority.
    exact = norm_root / rel
    if exact.exists():
        return exact, "exact_relative_path"

    # Conservative fallback: category + stream + symbol/year/quarter tail.
    # Never use basename alone because q=2.ndjson.zst is intentionally repeated.
    parts = rel.parts
    if len(parts) >= 5:
        tail = Path(*parts[-5:])
        matches = [p for p in norm_root.rglob(parts[-1]) if str(p).endswith(str(tail))]
        if len(matches) == 1:
            return matches[0], "unique_relative_tail"

    return None, "unresolved"

def classify(sf, cf, compressed_match):
    decompressed_ordered_match = (
        sf["decompressed_ordered_sha256"] ==
        cf["decompressed_ordered_sha256"]
    )
    canonical_ordered_match = (
        sf["canonical_ordered_sha256"] ==
        cf["canonical_ordered_sha256"]
    )
    canonical_multiset_match = (
        sf["row_count"] == cf["row_count"]
        and sf["parse_failures"] == 0
        and cf["parse_failures"] == 0
        and sf["canonical_multiset_sum256"] == cf["canonical_multiset_sum256"]
        and sf["canonical_multiset_xor256"] == cf["canonical_multiset_xor256"]
    )

    if compressed_match:
        label = "PHYSICAL_SHA_MATCH"
    elif decompressed_ordered_match:
        label = "COMPRESSED_BYTES_DIFFER_LOGICAL_BYTES_IDENTICAL"
    elif canonical_ordered_match:
        label = "SERIALIZATION_DIFF_CANONICAL_ORDER_IDENTICAL"
    elif canonical_multiset_match:
        label = "ROW_ORDER_DIFF_CANONICAL_MULTISET_IDENTICAL"
    else:
        label = "LOGICAL_CONTENT_MISMATCH"

    return {
        "classification": label,
        "decompressed_ordered_match": decompressed_ordered_match,
        "canonical_ordered_match": canonical_ordered_match,
        "canonical_multiset_match": canonical_multiset_match,
    }

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    a = ap.parse_args()

    repo = Path(a.repository_root).resolve()
    norm_root = repo / NORM_REL
    stage_root = repo / CANARY_STAGE_REL

    print("\n--- Options normalization canary logical parity v1.0.16 ---", flush=True)
    print(f"repository root:      {repo}", flush=True)
    print(f"staging root:         {stage_root}", flush=True)
    print(f"certified root:       {norm_root}", flush=True)
    print("authority mutation:   NONE", flush=True)
    print("repair:               exact relative-path pairing; basename matching disabled", flush=True)

    blockers = []
    if not stage_root.exists():
        blockers.append(f"missing_stage_root:{stage_root}")
    if not norm_root.exists():
        blockers.append(f"missing_normalized_root:{norm_root}")

    staged_files = []
    if not blockers:
        staged_files = sorted(
            p for p in stage_root.rglob("*")
            if p.is_file() and p.suffix.lower() in {".zst", ".ndjson"}
        )

    if len(staged_files) != 4:
        blockers.append(f"staged_payload_count:{len(staged_files)}:expected=4")

    results = []
    for i, staged in enumerate(staged_files, 1):
        certified, method = resolve_certified(norm_root, stage_root, staged)

        print(f"\n[{i}/{len(staged_files)}] {staged.relative_to(stage_root)}", flush=True)
        print(f"  pairing:    {method}", flush=True)
        print(f"  certified:  {certified}", flush=True)

        if certified is None:
            results.append({
                "staged": str(staged),
                "certified": None,
                "pairing_method": method,
                "classification": "UNRESOLVED_CERTIFIED_PATH",
            })
            blockers.append(
                f"unresolved_certified_path:{staged.relative_to(stage_root)}"
            )
            continue

        print("  fingerprinting staged...", flush=True)
        sf = logical_fingerprint(staged)
        print(f"    rows: {sf['row_count']:,}", flush=True)

        print("  fingerprinting certified...", flush=True)
        cf = logical_fingerprint(certified)
        print(f"    rows: {cf['row_count']:,}", flush=True)

        compressed_match = sha256_file(staged) == sha256_file(certified)
        comparison = classify(sf, cf, compressed_match)
        print(f"  classification: {comparison['classification']}", flush=True)

        result = {
            "staged": str(staged),
            "certified": str(certified),
            "pairing_method": method,
            "compressed_sha_match": compressed_match,
            "staged_fingerprint": sf,
            "certified_fingerprint": cf,
            **comparison,
        }
        results.append(result)

    unresolved_count = sum(
        1 for r in results
        if r.get("classification") == "UNRESOLVED_CERTIFIED_PATH"
    )
    logical_mismatch_count = sum(
        1 for r in results
        if r.get("classification") == "LOGICAL_CONTENT_MISMATCH"
    )
    logical_match_count = sum(
        1 for r in results
        if r.get("classification") in {
            "PHYSICAL_SHA_MATCH",
            "COMPRESSED_BYTES_DIFFER_LOGICAL_BYTES_IDENTICAL",
            "SERIALIZATION_DIFF_CANONICAL_ORDER_IDENTICAL",
            "ROW_ORDER_DIFF_CANONICAL_MULTISET_IDENTICAL",
        }
    )

    if logical_mismatch_count:
        blockers.append(f"logical_content_mismatch_count:{logical_mismatch_count}")

    ready = (
        not blockers
        and len(results) == 4
        and logical_match_count == 4
        and unresolved_count == 0
    )

    out_dir = (
        repo / "artifacts/current_run/00_sources/options/"
        "normalization_canary_logical_parity_v1016"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    detail_path = out_dir / "signalforge_options_normalization_canary_logical_parity_v1016_detail.json"
    summary_path = out_dir / "signalforge_options_normalization_canary_logical_parity_v1016_summary.json"

    detail = {
        "artifact_type": "signalforge_options_normalization_canary_logical_parity_detail",
        "version": VERSION,
        "pair_results": results,
    }
    detail_path.write_text(
        json.dumps(detail, indent=2, sort_keys=True),
        encoding="utf-8"
    )

    if ready:
        decision = "INCREMENTAL_NORMALIZATION_LOGICAL_PARITY_READY"
        next_gate = "BUILD_BOUNDED_2026Q3_INCREMENTAL_APPLY"
    elif logical_mismatch_count:
        decision = "INCREMENTAL_NORMALIZATION_LOGICAL_PARITY_BLOCKED"
        next_gate = "ATTRIBUTE_ONLY_MISMATCH_TO_V1576C_V1576D_POST_BUILD_TRANSFORMS"
    else:
        decision = "INCREMENTAL_NORMALIZATION_LOGICAL_PARITY_BLOCKED"
        next_gate = "REPAIR_ONLY_EXACT_PATH_PAIRING_BLOCKER"

    summary = {
        "artifact_type": "signalforge_options_normalization_canary_logical_parity",
        "version": VERSION,
        "is_ready": ready,
        "pair_count": len(results),
        "logical_match_count": logical_match_count,
        "logical_mismatch_count": logical_mismatch_count,
        "unresolved_pair_count": unresolved_count,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "authority_mutation": "NONE",
        "decision": decision,
        "next_gate": next_gate,
        "detail": str(detail_path),
    }
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8"
    )

    print("\n--- logical parity compact ---", flush=True)
    print(f"comparison pairs:        {len(results)} / 4", flush=True)
    print(f"resolved pairs:          {len(results)-unresolved_count} / 4", flush=True)
    print(f"logical matches:         {logical_match_count} / 4", flush=True)
    print(f"logical mismatches:      {logical_mismatch_count}", flush=True)
    print(f"blocker count:           {len(blockers)}", flush=True)
    print("authority mutation:      NONE", flush=True)
    print(f"decision:                {decision}", flush=True)
    print(f"summary:                 {summary_path}", flush=True)
    print(f"detail:                  {detail_path}", flush=True)
    print(f"next gate:               {next_gate}", flush=True)

    if blockers:
        print("\n--- blockers ---", flush=True)
        for b in blockers:
            print(f"- {b}", flush=True)

    return 0 if ready else 2

if __name__ == "__main__":
    raise SystemExit(main())
