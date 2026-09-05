
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.159"

V158_INVENTORY_REL = Path(
    "artifacts/current_run/04_physical_surface_authority_stream_reconciliation_v1158/"
    "option_authority_stream_inventory_v1158.json"
)
V158_SCHEMA_REL = Path(
    "artifacts/current_run/04_physical_surface_authority_stream_reconciliation_v1158/"
    "option_authority_schema_groups_v1158.json"
)
V158_SUMMARY_REL = Path(
    "artifacts/current_run/04_physical_surface_authority_stream_reconciliation_v1158/"
    "physical_surface_authority_stream_summary_v1158.json"
)
WORKFLOW_STATUS_REL = Path("workflow/current/signalforge_current_stage_status.json")

OUT_DIR_REL = Path(
    "artifacts/current_run/04_exact_option_authority_mapping_recovery_v1159"
)

SEARCH_ROOTS = (
    Path("tools/workflow"),
    Path("src/signalforge"),
)

AUTHORITY_TOKENS = (
    "thetadata_option_normalized_authority_v1576",
    "current_option_chain_20260827",
    "current_option_chain",
    "v1120",
    "option_normalized_authority",
)

SEMANTIC_TERMS = {
    "symbol": ("symbol", "underlying", "ticker", "root"),
    "quote_date": ("quote_date", "trade_date", "date", "as_of", "timestamp"),
    "expiration": ("expiration", "expiry", "exp_date"),
    "right": ("right", "option_type", "put_call", "call_put", "cp"),
    "strike": ("strike", "strike_price"),
    "bid": ("bid", "bid_price"),
    "ask": ("ask", "ask_price"),
    "delta": ("delta",),
    "iv": ("implied_volatility", "implied_vol", "iv"),
    "open_interest": ("open_interest", "oi"),
}

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0
MAX_SOURCE_BYTES = 5_000_000
MAX_CONTEXTS = 500


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def norm(v: Any) -> str:
    return str(v).strip().lower().replace("-", "_").replace(" ", "_")


def schema_signature(rec: dict[str, Any]) -> tuple[str, ...]:
    return tuple(norm(x) for x in rec.get("columns") or [])


