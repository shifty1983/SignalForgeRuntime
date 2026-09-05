from __future__ import annotations

import argparse
import ast
from pathlib import Path


REPLACEMENT = r"""
def load_stage04_helpers(repo):
    import hashlib
    import importlib.util
    import sys
    import types
    from pathlib import Path

    repo = Path(repo).resolve()
    required = ("read_zst_date_rows", "canonical_chain_rows")
    this_file = Path(__file__).resolve()

    for import_root in (repo, repo / "src"):
        import_root_text = str(import_root)
        if import_root.exists() and import_root_text not in sys.path:
            sys.path.insert(0, import_root_text)

    # Stage 05 consumes Stage 04 output, but it must not assume that the newest
    # accepted Stage 04 runner physically owns every chain-reader helper.
    # Resolve each helper by capability, preferring Stage 04/current-chain
    # workflow modules and falling back only when necessary.
    roots = [
        repo / "tools" / "workflow",
        repo / "src" / "signalforge",
    ]

    paths = []
    seen = set()
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*.py"):
            try:
                resolved = path.resolve()
            except OSError:
                continue
            if resolved == this_file or resolved in seen:
                continue
            seen.add(resolved)
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if not any(name in text for name in required):
                continue

            low = str(path).lower().replace("\\\\", "/")
            name_low = path.name.lower()

            score = 0
            if "stage04" in name_low or "stage_04" in name_low:
                score += 10000
            if "/workflow/" in low:
                score += 2000
            if "current" in name_low or "chain" in name_low:
                score += 1000
            if "producer" in name_low:
                score += 500
            if "archive" in low or "deprecated" in low or "legacy" in low:
                score -= 5000

            # Prefer later explicit vNNNN suffixes among equally suitable files.
            digits = "".join(ch if ch.isdigit() else " " for ch in path.stem).split()
            numeric_tail = int(digits[-1]) if digits else 0
            score += min(numeric_tail, 999)

            paths.append((score, str(path).lower(), path))

    paths.sort(key=lambda item: (-item[0], item[1]))

    resolved_helpers = {}
    helper_sources = {}
    import_failures = []

    def load_module(path):
        token = hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:16]
        module_name = f"_signalforge_stage04_capability_{token}"
        if module_name in sys.modules:
            return sys.modules[module_name]
        spec = importlib.util.spec_from_file_location(module_name, path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"unable to build import spec for {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        return module

    # First pass: prefer a single module that owns both capabilities.
    for score, _, path in paths:
        try:
            module = load_module(path)
        except BaseException as exc:
            import_failures.append(f"{path}: {type(exc).__name__}: {exc}")
            continue
        if all(callable(getattr(module, name, None)) for name in required):
            for name in required:
                resolved_helpers[name] = getattr(module, name)
                helper_sources[name] = str(path)
            break

    # Second pass: allow the two stable reader capabilities to live in separate
    # producer-chain modules. Function globals remain attached to their native
    # modules, so combining them in a namespace does not rewrite their behavior.
    if len(resolved_helpers) != len(required):
        for score, _, path in paths:
            if len(resolved_helpers) == len(required):
                break
            try:
                module = load_module(path)
            except BaseException as exc:
                marker = f"{path}: {type(exc).__name__}: {exc}"
                if marker not in import_failures:
                    import_failures.append(marker)
                continue
            for name in required:
                if name in resolved_helpers:
                    continue
                value = getattr(module, name, None)
                if callable(value):
                    resolved_helpers[name] = value
                    helper_sources[name] = str(path)

    missing = [name for name in required if name not in resolved_helpers]
    if missing:
        candidate_sample = [str(path) for _, _, path in paths[:12]]
        failure_sample = import_failures[:8]
        raise RuntimeError(
            "Stage 04/current-chain capability binding failed; "
            f"missing={','.join(missing)}; "
            f"candidate_sample={candidate_sample}; "
            f"import_failure_sample={failure_sample}"
        )

    namespace = types.SimpleNamespace()
    for name in required:
        setattr(namespace, name, resolved_helpers[name])
    namespace.__signalforge_helper_sources__ = helper_sources
    return namespace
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
    replacement_text = replacement.rstrip() + "\n\n"
    return "".join(lines[:start]) + replacement_text + "".join(lines[end:])


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True)
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    directory = repo / "tools" / "workflow" / "construction"
    source_path = directory / "run_stage05_construction_preflight_v1069.py"
    target_path = directory / "run_stage05_construction_preflight_v1070.py"

    if not source_path.exists():
        raise RuntimeError(f"required v1.0.69 source absent: {source_path}")

    source = source_path.read_text(encoding="utf-8")
    patched = replace_function(source, "load_stage04_helpers", REPLACEMENT)

    # Keep the v1.0.69 execution logic intact while giving the patched runner
    # an unambiguous identity in banners, artifacts, and diagnostics.
    patched = patched.replace("v1069", "v1070")
    patched = patched.replace("v1.0.69", "v1.0.70")
    patched = patched.replace("1.0.69", "1.0.70")

    target_path.write_text(patched, encoding="utf-8", newline="\n")

    print("--- Stage 05 v1.0.70 capability-binding overlay built ---")
    print(f"source: {source_path}")
    print(f"target: {target_path}")
    print("policy: bind read_zst_date_rows/canonical_chain_rows by capability; Construction policy unchanged")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
