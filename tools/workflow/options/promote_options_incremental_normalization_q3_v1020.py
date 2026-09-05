from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import inspect
import json
import os
import shutil
import sys
from pathlib import Path

VERSION = "1.0.20"

NORM_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/"
    "options_data/thetadata_option_normalized_authority_v1576"
)
PARENT_LOCK_REL = NORM_REL / "manifests/option_dataset_ready_for_research_v1577a.json"
BUILDER_REL = Path(
    "tools/workflow/options/build_thetadata_full_normalized_authority_v1576b.py"
)
Q3_DIR_REL = Path(
    "artifacts/current_run/00_sources/options/incremental_normalization_q3_v1017"
)
Q3_SUMMARY_REL = Q3_DIR_REL / "signalforge_options_incremental_normalization_q3_v1017_summary.json"
Q3_DETAIL_REL = Q3_DIR_REL / "signalforge_options_incremental_normalization_q3_v1017_detail.json"
Q3_STAGE_REL = Q3_DIR_REL / "staging_authority"
Q2_DETAIL_REL = Path(
    "artifacts/current_run/00_sources/options/incremental_normalization_canary_v1014/"
    "signalforge_options_incremental_normalization_canary_v1014_detail.json"
)

EXPECTED_LEDGERS = 579
EXPECTED_PAYLOADS = EXPECTED_LEDGERS * 4
EXPECTED_RECEIPTS = EXPECTED_LEDGERS
CATEGORIES = ("normalized", "malformed", "excluded_expired", "conflicts")
STREAMS = ("at_time_quote", "greeks_eod", "open_interest")
HARD_FREE_GIB = 70.0
RESERVE_GIB = 3.0

DYNAMIC_RECEIPT_FIELDS = {"elapsed_seconds", "rows_per_second"}
LEDGER_MARKER = "<!-- SIGNALFORGE_OPTIONS_INCREMENTAL_NORMALIZATION_V1020_ACCEPTED -->"

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def atomic_text(path: Path, text: str):
    tmp = path.with_name(path.name + ".next.write")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)