def top_schema_signatures(inventory: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups = defaultdict(list)
    for rec in inventory:
        groups[schema_signature(rec)].append(rec)

    rows = []
    for sig, records in groups.items():
        rows.append({
            "count": len(records),
            "columns": list(sig),
            "sample_files": [r.get("relative") for r in records[:8]],
            "sample_path_symbols": [r.get("symbol_from_path") for r in records[:8]],
            "sample_periods": [r.get("period_from_path") for r in records[:8]],
            "prior_stream_types": dict(Counter(r.get("stream_type") for r in records)),
            "prior_mappings": [
                r.get("mapping") for r in records[:5]
            ],
        })

    return sorted(rows, key=lambda x: (-x["count"], x["columns"]))


def source_files(repo: Path):
    for root_rel in SEARCH_ROOTS:
        root = repo / root_rel
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if not p.is_file() or p.suffix.lower() not in {".py", ".ps1", ".json", ".md"}:
                continue
            try:
                if p.stat().st_size > MAX_SOURCE_BYTES:
                    continue
                text = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            yield p, str(p.relative_to(repo)).replace("\\", "/"), text


def authority_source_contexts(repo: Path) -> list[dict[str, Any]]:
    rows = []
    seen = set()

    for p, rel, text in source_files(repo):
        low = text.lower()
        if not any(tok.lower() in low for tok in AUTHORITY_TOKENS):
            continue

        lines = text.splitlines()
        for i, line in enumerate(lines, 1):
            llow = line.lower()
            if not any(tok.lower() in llow for tok in AUTHORITY_TOKENS):
                continue

            start = max(0, i - 15)
            end = min(len(lines), i + 25)
            ctx = lines[start:end]
            blob = "\n".join(ctx).lower()

            semantic_hits = {
                semantic: sorted({
                    term for term in terms if term.lower() in blob
                })
                for semantic, terms in SEMANTIC_TERMS.items()
            }
            semantic_hits = {k: v for k, v in semantic_hits.items() if v}

            sig = (rel, i, "\n".join(ctx))
            if sig in seen:
                continue
            seen.add(sig)

            rows.append({
                "relative": rel,
                "line_number": i,
                "trigger_line": line,
                "semantic_hits": semantic_hits,
                "context": ctx,
            })

            if len(rows) >= MAX_CONTEXTS:
                return rows

    return rows


def ast_mapping_events(repo: Path) -> list[dict[str, Any]]:
    events = []

    for p, rel, text in source_files(repo):
        if p.suffix.lower() != ".py":
            continue

        low = text.lower()
        if not any(tok.lower() in low for tok in AUTHORITY_TOKENS):
            continue

        try:
            tree = ast.parse(text, filename=str(p))
        except SyntaxError:
            continue

        for node in ast.walk(tree):
            if not isinstance(node, (ast.Dict, ast.Assign, ast.AnnAssign, ast.Call, ast.Subscript)):
                continue
            try:
                src = ast.unparse(node)
            except Exception:
                continue

            lsrc = src.lower()
            semantic_hits = {
                semantic: sorted({
                    term for term in terms if term.lower() in lsrc
                })
                for semantic, terms in SEMANTIC_TERMS.items()
            }
            semantic_hits = {k: v for k, v in semantic_hits.items() if v}

            # Keep nodes likely to be adapters / renames / contract keys.
            mappingish = any(
                token in lsrc
                for token in (
                    "rename", "mapping", "aliases", "field", "column",
                    "contract_key", "join_key", "expiration", "strike",
                    "delta", "implied_volatility", "open_interest"
                )
            )
            if not semantic_hits or not mappingish:
                continue

            events.append({
                "relative": rel,
                "line_number": getattr(node, "lineno", None),
                "node_type": type(node).__name__,
                "semantic_hits": semantic_hits,
                "source": src[:12000],
            })

            if len(events) >= 1000:
                return events

    return events


def exact_column_candidates(
    schemas: list[dict[str, Any]],
    contexts: list[dict[str, Any]],
    ast_events: list[dict[str, Any]],
) -> dict[str, Any]:
    all_columns = sorted({
        c
        for schema in schemas
        for c in schema.get("columns") or []
    })

    context_blob = "\n".join(
        "\n".join(x.get("context") or [])
        for x in contexts
    ).lower()
    ast_blob = "\n".join(
        x.get("source") or ""
        for x in ast_events
    ).lower()

    out = {}

    for semantic, terms in SEMANTIC_TERMS.items():
        candidates = []
        for col in all_columns:
            ncol = norm(col)
            score = 0
            reasons = []

            if any(norm(term) == ncol for term in terms):
                score += 100
                reasons.append("exact_semantic_alias")

            if ncol in context_blob:
                score += 20
                reasons.append("column_name_appears_in_proven_source_context")

            if ncol in ast_blob:
                score += 30
                reasons.append("column_name_appears_in_mapping_AST")

            if any(norm(term) in ncol or ncol in norm(term) for term in terms):
                score += 10
                reasons.append("semantic_token_similarity")

            if score > 0:
                candidates.append({
                    "column": col,
                    "score": score,
                    "reasons": reasons,
                })

        candidates.sort(key=lambda x: (-x["score"], x["column"]))
        out[semantic] = candidates[:30]

    return out


def infer_stream_roles(
    schemas: list[dict[str, Any]],
    candidates: dict[str, Any],
) -> list[dict[str, Any]]:
    best = {
        semantic: (
            vals[0]["column"] if vals and vals[0]["score"] >= 30 else None
        )
        for semantic, vals in candidates.items()
    }

    rows = []
    for schema in schemas:
        cols = set(schema["columns"])
        present = {
            semantic: col
            for semantic, col in best.items()
            if col is not None and norm(col) in {norm(c) for c in cols}
        }

        has_key = all(
            x in present for x in ("expiration", "right", "strike")
        )
        has_quote = any(x in present for x in ("bid", "ask"))
        has_greek = any(x in present for x in ("delta", "iv"))

        if has_key and has_quote and has_greek:
            role = "combined_quote_greek_candidate"
        elif has_key and has_greek:
            role = "greek_candidate"
        elif has_key and has_quote:
            role = "quote_candidate"
        else:
            role = "unresolved"

        rows.append({
            **schema,
            "candidate_role": role,
            "candidate_mapping": present,
        })

    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "inventory": repo / V158_INVENTORY_REL,
        "schema": repo / V158_SCHEMA_REL,
        "summary": repo / V158_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }
    for label, p in required.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    v158 = read_json(required["summary"])
    if v158.get("decision") != "PHYSICAL_SURFACE_AUTHORITY_STREAM_SCHEMA_BLOCKED":
        raise RuntimeError("v1.0.158 did not establish exact authority schema mapping gap")

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j_structure_valuation")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    inventory = read_json(required["inventory"])
    schemas = top_schema_signatures(inventory)
    contexts = authority_source_contexts(repo)
    ast_events = ast_mapping_events(repo)
    candidates = exact_column_candidates(schemas, contexts, ast_events)
    roles = infer_stream_roles(schemas, candidates)

    print("--- exact option-authority mapping recovery v1.0.159 ---")
    print("v1.0.158 status:             quote/Greek streams undiscovered")
    print("new raw-data guessing:       NO")
    print("evidence source 1:           actual v1.0.158 physical headers")
    print("evidence source 2:           accepted current-chain producer source")
    print("data materialization:        NO")
    print("Forecast mutation:           NO")
    print("Construction mutation:       NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- actual physical schema signatures ---")
    for i, schema in enumerate(schemas[:20], 1):
        print(f"schema {i}: files={schema['count']}")
        print(f"  columns: {schema['columns']}")
        print(f"  samples: {schema['sample_files'][:4]}")
        print(f"  prior type: {schema['prior_stream_types']}")
    print()

    print("--- accepted producer source evidence ---")
    print(f"source contexts:              {len(contexts)}")
    print(f"mapping AST events:           {len(ast_events)}")
    for row in contexts[:30]:
        print(f"{row['relative']}:{row['line_number']}")
        print(f"  trigger: {row['trigger_line']}")
        print(f"  semantic hits: {row['semantic_hits']}")
        for line in row["context"][:25]:
            print(f"    {line}")
    print()

    print("--- exact column candidates ---")
    for semantic, vals in candidates.items():
        print(f"{semantic}:")
        for rec in vals[:10]:
            print(
                f"  {rec['column']} score={rec['score']} "
                f"reasons={rec['reasons']}"
            )
    print()

    print("--- reconciled schema roles ---")
    role_counts = Counter(r["candidate_role"] for r in roles)
    for role, count in sorted(role_counts.items()):
        print(f"{role:<35} {count}")
    for rec in roles[:20]:
        print(
            f"role={rec['candidate_role']} files={rec['count']} "
            f"mapping={rec['candidate_mapping']}"
        )
        print(f"  columns={rec['columns']}")
    print()

    quote_schemas = [r for r in roles if r["candidate_role"] in {
        "quote_candidate", "combined_quote_greek_candidate"
    }]
    greek_schemas = [r for r in roles if r["candidate_role"] in {
        "greek_candidate", "combined_quote_greek_candidate"
    }]

    blockers = []
    if not quote_schemas:
        blockers.append("quote_schema_still_not_recovered")
    if not greek_schemas:
        blockers.append("greek_schema_still_not_recovered")

    ready = not blockers

    if ready:
        decision = "EXACT_OPTION_AUTHORITY_QUOTE_GREEK_MAPPING_RECOVERED"
        next_gate = "REPAIR_AND_RERUN_PHYSICAL_SURFACE_FORECAST_FEASIBILITY_AUDIT"
    else:
        decision = "EXACT_OPTION_AUTHORITY_MAPPING_STILL_INCOMPLETE"
        next_gate = "USE_ACCEPTED_CURRENT_CHAIN_MATERIALIZER_AS_SURFACE_DATA_ADAPTER"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    schema_path = out_dir / "actual_authority_schema_signatures_v1159.json"
    schema_path.write_text(
        json.dumps(schemas, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contexts_path = out_dir / "accepted_current_chain_source_contexts_v1159.json"
    contexts_path.write_text(
        json.dumps(contexts, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    ast_path = out_dir / "accepted_current_chain_mapping_ast_v1159.json"
    ast_path.write_text(
        json.dumps(ast_events, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    mapping_path = out_dir / "reconciled_authority_mapping_v1159.json"
    mapping_path.write_text(
        json.dumps(
            {
                "column_candidates": candidates,
                "schema_roles": roles,
            },
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_exact_option_authority_mapping_recovery_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "schema_signature_count": len(schemas),
        "source_context_count": len(contexts),
        "mapping_ast_event_count": len(ast_events),
        "role_counts": dict(role_counts),
        "quote_schema_count": len(quote_schemas),
        "greek_schema_count": len(greek_schemas),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": 0,
        "warnings": [],
        "next_gate": next_gate,
        "schema_signatures": str(schema_path),
        "source_contexts": str(contexts_path),
        "mapping_ast": str(ast_path),
        "reconciled_mapping": str(mapping_path),
    }

    summary_path = out_dir / "exact_option_authority_mapping_summary_v1159.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"schema_signature_count:       {len(schemas)}")
    print(f"source_context_count:         {len(contexts)}")
    print(f"mapping_ast_event_count:      {len(ast_events)}")
    print(f"quote_schema_count:           {len(quote_schemas)}")
    print(f"greek_schema_count:           {len(greek_schemas)}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {next_gate}")
    print(f"reconciled mapping:            {mapping_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
