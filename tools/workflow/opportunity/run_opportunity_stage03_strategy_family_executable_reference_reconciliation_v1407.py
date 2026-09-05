
from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import tokenize
from pathlib import Path
from typing import Any

VERSION = "1.0.407"

V1406_REL = Path(
    "artifacts/current_run/"
    "05_opportunity_strategy_family_authority_clearance_v1406/"
    "opportunity_strategy_family_authority_clearance_result_v1406.json"
)
V1406_MANIFEST_REL = Path(
    "artifacts/current_run/"
    "05_opportunity_strategy_family_authority_clearance_v1406/"
    "opportunity_strategy_family_authority_clearance_v1406.json"
)

STAGE03_REL = Path(
    "tools/workflow/opportunity/run_stage03_opportunity_v1059.py"
)
CORE_OPPORTUNITY_REL = Path(
    "src/signalforge/engines/opportunity/forecast_native.py"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "05_opportunity_stage03_strategy_family_executable_reference_reconciliation_v1407"
)

AUTHORITY_TERMS = (
    "strategy_family_eligibility",
    "eligible_strategy",
    "strategy_eligibility",
    "build_strategy_family_eligibility",
    "select_strategy_family",
    "strategy_family_selector",
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def source_context(lines: list[str], line_number: int, radius: int = 3):
    start = max(1, line_number - radius)
    end = min(len(lines), line_number + radius)
    return [
        {
            "line": i,
            "text": lines[i - 1].rstrip(),
        }
        for i in range(start, end + 1)
    ]


def lexical_hits(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8-sig", errors="strict")
    lines = text.splitlines()

    hits = []

    for line_number, line in enumerate(lines, 1):
        low = line.lower()
        terms = [term for term in AUTHORITY_TERMS if term in low]
        if terms:
            hits.append({
                "line": line_number,
                "terms": terms,
                "text": line.rstrip(),
                "context": source_context(lines, line_number),
            })

    return hits


def token_hits(path: Path) -> list[dict[str, Any]]:
    raw = path.read_bytes()
    encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
    text = raw.decode(encoding)
    lines = text.splitlines()

    hits = []

    reader = io.StringIO(text).readline

    for tok in tokenize.generate_tokens(reader):
        low = tok.string.lower()
        terms = [term for term in AUTHORITY_TERMS if term in low]
        if not terms:
            continue

        if tok.type == tokenize.NAME:
            category = "EXECUTABLE_NAME_TOKEN"
        elif tok.type == tokenize.STRING:
            category = "STRING_LITERAL"
        elif tok.type == tokenize.COMMENT:
            category = "COMMENT"
        else:
            category = tokenize.tok_name.get(tok.type, str(tok.type))

        hits.append({
            "line": tok.start[0],
            "column": tok.start[1],
            "token_type": tokenize.tok_name.get(tok.type, str(tok.type)),
            "category": category,
            "terms": terms,
            "token": tok.string,
            "context": source_context(lines, tok.start[0]),
        })

    return hits


def dotted_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = dotted_name(node.value)
        if base:
            return f"{base}.{node.attr}"
        return node.attr
    return None


class AuthorityVisitor(ast.NodeVisitor):
    def __init__(self, lines: list[str]):
        self.lines = lines
        self.hits: list[dict[str, Any]] = []

    def add(self, node: ast.AST, kind: str, symbol: str):
        low = symbol.lower()
        terms = [term for term in AUTHORITY_TERMS if term in low]
        if not terms:
            return

        line = getattr(node, "lineno", None)

        self.hits.append({
            "ast_kind": kind,
            "symbol": symbol,
            "terms": terms,
            "line": line,
            "column": getattr(node, "col_offset", None),
            "context": (
                source_context(self.lines, line)
                if isinstance(line, int)
                else []
            ),
        })

    def visit_Name(self, node: ast.Name):
        self.add(node, "Name", node.id)
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute):
        symbol = dotted_name(node)
        if symbol:
            self.add(node, "Attribute", symbol)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call):
        symbol = dotted_name(node.func)
        if symbol:
            self.add(node, "Call", symbol)
        self.generic_visit(node)

    def visit_Import(self, node: ast.Import):
        for alias in node.names:
            self.add(node, "Import", alias.name)
            if alias.asname:
                self.add(node, "ImportAlias", alias.asname)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom):
        module = node.module or ""
        self.add(node, "ImportFromModule", module)

        for alias in node.names:
            full = f"{module}.{alias.name}" if module else alias.name
            self.add(node, "ImportFromName", full)
            if alias.asname:
                self.add(node, "ImportFromAlias", alias.asname)

        self.generic_visit(node)


