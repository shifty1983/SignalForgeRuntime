from __future__ import annotations

import argparse
import ast
import json
import math
import pickletools
import re
import shutil
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.145"
DAY = "2026-08-27"

V143_EVIDENCE_REL = Path(
    "artifacts/current_run/04_surface_target_lineage_trace_v1143/"
    "surface_target_lineage_evidence_v1143.json"
)
V144_SUMMARY_REL = Path(
    "artifacts/current_run/04_surface_target_interpretation_v1144/"
    "interpreted_surface_target_lineage_summary_v1144.json"
)
V144_EVIDENCE_REL = Path(
    "artifacts/current_run/04_surface_target_interpretation_v1144/"
    "interpreted_surface_target_evidence_v1144.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_surface_target_metadata_recovery_v1145"
)

FIELDS = ("skew_forecast", "term_structure_forecast")

SEARCH_ROOTS = (
    Path("src/signalforge/engines/forecasting"),
    Path("src/signalforge/decision_architecture"),
    Path("config"),
    Path("tools/workflow"),
    Path("artifacts/current_run/02_forecast"),
    Path("artifacts"),
)

TEXT_SUFFIXES = {
    ".py", ".ps1", ".json", ".jsonl", ".md", ".txt", ".yaml", ".yml",
    ".toml", ".csv", ".ini", ".cfg",
}

SERIALIZED_SUFFIXES = {
    ".pkl", ".pickle", ".joblib", ".bin", ".model",
}

ARCHIVE_SUFFIXES = {
    ".zip", ".npz",
}

MAX_TEXT_BYTES = 16_000_000
MAX_SERIALIZED_BYTES = 250_000_000
MAX_ARCHIVE_MEMBER_BYTES = 8_000_000
MAX_HITS_PER_TERM = 150
MAX_BINARY_STRINGS_PER_FILE = 4000
MAX_PICKLE_STRINGS_PER_FILE = 2000

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

ASCII_RE = re.compile(rb"[\x20-\x7e]{4,}")
TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")

SEMANTIC_MARKERS = (
    "target", "targets", "label", "labels", "forward", "future",
    "change", "delta", "diff", "absolute", "level", "factor", "score",
    "normalized", "standardized", "zscore", "scaler", "inverse_transform",
    "calibration", "calibrator", "horizon", "skew", "term", "surface",
    "slope", "spread", "curve", "risk_reversal", "25d", "25_delta",
)

