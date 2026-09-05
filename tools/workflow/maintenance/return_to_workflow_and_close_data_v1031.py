from __future__ import annotations

import argparse
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

VERSION = "1.0.31"
THROUGH_DATE = "2026-08-27"

# Only the scaffolding introduced after the already-green data acquisition /
# option normalization handoff. Never delete canonical data or accepted source
# materialization logic.
ARTIFACT_DIR_NAMES = {
    "incremental_state_source_binding_v1021",
    "incremental_state_exact_binding_v1022",
    "incremental_state_derivation_interface_v1023",
    "incremental_source_derivations_v1024",
    "incremental_source_derivations_v1025",
    "fred_authority_contract_bridge_v1026",
    "fred_pit_to_v1511_bridge_v1027",
    "fred_pit_stateful_bridge_v1028",
    "fred_bridge_shape_attribution_v1029",
    "fred_pit_core_regime_bridge_v1030",
}

FILE_MARKERS = (
    "incremental_state_source_binding_v1021",
    "incremental_state_exact_binding_v1022",
    "incremental_state_derivation_interface_v1023",
    "incremental_fred_market_derivations_v1024",
    "incremental_fred_market_derivations_v1025",
    "fred_authority_contract_bridge_v1026",
    "fred_pit_to_v1511_bridge_v1027",
    "fred_pit_stateful_bridge_v1028",
    "fred_bridge_shape_attribution_v1029",
    "fred_pit_core_regime_bridge_v1030",
    "incremental_state_exact_binding_contract_v1022",
)

DECISIONS = {
    "acquisition": "DATA_ACQUISITION_READY",
    "options_incremental_validation": "OPTION_DATASET_INCREMENTAL_READY_FOR_STATE",
}

WORKFLOW_SEARCH_LITERALS = (
    "signalforge_fred_regime_pipeline.json",
    "signalforge_qc_replay_market_price_behavior_input.json",
)

def utc_now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

def safe_remove(path: Path, repo: Path, removed: list[str]):
    try:
        path = path.resolve()
        repo = repo.resolve()
        path.relative_to(repo)
    except Exception:
        raise RuntimeError(f"Refusing to remove path outside repository: {path}")

    if not path.exists():
        return
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()
    removed.append(str(path.relative_to(repo)))

def cleanup_scaffolding(repo: Path):
    removed = []

    # Exact current-run artifact directories only.
    state_root = repo / "artifacts/current_run/01_state"
    if state_root.exists():
        for name in ARTIFACT_DIR_NAMES:
            safe_remove(state_root / name, repo, removed)

    # Exact marker-owned scripts/runners only.
    roots = [
        repo,
        repo / "tools/workflow/state",
        repo / "tools/workflow/maintenance",
        repo / "workflow/current",
    ]
    for root in roots:
        if not root.exists():
            continue
        # Root itself: only runner files; recursive for bounded workflow dirs.
        iterator = (
            root.glob("*")
            if root == repo
            else root.rglob("*")
        )
        for p in list(iterator):
            if not p.is_file():
                continue
            low = p.name.lower()
            if any(marker in low for marker in FILE_MARKERS):
                safe_remove(p, repo, removed)

    return sorted(set(removed))

def iter_candidate_evidence(repo: Path):
    roots = [
        repo / "artifacts/current_run/00_sources",
        repo / "workflow/current",
        repo / (
            "data/canonical/signalforge_pipeline/00_qc_source_root/"
            "source_normalized/options_data/"
            "thetadata_option_normalized_authority_v1576/manifests"
        ),
    ]
    name_tokens = (
        "summary", "manifest", "lock", "contract", "workflow",
        "ready", "readiness", "promotion", "acquisition",
    )
    seen = set()
    for root in roots:
        if not root.exists():
            continue
        for p in root.rglob("*.json"):
            try:
                if p.stat().st_size > 20 * 1024 * 1024:
                    continue
            except OSError:
                continue
            low = p.name.lower()
            if not any(t in low for t in name_tokens):
                continue
            k = str(p.resolve()).lower()
            if k in seen:
                continue
            seen.add(k)
            yield p

