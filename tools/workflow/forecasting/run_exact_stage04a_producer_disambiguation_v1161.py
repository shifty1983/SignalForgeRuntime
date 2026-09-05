
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

VERSION = "1.0.161"

CURRENT_CHAIN_DIR_REL = Path("artifacts/current_run/04_current_option_chain")
EXACT_OUTPUT_NAME = "signalforge_current_option_chain_20260827_v1120.jsonl"
EXACT_OUTPUT_REL = CURRENT_CHAIN_DIR_REL / EXACT_OUTPUT_NAME

WORKFLOW_FILES = (
    Path("workflow/current/signalforge_current_provenance_manifest.json"),
    Path("workflow/current/signalforge_current_stage_status.json"),
    Path("workflow/current/signalforge_current_workflow.json"),
    Path("workflow/current/CURRENT_WORKFLOW.lock.json"),
    Path("workflow/current/README.md"),
    Path("workflow/current/DECISIONS.md"),
)

V160_SUMMARY_REL = Path(
    "artifacts/current_run/04_accepted_current_chain_adapter_recovery_v1160/"
    "accepted_current_chain_adapter_summary_v1160.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_exact_stage04a_producer_disambiguation_v1161"
)

SEARCH_ROOTS = (
    Path("tools/workflow"),
    Path("src/signalforge"),
)

STAGE_TOKENS = (
    "04a_current_option_chain",
    "04_current_option_chain",
    "signalforge_current_option_chain_20260827_v1120",
    EXACT_OUTPUT_NAME,
)

DATE_TERMS = (
    "decision_date", "as_of", "as_of_date", "quote_date",
    "trade_date", "date",
)

AUTHORITY_TERMS = (
    "thetadata_option_normalized_authority_v1576",
    "option_normalized_authority",
    "source_normalized/options_data",
)

OUTPUT_FIELDS = (
    "symbol", "expiration", "strike", "option_type", "right",
    "bid", "ask", "delta", "implied_volatility",
    "open_interest", "volume", "underlying_price",
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0
MAX_SOURCE_BYTES = 8_000_000


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="ignore")


def norm_path(v: str) -> str:
    return str(v).replace("\\", "/").lower()


def extract_repo_paths(obj: Any, repo: Path) -> list[dict[str, Any]]:
    out = []
    seen = set()

    def rec(x: Any, breadcrumb: str):
        if isinstance(x, dict):
            for k, v in x.items():
                rec(v, f"{breadcrumb}.{k}")
            return
        if isinstance(x, list):
            for i, v in enumerate(x):
                rec(v, f"{breadcrumb}[{i}]")
            return
        if not isinstance(x, str):
            return

        s = x.strip()
        low = norm_path(s)
        if not any(tok.lower() in low for tok in STAGE_TOKENS):
            return

        # Pull path-like strings from the exact stage evidence.
        candidates = re.findall(
            r'(?:(?:[A-Za-z]:[\\/])|(?:tools[\\/])|(?:src[\\/])|(?:artifacts[\\/])|(?:workflow[\\/]))'
            r'[^"\']+\.(?:py|ps1|json|jsonl|csv|parquet|md)',
            s,
            flags=re.I,
        )
        if not candidates and (
            s.lower().endswith((".py", ".ps1", ".json", ".jsonl", ".csv", ".parquet"))
        ):
            candidates = [s]

        for candidate in candidates:
            c = candidate.strip().rstrip(" ,;)")
            key = norm_path(c)
            if key in seen:
                continue
            seen.add(key)

            p = Path(c)
            if not p.is_absolute():
                p = repo / c

            out.append({
                "value": c,
                "breadcrumb": breadcrumb,
                "exists": p.exists(),
                "resolved": str(p),
            })

    rec(obj, "$")
    return out


def sidecar_files(chain_dir: Path) -> list[Path]:
    if not chain_dir.exists():
        return []
    return sorted([
        p for p in chain_dir.rglob("*")
        if p.is_file()
        and p.name != EXACT_OUTPUT_NAME
        and p.suffix.lower() in {".json", ".md", ".txt", ".csv", ".ps1", ".py"}
    ])