def load_builder(repo: Path):
    path = repo / BUILDER_REL
    if not path.exists():
        raise RuntimeError(f"Missing frozen builder: {path}")
    if str(path.parent) not in sys.path:
        sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location("sf_builder_v1576b_v1020", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot import frozen builder: {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not hasattr(mod, "write_receipt"):
        raise RuntimeError("Frozen builder has no write_receipt.")
    if len(inspect.signature(mod.write_receipt).parameters) != 2:
        raise RuntimeError("Unexpected frozen write_receipt signature.")
    return mod

def replace_prefix(obj, old_root: Path, new_root: Path):
    old1 = str(old_root)
    old2 = str(old_root).replace("\\", "/")
    new1 = str(new_root)
    new2 = str(new_root).replace("\\", "/")
    if isinstance(obj, dict):
        return {k: replace_prefix(v, old_root, new_root) for k, v in obj.items()}
    if isinstance(obj, list):
        return [replace_prefix(v, old_root, new_root) for v in obj]
    if isinstance(obj, tuple):
        return tuple(replace_prefix(v, old_root, new_root) for v in obj)
    if isinstance(obj, str):
        if obj.startswith(old1):
            return new1 + obj[len(old1):]
        if obj.startswith(old2):
            return new2 + obj[len(old2):]
    return obj

def normalize_receipt_contract(result: dict) -> dict:
    """
    Preserve the historical receipt contract observed in certified v1576 receipts.
    The original builder writes the process result directly; historical tasks stored
    year/quarter as strings. Runtime telemetry is intentionally not frozen.
    """
    out = copy.deepcopy(result)
    if "year" in out:
        out["year"] = str(out["year"])
    if "quarter" in out:
        out["quarter"] = str(out["quarter"])
    return out

def invariant_receipt_view(obj: dict) -> dict:
    out = copy.deepcopy(obj)
    for k in DYNAMIC_RECEIPT_FIELDS:
        out.pop(k, None)
    return out

def receipt_contract_canary(repo: Path, builder, norm_root: Path):
    detail_path = repo / Q2_DETAIL_REL
    detail = json.loads(detail_path.read_text(encoding="utf-8-sig"))
    desc = detail.get("descriptor") or {}
    proc = detail.get("process_result")
    receipt_s = desc.get("metadata_path")
    if not isinstance(proc, dict) or not receipt_s:
        raise RuntimeError("v1.0.14 Q2 canary detail is incomplete.")

    certified = Path(receipt_s)
    if not certified.exists():
        raise RuntimeError(f"Certified Q2 receipt missing: {certified}")

    q2_stage_root = (
        repo / "artifacts/current_run/00_sources/options/"
        "incremental_normalization_canary_v1014/staging"
    )

    generated_obj = normalize_receipt_contract(
        replace_prefix(copy.deepcopy(proc), q2_stage_root, norm_root)
    )

    temp = (
        repo / "artifacts/current_run/00_sources/options/"
        "incremental_normalization_q3_v1020_receipt_canary.json"
    )
    temp.parent.mkdir(parents=True, exist_ok=True)
    if temp.exists():
        temp.unlink()

    builder.write_receipt(temp, generated_obj)
    generated = json.loads(temp.read_text(encoding="utf-8-sig"))
    certified_obj = json.loads(certified.read_text(encoding="utf-8-sig"))
    temp.unlink()

    same_keys = sorted(generated.keys()) == sorted(certified_obj.keys())
    invariant_match = invariant_receipt_view(generated) == invariant_receipt_view(certified_obj)

    dynamic = {}
    for field in sorted(DYNAMIC_RECEIPT_FIELDS):
        dynamic[field] = {
            "generated": generated.get(field),
            "certified": certified_obj.get(field),
            "allowed_to_differ": True,
        }

    return {
        "same_top_level_keys": same_keys,
        "invariant_fields_match": invariant_match,
        "dynamic_fields": dynamic,
        "generated_year_type": type(generated.get("year")).__name__,
        "certified_year_type": type(certified_obj.get("year")).__name__,
        "generated_quarter_type": type(generated.get("quarter")).__name__,
        "certified_quarter_type": type(certified_obj.get("quarter")).__name__,
        "certified_receipt": str(certified),
    }

def staged_payloads(stage_root: Path):
    files = []
    for category in CATEGORIES:
        for stream in STREAMS:
            files.extend(sorted(
                (stage_root / category / stream).glob(
                    "symbol=*/year=2026/q=3.ndjson.zst"
                )
            ))
    return files

def receipt_path(norm_root: Path, result_outer: dict):
    return (
        norm_root / "receipts" / result_outer["stream"] /
        f"{result_outer['symbol']}_2026Q3.json"
    )

def canonical_process_result(result_outer: dict, stage_root: Path, norm_root: Path):
    proc = result_outer.get("result")
    if not isinstance(proc, dict):
        raise RuntimeError(
            f"Missing receipt-ready process result for "
            f"{result_outer.get('stream')}:{result_outer.get('symbol')}"
        )
    proc = replace_prefix(copy.deepcopy(proc), stage_root, norm_root)
    return normalize_receipt_contract(proc)

def rollback(promoted):
    for dest in reversed(promoted):
        try:
            if dest.exists():
                dest.unlink()
        except Exception:
            pass
        prev = dest.with_name(dest.name + ".previous")
        if prev.exists():
            try:
                os.replace(prev, dest)
            except Exception:
                pass

def update_workflow(repo: Path, manifest: dict):
    current = repo / "workflow/current"
    contract_path = current / "workflow_contract.json"
    ledger_path = current / "workflow_ledger.md"
    if not contract_path.exists() or not ledger_path.exists():
        raise RuntimeError("workflow/current contract or ledger missing.")

    contract_original = contract_path.read_text(encoding="utf-8-sig")
    ledger_original = ledger_path.read_text(encoding="utf-8-sig")
    contract = json.loads(contract_original)

    contract["options_incremental_normalization"] = {
        "version": VERSION,
        "status": "accepted_operational",
        "decision": "OPTION_DATASET_INCREMENTAL_READY_FOR_STATE",
        "normalized_authority": str(manifest["normalized_authority"]),
        "parent_historical_lock": str(manifest["parent_historical_readiness_lock"]),
        "coverage_through": "2026-08-27",
        "target_quarter": "2026Q3",
        "ledger_count": EXPECTED_LEDGERS,
        "normalized_row_count": manifest["incremental_build"]["normalized_row_count"],
        "malformed_rows": 0,
        "conflict_rows": 0,
        "receipt_contract": {
            "year_type": "string",
            "quarter_type": "string",
            "dynamic_fields": sorted(DYNAMIC_RECEIPT_FIELDS),
        },
        "next_stage": "incremental_fred_regime_and_market_asset_behavior_then_option_state",
    }

    ledger_add = f"""
{LEDGER_MARKER}
## 2026-08-27 - Options incremental normalization v1.0.20 accepted

Status: CLOSED / OPERATIONAL

Decision: OPTION_DATASET_INCREMENTAL_READY_FOR_STATE

- Historical normalized authority remains rooted in the frozen v1.5.76/v1.5.77 chain.
- 2026Q3 was rebuilt from current RAW authority using the exact frozen v1.5.76b process_ledger implementation.
- Scope: 579 / 579 ledgers = 193 symbols x 3 streams.
- Normalized rows: {manifest["incremental_build"]["normalized_row_count"]:,}.
- Malformed rows: 0.
- Conflict rows: 0.
- Receipt schema was reproduced from the certified SPY 2026Q2 contract.
- Receipt year/quarter retain historical string typing.
- elapsed_seconds and rows_per_second are run-specific receipt telemetry and are allowed to differ across physically equivalent reruns.
- Coverage is extended through 2026-08-27.
- Next boundary: incremental FRED regime derivation + Market asset behavior, then Option State and Unified State.
""".lstrip()

    contract_new = json.dumps(contract, indent=2, ensure_ascii=True) + "\n"
    ledger_new = ledger_original
    if LEDGER_MARKER not in ledger_new:
        if not ledger_new.endswith("\n"):
            ledger_new += "\n"
        ledger_new += "\n" + ledger_add

    atomic_text(contract_path, contract_new)
    atomic_text(ledger_path, ledger_new)
    return contract_path, ledger_path, contract_original, ledger_original

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    args = ap.parse_args()

    repo = Path(args.repository_root).resolve()
    norm_root = repo / NORM_REL
    parent_lock = repo / PARENT_LOCK_REL
    q3_summary_path = repo / Q3_SUMMARY_REL
    q3_detail_path = repo / Q3_DETAIL_REL
    stage_root = repo / Q3_STAGE_REL

    print("\n--- Options 2026Q3 normalized authority promotion v1.0.20 ---", flush=True)
    print(f"repository root:       {repo}", flush=True)
    print(f"normalized authority:  {norm_root}", flush=True)
    print(f"staged candidate:      {stage_root}", flush=True)
    print("receipt repair:        historical string year/quarter; dynamic runtime fields exempt", flush=True)
    print("promotion policy:      prepare all .next -> validate -> rollback-safe replace", flush=True)

    blockers = []
    for p, label in (
        (norm_root, "normalized_authority"),
        (parent_lock, "parent_readiness_lock"),
        (q3_summary_path, "q3_summary"),
        (q3_detail_path, "q3_detail"),
        (stage_root, "q3_stage"),
    ):
        if not p.exists():
            blockers.append(f"missing:{label}:{p}")

    if blockers:
        for b in blockers:
            print(f"- {b}", flush=True)
        return 2

    q3_summary = json.loads(q3_summary_path.read_text(encoding="utf-8-sig"))
    q3_detail = json.loads(q3_detail_path.read_text(encoding="utf-8-sig"))
    inv = q3_summary.get("category_inventory") or {}

    if not q3_summary.get("is_ready"):
        blockers.append("v1017_candidate_not_ready")
    if q3_summary.get("completed_ledger_count") != EXPECTED_LEDGERS:
        blockers.append("v1017_completed_ledger_count_mismatch")
    if (inv.get("malformed") or {}).get("rows") != 0:
        blockers.append("v1017_malformed_rows_nonzero")
    if (inv.get("conflicts") or {}).get("rows") != 0:
        blockers.append("v1017_conflict_rows_nonzero")

    payloads = staged_payloads(stage_root)
    results = q3_detail.get("results") or []
    if len(payloads) != EXPECTED_PAYLOADS:
        blockers.append(f"staged_payload_count:{len(payloads)}:expected={EXPECTED_PAYLOADS}")
    if len(results) != EXPECTED_LEDGERS:
        blockers.append(f"staged_result_count:{len(results)}:expected={EXPECTED_LEDGERS}")

    free = shutil.disk_usage(repo).free / (1024 ** 3)
    if free - RESERVE_GIB < HARD_FREE_GIB:
        blockers.append(
            f"insufficient_disk:free={free:.2f}:reserve={RESERVE_GIB}:floor={HARD_FREE_GIB}"
        )

    builder = load_builder(repo)

    print("\n--- repaired receipt contract canary ---", flush=True)
    try:
        receipt_canary = receipt_contract_canary(repo, builder, norm_root)
        print(f"same top-level keys:      {receipt_canary['same_top_level_keys']}", flush=True)
        print(f"invariant fields match:   {receipt_canary['invariant_fields_match']}", flush=True)
        print(
            f"year type:                generated={receipt_canary['generated_year_type']} "
            f"certified={receipt_canary['certified_year_type']}",
            flush=True,
        )
        print(
            f"quarter type:             generated={receipt_canary['generated_quarter_type']} "
            f"certified={receipt_canary['certified_quarter_type']}",
            flush=True,
        )
        print(
            "dynamic exemptions:       elapsed_seconds, rows_per_second",
            flush=True,
        )
        if not receipt_canary["same_top_level_keys"]:
            blockers.append("receipt_top_level_schema_mismatch")
        if not receipt_canary["invariant_fields_match"]:
            blockers.append("receipt_invariant_field_mismatch")
    except Exception as exc:
        receipt_canary = {"error": f"{type(exc).__name__}: {exc}"}
        blockers.append(f"receipt_contract_canary_failed:{type(exc).__name__}:{exc}")

    if blockers:
        print("\n--- pre-promotion blockers ---", flush=True)
        for b in blockers:
            print(f"- {b}", flush=True)
        return 2

    payload_dests = []
    receipt_dests = []
    all_next = []
    promoted = []
    workflow_backup = None
    manifest_path = norm_root / "manifests/option_dataset_incremental_ready_v1020.json"

    try:
        print("\n--- prepare payload .next files ---", flush=True)
        for i, staged in enumerate(payloads, 1):
            rel = staged.relative_to(stage_root)
            dest = norm_root / rel
            if not dest.exists():
                raise RuntimeError(f"Expected existing Q3 destination missing: {dest}")
            nxt = dest.with_name(dest.name + ".next")
            if nxt.exists():
                nxt.unlink()
            shutil.copy2(staged, nxt)
            if sha256(staged) != sha256(nxt):
                raise RuntimeError(f"Payload .next SHA mismatch: {rel}")
            payload_dests.append(dest)
            all_next.append(nxt)
            if i % 250 == 0 or i == len(payloads):
                print(f"payload .next prepared: {i}/{len(payloads)}", flush=True)

        print("\n--- prepare frozen-format receipt .next files ---", flush=True)
        for i, outer in enumerate(results, 1):
            dest = receipt_path(norm_root, outer)
            if not dest.exists():
                raise RuntimeError(f"Expected existing Q3 receipt missing: {dest}")
            nxt = dest.with_name(dest.name + ".next")
            if nxt.exists():
                nxt.unlink()
            proc = canonical_process_result(outer, stage_root, norm_root)
            builder.write_receipt(nxt, proc)
            check = json.loads(nxt.read_text(encoding="utf-8-sig"))
            if not isinstance(check.get("year"), str) or not isinstance(check.get("quarter"), str):
                raise RuntimeError(f"Receipt year/quarter type mismatch: {dest}")
            receipt_dests.append(dest)
            all_next.append(nxt)
            if i % 100 == 0 or i == len(results):
                print(f"receipt .next prepared: {i}/{len(results)}", flush=True)

        print("\n--- pre-promotion physical inventory ---", flush=True)
        print(f"payload replacements:     {len(payload_dests)} / {EXPECTED_PAYLOADS}", flush=True)
        print(f"receipt replacements:     {len(receipt_dests)} / {EXPECTED_RECEIPTS}", flush=True)

        print("\n--- rollback-safe canonical promotion ---", flush=True)
        destinations = payload_dests + receipt_dests
        for i, dest in enumerate(destinations, 1):
            nxt = dest.with_name(dest.name + ".next")
            prev = dest.with_name(dest.name + ".previous")
            if prev.exists():
                prev.unlink()
            os.replace(dest, prev)
            os.replace(nxt, dest)
            promoted.append(dest)
            if i % 250 == 0 or i == len(destinations):
                print(f"promoted files: {i}/{len(destinations)}", flush=True)

        print("\n--- post-promotion certification ---", flush=True)
        mismatch = 0
        for staged, dest in zip(payloads, payload_dests):
            if sha256(staged) != sha256(dest):
                mismatch += 1
        if mismatch:
            raise RuntimeError(f"post_promotion_payload_sha_mismatches:{mismatch}")

        receipt_invalid = 0
        receipt_type_mismatch = 0
        for dest in receipt_dests:
            try:
                obj = json.loads(dest.read_text(encoding="utf-8-sig"))
                if not isinstance(obj.get("year"), str) or not isinstance(obj.get("quarter"), str):
                    receipt_type_mismatch += 1
            except Exception:
                receipt_invalid += 1
        if receipt_invalid:
            raise RuntimeError(f"post_promotion_invalid_receipts:{receipt_invalid}")
        if receipt_type_mismatch:
            raise RuntimeError(f"post_promotion_receipt_type_mismatches:{receipt_type_mismatch}")

        normalized_rows = (inv.get("normalized") or {}).get("rows")
        manifest = {
            "artifact_type": "signalforge_option_dataset_incremental_readiness_lock",
            "version": VERSION,
            "decision": "OPTION_DATASET_INCREMENTAL_READY_FOR_STATE",
            "normalized_authority": str(norm_root),
            "parent_historical_readiness_lock": str(parent_lock),
            "parent_historical_readiness_lock_sha256": sha256(parent_lock),
            "incremental_build": {
                "source": str(stage_root),
                "source_summary": str(q3_summary_path),
                "source_summary_sha256": sha256(q3_summary_path),
                "year": 2026,
                "quarter": 3,
                "coverage_through": "2026-08-27",
                "new_acquisition_dates": ["2026-08-25", "2026-08-26", "2026-08-27"],
                "ledger_count": EXPECTED_LEDGERS,
                "payload_file_count": EXPECTED_PAYLOADS,
                "receipt_count": EXPECTED_RECEIPTS,
                "normalized_row_count": normalized_rows,
                "malformed_rows": 0,
                "conflict_rows": 0,
                "excluded_expired_rows": (inv.get("excluded_expired") or {}).get("rows"),
                "payload_sha_mismatch_count": 0,
                "receipt_invalid_count": 0,
                "receipt_type_mismatch_count": 0,
            },
            "receipt_contract": {
                "historical_schema_canary": receipt_canary,
                "year_type": "string",
                "quarter_type": "string",
                "dynamic_fields": sorted(DYNAMIC_RECEIPT_FIELDS),
            },
            "is_ready": True,
        }

        mtmp = manifest_path.with_name(manifest_path.name + ".next")
        mtmp.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
        json.loads(mtmp.read_text(encoding="utf-8"))
        os.replace(mtmp, manifest_path)

        print("\n--- update workflow/current ---", flush=True)
        workflow_backup = update_workflow(repo, manifest)

        for dest in promoted:
            prev = dest.with_name(dest.name + ".previous")
            if prev.exists():
                prev.unlink()

    except Exception as exc:
        print(f"\nPROMOTION FAILURE: {type(exc).__name__}: {exc}", flush=True)
        print("rolling back canonical files...", flush=True)

        if workflow_backup:
            cp, lp, ctext, ltext = workflow_backup
            try:
                atomic_text(cp, ctext)
                atomic_text(lp, ltext)
            except Exception:
                pass

        if manifest_path.exists():
            try:
                manifest_path.unlink()
            except Exception:
                pass

        rollback(promoted)
        for nxt in all_next:
            if nxt.exists():
                try:
                    nxt.unlink()
                except Exception:
                    pass
        return 2

    out_dir = (
        repo / "artifacts/current_run/00_sources/options/"
        "incremental_normalization_q3_promotion_v1020"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "signalforge_options_incremental_normalization_q3_promotion_v1020_summary.json"
    summary = {
        "artifact_type": "signalforge_options_incremental_normalization_q3_promotion",
        "version": VERSION,
        "is_ready": True,
        "blocker_count": 0,
        "blockers": [],
        "normalized_authority": str(norm_root),
        "incremental_readiness_lock": str(manifest_path),
        "payload_promoted_count": len(payload_dests),
        "receipt_promoted_count": len(receipt_dests),
        "payload_sha_mismatch_count": 0,
        "normalized_row_count": (inv.get("normalized") or {}).get("rows"),
        "malformed_rows": 0,
        "conflict_rows": 0,
        "coverage_through": "2026-08-27",
        "workflow_current_updated": True,
        "decision": "OPTION_DATASET_INCREMENTAL_READY_FOR_STATE",
        "next_gate": "BUILD_INCREMENTAL_FRED_REGIME_AND_MARKET_ASSET_BEHAVIOR",
    }
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("\n--- 2026Q3 promotion compact ---", flush=True)
    print(f"payloads promoted:        {len(payload_dests)} / {EXPECTED_PAYLOADS}", flush=True)
    print(f"receipts promoted:        {len(receipt_dests)} / {EXPECTED_RECEIPTS}", flush=True)
    print("payload SHA mismatches:   0", flush=True)
    print(f"normalized rows:          {(inv.get('normalized') or {}).get('rows'):,}", flush=True)
    print("malformed rows:           0", flush=True)
    print("conflict rows:            0", flush=True)
    print("coverage through:         2026-08-27", flush=True)
    print("workflow/current updated: True", flush=True)
    print("blocker count:            0", flush=True)
    print("decision:                 OPTION_DATASET_INCREMENTAL_READY_FOR_STATE", flush=True)
    print(f"readiness lock:           {manifest_path}", flush=True)
    print(f"summary:                  {summary_path}", flush=True)
    print("next gate:                BUILD_INCREMENTAL_FRED_REGIME_AND_MARKET_ASSET_BEHAVIOR", flush=True)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