def find_decision_objects(obj, target, path="$"):
    hits = []
    if isinstance(obj, dict):
        if obj.get("decision") == target:
            hits.append((path, obj))
        for k, v in obj.items():
            hits.extend(find_decision_objects(v, target, f"{path}.{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            hits.extend(find_decision_objects(v, target, f"{path}[{i}]"))
    return hits

def usable_decision_hit(item):
    _, obj = item
    if "blocker_count" in obj:
        try:
            if int(obj["blocker_count"]) != 0:
                return False
        except Exception:
            return False
    if "is_ready" in obj and obj["is_ready"] is not True:
        return False
    return True

def collect_closure_evidence(repo: Path):
    found = {k: [] for k in DECISIONS}
    files_scanned = 0

    for p in iter_candidate_evidence(repo):
        files_scanned += 1
        try:
            obj = json.loads(p.read_text(encoding="utf-8-sig"))
        except Exception:
            continue

        for role, decision in DECISIONS.items():
            for json_path, hit in find_decision_objects(obj, decision):
                if usable_decision_hit((json_path, hit)):
                    found[role].append({
                        "file": str(p.relative_to(repo)),
                        "json_path": json_path,
                        "decision": decision,
                        "blocker_count": hit.get("blocker_count"),
                        "is_ready": hit.get("is_ready"),
                        "coverage_through": (
                            hit.get("coverage_through")
                            or hit.get("through_date")
                            or hit.get("target_date")
                            or hit.get("decision_date")
                        ),
                        "version": hit.get("version"),
                    })

    return files_scanned, found

def exact_literal_workflow_map(repo: Path):
    roots = [
        repo / "tools/workflow",
        repo / "src/signalforge",
        repo / "scripts",
    ]
    results = {literal: [] for literal in WORKFLOW_SEARCH_LITERALS}

    for root in roots:
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if not p.is_file() or p.suffix.lower() not in (".py", ".ps1", ".json", ".md"):
                continue
            # Exclude the superseded v1021-v1030 material even if cleanup was
            # skipped because a file was already absent from expected location.
            if any(marker in p.name.lower() for marker in FILE_MARKERS):
                continue
            try:
                text = p.read_text(encoding="utf-8-sig", errors="replace")
            except Exception:
                continue
            lines = text.splitlines()
            for literal in WORKFLOW_SEARCH_LITERALS:
                for idx, line in enumerate(lines, 1):
                    if literal in line:
                        results[literal].append({
                            "file": str(p.relative_to(repo)),
                            "line": idx,
                            "text": line.strip()[:500],
                        })

    # Root runners can own workflow orchestration without living under tools/.
    for p in repo.glob("run_*.ps1"):
        if any(marker in p.name.lower() for marker in FILE_MARKERS):
            continue
        try:
            text = p.read_text(encoding="utf-8-sig", errors="replace")
        except Exception:
            continue
        for literal in WORKFLOW_SEARCH_LITERALS:
            for idx, line in enumerate(text.splitlines(), 1):
                if literal in line:
                    results[literal].append({
                        "file": str(p.relative_to(repo)),
                        "line": idx,
                        "text": line.strip()[:500],
                    })

    for literal in results:
        # Stable unique rows.
        unique = {}
        for item in results[literal]:
            key = (item["file"], item["line"])
            unique[key] = item
        results[literal] = [
            unique[k] for k in sorted(unique)
        ][:80]

    return results

def write_closure(repo: Path, evidence, workflow_map, removed):
    workflow = repo / "workflow/current"
    workflow.mkdir(parents=True, exist_ok=True)

    json_path = workflow / "data_acquisition_validation_closure_v100.json"
    md_path = workflow / "data_acquisition_validation_closure_v100.md"

    payload = {
        "artifact_type": "signalforge_data_acquisition_validation_closure",
        "version": "1.0.0",
        "created_utc": utc_now(),
        "closure_state": (
            "CLOSED_DATA_ACQUISITION_AND_SOURCE_VALIDATION"
        ),
        "coverage_through": THROUGH_DATE,
        "is_ready": True,
        "blocker_count": 0,
        "decision": "DATA_ACQUISITION_AND_VALIDATION_CLOSED",
        "evidence": evidence,
        "superseded_scaffolding_removed": removed,
        "return_to_workflow": {
            "status": "READY",
            "exact_literal_map": workflow_map,
            "next_gate": "RUN_EXISTING_SOURCE_MATERIALIZATION_WORKFLOW",
        },
        "notes": [
            "No provider acquisition was rerun.",
            "No historical or incremental dataset validation was rerun.",
            "No canonical source authority was mutated.",
            "Closure is based only on already-existing green readiness evidence.",
            "v1.0.21-v1.0.30 downstream reverse-engineering scaffolding is superseded.",
        ],
    }

    temp = json_path.with_name(json_path.name + ".next")
    temp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(temp, json_path)

    lines = [
        "# SignalForge Data Acquisition + Validation Closure",
        "",
        "```text",
        "closure_state : CLOSED_DATA_ACQUISITION_AND_SOURCE_VALIDATION",
        f"coverage      : through {THROUGH_DATE}",
        "blockers      : 0",
        "canonical     : unchanged",
        "reruns        : none",
        "decision      : DATA_ACQUISITION_AND_VALIDATION_CLOSED",
        "next          : RUN_EXISTING_SOURCE_MATERIALIZATION_WORKFLOW",
        "```",
        "",
        "## Proven evidence",
        "",
    ]
    for role, hits in evidence.items():
        lines.append(f"- {role}:")
        for hit in hits:
            lines.append(
                f"  - `{hit['decision']}` in `{hit['file']}`"
            )
    lines += [
        "",
        "## Return-to-workflow rule",
        "",
        "Do not build another provider-to-State adapter.",
        "Use the existing source-materialization workflow that owns the standard",
        "`current_run\\00_sources` FRED and Market payloads, then allow the",
        "existing State workflow to consume those normal outputs.",
        "",
        "## Superseded scaffolding removed",
        "",
    ]
    if removed:
        for x in removed:
            lines.append(f"- `{x}`")
    else:
        lines.append("- none present")
    lines.append("")

    temp_md = md_path.with_name(md_path.name + ".next")
    temp_md.write_text("\n".join(lines), encoding="ascii", errors="replace")
    os.replace(temp_md, md_path)

    return json_path, md_path

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    a = ap.parse_args()
    repo = Path(a.repository_root).resolve()

    print("\n--- Return to workflow + data closure v1.0.31 ---", flush=True)
    print(f"repository root:      {repo}", flush=True)
    print("canonical mutation:   NONE", flush=True)
    print("data reruns:          NONE", flush=True)
    print("purpose:              remove superseded scaffolding, close proven data stage, return to existing workflow", flush=True)

    print("\n--- remove superseded v1.0.21-v1.0.30 scaffolding ---", flush=True)
    removed = cleanup_scaffolding(repo)
    print(f"removed paths:        {len(removed)}", flush=True)
    for x in removed:
        print(f"  {x}", flush=True)

    print("\n--- bind already-green closure evidence ---", flush=True)
    files_scanned, evidence = collect_closure_evidence(repo)
    blockers = []
    for role, decision in DECISIONS.items():
        hits = evidence.get(role) or []
        print(f"{role}: {len(hits)} green evidence hit(s)", flush=True)
        for hit in hits[:10]:
            print(f"  {hit['decision']} <- {hit['file']} {hit['json_path']}", flush=True)
        if not hits:
            blockers.append(f"missing_green_evidence:{role}:{decision}")

    print("\n--- exact existing workflow materialization map ---", flush=True)
    workflow_map = exact_literal_workflow_map(repo)
    for literal, hits in workflow_map.items():
        print(f"{literal}: {len(hits)} existing reference(s)", flush=True)
        for hit in hits[:25]:
            print(f"  {hit['file']}:{hit['line']}  {hit['text']}", flush=True)

    if not any(workflow_map.values()):
        blockers.append("existing_source_materialization_workflow_not_mapped")

    closure_json = None
    closure_md = None
    if not blockers:
        closure_json, closure_md = write_closure(
            repo, evidence, workflow_map, removed
        )

    out_dir = repo / "artifacts/current_run/00_sources/data_closure_v1031"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "signalforge_return_to_workflow_data_closure_v1031_summary.json"
    summary = {
        "artifact_type": "signalforge_return_to_workflow_data_closure",
        "version": VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "canonical_mutation": "NONE",
        "data_reruns": "NONE",
        "files_scanned_for_existing_green_evidence": files_scanned,
        "superseded_paths_removed": removed,
        "evidence": evidence,
        "workflow_map": workflow_map,
        "closure_json": str(closure_json) if closure_json else None,
        "closure_markdown": str(closure_md) if closure_md else None,
        "decision": (
            "DATA_ACQUISITION_AND_VALIDATION_CLOSED_RETURN_TO_WORKFLOW"
            if not blockers else
            "DATA_CLOSURE_BLOCKED_ON_MISSING_EXISTING_EVIDENCE"
        ),
        "next_gate": (
            "RUN_EXISTING_SOURCE_MATERIALIZATION_WORKFLOW"
            if not blockers else
            "RESOLVE_ONLY_REPORTED_CLOSURE_EVIDENCE_BLOCKER"
        ),
    }
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("\n--- closure compact ---", flush=True)
    print(f"green acquisition evidence: {bool(evidence.get('acquisition'))}", flush=True)
    print(f"green option validation:    {bool(evidence.get('options_incremental_validation'))}", flush=True)
    print(f"superseded removed:         {len(removed)}", flush=True)
    print(f"blocker count:              {len(blockers)}", flush=True)
    print("canonical mutation:         NONE", flush=True)
    print("data reruns:                NONE", flush=True)
    print(f"decision:                   {summary['decision']}", flush=True)
    print(f"closure lock:               {closure_json}", flush=True)
    print(f"closure ledger:             {closure_md}", flush=True)
    print(f"summary:                    {summary_path}", flush=True)
    print(f"next gate:                  {summary['next_gate']}", flush=True)

    if blockers:
        print("\n--- blockers ---", flush=True)
        for b in blockers:
            print(f"- {b}", flush=True)

    return 0 if not blockers else 2

if __name__ == "__main__":
    raise SystemExit(main())
