from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path
from typing import Any


REPO = Path(".").resolve()
OUT = REPO / "artifacts/stage41a_daily_paper_trading_surface_locator"

SEARCH_ROOTS = [
    REPO / "src",
    REPO / "tools",
]

SURFACES = {
    "market_price_history": [
        "price", "prices", "market_price", "market_history", "ohlc", "ohlcv", "bars", "equity_price"
    ],
    "options_data": [
        "option", "options", "chain", "quote", "contract", "greeks", "iv"
    ],
    "regime": [
        "regime", "macro", "weekly_regime"
    ],
    "asset_behavior": [
        "asset_behavior", "behavior"
    ],
    "option_behavior": [
        "option_behavior", "options_behavior", "term_structure"
    ],
    "daily_decision": [
        "decision", "candidate", "eligibility", "execution_qualified", "selector", "leg_selection"
    ],
    "expectancy_selection": [
        "expectancy", "selection", "cohort", "pruned"
    ],
    "portfolio_construction": [
        "trade_sequence", "position_sizing", "allocator", "portfolio"
    ],
    "paper_execution": [
        "paper", "deployment", "execution", "order", "ticket", "ibkr", "broker"
    ],
}


def rel(path: Path) -> str:
    try:
        return path.relative_to(REPO).as_posix()
    except Exception:
        return path.as_posix()


def parse_module(path: Path) -> str | None:
    try:
        relative = path.relative_to(REPO / "src")
    except Exception:
        return None

    if relative.suffix != ".py":
        return None

    parts = list(relative.with_suffix("").parts)

    if parts[-1] == "__init__":
        return None

    return ".".join(parts)


def source_info(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8", errors="replace")
    has_argparse = "argparse" in text or "ArgumentParser" in text
    has_click = "click." in text
    has_main = "if __name__" in text or "def main" in text
    imports = []

    try:
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(alias.name)
            elif isinstance(node, ast.ImportFrom):
                imports.append(node.module or "")
    except Exception:
        pass

    return {
        "has_argparse": has_argparse,
        "has_click": has_click,
        "has_main": has_main,
        "imports": sorted(set(imports))[:50],
    }


def classify(path: Path) -> list[str]:
    lowered = path.as_posix().lower()
    hits = []

    for surface, tokens in SURFACES.items():
        if any(token in lowered for token in tokens):
            hits.append(surface)

    return hits


def help_probe(module: str) -> dict[str, Any]:
    try:
        result = subprocess.run(
            [sys.executable, "-m", module, "--help"],
            cwd=str(REPO),
            text=True,
            capture_output=True,
            timeout=12,
        )

        return {
            "module": module,
            "help_exit_code": result.returncode,
            "help_ok": result.returncode == 0,
            "stdout_head": result.stdout[:3000],
            "stderr_head": result.stderr[:3000],
        }
    except Exception as exc:
        return {
            "module": module,
            "help_exit_code": None,
            "help_ok": False,
            "error": repr(exc),
        }


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)

    files = []

    for root in SEARCH_ROOTS:
        if not root.exists():
            continue

        for path in root.rglob("*.py"):
            hits = classify(path)

            if not hits:
                continue

            info = source_info(path)
            module = parse_module(path)

            files.append({
                "path": rel(path),
                "module": module,
                "surface_hits": hits,
                **info,
            })

    # Probe likely executable modules only.
    probe_candidates = [
        item for item in files
        if item.get("module")
        and (
            item.get("has_argparse")
            or item.get("has_click")
            or item["path"].endswith("_cli.py")
        )
    ]

    help_reports = []
    for item in probe_candidates[:250]:
        help_reports.append(help_probe(item["module"]))

    by_surface: dict[str, list[dict[str, Any]]] = {surface: [] for surface in SURFACES}

    for item in files:
        for surface in item["surface_hits"]:
            by_surface[surface].append(item)

    surface_summary = {}

    for surface, items in by_surface.items():
        modules = [item for item in items if item.get("module")]
        cli_like = [
            item for item in items
            if item.get("has_argparse") or item.get("has_click") or item["path"].endswith("_cli.py")
        ]

        surface_summary[surface] = {
            "file_count": len(items),
            "module_count": len(modules),
            "cli_like_count": len(cli_like),
            "top_files": items[:25],
        }

    summary = {
        "adapter_type": "stage41a_daily_paper_trading_surface_locator",
        "artifact_type": "signalforge_stage41a_daily_paper_trading_surface_locator",
        "contract": "stage41a_daily_paper_trading_surface_locator",
        "is_ready": True,
        "closure_state": "daily_paper_trading_surfaces_located",
        "surface_summary": surface_summary,
        "help_report_count": len(help_reports),
        "help_ok_count": sum(1 for row in help_reports if row.get("help_ok")),
        "help_reports": help_reports,
        "paths": {
            "summary_path": "artifacts/stage41a_daily_paper_trading_surface_locator/signalforge_stage41a_daily_paper_trading_surface_locator_summary.json",
            "detail_path": "artifacts/stage41a_daily_paper_trading_surface_locator/signalforge_stage41a_daily_paper_trading_surface_locator_detail.json",
        },
    }

    detail = {
        **summary,
        "all_files": files,
    }

    (OUT / "signalforge_stage41a_daily_paper_trading_surface_locator_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    (OUT / "signalforge_stage41a_daily_paper_trading_surface_locator_detail.json").write_text(
        json.dumps(detail, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2, sort_keys=True))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
