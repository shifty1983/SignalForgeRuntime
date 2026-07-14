"""Select a real dated requirement bundle and generate its Research script."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import py_compile
import re
import subprocess
import sys
from pathlib import Path
from typing import Any


REPO_ROOT = Path.cwd()

DEFAULT_BUNDLES_PATH = (
    REPO_ROOT
    / "artifacts"
    / "stage41e27_dated_strategy_contract_requirements"
    / "signalforge_dated_symbol_contract_requirement_bundles.jsonl"
)

DEFAULT_GENERATOR_PATH = (
    REPO_ROOT
    / "tools"
    / "quantconnect"
    / "signalforge_quote_aware_requirement_retained_research_generator.py"
)

DEFAULT_TEMPLATE_PATH = (
    REPO_ROOT
    / "tools"
    / "quantconnect"
    / "templates"
    / "signalforge_quote_aware_retained_research_template.py"
)

DEFAULT_RETENTION_ENGINE_PATH = (
    REPO_ROOT
    / "src"
    / "signalforge"
    / "engines"
    / "options"
    / "contract_requirement_retention.py"
)

DEFAULT_OUTPUT_DIR = (
    REPO_ROOT
    / "artifacts"
    / "stage41e31_dated_bundle_research_script"
)


DISALLOWED_SOURCE_TOKENS = (
    "repaired_",
    "execution_qualified",
    "execution_rejected",
    "selected_trade",
    "portfolio_candidate",
)


def stable_json(
    value: Any,
) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def json_sha256(
    value: Any,
) -> str:
    return hashlib.sha256(
        stable_json(value).encode(
            "utf-8"
        )
    ).hexdigest()


def contains_key(
    value: Any,
    key: str,
) -> bool:
    if isinstance(value, dict):
        if key in value:
            return True

        return any(
            contains_key(child, key)
            for child in value.values()
        )

    if isinstance(value, list):
        return any(
            contains_key(child, key)
            for child in value
        )

    return False


def load_bundles(
    path: Path,
) -> list[dict[str, Any]]:
    bundles = []

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="replace",
    ) as handle:
        for line_number, line in enumerate(
            handle,
            start=1,
        ):
            line = line.strip()

            if not line:
                continue

            try:
                bundle = json.loads(line)
            except json.JSONDecodeError as error:
                raise RuntimeError(
                    f"{path}:{line_number}: {error}"
                ) from error

            if not isinstance(bundle, dict):
                raise RuntimeError(
                    f"{path}:{line_number}: "
                    "bundle is not an object"
                )

            bundles.append(bundle)

    if not bundles:
        raise RuntimeError(
            "No dated requirement bundles were found."
        )

    return bundles


def select_bundle(
    bundles: list[dict[str, Any]],
    *,
    symbol: str | None,
    decision_date: str | None,
) -> tuple[dict[str, Any], str]:
    filtered = bundles

    if symbol:
        normalized_symbol = (
            symbol.strip().upper()
        )

        filtered = [
            bundle
            for bundle in filtered
            if str(
                bundle.get("symbol")
                or ""
            ).strip().upper()
            == normalized_symbol
        ]

    if decision_date:
        filtered = [
            bundle
            for bundle in filtered
            if str(
                bundle.get(
                    "decision_date"
                )
                or ""
            ).strip()
            == decision_date
        ]

    if not filtered:
        raise RuntimeError(
            "No bundle matches the requested "
            "symbol/date filters."
        )

    if symbol or decision_date:
        selection_policy = (
            "explicit_symbol_or_date_filter"
        )

        filtered.sort(
            key=lambda bundle: (
                str(
                    bundle.get(
                        "decision_date"
                    )
                    or ""
                ),
                int(
                    bundle.get(
                        "strategy_count"
                    )
                    or 0
                ),
                int(
                    bundle.get(
                        "retention_requirement_count"
                    )
                    or 0
                ),
                str(
                    bundle.get(
                        "symbol"
                    )
                    or ""
                ),
            ),
            reverse=True,
        )

    else:
        selection_policy = (
            "latest_date_then_maximum_"
            "strategy_coverage"
        )

        latest_date = max(
            str(
                bundle.get(
                    "decision_date"
                )
                or ""
            )
            for bundle in filtered
        )

        filtered = [
            bundle
            for bundle in filtered
            if str(
                bundle.get(
                    "decision_date"
                )
                or ""
            )
            == latest_date
        ]

        filtered.sort(
            key=lambda bundle: (
                int(
                    bundle.get(
                        "strategy_count"
                    )
                    or 0
                ),
                int(
                    bundle.get(
                        "retention_requirement_count"
                    )
                    or 0
                ),
                int(
                    bundle.get(
                        "candidate_count"
                    )
                    or 0
                ),
                str(
                    bundle.get(
                        "symbol"
                    )
                    or ""
                ),
            ),
            reverse=True,
        )

    return (
        filtered[0],
        selection_policy,
    )


def assignment_literals(
    source: str,
) -> dict[str, Any]:
    tree = ast.parse(source)

    values = {}

    for node in tree.body:
        if not isinstance(
            node,
            ast.Assign,
        ):
            continue

        if len(node.targets) != 1:
            continue

        target = node.targets[0]

        if not isinstance(
            target,
            ast.Name,
        ):
            continue

        try:
            values[target.id] = (
                ast.literal_eval(
                    node.value
                )
            )
        except Exception:
            continue

    return values


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Select a real dated Stage 41E27 "
            "requirement bundle and generate a "
            "requirement-retained QuantConnect script."
        )
    )

    parser.add_argument(
        "--bundles",
        default=str(
            DEFAULT_BUNDLES_PATH
        ),
    )

    parser.add_argument(
        "--generator",
        default=str(
            DEFAULT_GENERATOR_PATH
        ),
    )

    parser.add_argument(
        "--template",
        default=str(
            DEFAULT_TEMPLATE_PATH
        ),
    )

    parser.add_argument(
        "--retention-engine",
        default=str(
            DEFAULT_RETENTION_ENGINE_PATH
        ),
    )

    parser.add_argument(
        "--output-dir",
        default=str(
            DEFAULT_OUTPUT_DIR
        ),
    )

    parser.add_argument(
        "--symbol",
    )

    parser.add_argument(
        "--decision-date",
    )

    args = parser.parse_args()

    bundles_path = Path(
        args.bundles
    )

    generator_path = Path(
        args.generator
    )

    template_path = Path(
        args.template
    )

    retention_engine_path = Path(
        args.retention_engine
    )

    output_dir = Path(
        args.output_dir
    )

    required_paths = (
        bundles_path,
        generator_path,
        template_path,
        retention_engine_path,
    )

    missing_paths = [
        str(path)
        for path in required_paths
        if not path.exists()
    ]

    if missing_paths:
        raise FileNotFoundError(
            f"Missing inputs: {missing_paths}"
        )

    bundles = load_bundles(
        bundles_path
    )

    selected_bundle, selection_policy = (
        select_bundle(
            bundles,
            symbol=args.symbol,
            decision_date=(
                args.decision_date
            ),
        )
    )

    symbol = str(
        selected_bundle.get(
            "symbol"
        )
        or ""
    ).strip().upper()

    decision_date = str(
        selected_bundle.get(
            "decision_date"
        )
        or ""
    ).strip()

    source_boundary = str(
        selected_bundle.get(
            "source_boundary"
        )
        or ""
    ).strip()

    blockers = []

    if not symbol:
        blockers.append(
            "selected_bundle_missing_symbol"
        )

    if not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}",
        decision_date,
    ):
        blockers.append(
            "selected_bundle_invalid_date"
        )

    if source_boundary != (
        "upstream_family_gated_"
        "strategy_candidates"
    ):
        blockers.append(
            "selected_bundle_not_from_"
            "upstream_candidate_boundary"
        )

    serialized_bundle = (
        stable_json(
            selected_bundle
        ).lower()
    )

    matched_downstream_tokens = [
        token
        for token
        in DISALLOWED_SOURCE_TOKENS
        if token in serialized_bundle
    ]

    if matched_downstream_tokens:
        blockers.append(
            "selected_bundle_contains_"
            "downstream_source_tokens"
        )

    if contains_key(
        selected_bundle,
        "top_contract_delta",
    ):
        blockers.append(
            "selected_bundle_uses_"
            "top_contract_delta"
        )

    if not selected_bundle.get(
        "retention_requirements"
    ):
        blockers.append(
            "selected_bundle_has_no_"
            "retention_requirements"
        )

    if blockers:
        raise RuntimeError(
            f"Selected bundle failed guards: "
            f"{blockers}"
        )

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    selected_bundle_path = (
        output_dir
        / (
            "signalforge_selected_dated_"
            "contract_requirement_bundle.json"
        )
    )

    selected_bundle_path.write_text(
        json.dumps(
            selected_bundle,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )

    safe_symbol = re.sub(
        r"[^A-Za-z0-9_-]+",
        "_",
        symbol.lower(),
    )

    date_token = decision_date.replace(
        "-",
        "",
    )

    output_name = (
        "quantconnect_quote_aware_"
        "requirement_retained_"
        f"{safe_symbol}_{date_token}.py"
    )

    generated_script_path = (
        output_dir
        / output_name
    )

    command = [
        sys.executable,
        str(generator_path),
        "--template",
        str(template_path),
        "--retention-engine",
        str(retention_engine_path),
        "--requirement-bundle",
        str(selected_bundle_path),
        "--output-dir",
        str(output_dir),
        "--output-name",
        output_name,
    ]

    generation_result = subprocess.run(
        command,
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )

    if generation_result.returncode != 0:
        raise RuntimeError(
            "Requirement-retained generator failed.\n"
            + generation_result.stdout
            + "\n"
            + generation_result.stderr
        )

    if not generated_script_path.exists():
        raise RuntimeError(
            "Generator did not create the "
            "expected Research script."
        )

    py_compile.compile(
        str(generated_script_path),
        doraise=True,
    )

    generation_report_path = (
        output_dir
        / (
            "signalforge_requirement_retained_"
            "research_script_generation.json"
        )
    )

    generation_report = json.loads(
        generation_report_path.read_text(
            encoding="utf-8-sig"
        )
    )

    generated_source = (
        generated_script_path.read_text(
            encoding="utf-8-sig"
        )
    )

    assignments = assignment_literals(
        generated_source
    )

    selected_bundle_sha256 = (
        json_sha256(
            selected_bundle
        )
    )

    checks = {
        "selected_bundle_is_upstream": (
            source_boundary
            == "upstream_family_gated_"
            "strategy_candidates"
        ),
        "no_downstream_source_tokens": (
            not matched_downstream_tokens
        ),
        "no_top_contract_delta": (
            not contains_key(
                selected_bundle,
                "top_contract_delta",
            )
            and "top_contract_delta"
            not in generated_source
        ),
        "bundle_symbol_matches_script": (
            assignments.get(
                "SYMBOLS"
            )
            == [symbol]
        ),
        "bundle_date_matches_script": (
            assignments.get(
                "QUOTE_DATES"
            )
            == [decision_date]
        ),
        "bundle_embedded_exactly": (
            assignments.get(
                "SIGNALFORGE_CONTRACT_"
                "REQUIREMENT_BUNDLE"
            )
            == selected_bundle
        ),
        "bundle_sha256_matches_report": (
            generation_report.get(
                "requirement_bundle_sha256"
            )
            == selected_bundle_sha256
        ),
        "retention_policy_matches": (
            assignments.get(
                "SIGNALFORGE_RETENTION_"
                "POLICY_VERSION"
            )
            == "contract_requirement_retention_v1"
        ),
        "raw_extraction_cap_disabled": (
            assignments.get(
                "MAX_ROWS_PER_SYMBOL_DATE"
            )
            is None
        ),
        "bounded_transport_limit_200": (
            "total_limit=200"
            in generated_source
        ),
        "retention_before_serialization": (
            generated_source.index(
                "_sf_retention_result ="
            )
            < generated_source.index(
                "start_label"
            )
        ),
    }

    is_ready = all(
        checks.values()
    )

    report = {
        "adapter_type": (
            "stage41e31_dated_bundle_"
            "research_script_adapter"
        ),
        "artifact_type": (
            "signalforge_dated_bundle_"
            "research_script_generation"
        ),
        "is_ready": is_ready,
        "selection_policy": (
            selection_policy
        ),
        "available_bundle_count": len(
            bundles
        ),
        "selected_bundle": {
            "symbol": symbol,
            "decision_date": (
                decision_date
            ),
            "candidate_count": (
                selected_bundle.get(
                    "candidate_count"
                )
            ),
            "strategy_count": (
                selected_bundle.get(
                    "strategy_count"
                )
            ),
            "strategies": (
                selected_bundle.get(
                    "strategies"
                )
            ),
            "retention_requirement_count": (
                selected_bundle.get(
                    "retention_requirement_count"
                )
            ),
            "source_boundary": (
                source_boundary
            ),
        },
        "selected_bundle_sha256": (
            selected_bundle_sha256
        ),
        "checks": checks,
        "paths": {
            "source_bundles": str(
                bundles_path
            ),
            "selected_bundle": str(
                selected_bundle_path
            ),
            "generated_script": str(
                generated_script_path
            ),
            "generation_report": str(
                generation_report_path
            ),
        },
        "canonical_mutation_policy": (
            "read_only_no_append"
        ),
    }

    report_path = (
        output_dir
        / (
            "signalforge_stage41e31_"
            "dated_bundle_research_"
            "script_validation.json"
        )
    )

    report_path.write_text(
        json.dumps(
            report,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )

    compact = {
        "is_ready": (
            report["is_ready"]
        ),
        "selection_policy": (
            report[
                "selection_policy"
            ]
        ),
        "available_bundle_count": (
            report[
                "available_bundle_count"
            ]
        ),
        "selected_bundle": (
            report[
                "selected_bundle"
            ]
        ),
        "checks": (
            report["checks"]
        ),
    }

    print(
        "\n--- Stage 41E31 dated bundle "
        "Research-script handoff compact ---"
    )

    print(
        json.dumps(
            compact,
            indent=2,
            sort_keys=True,
            default=str,
        )
    )

    print(
        "\nSelected bundle:",
        selected_bundle_path,
    )

    print(
        "Generated script:",
        generated_script_path,
    )

    print(
        "Report:",
        report_path,
    )

    return (
        0
        if is_ready
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
