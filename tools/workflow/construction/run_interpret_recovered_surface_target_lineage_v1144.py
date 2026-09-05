from __future__ import annotations

import argparse
import ast
import json
import math
import re
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.144"
DAY = "2026-08-27"

V143_SUMMARY_REL = Path(
    "artifacts/current_run/04_surface_target_lineage_trace_v1143/"
    "surface_target_lineage_trace_summary_v1143.json"
)
V143_EVIDENCE_REL = Path(
    "artifacts/current_run/04_surface_target_lineage_trace_v1143/"
    "surface_target_lineage_evidence_v1143.json"
)
V143_INVENTORY_REL = Path(
    "artifacts/current_run/04_surface_target_lineage_trace_v1143/"
    "forecast_v148_lineage_artifact_inventory_v1143.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_surface_target_interpretation_v1144"
)

SEARCH_ROOTS = (
    Path("src/signalforge/engines/forecasting"),
    Path("src/signalforge/decision_architecture"),
    Path("src/signalforge/engines/opportunity"),
    Path("config"),
    Path("tools/workflow"),
    Path("artifacts/current_run/02_forecast"),
)

TEXT_SUFFIXES = {
    ".py", ".json", ".jsonl", ".md", ".txt", ".yaml", ".yml", ".toml", ".csv"
}
MAX_FILE_BYTES = 12_000_000
MAX_HITS = 120
DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

FIELDS = ("skew_forecast", "term_structure_forecast")

TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")

# These classifications are deliberately strict. We only authorize a
# contract when the target expression itself demonstrates the semantic form.
CLASS_PATTERNS = {
    "future_minus_current_change": [
        re.compile(r"\bfuture[_a-z0-9]*\s*-\s*current[_a-z0-9]*", re.I),
        re.compile(r"\bforward[_a-z0-9]*\s*-\s*current[_a-z0-9]*", re.I),
        re.compile(r"\bnext[_a-z0-9]*\s*-\s*current[_a-z0-9]*", re.I),
        re.compile(r"\b[a-z0-9_]*future[a-z0-9_]*\s*-\s*[a-z0-9_]*current[a-z0-9_]*", re.I),
    ],
    "raw_difference_or_spread": [
        re.compile(r"\b[a-z0-9_]*(?:put|far|long|back)[a-z0-9_]*\s*-\s*[a-z0-9_]*(?:call|near|short|front)[a-z0-9_]*", re.I),
        re.compile(r"\bdiff(?:erence)?\s*\(", re.I),
        re.compile(r"\bspread\b", re.I),
    ],
    "absolute_future_level": [
        re.compile(r"\btarget\s*=\s*future[_a-z0-9]*\b", re.I),
        re.compile(r"\breturn\s+future[_a-z0-9]*\b", re.I),
        re.compile(r"\bfuture_(?:skew|term|surface|iv)\b", re.I),
    ],
    "normalized_factor": [
        re.compile(r"\bzscore\b", re.I),
        re.compile(r"\bz_score\b", re.I),
        re.compile(r"\bstandard(?:ize|ized|ization)\b", re.I),
        re.compile(r"\bnormalize(?:d|r|ation)?\b", re.I),
        re.compile(r"\bscaler\b", re.I),
        re.compile(r"\bfactor\b", re.I),
    ],
    "slope_or_curve_shape": [
        re.compile(r"\bslope\b", re.I),
        re.compile(r"\bgradient\b", re.I),
        re.compile(r"\bcurve\b", re.I),
        re.compile(r"\bterm_structure\b", re.I),
    ],
}