def ast_authority_hits(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8-sig", errors="strict")
    lines = text.splitlines()

    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError as exc:
        return {
            "parse_ok": False,
            "syntax_error": {
                "line": exc.lineno,
                "offset": exc.offset,
                "message": exc.msg,
                "text": exc.text,
            },
            "hits": [],
        }

    visitor = AuthorityVisitor(lines)
    visitor.visit(tree)

    # Deduplicate because a call can also contain Attribute/Name child hits.
    dedup = {}

    for hit in visitor.hits:
        key = (
            hit["ast_kind"],
            hit["symbol"],
            hit["line"],
            hit["column"],
        )
        dedup[key] = hit

    return {
        "parse_ok": True,
        "syntax_error": None,
        "hits": list(dedup.values()),
    }


def exact_contract_hits(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8-sig", errors="strict")
    lines = text.splitlines()

    none_lines = []
    used_false_lines = []
    used_true_lines = []

    for line_number, line in enumerate(lines, 1):
        compact = line.replace(" ", "")

        if (
            '"strategy_family_logic":"none"' in compact
            or "'strategy_family_logic':'none'" in compact
        ):
            none_lines.append({
                "line": line_number,
                "text": line.strip(),
                "context": source_context(lines, line_number),
            })

        if (
            '"strategy_family_logic_used":False' in compact
            or "'strategy_family_logic_used':False" in compact
        ):
            used_false_lines.append({
                "line": line_number,
                "text": line.strip(),
                "context": source_context(lines, line_number),
            })

        if (
            '"strategy_family_logic_used":True' in compact
            or "'strategy_family_logic_used':True" in compact
        ):
            used_true_lines.append({
                "line": line_number,
                "text": line.strip(),
                "context": source_context(lines, line_number),
            })

    return {
        "strategy_family_logic_none_assignments": none_lines,
        "strategy_family_logic_used_false_assignments": used_false_lines,
        "strategy_family_logic_used_true_assignments": used_true_lines,
    }


def analyze(path: Path) -> dict[str, Any]:
    lex = lexical_hits(path)
    tok = token_hits(path)
    ast_result = ast_authority_hits(path)
    contract = exact_contract_hits(path)

    executable_name_tokens = [
        rec for rec in tok
        if rec["category"] == "EXECUTABLE_NAME_TOKEN"
    ]
    string_or_comment_hits = [
        rec for rec in tok
        if rec["category"] in ("STRING_LITERAL", "COMMENT")
    ]

    return {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "lexical_hit_count": len(lex),
        "lexical_hits": lex,
        "token_hit_count": len(tok),
        "executable_name_token_hit_count": len(executable_name_tokens),
        "executable_name_token_hits": executable_name_tokens,
        "string_or_comment_hit_count": len(string_or_comment_hits),
        "string_or_comment_hits": string_or_comment_hits,
        "ast_parse_ok": ast_result["parse_ok"],
        "ast_syntax_error": ast_result["syntax_error"],
        "ast_executable_authority_hit_count": len(ast_result["hits"]),
        "ast_executable_authority_hits": ast_result["hits"],
        "contract_hits": contract,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1406_path = repo / V1406_REL
    v1406_manifest_path = repo / V1406_MANIFEST_REL
    stage03_path = repo / STAGE03_REL
    core_path = repo / CORE_OPPORTUNITY_REL

    for label, path in (
        ("v1406 result", v1406_path),
        ("v1406 manifest", v1406_manifest_path),
        ("Stage 03 Opportunity producer", stage03_path),
        ("core Opportunity producer", core_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1406 = read_json(v1406_path)
    v1406_manifest = read_json(v1406_manifest_path)

    blockers = []

    if v1406.get("is_ready") is not False:
        blockers.append("v1406_not_blocked_as_expected")

    if v1406.get("decision") != (
        "OPPORTUNITY_STRATEGY_FAMILY_AUTHORITY_CLEARANCE_BLOCKED"
    ):
        blockers.append("v1406_decision_mismatch")

    if v1406.get("blocker_count") != 1:
        blockers.append(
            f"v1406_blocker_count_not_1:{v1406.get('blocker_count')}"
        )

    expected_blocker_prefix = (
        "producer_contains_strategy_eligibility_or_selector_terms:"
    )

    reported = v1406.get("blockers") or []
    matching = [
        x for x in reported
        if str(x).startswith(expected_blocker_prefix)
    ]

    if len(matching) != 1:
        blockers.append(
            f"v1406_expected_source_blocker_count_not_1:{len(matching)}"
        )

    if v1406.get(
        "matrix_metadata_strategy_family_inert_null"
    ) is not True:
        blockers.append("v1406_matrix_metadata_not_inert_null")

    if v1406.get(
        "strategy_family_bias_inert_null"
    ) is not True:
        blockers.append("v1406_strategy_family_bias_not_inert_null")

    if v1406.get(
        "provenance_strategy_family_logic_uniform_none"
    ) is not True:
        blockers.append("v1406_provenance_not_uniform_none")

    if v1406.get(
        "producer_non_none_strategy_family_logic_count"
    ) != 0:
        blockers.append("v1406_non_none_family_logic_present")

    if v1406.get(
        "tracker_strategy_family_gate_count"
    ) != 0:
        blockers.append("v1406_tracker_gate_present")

    stage03 = analyze(stage03_path)
    core = analyze(core_path)

    if not stage03["ast_parse_ok"]:
        blockers.append("stage03_ast_parse_failed")

    if not core["ast_parse_ok"]:
        blockers.append("core_opportunity_ast_parse_failed")

    # v1406 reported two lexical authority-term hits in the Stage 03 producer.
    # We reconcile them based on AST/token category, not substring presence.
    if stage03["lexical_hit_count"] != 2:
        blockers.append(
            f"stage03_lexical_hit_count_not_2:{stage03['lexical_hit_count']}"
        )

    if stage03["ast_executable_authority_hit_count"] != 0:
        blockers.append(
            "stage03_has_executable_strategy_eligibility_or_selector_refs:"
            + str(stage03["ast_executable_authority_hit_count"])
        )

    if stage03["executable_name_token_hit_count"] != 0:
        blockers.append(
            "stage03_has_executable_name_tokens_for_authority_terms:"
            + str(stage03["executable_name_token_hit_count"])
        )

    if core["ast_executable_authority_hit_count"] != 0:
        blockers.append(
            "core_opportunity_has_executable_strategy_eligibility_or_selector_refs:"
            + str(core["ast_executable_authority_hit_count"])
        )

    if core["executable_name_token_hit_count"] != 0:
        blockers.append(
            "core_opportunity_has_executable_name_tokens_for_authority_terms:"
            + str(core["executable_name_token_hit_count"])
        )

    none_assignments = (
        stage03["contract_hits"][
            "strategy_family_logic_none_assignments"
        ]
    )

    used_true_assignments = (
        stage03["contract_hits"][
            "strategy_family_logic_used_true_assignments"
        ]
    )

    if not none_assignments:
        blockers.append(
            "stage03_missing_explicit_strategy_family_logic_none"
        )

    if used_true_assignments:
        blockers.append(
            "stage03_sets_strategy_family_logic_used_true"
        )

    # Ensure the two lexical hits are explainable entirely by non-executable
    # token categories. A line may contain more than one token hit, so compare
    # line sets rather than raw token counts.
    lexical_lines = {
        rec["line"]
        for rec in stage03["lexical_hits"]
    }

    passive_token_lines = {
        rec["line"]
        for rec in stage03["string_or_comment_hits"]
    }

    unexplained_lexical_lines = sorted(
        lexical_lines - passive_token_lines
    )

    if unexplained_lexical_lines:
        blockers.append(
            "stage03_lexical_authority_lines_not_explained_by_strings_comments:"
            + ",".join(str(x) for x in unexplained_lexical_lines)
        )

    ready = not blockers

    interpretation = {
        "artifact_type":
            "signalforge_opportunity_stage03_strategy_family_executable_reference_reconciliation",
        "runtime_version":
            VERSION,
        "status":
            "CLEARED_LEXICAL_FALSE_POSITIVE"
            if ready
            else "BLOCKED",
        "stage03_analysis":
            stage03,
        "core_opportunity_analysis":
            core,
        "interpretation": {
            "v1406_two_textual_hits_executable":
                False if ready else None,
            "v1406_two_textual_hits_classification":
                "STRING_OR_COMMENT_ONLY"
                if ready
                else "UNRESOLVED",
            "stage03_executable_strategy_family_eligibility_refs":
                0 if ready else None,
            "stage03_executable_strategy_family_selector_refs":
                0 if ready else None,
            "core_executable_strategy_family_eligibility_refs":
                0 if ready else None,
            "current_opportunity_strategy_family_authority":
                False if ready else None,
        },
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    interpretation_path = (
        out_dir
        / "opportunity_stage03_strategy_family_executable_reference_reconciliation_v1407.json"
    )
    write_json(interpretation_path, interpretation)

    result = {
        "artifact_type":
            "signalforge_opportunity_stage03_strategy_family_executable_reference_reconciliation_result",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "V1406_SOURCE_TERM_BLOCKER_CLEARED_NONEXECUTABLE_LEXICAL_REFERENCES_ONLY"
            if ready
            else "OPPORTUNITY_STAGE03_EXECUTABLE_REFERENCE_RECONCILIATION_BLOCKED"
        ),
        "v1406_lexical_hit_count":
            stage03["lexical_hit_count"],
        "stage03_executable_name_token_hit_count":
            stage03["executable_name_token_hit_count"],
        "stage03_ast_executable_authority_hit_count":
            stage03["ast_executable_authority_hit_count"],
        "stage03_string_or_comment_hit_count":
            stage03["string_or_comment_hit_count"],
        "stage03_unexplained_lexical_lines":
            unexplained_lexical_lines,
        "core_ast_executable_authority_hit_count":
            core["ast_executable_authority_hit_count"],
        "core_executable_name_token_hit_count":
            core["executable_name_token_hit_count"],
        "strategy_family_logic_none_assignment_count":
            len(none_assignments),
        "strategy_family_logic_used_true_assignment_count":
            len(used_true_assignments),
        "strategy_family_eligibility_authority":
            False if ready else None,
        "strategy_family_selection_authority":
            False if ready else None,
        "construction_authority":
            False if ready else None,
        "opportunity_role":
            "CHARACTERIZATION_CONTEXT",
        "opportunity_rebuild_required":
            False if ready else None,
        "forecast_mutation":
            False,
        "opportunity_mutation":
            False,
        "workflow_mutation":
            False,
        "interpretation_manifest":
            str(interpretation_path),
        "interpretation_manifest_sha256":
            sha256_file(interpretation_path),
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "REVALIDATE_CLOSED_FORECAST_EXISTING_OPPORTUNITY_HANDOFF_WITH_V1407_CLEARANCE"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1407_BLOCKERS"
        ),
    }

    result_path = (
        out_dir
        / "opportunity_stage03_strategy_family_executable_reference_reconciliation_result_v1407.json"
    )
    write_json(result_path, result)

    print(
        "--- Opportunity Stage 03 strategy-family executable reference "
        "reconciliation v1.0.407 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(
        f"v1406_lexical_hit_count:          "
        f"{stage03['lexical_hit_count']}"
    )
    print(
        f"stage03_executable_name_tokens:   "
        f"{stage03['executable_name_token_hit_count']}"
    )
    print(
        f"stage03_ast_executable_refs:      "
        f"{stage03['ast_executable_authority_hit_count']}"
    )
    print(
        f"stage03_string_or_comment_hits:   "
        f"{stage03['string_or_comment_hit_count']}"
    )
    print(
        f"stage03_unexplained_lexical_lines:"
        f"{unexplained_lexical_lines}"
    )
    print(
        f"core_ast_executable_refs:         "
        f"{core['ast_executable_authority_hit_count']}"
    )
    print(
        f"core_executable_name_tokens:      "
        f"{core['executable_name_token_hit_count']}"
    )
    print(
        f"strategy_family_logic_none_assignments:"
        f"{len(none_assignments)}"
    )
    print(
        f"strategy_family_logic_used_true_assignments:"
        f"{len(used_true_assignments)}"
    )
    print(
        "strategy_family_eligibility_authority:"
        f"{result['strategy_family_eligibility_authority']}"
    )
    print(
        "strategy_family_selection_authority:"
        f"{result['strategy_family_selection_authority']}"
    )
    print(
        "construction_authority:           "
        f"{result['construction_authority']}"
    )
    print(
        "opportunity_role:                 "
        "CHARACTERIZATION_CONTEXT"
    )
    print(
        f"opportunity_rebuild_required:     "
        f"{result['opportunity_rebuild_required']}"
    )
    print("forecast_mutation:                False")
    print("opportunity_mutation:             False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    if stage03["lexical_hits"]:
        print()
        print("--- Stage 03 lexical hits ---")
        for rec in stage03["lexical_hits"]:
            print(
                f"line {rec['line']}: terms={rec['terms']} :: "
                f"{rec['text']}"
            )

    if stage03["token_hits"] if "token_hits" in stage03 else False:
        pass

    if stage03["string_or_comment_hits"]:
        print()
        print("--- classified non-executable token hits ---")
        for rec in stage03["string_or_comment_hits"]:
            print(
                f"line {rec['line']} {rec['category']}: "
                f"{rec['token'][:500]}"
            )

    if stage03["ast_executable_authority_hits"]:
        print()
        print("--- executable AST authority hits ---")
        for rec in stage03["ast_executable_authority_hits"]:
            print(
                f"line {rec['line']} {rec['ast_kind']} "
                f"{rec['symbol']}"
            )

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"interpretation_manifest:           {interpretation_path}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