STRONG_EXPR_PATTERNS = {
    "future_minus_current_change": [
        re.compile(r"\b(?:future|forward|next)[A-Za-z0-9_]*\s*-\s*(?:current|spot|present)[A-Za-z0-9_]*", re.I),
        re.compile(r"\b[A-Za-z0-9_]*(?:future|forward|next)[A-Za-z0-9_]*\s*-\s*[A-Za-z0-9_]*(?:current|spot|present)[A-Za-z0-9_]*", re.I),
    ],
    "raw_difference_or_spread": [
        re.compile(r"\b[A-Za-z0-9_]*(?:put|far|back|long)[A-Za-z0-9_]*\s*-\s*[A-Za-z0-9_]*(?:call|near|front|short)[A-Za-z0-9_]*", re.I),
        re.compile(r"\bdiff(?:erence)?\s*\(", re.I),
    ],
    "absolute_future_level": [
        re.compile(r"\b(?:return|target|label)\s+.*\bfuture_[A-Za-z0-9_]+", re.I),
        re.compile(r"\bfuture_(?:skew|term|surface|iv)[A-Za-z0-9_]*\b", re.I),
    ],
    "normalized_factor": [
        re.compile(r"\b(?:zscore|z_score|standardized|normalized|factor|score|scaler|inverse_transform)\b", re.I),
    ],
    "slope_or_curve_shape": [
        re.compile(r"\b(?:slope|gradient|curve|term_structure)\b", re.I),
    ],
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def safe_text(path: Path) -> str | None:
    try:
        if path.stat().st_size > MAX_TEXT_BYTES:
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


def target_identifiers(v143: dict[str, Any], v144: dict[str, Any]) -> dict[str, list[str]]:
    out = {}

    v143_cls = v143.get("lineage_classification") or {}
    v144_results = v144.get("field_results") or {}

    for field in FIELDS:
        vals = []
        seen = set()

        for rec in (v143_cls.get(field) or {}).get("direct_candidate_identifiers") or []:
            ident = rec.get("identifier")
            if ident and str(ident).lower() not in seen:
                seen.add(str(ident).lower())
                vals.append(str(ident))

        for rec in v144_results.get(field) or []:
            ident = rec.get("identifier")
            if ident and str(ident).lower() not in seen:
                seen.add(str(ident).lower())
                vals.append(str(ident))

        out[field] = vals

    return out


def line_context(lines: list[str], lineno: int, radius: int = 6) -> list[str]:
    i = max(0, lineno - 1)
    return lines[max(0, i-radius):min(len(lines), i+radius+1)]


def text_hits_for_terms(repo: Path, terms: list[str]) -> list[dict[str, Any]]:
    lows = [(t, t.lower()) for t in terms]
    hits = []
    counts = Counter()

    for p, rel in iter_files(repo):
        if p.suffix.lower() not in TEXT_SUFFIXES:
            continue
        text = safe_text(p)
        if text is None:
            continue
        lowtext = text.lower()
        if not any(low in lowtext for _, low in lows):
            continue

        lines = text.splitlines()
        for i, line in enumerate(lines, 1):
            lowline = line.lower()
            matched = [t for t, low in lows if low in lowline]
            if not matched:
                continue

            for t in matched:
                if counts[t] >= MAX_HITS_PER_TERM:
                    continue
                ctx = line_context(lines, i)
                blob = "\n".join(ctx).lower()
                markers = [m for m in SEMANTIC_MARKERS if m in blob]
                hits.append({
                    "term": t,
                    "relative": rel,
                    "line_number": i,
                    "line": line,
                    "semantic_markers": markers,
                    "context": ctx,
                })
                counts[t] += 1

    return hits


def ast_target_builder_events(repo: Path, vocabulary: set[str]) -> list[dict[str, Any]]:
    """
    Recover likely label/target builders and calibration transforms.

    We select functions/assignments when:
      - they reference one of the recovered identifiers/fields, AND
      - nearby AST text includes target/label/forward/calibration/transform terms.
    """
    events = []
    vocab_low = {x.lower() for x in vocabulary}

    for p, rel in iter_files(repo):
        if p.suffix.lower() != ".py":
            continue
        text = safe_text(p)
        if text is None:
            continue

        lowtext = text.lower()
        if not any(v in lowtext for v in vocab_low):
            continue

        try:
            tree = ast.parse(text, filename=str(p))
        except SyntaxError:
            continue

        lines = text.splitlines()

        for node in ast.walk(tree):
            if not isinstance(
                node,
                (
                    ast.FunctionDef, ast.AsyncFunctionDef,
                    ast.Assign, ast.AnnAssign, ast.Return, ast.Call,
                ),
            ):
                continue

            try:
                src = ast.unparse(node)
            except Exception:
                src = ""

            lowsrc = src.lower()
            matched_vocab = sorted(v for v in vocab_low if v in lowsrc)
            if not matched_vocab:
                continue

            markers = [m for m in SEMANTIC_MARKERS if m in lowsrc]
            if not markers:
                continue

            lineno = getattr(node, "lineno", 0)
            end = getattr(node, "end_lineno", lineno)
            events.append({
                "relative": rel,
                "line_number": lineno,
                "end_line_number": end,
                "node_type": type(node).__name__,
                "matched_vocabulary": matched_vocab,
                "semantic_markers": markers,
                "source": src[:12000],
                "context": line_context(lines, lineno, 8) if lineno else [],
            })

    events.sort(
        key=lambda x: (
            -len(x["semantic_markers"]),
            x["relative"],
            x["line_number"],
        )
    )
    return events[:500]


def extract_ascii_strings(data: bytes) -> list[str]:
    out = []
    seen = set()
    for m in ASCII_RE.finditer(data):
        try:
            s = m.group(0).decode("ascii", errors="ignore")
        except Exception:
            continue
        if s in seen:
            continue
        seen.add(s)
        out.append(s)
        if len(out) >= MAX_BINARY_STRINGS_PER_FILE:
            break
    return out


def pickle_string_ops(path: Path) -> list[str]:
    out = []
    seen = set()

    try:
        data = path.read_bytes()
        if len(data) > MAX_SERIALIZED_BYTES:
            return []
    except OSError:
        return []

    try:
        for op, arg, pos in pickletools.genops(data):
            if op.name in {
                "SHORT_BINUNICODE", "BINUNICODE", "BINUNICODE8",
                "UNICODE", "STRING", "BINSTRING", "SHORT_BINSTRING",
            }:
                s = str(arg)
                if s not in seen:
                    seen.add(s)
                    out.append(s)
                    if len(out) >= MAX_PICKLE_STRINGS_PER_FILE:
                        break
    except Exception:
        return []

    return out


def relevant_binary_strings(strings: list[str], vocabulary: set[str]) -> list[dict[str, Any]]:
    vocab_low = {x.lower() for x in vocabulary}
    rows = []

    for s in strings:
        low = s.lower()
        matched_vocab = [v for v in vocab_low if v in low]
        markers = [m for m in SEMANTIC_MARKERS if m in low]

        if not matched_vocab and not (
            markers and any(x in low for x in ("skew", "term", "surface", "target", "label"))
        ):
            continue

        rows.append({
            "string": s,
            "matched_vocabulary": matched_vocab,
            "semantic_markers": markers,
        })

    return rows[:1000]


def serialized_metadata(repo: Path, vocabulary: set[str]) -> list[dict[str, Any]]:
    results = []

    for p, rel in iter_files(repo):
        if p.suffix.lower() not in SERIALIZED_SUFFIXES:
            continue

        try:
            size = p.stat().st_size
        except OSError:
            continue

        if size > MAX_SERIALIZED_BYTES:
            results.append({
                "relative": rel,
                "size_bytes": size,
                "status": "skipped_too_large",
                "deserialized": False,
            })
            continue

        try:
            data = p.read_bytes()
        except OSError:
            continue

        raw = relevant_binary_strings(extract_ascii_strings(data), vocabulary)
        pickled = []
        if p.suffix.lower() in {".pkl", ".pickle"}:
            pickled = relevant_binary_strings(pickle_string_ops(p), vocabulary)

        results.append({
            "relative": rel,
            "size_bytes": size,
            "status": "scanned_static_only",
            "deserialized": False,
            "raw_relevant_strings": raw,
            "pickle_opcode_relevant_strings": pickled,
        })

    return results


def archive_metadata(repo: Path, vocabulary: set[str]) -> list[dict[str, Any]]:
    results = []

    for p, rel in iter_files(repo):
        if p.suffix.lower() not in ARCHIVE_SUFFIXES:
            continue

        try:
            with zipfile.ZipFile(p, "r") as z:
                members = []
                for info in z.infolist():
                    rec = {
                        "name": info.filename,
                        "file_size": info.file_size,
                        "relevant_strings": [],
                    }

                    lowname = info.filename.lower()
                    if (
                        any(v.lower() in lowname for v in vocabulary)
                        or any(m in lowname for m in SEMANTIC_MARKERS)
                    ):
                        rec["filename_relevant"] = True
                    else:
                        rec["filename_relevant"] = False

                    if 0 < info.file_size <= MAX_ARCHIVE_MEMBER_BYTES:
                        try:
                            data = z.read(info)
                            rec["relevant_strings"] = relevant_binary_strings(
                                extract_ascii_strings(data),
                                vocabulary,
                            )[:200]
                        except Exception:
                            pass

                    if rec["filename_relevant"] or rec["relevant_strings"]:
                        members.append(rec)

                if members:
                    results.append({
                        "relative": rel,
                        "deserialized": False,
                        "members": members[:200],
                    })
        except Exception:
            continue

    return results


def strong_expression_evidence(blob: str) -> dict[str, Any]:
    scores = {}
    examples = defaultdict(list)

    for cls, patterns in STRONG_EXPR_PATTERNS.items():
        score = 0
        for pat in patterns:
            for m in pat.finditer(blob):
                score += 1
                if len(examples[cls]) < 20:
                    start = max(0, m.start() - 160)
                    end = min(len(blob), m.end() + 160)
                    examples[cls].append(blob[start:end])
        scores[cls] = score

    ranked = sorted(scores.items(), key=lambda x: (-x[1], x[0]))
    top = ranked[0] if ranked else ("unknown", 0)
    second = ranked[1] if len(ranked) > 1 else ("unknown", 0)

    if top[1] == 0:
        status = "no_strong_semantic_expression"
        semantic_class = None
    elif top[1] == second[1]:
        status = "conflicting_strong_semantic_expressions"
        semantic_class = None
    else:
        status = "strong_semantic_expression_recovered"
        semantic_class = top[0]

    return {
        "status": status,
        "semantic_class": semantic_class,
        "scores": scores,
        "examples": dict(examples),
    }


def field_blob(
    field: str,
    identifiers: list[str],
    text_hits: list[dict[str, Any]],
    ast_events: list[dict[str, Any]],
    serialized: list[dict[str, Any]],
    archives: list[dict[str, Any]],
) -> str:
    terms = {field.lower(), *(x.lower() for x in identifiers)}
    chunks = []

    for hit in text_hits:
        if hit["term"].lower() in terms:
            chunks.append("\n".join(hit["context"]))

    for ev in ast_events:
        if any(v in (ev.get("matched_vocabulary") or []) for v in terms):
            chunks.append(ev.get("source") or "")
            chunks.append("\n".join(ev.get("context") or []))

    for rec in serialized:
        for key in ("raw_relevant_strings", "pickle_opcode_relevant_strings"):
            for srec in rec.get(key) or []:
                low = (srec.get("string") or "").lower()
                if any(t in low for t in terms):
                    chunks.append(srec.get("string") or "")

    for rec in archives:
        for member in rec.get("members") or []:
            for srec in member.get("relevant_strings") or []:
                low = (srec.get("string") or "").lower()
                if any(t in low for t in terms):
                    chunks.append(srec.get("string") or "")

    return "\n".join(chunks)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "v143": repo / V143_EVIDENCE_REL,
        "v144_summary": repo / V144_SUMMARY_REL,
        "v144_evidence": repo / V144_EVIDENCE_REL,
        "status": repo / WORKFLOW_STATUS_REL,
    }
    for label, p in required.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    v144_summary = read_json(required["v144_summary"])
    if v144_summary.get("decision") != "SKEW_TERM_TARGET_SEMANTICS_STILL_AMBIGUOUS":
        raise RuntimeError("v1.0.144 did not establish ambiguous target semantics")

    status = read_json(required["status"])
    if status.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")
    if status.get("active_next_substage_id") != "04j_surface_binding":
        raise RuntimeError("workflow/current active substage is not 04j_surface_binding")

    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    v143 = read_json(required["v143"])
    v144 = read_json(required["v144_evidence"])

    identifiers = target_identifiers(v143, v144)
    vocabulary = set(FIELDS)
    for vals in identifiers.values():
        vocabulary.update(vals)

    print("--- recover missing surface target expression / calibration metadata v1.0.145 ---")
    print(f"decision date:               {DAY}")
    print("active stage:                04j_structure_valuation / 04j_surface_binding")
    print("v1.0.144 target semantics:   AMBIGUOUS")
    print("serialized object execution: PROHIBITED")
    print("pickle deserialization:      NO")
    print("static pickle opcode scan:   YES")
    print("binary string scan:          YES")
    print("surface formula applied:     NO")
    print("valuation metrics changed:   NO")
    print("Execution adjustment:        NOT RUN")
    print("Strategy Family Eligibility: NOT USED")
    print()

    for field in FIELDS:
        print(f"{field} recovered identifiers: {identifiers[field]}")

    text_hits = text_hits_for_terms(repo, sorted(vocabulary))
    ast_events = ast_target_builder_events(repo, vocabulary)
    serialized = serialized_metadata(repo, vocabulary)
    archives = archive_metadata(repo, vocabulary)

    print()
    print("--- static metadata inventory ---")
    print(f"text/config hits:             {len(text_hits)}")
    print(f"AST target/calibration events:{len(ast_events)}")
    print(f"serialized files scanned:    {len(serialized)}")
    print(f"archive files with evidence: {len(archives)}")
    print()

    field_semantics = {}

    for field in FIELDS:
        blob = field_blob(
            field,
            identifiers[field],
            text_hits,
            ast_events,
            serialized,
            archives,
        )
        sem = strong_expression_evidence(blob)
        field_semantics[field] = sem

        print(f"--- {field} metadata interpretation ---")
        print(f"status:                       {sem['status']}")
        print(f"semantic class:               {sem['semantic_class']}")
        print(f"scores:                       {sem['scores']}")

        for cls, examples in sem["examples"].items():
            if not examples:
                continue
            print(f"  {cls} examples:")
            for ex in examples[:5]:
                compact = " ".join(ex.split())
                print(f"    {compact[:420]}")
        print()

    both_strong = all(
        field_semantics[f]["status"] == "strong_semantic_expression_recovered"
        and field_semantics[f]["semantic_class"] is not None
        for f in FIELDS
    )

    if both_strong:
        decision = "SURFACE_TARGET_SEMANTICS_RECOVERED_FROM_STATIC_METADATA"
        next_gate = "DESIGN_CONTRACT_LEVEL_SURFACE_BINDING_FROM_PROVEN_TARGET_SEMANTICS"
    else:
        decision = "SURFACE_TARGET_METADATA_RECOVERY_STILL_INCOMPLETE"
        next_gate = "INSPECT_SPECIFIC_TARGET_BUILDER_OR_MODEL_SIDECAR_EVIDENCE"

    warnings = []
    skipped_large = [
        x["relative"] for x in serialized
        if x.get("status") == "skipped_too_large"
    ]
    if skipped_large:
        warnings.append(
            f"serialized_files_skipped_due_to_static_scan_size_limit:{len(skipped_large)}"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    text_path = out_dir / "surface_target_text_config_hits_v1145.jsonl"
    with text_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in text_hits:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    ast_path = out_dir / "surface_target_builder_ast_events_v1145.jsonl"
    with ast_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in ast_events:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    serialized_path = out_dir / "surface_target_serialized_static_metadata_v1145.json"
    serialized_path.write_text(
        json.dumps(serialized, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    archive_path = out_dir / "surface_target_archive_static_metadata_v1145.json"
    archive_path.write_text(
        json.dumps(archives, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    evidence = {
        "recovered_identifiers": identifiers,
        "field_semantics": field_semantics,
        "serialized_scan_policy": {
            "deserialized": False,
            "pickle_opcodes_static_only": True,
            "raw_binary_strings_static_only": True,
        },
        "skipped_large_serialized_files": skipped_large,
    }
    evidence_path = out_dir / "surface_target_metadata_interpretation_v1145.json"
    evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_surface_target_metadata_recovery_contract",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "fields": field_semantics,
        "surface_binding_authorized_for_design": both_strong,
        "surface_binding_formula_applied": False,
        "v1141_metrics_rank_ready": False,
        "candidate_retention_run": False,
        "execution_adjustment_applied": False,
        "historical_expectancy_filter_applied": False,
        "strategy_family_eligibility_used": False,
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "surface_target_metadata_recovery_contract_v1145.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_surface_target_metadata_recovery_summary",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "is_ready": True,
        "decision": decision,
        "skew_semantic_status": field_semantics["skew_forecast"]["status"],
        "skew_semantic_class": field_semantics["skew_forecast"]["semantic_class"],
        "term_semantic_status": field_semantics["term_structure_forecast"]["status"],
        "term_semantic_class": field_semantics["term_structure_forecast"]["semantic_class"],
        "surface_binding_authorized_for_design": both_strong,
        "surface_formula_applied": False,
        "v1141_metrics_rank_ready": False,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": 0,
        "blockers": [],
        "next_gate": next_gate,
        "text_hits": str(text_path),
        "ast_events": str(ast_path),
        "serialized_metadata": str(serialized_path),
        "archive_metadata": str(archive_path),
        "interpretation": str(evidence_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "surface_target_metadata_recovery_summary_v1145.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- target metadata compact ---")
    print(f"skew status:                  {summary['skew_semantic_status']}")
    print(f"skew class:                   {summary['skew_semantic_class']}")
    print(f"term status:                  {summary['term_semantic_status']}")
    print(f"term class:                   {summary['term_semantic_class']}")
    print(f"surface design authorized:    {summary['surface_binding_authorized_for_design']}")
    print("surface formula applied:      False")
    print("v1.0.141 metrics rank-ready:  False")
    print()
    print("--- compact result ---")
    print("is_ready:                     True")
    print(f"decision:                     {decision}")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print("blocker_count:                 0")
    print(f"next_gate:                     {next_gate}")
    print(f"text/config hits:              {text_path}")
    print(f"AST target events:             {ast_path}")
    print(f"serialized metadata:           {serialized_path}")
    print(f"archive metadata:              {archive_path}")
    print(f"interpretation:                {evidence_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