SURFACE_TERMS = {
    "skew_forecast": ("skew", "put", "call", "delta", "25d", "smile", "rr", "risk_reversal"),
    "term_structure_forecast": ("term", "far", "near", "front", "back", "expiry", "expiration", "slope", "curve"),
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def safe_text(path: Path) -> str | None:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


def iter_files(repo: Path):
    seen = set()
    for relroot in SEARCH_ROOTS:
        root = repo / relroot
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if not p.is_file():
                continue
            try:
                rel = str(p.relative_to(repo)).replace("\\", "/")
            except ValueError:
                continue
            if rel in seen:
                continue
            seen.add(rel)
            yield p, rel


def line_context(lines: list[str], lineno: int, radius: int = 7) -> list[str]:
    i = max(0, lineno - 1)
    return lines[max(0, i-radius):min(len(lines), i+radius+1)]


def text_search(repo: Path, term: str) -> list[dict[str, Any]]:
    low = term.lower()
    hits = []
    for p, rel in iter_files(repo):
        if p.suffix.lower() not in TEXT_SUFFIXES:
            continue
        text = safe_text(p)
        if text is None or low not in text.lower():
            continue
        lines = text.splitlines()
        for i, line in enumerate(lines, 1):
            if low in line.lower():
                hits.append({
                    "relative": rel,
                    "line_number": i,
                    "line": line,
                    "context": line_context(lines, i),
                })
                if len(hits) >= MAX_HITS:
                    return hits
    return hits


def ast_definitions(repo: Path, identifier: str) -> list[dict[str, Any]]:
    """
    Find places where identifier is defined/assigned or used as a mapping key.
    """
    low = identifier.lower()
    hits = []

    for p, rel in iter_files(repo):
        if p.suffix.lower() != ".py":
            continue
        text = safe_text(p)
        if text is None or low not in text.lower():
            continue
        try:
            tree = ast.parse(text, filename=str(p))
        except SyntaxError:
            continue
        lines = text.splitlines()

        for node in ast.walk(tree):
            kind = None
            lhs = None
            rhs = None

            if isinstance(node, ast.Assign):
                lhs = ", ".join(
                    ast.unparse(t) if hasattr(ast, "unparse") else "?"
                    for t in node.targets
                )
                rhs = ast.unparse(node.value) if hasattr(ast, "unparse") else None
                kind = "assign"
            elif isinstance(node, ast.AnnAssign):
                lhs = ast.unparse(node.target) if hasattr(ast, "unparse") else None
                rhs = ast.unparse(node.value) if node.value is not None and hasattr(ast, "unparse") else None
                kind = "annassign"
            elif isinstance(node, ast.keyword):
                lhs = node.arg
                rhs = ast.unparse(node.value) if hasattr(ast, "unparse") else None
                kind = "keyword"
            elif isinstance(node, ast.Dict):
                keys = []
                vals = []
                for k, v in zip(node.keys, node.values):
                    try:
                        keys.append(ast.literal_eval(k))
                    except Exception:
                        keys.append(ast.unparse(k) if k is not None and hasattr(ast, "unparse") else None)
                    vals.append(ast.unparse(v) if hasattr(ast, "unparse") else None)
                blob = " ".join(str(x) for x in keys + vals if x is not None)
                if low not in blob.lower():
                    continue
                lineno = getattr(node, "lineno", 0)
                hits.append({
                    "relative": rel,
                    "line_number": lineno,
                    "kind": "dict_literal",
                    "lhs": keys,
                    "rhs": vals,
                    "context": line_context(lines, lineno),
                })
                continue
            else:
                continue

            blob = f"{lhs or ''} {rhs or ''}".lower()
            if low not in blob:
                continue

            lineno = getattr(node, "lineno", 0)
            hits.append({
                "relative": rel,
                "line_number": lineno,
                "kind": kind,
                "lhs": lhs,
                "rhs": rhs,
                "context": line_context(lines, lineno),
            })
            if len(hits) >= MAX_HITS:
                return hits

    return hits


def recursive_json_hits(obj: Any, term: str, path: str = "$") -> list[dict[str, Any]]:
    low = term.lower()
    hits = []

    def rec(x: Any, pth: str):
        if len(hits) >= MAX_HITS:
            return
        if isinstance(x, dict):
            for k, v in x.items():
                kp = f"{pth}.{k}"
                if low in str(k).lower():
                    hits.append({
                        "path": kp,
                        "matched": "key",
                        "value": v if isinstance(v, (str, int, float, bool, type(None))) else None,
                        "parent": {
                            str(pk): pv
                            for pk, pv in list(x.items())[:30]
                            if isinstance(pv, (str, int, float, bool, type(None), list))
                        },
                    })
                if isinstance(v, str) and low in v.lower():
                    hits.append({
                        "path": kp,
                        "matched": "value",
                        "value": v,
                        "parent": {
                            str(pk): pv
                            for pk, pv in list(x.items())[:30]
                            if isinstance(pv, (str, int, float, bool, type(None), list))
                        },
                    })
                rec(v, kp)
        elif isinstance(x, list):
            for i, v in enumerate(x[:10000]):
                rec(v, f"{pth}[{i}]")

    rec(obj, path)
    return hits


def json_search(repo: Path, term: str) -> list[dict[str, Any]]:
    hits = []
    low = term.lower()
    for p, rel in iter_files(repo):
        if p.suffix.lower() != ".json":
            continue
        text = safe_text(p)
        if text is None or low not in text.lower():
            continue
        try:
            obj = json.loads(text)
        except Exception:
            continue
        for hit in recursive_json_hits(obj, term):
            hit["relative"] = rel
            hits.append(hit)
            if len(hits) >= MAX_HITS:
                return hits
    return hits


def direct_candidates(v143_evidence: dict[str, Any], field: str) -> list[str]:
    cls = (v143_evidence.get("lineage_classification") or {}).get(field) or {}
    direct = cls.get("direct_candidate_identifiers") or []
    out = []
    seen = set()
    for x in direct:
        ident = x.get("identifier")
        if not ident:
            continue
        low = str(ident).lower()
        if low in seen:
            continue
        seen.add(low)
        out.append(str(ident))
    return out


def evidence_blob(evidence: dict[str, Any]) -> str:
    parts = []
    for hit in evidence.get("ast_definitions") or []:
        parts.extend([
            str(hit.get("lhs") or ""),
            str(hit.get("rhs") or ""),
            "\n".join(hit.get("context") or []),
        ])
    for hit in evidence.get("text_hits") or []:
        parts.append("\n".join(hit.get("context") or []))
    for hit in evidence.get("json_hits") or []:
        parts.extend([
            str(hit.get("path") or ""),
            str(hit.get("value") or ""),
            json.dumps(hit.get("parent") or {}, default=str),
        ])
    return "\n".join(parts)


def classify_identifier(field: str, identifier: str, evidence: dict[str, Any]) -> dict[str, Any]:
    blob = evidence_blob(evidence)
    low = blob.lower()

    scores = {}
    pattern_examples = defaultdict(list)

    for cls, patterns in CLASS_PATTERNS.items():
        score = 0
        for pat in patterns:
            for m in pat.finditer(blob):
                score += 1
                if len(pattern_examples[cls]) < 12:
                    start = max(0, m.start() - 120)
                    end = min(len(blob), m.end() + 120)
                    pattern_examples[cls].append(blob[start:end])
        scores[cls] = score

    # Surface-specific semantic evidence is required as well.
    surface_hits = sorted({
        term for term in SURFACE_TERMS[field]
        if term.lower() in low
    })

    ranked = sorted(scores.items(), key=lambda x: (-x[1], x[0]))
    top_cls, top_score = ranked[0] if ranked else ("unknown", 0)
    second_score = ranked[1][1] if len(ranked) > 1 else 0

    if top_score == 0:
        status = "semantic_form_not_recovered"
    elif top_score == second_score and second_score > 0:
        status = "semantic_form_conflicting"
    elif not surface_hits:
        status = "semantic_form_suggested_but_surface_definition_missing"
    else:
        status = f"{top_cls}_supported"

    return {
        "field": field,
        "identifier": identifier,
        "status": status,
        "scores": scores,
        "surface_term_hits": surface_hits,
        "pattern_examples": dict(pattern_examples),
    }


def derive_binding_contract(field: str, classified: list[dict[str, Any]]) -> dict[str, Any]:
    supported = [
        x for x in classified
        if x["status"].endswith("_supported")
    ]

    if not supported:
        return {
            "field": field,
            "authorized": False,
            "semantic_class": None,
            "reason": "no exact recovered target expression supports an unambiguous semantic form",
        }

    classes = {
        x["status"].removesuffix("_supported")
        for x in supported
    }

    if len(classes) != 1:
        return {
            "field": field,
            "authorized": False,
            "semantic_class": None,
            "reason": f"recovered candidate identifiers imply conflicting semantic classes: {sorted(classes)}",
        }

    semantic_class = next(iter(classes))

    # This stage interprets target semantics only. It still does not decide the
    # exact per-contract interpolation geometry unless the expression proves it.
    return {
        "field": field,
        "authorized": True,
        "semantic_class": semantic_class,
        "supporting_identifiers": [
            x["identifier"] for x in supported
            if x["status"] == f"{semantic_class}_supported"
        ],
        "binding_implication": (
            "target semantic class is now recoverable; contract-level surface interpolation "
            "must preserve this semantic form and use observable current-chain geometry"
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "v143_summary": repo / V143_SUMMARY_REL,
        "v143_evidence": repo / V143_EVIDENCE_REL,
        "v143_inventory": repo / V143_INVENTORY_REL,
        "status": repo / WORKFLOW_STATUS_REL,
    }
    for label, p in required.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    v143_summary = read_json(required["v143_summary"])
    if v143_summary.get("decision") != "SURFACE_FORECAST_OUTPUT_LINEAGE_RECOVERED_TARGET_SEMANTICS_STILL_REQUIRE_INTERPRETATION":
        raise RuntimeError("v1.0.143 did not recover direct output lineage")

    status = read_json(required["status"])
    if status.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")
    if status.get("active_next_substage_id") != "04j_surface_binding":
        raise RuntimeError("workflow/current active substage is not 04j_surface_binding")

    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    v143_evidence = read_json(required["v143_evidence"])

    print("--- interpret recovered skew / term target lineage v1.0.144 ---")
    print(f"decision date:               {DAY}")
    print("active stage:                04j_structure_valuation / 04j_surface_binding")
    print("direct output lineage:       RECOVERED")
    print("surface formula applied:     NO")
    print("valuation metrics changed:   NO")
    print("candidate ranking:           NOT RUN")
    print("Execution adjustment:        NOT RUN")
    print("Strategy Family Eligibility: NOT USED")
    print()

    field_results = {}
    binding_contracts = {}

    for field in FIELDS:
        candidates = direct_candidates(v143_evidence, field)
        print(f"--- {field} recovered identifiers ---")
        print(f"candidate count:              {len(candidates)}")

        candidate_results = []

        for ident in candidates:
            ev = {
                "ast_definitions": ast_definitions(repo, ident),
                "text_hits": text_search(repo, ident),
                "json_hits": json_search(repo, ident),
            }
            cls = classify_identifier(field, ident, ev)
            candidate_results.append({
                "identifier": ident,
                "classification": cls,
                "evidence": ev,
            })

            print(f"identifier: {ident}")
            print(f"  status:                    {cls['status']}")
            print(f"  surface terms:             {cls['surface_term_hits']}")
            print(f"  semantic scores:           {cls['scores']}")

            # Surface the most direct AST definitions because these are the
            # strongest evidence for human review.
            for hit in ev["ast_definitions"][:6]:
                print(
                    f"  AST {hit['relative']}:{hit['line_number']} "
                    f"kind={hit['kind']} lhs={hit.get('lhs')!r} rhs={hit.get('rhs')!r}"
                )

            # Show JSON metadata where target lists/transforms are often stored.
            for hit in ev["json_hits"][:5]:
                print(
                    f"  JSON {hit['relative']} {hit['path']} "
                    f"value={hit.get('value')!r}"
                )

        field_results[field] = candidate_results
        binding_contracts[field] = derive_binding_contract(
            field,
            [x["classification"] for x in candidate_results],
        )

        print("field target contract:")
        print(json.dumps(binding_contracts[field], indent=2, sort_keys=True))
        print()

    both_authorized = all(
        binding_contracts[f]["authorized"]
        for f in FIELDS
    )

    semantic_classes = {
        f: binding_contracts[f].get("semantic_class")
        for f in FIELDS
    }

    if both_authorized:
        decision = "SKEW_TERM_TARGET_SEMANTICS_PROVEN"
        next_gate = "DESIGN_CONTRACT_LEVEL_SURFACE_BINDING_FROM_PROVEN_TARGET_SEMANTICS"
    else:
        decision = "SKEW_TERM_TARGET_SEMANTICS_STILL_AMBIGUOUS"
        next_gate = "RECOVER_MISSING_TARGET_EXPRESSION_OR_CALIBRATION_METADATA"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence_path = out_dir / "interpreted_surface_target_evidence_v1144.json"
    evidence_path.write_text(
        json.dumps(
            {
                "field_results": field_results,
                "binding_contracts": binding_contracts,
            },
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_interpreted_surface_target_semantics_contract",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "fields": binding_contracts,
        "semantic_classes": semantic_classes,
        "surface_binding_formula_applied": False,
        "surface_binding_authorized_for_design": both_authorized,
        "v1141_metrics_rank_ready": False,
        "candidate_retention_run": False,
        "execution_adjustment_applied": False,
        "historical_expectancy_filter_applied": False,
        "strategy_family_eligibility_used": False,
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "interpreted_surface_target_contract_v1144.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_interpreted_surface_target_lineage_summary",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "is_ready": True,
        "decision": decision,
        "skew_target_semantic_class": semantic_classes["skew_forecast"],
        "term_target_semantic_class": semantic_classes["term_structure_forecast"],
        "surface_binding_authorized_for_design": both_authorized,
        "surface_formula_applied": False,
        "v1141_metrics_rank_ready": False,
        "warning_count": 0,
        "warnings": [],
        "blocker_count": 0,
        "blockers": [],
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "interpreted_surface_target_lineage_summary_v1144.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- interpreted target compact ---")
    print(f"skew semantic class:          {semantic_classes['skew_forecast']}")
    print(f"term semantic class:          {semantic_classes['term_structure_forecast']}")
    print(f"surface design authorized:    {both_authorized}")
    print("surface formula applied:      False")
    print("v1.0.141 metrics rank-ready:  False")
    print()
    print("--- compact result ---")
    print("is_ready:                     True")
    print(f"decision:                     {decision}")
    print("warning_count:                0")
    print("blocker_count:                 0")
    print(f"next_gate:                     {next_gate}")
    print(f"evidence:                      {evidence_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
