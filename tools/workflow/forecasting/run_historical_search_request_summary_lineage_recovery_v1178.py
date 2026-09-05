
from __future__ import annotations

import argparse
import collections
import json
import math
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.178"
TARGET_DATE = "2026-07-10"

V171_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_search_request_dependency_recovery_v1171/"
    "historical_search_request_dependency_summary_v1171.json"
)
V176_EVIDENCE_REL = Path(
    "artifacts/current_run/04_search_request_mismatch_operand_trace_v1176/"
    "search_request_mismatch_operand_trace_evidence_v1176.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

CURRENT_SUMMARY_REL = Path(
    "artifacts/current_run/04_construction_search_request_shadow/"
    "structure_search_request_stage_summary_v1115.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_historical_search_request_summary_lineage_recovery_v1178"
)

MAX_DISCOVERED_NODES = 500
MAX_DIR_FILES = 150
MAX_RECURSION_DEPTH = 6
DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def norm_key(v: Any) -> str:
    return str(v).strip().lower().replace("-", "_").replace(" ", "_")


def as_repo_relative(path: Path, repo: Path) -> str:
    try:
        return str(path.resolve().relative_to(repo.resolve())).replace("\\", "/")
    except Exception:
        return str(path.resolve())


def decision_date_from_obj(obj: Any) -> str | None:
    if not isinstance(obj, dict):
        return None

    for key, value in obj.items():
        if norm_key(key) == "decision_date" and value is not None:
            return str(value)[:10]

    # Some summaries may nest their contract.
    for key in ("summary", "contract", "validation", "metadata"):
        nested = obj.get(key)
        if isinstance(nested, dict):
            found = decision_date_from_obj(nested)
            if found:
                return found

    return None


def scalar_signature(obj: Any) -> dict[str, str]:
    if not isinstance(obj, dict):
        return {}

    out = {}
    for key, value in obj.items():
        if isinstance(value, (dict, list)):
            continue
        if value is None:
            typ = "null"
        elif isinstance(value, bool):
            typ = "bool"
        elif isinstance(value, int):
            typ = "int"
        elif isinstance(value, float):
            typ = "float"
        else:
            typ = "str"
        out[norm_key(key)] = typ
    return out


def key_signature(obj: Any) -> set[str]:
    if not isinstance(obj, dict):
        return set()
    return {norm_key(k) for k in obj.keys()}


def json_shape(path: Path) -> dict[str, Any]:
    try:
        obj = read_json(path)
    except Exception as exc:
        return {
            "path": str(path),
            "read_error": f"{type(exc).__name__}: {exc}",
            "is_object": False,
        }

    is_object = isinstance(obj, dict)

    return {
        "path": str(path),
        "is_object": is_object,
        "artifact_type": obj.get("artifact_type") if is_object else None,
        "decision_date": decision_date_from_obj(obj),
        "keys": sorted(key_signature(obj)),
        "scalar_signature": scalar_signature(obj),
        "object": obj if is_object else None,
    }


def similarity(current: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    ck = set(current.get("keys") or [])
    hk = set(candidate.get("keys") or [])

    inter = ck & hk
    union = ck | hk
    jaccard = len(inter) / len(union) if union else 0.0
    coverage = len(inter) / len(ck) if ck else 0.0

    cs = current.get("scalar_signature") or {}
    hs = candidate.get("scalar_signature") or {}

    shared_scalar = set(cs) & set(hs)
    matching_types = sum(1 for key in shared_scalar if cs[key] == hs[key])
    scalar_type_agreement = (
        matching_types / len(shared_scalar)
        if shared_scalar else 0.0
    )

    score = 0.0
    reasons = []

    if candidate.get("decision_date") == TARGET_DATE:
        score += 500
        reasons.append("target_decision_date")

    score += 220 * coverage
    score += 120 * jaccard
    score += 80 * scalar_type_agreement

    cart = str(current.get("artifact_type") or "").strip()
    hart = str(candidate.get("artifact_type") or "").strip()

    if cart and hart and cart == hart:
        score += 200
        reasons.append("same_artifact_type")
    elif cart and hart:
        # same token family still useful across historical version changes
        ctoks = set(re.findall(r"[a-z0-9]+", cart.lower()))
        htoks = set(re.findall(r"[a-z0-9]+", hart.lower()))
        overlap = ctoks & htoks
        if overlap:
            score += min(80, 20 * len(overlap))
            reasons.append("artifact_type_token_overlap")

    name = Path(candidate["path"]).name.lower()
    if "search_request" in name:
        score += 50
        reasons.append("search_request_name")
    if "stage_summary" in name:
        score += 80
        reasons.append("stage_summary_name")
    if "summary" in name:
        score += 20
        reasons.append("summary_name")

    return {
        "score": round(score, 6),
        "key_jaccard": round(jaccard, 6),
        "current_key_coverage": round(coverage, 6),
        "scalar_type_agreement": round(scalar_type_agreement, 6),
        "shared_keys": sorted(inter),
        "missing_current_keys": sorted(ck - hk),
        "extra_candidate_keys": sorted(hk - ck),
        "reasons": reasons,
    }


def looks_path_like(value: str) -> bool:
    s = value.strip()
    low = s.lower().replace("\\", "/")

    if low.startswith("artifacts/"):
        return True
    if re.match(r"^[a-z]:[\\/]", s, flags=re.I):
        return True
    if low.endswith((".json", ".jsonl", ".csv", ".parquet")):
        return True
    if "artifact" in low and ("/" in low or "\\" in low):
        return True

    return False


def extract_path_strings(obj: Any) -> list[str]:
    found = []

    def walk(x: Any):
        if isinstance(x, dict):
            for value in x.values():
                walk(value)
        elif isinstance(x, list):
            for value in x[:200]:
                walk(value)
        elif isinstance(x, str):
            if looks_path_like(x):
                found.append(x)

    walk(obj)

    # stable unique
    seen = set()
    out = []
    for value in found:
        key = value.lower().replace("\\", "/")
        if key in seen:
            continue
        seen.add(key)
        out.append(value)

    return out


def resolve_reference(raw: str, repo: Path, parent_dir: Path) -> Path:
    p = Path(raw)

    if p.is_absolute():
        return p

    # Repo-relative artifacts/workflow/data references are authoritative.
    low = raw.lower().replace("\\", "/")
    if low.startswith(("artifacts/", "workflow/", "data/", "tools/", "src/")):
        return repo / raw

    # Otherwise try relative to the JSON that carried the reference first.
    local = parent_dir / raw
    if local.exists():
        return local

    return repo / raw


def directory_json_candidates(path: Path) -> list[Path]:
    if not path.is_dir():
        return []

    files = []
    for p in sorted(path.iterdir()):
        if len(files) >= MAX_DIR_FILES:
            break
        if not p.is_file():
            continue
        if p.suffix.lower() != ".json":
            continue

        low = p.name.lower()
        # Bound to semantically related metadata; avoid unrelated artifact JSON.
        if any(token in low for token in (
            "summary",
            "contract",
            "manifest",
            "request",
            "adapter",
            "provenance",
        )):
            files.append(p)

    return files


def lineage_walk(
    roots: list[Path],
    repo: Path,
) -> dict[str, Any]:
    queue = collections.deque((root, 0, None) for root in roots)
    seen = set()
    nodes = []
    edges = []

    while queue and len(nodes) < MAX_DISCOVERED_NODES:
        path, depth, source = queue.popleft()
        try:
            resolved = path.resolve()
        except Exception:
            resolved = path

        key = str(resolved).lower()
        if key in seen:
            continue
        seen.add(key)

        exists = resolved.exists()
        node = {
            "path": str(resolved),
            "relative": as_repo_relative(resolved, repo),
            "exists": exists,
            "depth": depth,
            "source": source,
            "kind": (
                "directory" if exists and resolved.is_dir()
                else "file" if exists and resolved.is_file()
                else "missing"
            ),
        }
        nodes.append(node)

        if not exists or depth >= MAX_RECURSION_DEPTH:
            continue

        if resolved.is_dir():
            for child in directory_json_candidates(resolved):
                edges.append({
                    "from": str(resolved),
                    "to": str(child.resolve()),
                    "type": "bounded_directory_member",
                })
                queue.append((child, depth + 1, str(resolved)))
            continue

        if resolved.suffix.lower() != ".json":
            continue

        try:
            obj = read_json(resolved)
        except Exception:
            continue

        for raw in extract_path_strings(obj):
            target = resolve_reference(raw, repo, resolved.parent)
            edges.append({
                "from": str(resolved),
                "to": str(target),
                "raw_reference": raw,
                "type": "json_path_reference",
            })
            queue.append((target, depth + 1, str(resolved)))

    return {
        "node_count": len(nodes),
        "edge_count": len(edges),
        "nodes": nodes,
        "edges": edges,
        "truncated": bool(queue),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "v171_summary": repo / V171_SUMMARY_REL,
        "v176_evidence": repo / V176_EVIDENCE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
        "current_summary": repo / CURRENT_SUMMARY_REL,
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

    v171 = read_json(required["v171_summary"])
    if v171.get("decision") != "EXACT_20260710_SEARCH_REQUEST_ARTIFACT_RECOVERED":
        raise RuntimeError("v1.0.171 did not recover exact July 10 request rows")

    selected = v171.get("selected_candidate") or {}
    rows_rel = selected.get("relative")
    if not rows_rel:
        raise RuntimeError("v1.0.171 selected request rows path missing")

    rows_path = repo / rows_rel
    if not rows_path.is_file():
        raise RuntimeError(f"July 10 request rows artifact missing: {rows_path}")

    historical_dir = rows_path.parent

    # v1.0.177 physically identified this adapter summary in the same directory.
    adapter_summaries = [
        p for p in sorted(historical_dir.glob("*.json"))
        if "adapter_summary" in p.name.lower()
        and "search_request" in p.name.lower()
    ]
    if len(adapter_summaries) != 1:
        raise RuntimeError(
            f"expected exactly one historical request adapter summary; found "
            f"{len(adapter_summaries)} in {historical_dir}"
        )

    adapter_summary = adapter_summaries[0]
    adapter_shape = json_shape(adapter_summary)

    current_shape = json_shape(required["current_summary"])
    if not current_shape.get("is_object"):
        raise RuntimeError("current Stage 04a request summary is not a JSON object")

    if current_shape.get("decision_date") != "2026-08-27":
        raise RuntimeError(
            "current request summary does not physically show accepted 2026-08-27 date"
        )

    # Lineage starts only from the recovered July 10 request artifact directory
    # and its own adapter summary. No repository-wide search.
    lineage = lineage_walk(
        [adapter_summary, historical_dir],
        repo,
    )

    candidate_paths = []
    for node in lineage["nodes"]:
        p = Path(node["path"])
        if (
            node["kind"] == "file"
            and p.suffix.lower() == ".json"
            and p.resolve() != required["current_summary"].resolve()
        ):
            candidate_paths.append(p)

    # Deduplicate.
    uniq = []
    seen = set()
    for p in candidate_paths:
        k = str(p.resolve()).lower()
        if k in seen:
            continue
        seen.add(k)
        uniq.append(p)

    candidates = []

    for p in uniq:
        shape = json_shape(p)
        if not shape.get("is_object"):
            continue

        sim = similarity(current_shape, shape)
        rec = {
            "relative": as_repo_relative(p, repo),
            "decision_date": shape.get("decision_date"),
            "artifact_type": shape.get("artifact_type"),
            "keys": shape.get("keys"),
            "similarity": sim,
        }
        candidates.append(rec)

    candidates.sort(
        key=lambda x: (
            -x["similarity"]["score"],
            x["relative"],
        )
    )

    target_candidates = [
        c for c in candidates
        if c.get("decision_date") == TARGET_DATE
    ]

    # Require structural evidence, not merely a target date.
    structurally_plausible = [
        c for c in target_candidates
        if c["similarity"]["current_key_coverage"] >= 0.50
        or c["similarity"]["key_jaccard"] >= 0.40
        or "stage_summary_name" in c["similarity"]["reasons"]
    ]

    selected_candidate = None
    selected_unique = False

    if structurally_plausible:
        selected_candidate = structurally_plausible[0]
        second = (
            structurally_plausible[1]
            if len(structurally_plausible) > 1
            else None
        )
        selected_unique = (
            second is None
            or selected_candidate["similarity"]["score"]
            > second["similarity"]["score"]
        )

    print("--- historical search-request summary lineage recovery v1.0.178 ---")
    print(f"target date:                  {TARGET_DATE}")
    print(f"historical request rows:      {rows_rel}")
    print(f"historical artifact dir:      {as_repo_relative(historical_dir, repo)}")
    print(f"adapter summary:              {as_repo_relative(adapter_summary, repo)}")
    print("adapter summary decision date:None (expected)")
    print(f"current req_summary:          {CURRENT_SUMMARY_REL.as_posix()}")
    print(f"current summary date:         {current_shape.get('decision_date')}")
    print("repository-wide search:       NO")
    print("new historical run:           NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- current Stage 04a req_summary structural signature ---")
    print(f"artifact_type:                {current_shape.get('artifact_type')}")
    print(f"keys:                         {current_shape.get('keys')}")
    print(f"scalar signature:             {current_shape.get('scalar_signature')}")
    print()

    print("--- historical adapter summary lineage roots ---")
    print(f"adapter keys:                 {adapter_shape.get('keys')}")
    obj = adapter_shape.get("object") or {}
    for key in (
        "source_artifact_dir",
        "output_contract_path",
        "output_rows_path",
        "source_opportunity_product",
    ):
        if key in obj:
            print(f"{key}: {obj.get(key)}")
    print()

    print("--- bounded lineage graph ---")
    print(f"nodes:                        {lineage['node_count']}")
    print(f"edges:                        {lineage['edge_count']}")
    print(f"truncated:                    {lineage['truncated']}")
    for node in lineage["nodes"]:
        print(
            f"depth={node['depth']} kind={node['kind']} "
            f"exists={node['exists']} {node['relative']}"
        )
    print()

    print("--- candidate historical req_summary JSONs ---")
    print(f"candidate_count:              {len(candidates)}")
    print(f"target_date_candidates:       {len(target_candidates)}")
    print(f"structurally_plausible:       {len(structurally_plausible)}")

    for rec in candidates[:50]:
        sim = rec["similarity"]
        print(
            f"score={sim['score']:8.3f} date={rec['decision_date']} "
            f"coverage={sim['current_key_coverage']:.3f} "
            f"jaccard={sim['key_jaccard']:.3f} "
            f"type_agree={sim['scalar_type_agreement']:.3f} "
            f"{rec['relative']}"
        )
        print(f"  reasons={sim['reasons']}")
        print(f"  shared_keys={sim['shared_keys']}")
    print()

    blockers = []
    warnings = []

    if selected_candidate is not None and selected_unique:
        decision = "EXACT_20260710_STAGE_SEARCH_REQUEST_SUMMARY_RECOVERED"
        next_gate = "BIND_RECOVERED_20260710_REQ_SUMMARY_AND_RERUN_HISTORICAL_CANARY"
        ready = True
    elif structurally_plausible:
        decision = "MULTIPLE_20260710_STAGE_SEARCH_REQUEST_SUMMARIES_REQUIRE_SELECTION"
        next_gate = "SELECT_SUMMARY_BY_ACCEPTED_REQ_SUMMARY_STRUCTURAL_CONTRACT"
        ready = True
        warnings.append("multiple structurally plausible July 10 summaries recovered")
    else:
        decision = "NO_EXISTING_20260710_STAGE_SEARCH_REQUEST_SUMMARY_RECOVERED"
        next_gate = "RECONSTRUCT_20260710_REQ_SUMMARY_FROM_GENUINE_REQUEST_ROWS_AND_ACCEPTED_SUMMARY_CONTRACT"
        ready = True

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": "signalforge_historical_search_request_summary_lineage_recovery",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "historical_request_rows": rows_rel,
        "historical_artifact_dir": as_repo_relative(historical_dir, repo),
        "adapter_summary": as_repo_relative(adapter_summary, repo),
        "adapter_summary_shape": {
            k: v for k, v in adapter_shape.items()
            if k != "object"
        },
        "current_request_summary": CURRENT_SUMMARY_REL.as_posix(),
        "current_request_summary_shape": {
            k: v for k, v in current_shape.items()
            if k != "object"
        },
        "lineage": lineage,
        "candidates": candidates,
        "target_date_candidates": target_candidates,
        "structurally_plausible_candidates": structurally_plausible,
        "selected_candidate": selected_candidate if selected_unique else None,
        "selected_unique": selected_unique,
    }

    evidence_path = out_dir / "historical_search_request_summary_lineage_evidence_v1178.json"
    evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_historical_search_request_summary_lineage_contract",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "repository_wide_search_used": False,
        "lineage_roots": [
            as_repo_relative(adapter_summary, repo),
            as_repo_relative(historical_dir, repo),
        ],
        "current_summary_contract_source": CURRENT_SUMMARY_REL.as_posix(),
        "target_summary_must_physically_contain_decision_date": TARGET_DATE,
        "new_historical_run_used": False,
        "mismatch_bypass_allowed": False,
        "forecast_mutated": False,
        "opportunity_mutated": False,
        "construction_mutated": False,
        "strategy_family_eligibility_used": False,
        "workflow_current_mutated": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "historical_search_request_summary_lineage_contract_v1178.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_historical_search_request_summary_lineage_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "target_date": TARGET_DATE,
        "historical_request_rows": rows_rel,
        "adapter_summary": as_repo_relative(adapter_summary, repo),
        "lineage_node_count": lineage["node_count"],
        "lineage_edge_count": lineage["edge_count"],
        "candidate_count": len(candidates),
        "target_date_candidate_count": len(target_candidates),
        "structurally_plausible_candidate_count": len(structurally_plausible),
        "selected_candidate": selected_candidate if selected_unique else None,
        "selected_unique": selected_unique,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "historical_search_request_summary_lineage_summary_v1178.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"target_date:                  {TARGET_DATE}")
    print(f"lineage_nodes:                {lineage['node_count']}")
    print(f"lineage_edges:                {lineage['edge_count']}")
    print(f"candidate_count:              {len(candidates)}")
    print(f"target_date_candidates:       {len(target_candidates)}")
    print(f"structurally_plausible:       {len(structurally_plausible)}")
    print(
        "selected_candidate:           "
        + (
            selected_candidate["relative"]
            if selected_candidate is not None and selected_unique
            else "None"
        )
    )
    print(f"selected_unique:              {selected_unique}")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                {len(blockers)}")
    print(f"next_gate:                     {next_gate}")
    print(f"evidence:                      {evidence_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
