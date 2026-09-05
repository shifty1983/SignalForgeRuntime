from __future__ import annotations

import argparse
import ast
from pathlib import Path


REPLACEMENT = r"""
def load_stage04_helpers(repo):
    import importlib.util
    import sys
    from pathlib import Path

    repo = Path(repo).resolve()
    runner = repo / STAGE04_RUNNER_REL
    if not runner.is_file():
        raise RuntimeError(f"accepted Stage 04 runner missing: {runner}")

    module_name = "_signalforge_accepted_stage04_v1065_physical_producer"
    spec = importlib.util.spec_from_file_location(module_name, runner)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not load accepted Stage 04 runner: {runner}")

    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    spec.loader.exec_module(mod)

    required = ("zrows", "chain_rows")
    missing = [
        name
        for name in required
        if not callable(getattr(mod, name, None))
    ]
    if missing:
        raise RuntimeError(
            "accepted Stage 04 physical producer lacks required functions: "
            + ",".join(missing)
        )

    stage04_day = str(getattr(mod, "DAY", "") or "")[:10]
    if stage04_day != DAY:
        raise RuntimeError(
            f"Stage 04 physical producer decision-date mismatch: "
            f"{stage04_day!r} != {DAY!r}"
        )

    rel = getattr(mod, "REL", None)
    if not isinstance(rel, dict) or "option_root" not in rel:
        raise RuntimeError(
            "accepted Stage 04 physical producer does not expose REL['option_root']"
        )

    stage04_option_root = Path(rel["option_root"])
    if stage04_option_root != OPTION_ROOT_REL:
        raise RuntimeError(
            "Stage 04/05 option-authority binding mismatch: "
            f"stage04={stage04_option_root} stage05={OPTION_ROOT_REL}"
        )

    return mod
""".strip()


def replace_function(source: str, function_name: str, replacement: str) -> str:
    tree = ast.parse(source)
    node = None
    for item in tree.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == function_name:
            node = item
            break
    if node is None:
        raise RuntimeError(f"function not found: {function_name}")

    lines = source.splitlines(keepends=True)
    start = node.lineno - 1
    end = node.end_lineno
    return "".join(lines[:start]) + replacement.rstrip() + "\n\n" + "".join(lines[end:])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    directory = repo / "tools" / "workflow" / "construction"
    source_path = directory / "run_stage05_construction_preflight_v1069.py"
    target_path = directory / "run_stage05_construction_preflight_v1074.py"

    if not source_path.is_file():
        raise RuntimeError(f"required clean v1.0.69 source absent: {source_path}")

    source = source_path.read_text(encoding="utf-8")
    patched = replace_function(source, "load_stage04_helpers", REPLACEMENT)

    replacements = {
        'stage04.read_zst_date_rows(paths["at_time_quote"], DAY)':
            'stage04.zrows(paths["at_time_quote"], DAY)',
        'stage04.read_zst_date_rows(paths["greeks_eod"], DAY)':
            'stage04.zrows(paths["greeks_eod"], DAY)',
        'stage04.read_zst_date_rows(paths["open_interest"], DAY)':
            'stage04.zrows(paths["open_interest"], DAY)',
        'stage04.canonical_chain_rows(':
            'stage04.chain_rows(',
    }
    for old, new in replacements.items():
        count = patched.count(old)
        if count != 1:
            raise RuntimeError(
                f"expected exactly one worker binding {old!r}, found {count}"
            )
        patched = patched.replace(old, new, 1)

    # Give the repaired runner a distinct identity while preserving all
    # v1.0.69 preflight semantics outside the physical Stage 04 binding.
    patched = patched.replace("v1069", "v1074")
    patched = patched.replace("v1.0.69", "v1.0.74")
    patched = patched.replace("1.0.69", "1.0.74")

    target_path.write_text(patched, encoding="utf-8", newline="\n")

    installed = target_path.read_text(encoding="utf-8")
    checks = {
        "physical_zrows_binding":
            'stage04.zrows(paths["at_time_quote"], DAY)' in installed
            and 'stage04.zrows(paths["greeks_eod"], DAY)' in installed
            and 'stage04.zrows(paths["open_interest"], DAY)' in installed,
        "physical_chain_rows_binding":
            "stage04.chain_rows(" in installed,
        "stale_helper_call_removed":
            "stage04.read_zst_date_rows(" not in installed
            and "stage04.canonical_chain_rows(" not in installed,
        "accepted_stage04_runner_preserved":
            "run_stage04_feature_native_eligibility_v1065.py" in installed,
        "normalized_option_authority_preserved":
            "thetadata_option_normalized_authority_v1576" in installed,
    }
    failed = [name for name, ok in checks.items() if not ok]
    if failed:
        raise RuntimeError(
            "v1.0.74 installed-runner verification failed: " + ",".join(failed)
        )

    print("--- Stage 05 v1.0.74 physical Stage 04 binding overlay built ---")
    print(f"source: {source_path}")
    print(f"target: {target_path}")
    print("Stage 04 producer: accepted v1.0.65 zrows + chain_rows")
    print("option authority:  locked to same normalized v1.5.76 root")
    print("Construction logic: unchanged from v1.0.69")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