def sidecar_evidence(repo: Path, chain_dir: Path) -> list[dict[str, Any]]:
    rows = []

    for p in sidecar_files(chain_dir):
        try:
            text = read_text(p)
        except OSError:
            continue

        low = text.lower()
        exact_hits = [
            tok for tok in STAGE_TOKENS
            if tok.lower() in low
        ]
        authority_hits = [
            tok for tok in AUTHORITY_TERMS
            if tok.lower() in low
        ]

        paths = re.findall(
            r'(?:(?:[A-Za-z]:[\\/])|(?:tools[\\/])|(?:src[\\/]))[^"\r\n]+?\.(?:py|ps1)',
            text,
            flags=re.I,
        )

        rows.append({
            "relative": str(p.relative_to(repo)).replace("\\", "/"),
            "exact_stage_hits": exact_hits,
            "authority_hits": authority_hits,
            "source_path_strings": paths[:100],
            "excerpt": text[:12000],
        })

    return rows


def exact_source_matches(repo: Path) -> list[dict[str, Any]]:
    rows = []

    for root_rel in SEARCH_ROOTS:
        root = repo / root_rel
        if not root.exists():
            continue

        for p in root.rglob("*"):
            if not p.is_file() or p.suffix.lower() not in {".py", ".ps1"}:
                continue
            try:
                if p.stat().st_size > MAX_SOURCE_BYTES:
                    continue
                text = read_text(p)
            except OSError:
                continue

            low = text.lower()
            exact_hits = [
                tok for tok in STAGE_TOKENS
                if tok.lower() in low
            ]
            if not exact_hits:
                continue

            authority_hits = [
                tok for tok in AUTHORITY_TERMS
                if tok.lower() in low
            ]

            rows.append({
                "relative": str(p.relative_to(repo)).replace("\\", "/"),
                "suffix": p.suffix.lower(),
                "exact_stage_hits": exact_hits,
                "authority_hits": authority_hits,
                "size_bytes": p.stat().st_size,
            })

    return rows


def signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, Any]:
    args = []
    pos = list(node.args.posonlyargs) + list(node.args.args)
    defaults = [None] * (len(pos) - len(node.args.defaults)) + list(node.args.defaults)

    for arg, default in zip(pos, defaults):
        try:
            d = ast.unparse(default) if default is not None else None
        except Exception:
            d = None
        args.append({"name": arg.arg, "kind": "positional", "default": d})

    for arg, default in zip(node.args.kwonlyargs, node.args.kw_defaults):
        try:
            d = ast.unparse(default) if default is not None else None
        except Exception:
            d = None
        args.append({"name": arg.arg, "kind": "keyword_only", "default": d})

    if node.args.vararg:
        args.append({"name": node.args.vararg.arg, "kind": "vararg", "default": None})
    if node.args.kwarg:
        args.append({"name": node.args.kwarg.arg, "kind": "kwarg", "default": None})

    return {"name": node.name, "arguments": args}


def function_source(text: str, node: ast.AST) -> str:
    try:
        return ast.get_source_segment(text, node) or ast.unparse(node)
    except Exception:
        try:
            return ast.unparse(node)
        except Exception:
            return ""


def analyze_python_source(repo: Path, rec: dict[str, Any]) -> dict[str, Any]:
    p = repo / rec["relative"]
    text = read_text(p)
    tree = ast.parse(text, filename=str(p))

    functions = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue

        src = function_source(text, node)
        low = src.lower()

        exact_hits = [
            tok for tok in STAGE_TOKENS
            if tok.lower() in low
        ]
        authority_hits = [
            tok for tok in AUTHORITY_TERMS
            if tok.lower() in low
        ]
        output_hits = [
            fld for fld in OUTPUT_FIELDS
            if fld.lower() in low
        ]

        sig = signature(node)
        date_args = [
            a["name"]
            for a in sig["arguments"]
            if any(dt in a["name"].lower() for dt in DATE_TERMS)
        ]

        # Strong scoring only for direct evidence from accepted 04a.
        score = 0
        reasons = []

        if EXACT_OUTPUT_NAME.lower() in low:
            score += 200
            reasons.append("exact_v1120_output_filename")
        if "signalforge_current_option_chain_20260827_v1120" in low:
            score += 160
            reasons.append("exact_v1120_output_stem")
        if "04_current_option_chain" in low:
            score += 120
            reasons.append("exact_stage_output_directory")
        if "04a_current_option_chain" in low:
            score += 120
            reasons.append("exact_workflow_stage_id")
        if authority_hits:
            score += 80
            reasons.append("normalized_authority_reference")
        if len(output_hits) >= 6:
            score += 60
            reasons.append("current_chain_output_contract")
        if date_args:
            score += 30
            reasons.append("date_argument")

        calls = []
        for x in ast.walk(node):
            if not isinstance(x, ast.Call):
                continue
            try:
                call_src = ast.unparse(x)
            except Exception:
                call_src = "<unparse_failed>"
            callee = None
            if isinstance(x.func, ast.Name):
                callee = x.func.id
            elif isinstance(x.func, ast.Attribute):
                try:
                    callee = ast.unparse(x.func)
                except Exception:
                    callee = x.func.attr
            calls.append({
                "line_number": getattr(x, "lineno", None),
                "callee": callee,
                "source": call_src[:3000],
            })

        functions.append({
            "function": node.name,
            "line_number": getattr(node, "lineno", None),
            "end_line_number": getattr(node, "end_lineno", None),
            "signature": sig,
            "date_arguments": date_args,
            "score": score,
            "reasons": reasons,
            "exact_stage_hits": exact_hits,
            "authority_hits": authority_hits,
            "output_field_hits": output_hits,
            "calls": calls,
        })

    # CLI options
    cli = []
    for x in ast.walk(tree):
        if not isinstance(x, ast.Call):
            continue
        fn = x.func.attr if isinstance(x.func, ast.Attribute) else (
            x.func.id if isinstance(x.func, ast.Name) else None
        )
        if fn != "add_argument":
            continue
        opts = [
            a.value for a in x.args
            if isinstance(a, ast.Constant) and isinstance(a.value, str)
        ]
        kws = {}
        for kw in x.keywords:
            try:
                kws[kw.arg] = ast.unparse(kw.value)
            except Exception:
                kws[kw.arg] = None
        cli.append({
            "line_number": getattr(x, "lineno", None),
            "options": opts,
            "keywords": kws,
        })

    return {
        **rec,
        "functions": sorted(
            functions,
            key=lambda x: (-x["score"], x["line_number"] or 10**9),
        ),
        "cli_options": cli,
    }


def select_candidate(source_reports: list[dict[str, Any]], provenance_paths: list[dict[str, Any]]):
    prov_norms = {
        norm_path(x["value"])
        for x in provenance_paths
        if x["value"].lower().endswith((".py", ".ps1"))
    }

    candidates = []

    for report in source_reports:
        rel_norm = norm_path(report["relative"])
        provenance_bonus = 0
        prov_reasons = []

        for p in prov_norms:
            if rel_norm.endswith(p) or p.endswith(rel_norm):
                provenance_bonus = 300
                prov_reasons.append("workflow_or_sidecar_provenance_exact_source_path")
                break

        if report["suffix"] == ".py":
            for fn in report.get("functions") or []:
                total = fn["score"] + provenance_bonus
                candidates.append({
                    "relative": report["relative"],
                    "function": fn["function"],
                    "line_number": fn["line_number"],
                    "signature": fn["signature"],
                    "date_arguments": fn["date_arguments"],
                    "score": total,
                    "base_score": fn["score"],
                    "reasons": fn["reasons"] + prov_reasons,
                    "authority_hits": fn["authority_hits"],
                    "output_field_hits": fn["output_field_hits"],
                })
        else:
            # PS1 source itself may be the exact entrypoint.
            base = 0
            reasons = []
            hits = report["exact_stage_hits"]
            if EXACT_OUTPUT_NAME in hits:
                base += 200
                reasons.append("exact_output_filename")
            if any("04_current_option_chain" in h for h in hits):
                base += 120
                reasons.append("exact_stage_directory")
            if report["authority_hits"]:
                base += 80
                reasons.append("normalized_authority_reference")
            candidates.append({
                "relative": report["relative"],
                "function": None,
                "line_number": None,
                "signature": None,
                "date_arguments": [],
                "score": base + provenance_bonus,
                "base_score": base,
                "reasons": reasons + prov_reasons,
                "authority_hits": report["authority_hits"],
                "output_field_hits": [],
            })

    candidates.sort(
        key=lambda x: (
            -x["score"],
            -len(x["output_field_hits"]),
            x["relative"],
            x["line_number"] or 10**9,
        )
    )

    selected = candidates[0] if candidates else None
    unique = False
    if selected:
        second = candidates[1] if len(candidates) > 1 else None
        if second is None or selected["score"] > second["score"]:
            unique = True
        elif (
            selected["score"] == second["score"]
            and len(selected["output_field_hits"]) > len(second["output_field_hits"])
        ):
            unique = True

    return candidates, selected, unique


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v160_summary": repo / V160_SUMMARY_REL,
        "exact_output": repo / EXACT_OUTPUT_REL,
    }
    for label, p in required.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    v160 = read_json(required["v160_summary"])
    if v160.get("decision") != "ACCEPTED_CURRENT_CHAIN_ADAPTER_RECOVERY_INCOMPLETE":
        raise RuntimeError("v1.0.160 did not establish adapter ambiguity")

    workflow_status = repo / "workflow/current/signalforge_current_stage_status.json"
    if not workflow_status.is_file():
        raise RuntimeError("workflow/current stage status missing")
    status = read_json(workflow_status)
    if status.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j_structure_valuation")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    print("--- exact Stage 04a producer disambiguation v1.0.161 ---")
    print(f"accepted output:              {repo / EXACT_OUTPUT_REL}")
    print("generic current-chain search: DISABLED")
    print("State-stage candidates:       EXCLUDED unless exact 04a evidence")
    print("workflow provenance:          REQUIRED evidence source")
    print("04a sidecars:                 REQUIRED evidence source")
    print("source execution:             NO")
    print("Forecast mutation:            NO")
    print("Construction mutation:        NO")
    print("Strategy Family Eligibility:  NOT USED")
    print()

    provenance_records = []
    provenance_paths = []

    for rel in WORKFLOW_FILES:
        p = repo / rel
        if not p.is_file():
            continue

        if p.suffix.lower() == ".json":
            obj = read_json(p)
            text = json.dumps(obj, default=str)
            if not any(tok.lower() in text.lower() for tok in STAGE_TOKENS):
                continue
            paths = extract_repo_paths(obj, repo)
        else:
            text = read_text(p)
            if not any(tok.lower() in text.lower() for tok in STAGE_TOKENS):
                continue
            paths = []
            for line_no, line in enumerate(text.splitlines(), 1):
                if not any(tok.lower() in line.lower() for tok in STAGE_TOKENS):
                    continue
                for match in re.findall(
                    r'(?:(?:tools[\\/])|(?:src[\\/])|(?:artifacts[\\/]))[^`\s"\']+\.(?:py|ps1|json|jsonl)',
                    line,
                    flags=re.I,
                ):
                    rp = repo / match
                    paths.append({
                        "value": match,
                        "breadcrumb": f"line:{line_no}",
                        "exists": rp.exists(),
                        "resolved": str(rp),
                    })

        provenance_records.append({
            "relative": str(rel).replace("\\", "/"),
            "paths": paths,
        })
        provenance_paths.extend(paths)

    sidecars = sidecar_evidence(repo, repo / CURRENT_CHAIN_DIR_REL)
    for rec in sidecars:
        for raw in rec.get("source_path_strings") or []:
            p = Path(raw)
            if not p.is_absolute():
                p = repo / raw
            provenance_paths.append({
                "value": raw,
                "breadcrumb": f"sidecar:{rec['relative']}",
                "exists": p.exists(),
                "resolved": str(p),
            })

    source_matches = exact_source_matches(repo)

    source_reports = []
    parse_failures = []
    for rec in source_matches:
        if rec["suffix"] == ".py":
            try:
                source_reports.append(analyze_python_source(repo, rec))
            except Exception as exc:
                parse_failures.append({
                    "relative": rec["relative"],
                    "error": f"{type(exc).__name__}: {exc}",
                })
        else:
            source_reports.append(rec)

    candidates, selected, unique = select_candidate(source_reports, provenance_paths)

    print("--- workflow / sidecar provenance ---")
    print(f"workflow records:             {len(provenance_records)}")
    print(f"sidecars inspected:           {len(sidecars)}")
    print(f"path references recovered:    {len(provenance_paths)}")
    for rec in provenance_paths[:50]:
        print(
            f"  {rec['value']} exists={rec['exists']} "
            f"source={rec['breadcrumb']}"
        )
    print()

    print("--- exact 04a source matches ---")
    print(f"source files:                 {len(source_matches)}")
    print(f"parse failures:               {len(parse_failures)}")
    for rec in source_matches[:50]:
        print(
            f"  {rec['relative']} exact={rec['exact_stage_hits']} "
            f"authority={rec['authority_hits']}"
        )
    print()

    print("--- exact producer candidates ---")
    for c in candidates[:40]:
        print(
            f"{c['relative']}::{c['function']} "
            f"score={c['score']} base={c['base_score']}"
        )
        print(f"  reasons: {c['reasons']}")
        print(f"  date args: {c['date_arguments']}")
        print(f"  output fields: {c['output_field_hits']}")
        if c["signature"]:
            print(f"  signature: {json.dumps(c['signature'], sort_keys=True)}")
    print()

    historical_date_binding = bool(selected and selected["date_arguments"])

    if selected:
        print("--- selected exact Stage 04a producer ---")
        print(f"source:                       {selected['relative']}")
        print(f"function:                     {selected['function']}")
        print(f"score:                        {selected['score']}")
        print(f"unique:                       {unique}")
        print(f"date arguments:               {selected['date_arguments']}")
        print(f"output fields:                {selected['output_field_hits']}")
        print()

    blockers = []

    if selected is None:
        blockers.append("no_exact_stage04a_producer_source_recovered")
    elif not unique:
        blockers.append("exact_stage04a_producer_still_ambiguous")

    if selected and unique:
        if historical_date_binding:
            decision = "EXACT_STAGE04A_PRODUCER_AND_HISTORICAL_DATE_BINDING_RECOVERED"
            next_gate = "RUN_BOUNDED_HISTORICAL_SURFACE_ADAPTER_CANARY"
            ready = True
        else:
            decision = "EXACT_STAGE04A_PRODUCER_RECOVERED_DATE_BINDING_REQUIRES_INTERNAL_TRACE"
            next_gate = "TRACE_SELECTED_STAGE04A_PRODUCER_TO_DATE_PARAMETERIZED_INTERNAL_LOADER"
            ready = True
    else:
        # If exact source is absent but provenance clearly names a missing old
        # creator, stop source archaeology and pivot to accepted artifact /
        # historical canonical source instead.
        existing_source_refs = [
            p for p in provenance_paths
            if p["exists"] and p["value"].lower().endswith((".py", ".ps1"))
        ]
        if not existing_source_refs and not source_matches:
            decision = "EXACT_STAGE04A_CREATOR_SOURCE_NOT_PRESENT_IN_REPOSITORY"
            next_gate = "USE_PROVEN_HISTORICAL_OPTION_FEATURE_AUTHORITY_FOR_SURFACE_AUDIT"
            ready = True
            blockers = []
        else:
            decision = "EXACT_STAGE04A_PRODUCER_DISAMBIGUATION_INCOMPLETE"
            next_gate = "RESOLVE_ONLY_TOP_EXACT_STAGE04A_PROVENANCE_REFERENCES"
            ready = False

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    provenance_path = out_dir / "stage04a_workflow_sidecar_provenance_v1161.json"
    provenance_path.write_text(
        json.dumps(
            {
                "workflow_records": provenance_records,
                "sidecars": sidecars,
                "path_references": provenance_paths,
            },
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    sources_path = out_dir / "exact_stage04a_source_analysis_v1161.json"
    sources_path.write_text(
        json.dumps(
            {
                "source_matches": source_matches,
                "source_reports": source_reports,
                "parse_failures": parse_failures,
            },
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    candidate_path = out_dir / "exact_stage04a_producer_candidates_v1161.json"
    candidate_path.write_text(
        json.dumps(
            {
                "candidates": candidates,
                "selected": selected,
                "selected_unique": unique,
                "historical_date_binding": historical_date_binding,
            },
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_exact_stage04a_producer_disambiguation_contract",
        "runtime_version": VERSION,
        "accepted_output": str(repo / EXACT_OUTPUT_REL),
        "evidence_contract": {
            "generic_current_chain_search_allowed": False,
            "exact_stage04a_tokens_required": True,
            "workflow_current_provenance_used": True,
            "stage04a_sidecar_provenance_used": True,
        },
        "selected_producer": selected,
        "selected_unique": unique,
        "historical_date_binding_proven": historical_date_binding,
        "forecast_mutated": False,
        "construction_mutated": False,
        "valuation_rerun": False,
        "strategy_family_eligibility_used": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "exact_stage04a_producer_contract_v1161.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_exact_stage04a_producer_disambiguation_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "workflow_provenance_record_count": len(provenance_records),
        "sidecar_count": len(sidecars),
        "source_match_count": len(source_matches),
        "candidate_count": len(candidates),
        "selected_source": selected["relative"] if selected else None,
        "selected_function": selected["function"] if selected else None,
        "selected_unique": unique,
        "historical_date_binding_proven": historical_date_binding,
        "warning_count": 0,
        "warnings": [],
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "provenance": str(provenance_path),
        "source_analysis": str(sources_path),
        "candidate_evidence": str(candidate_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "exact_stage04a_producer_summary_v1161.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"workflow_provenance_records:  {len(provenance_records)}")
    print(f"sidecar_count:                {len(sidecars)}")
    print(f"source_match_count:           {len(source_matches)}")
    print(f"candidate_count:              {len(candidates)}")
    print(f"selected_source:              {summary['selected_source']}")
    print(f"selected_function:            {summary['selected_function']}")
    print(f"selected_unique:              {unique}")
    print(f"historical_date_binding:      {historical_date_binding}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {next_gate}")
    print(f"candidate evidence:            {candidate_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
