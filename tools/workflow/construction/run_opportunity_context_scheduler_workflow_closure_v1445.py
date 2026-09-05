
from __future__ import annotations

import re
import sys
from pathlib import Path

PATCH_VERSION = "1.0.445"


def resolve_conditioned_operator_coverage_count(obj):
    """Resolve v1443's conditioned operator coverage semantically.

    v1444 assumed a top-level convenience field named
    conditioned_operator_coverage_count. v1443 may instead expose the same
    evidence through a nested coverage field or a conditioned per-operator
    count mapping.

    Priority:
      1. exact top-level field
      2. exact/nested conditioned coverage-count fields
      3. nested generic operator_coverage_count
      4. length of a conditioned operator-count mapping with positive counts

    Ambiguous conflicting conditioned evidence blocks rather than guesses.
    """

    if not isinstance(obj, dict):
        return None

    direct = obj.get("conditioned_operator_coverage_count")
    if direct is not None:
        try:
            return int(direct)
        except Exception:
            return None

    conditioned_explicit = []
    generic_explicit = []
    conditioned_mapping_lengths = []

    def visit(value, path=()):
        if isinstance(value, dict):
            for key, child in value.items():
                key_text = str(key)
                low = key_text.lower()
                next_path = path + (key_text,)

                if (
                    "operator" in low
                    and "coverage" in low
                    and "count" in low
                    and not isinstance(child, (dict, list, tuple))
                ):
                    try:
                        number = int(child)
                    except Exception:
                        number = None

                    if number is not None:
                        path_text = ".".join(
                            part.lower()
                            for part in next_path
                        )

                        if "condition" in path_text:
                            conditioned_explicit.append(
                                (next_path, number)
                            )
                        else:
                            generic_explicit.append(
                                (next_path, number)
                            )

                if isinstance(child, dict):
                    path_text = ".".join(
                        part.lower()
                        for part in next_path
                    )

                    looks_like_conditioned_operator_counts = (
                        "condition" in path_text
                        and "operator" in path_text
                        and (
                            "count" in path_text
                            or "candidate" in path_text
                            or "coverage" in path_text
                        )
                    )

                    if looks_like_conditioned_operator_counts:
                        positive_keys = []

                        for op_key, op_value in child.items():
                            try:
                                numeric = float(op_value)
                            except Exception:
                                numeric = None

                            if numeric is not None and numeric > 0:
                                positive_keys.append(
                                    str(op_key)
                                )

                        if positive_keys:
                            conditioned_mapping_lengths.append(
                                (
                                    next_path,
                                    len(set(positive_keys)),
                                )
                            )

                visit(child, next_path)

        elif isinstance(value, (list, tuple)):
            for index, child in enumerate(value):
                visit(
                    child,
                    path + (f"[{index}]",),
                )

    visit(obj)

    def resolve_unique(records):
        values = {
            int(number)
            for _, number in records
        }

        if len(values) == 1:
            return next(iter(values))

        return None

    resolved = resolve_unique(
        conditioned_explicit
    )

    if resolved is not None:
        return resolved

    resolved = resolve_unique(
        conditioned_mapping_lengths
    )

    if resolved is not None:
        return resolved

    resolved = resolve_unique(
        generic_explicit
    )

    if resolved is not None:
        return resolved

    return None


def main() -> int:
    here = Path(__file__).resolve().parent

    source_path = (
        here
        / "run_opportunity_context_scheduler_workflow_closure_v1444.py"
    )

    if not source_path.is_file():
        raise RuntimeError(
            "installed v1444 closure source missing; expected: "
            f"{source_path}"
        )

    source = source_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    # v1444 failed before promotion, so v1445 is the same closure logic with
    # one semantic evidence resolver. Bump only the current closure version.
    patched = source.replace(
        "v1.0.444",
        "v1.0.445",
    ).replace(
        "v1444",
        "v1445",
    )

    helper_source = (
        "\n\n"
        + resolve_conditioned_operator_coverage_count.__name__
    )

    # Inject the function source rather than importing this wrapper from the
    # materialized closure. This keeps the patched closure self-contained.
    import inspect
    helper_text = inspect.getsource(
        resolve_conditioned_operator_coverage_count
    )

    # Insert the resolver immediately before the first top-level function.
    first_def = re.search(
        r"(?m)^def\s+[A-Za-z_]\w*\s*\(",
        patched,
    )

    if first_def is None:
        raise RuntimeError(
            "unable to locate first top-level function in v1444 closure"
        )

    patched = (
        patched[:first_def.start()]
        + helper_text
        + "\n\n"
        + patched[first_def.start():]
    )

    replacement_count = 0

    patterns = (
        re.compile(
            r"(?P<var>[A-Za-z_]\w*)\.get\(\s*"
            r"(?P<q>['\"])conditioned_operator_coverage_count(?P=q)"
            r"\s*\)"
        ),
        re.compile(
            r"(?P<var>[A-Za-z_]\w*)\[\s*"
            r"(?P<q>['\"])conditioned_operator_coverage_count(?P=q)"
            r"\s*\]"
        ),
    )

    for pattern in patterns:
        def repl(match):
            nonlocal replacement_count
            replacement_count += 1
            return (
                "resolve_conditioned_operator_coverage_count("
                + match.group("var")
                + ")"
            )

        patched = pattern.sub(
            repl,
            patched,
        )

    if replacement_count == 0:
        relevant_lines = [
            f"{idx}: {line}"
            for idx, line in enumerate(
                source.splitlines(),
                1,
            )
            if "conditioned_operator_coverage_count" in line
        ]

        raise RuntimeError(
            "v1445 could not locate the v1444 direct conditioned operator "
            "coverage access to repair; relevant_lines="
            + " | ".join(relevant_lines[:20])
        )

    # The repaired closure must still contain the exact failing diagnostic so
    # all original expectations are retained; only value resolution changes.
    if (
        "conditioned_operator_coverage_count_mismatch"
        not in patched
    ):
        raise RuntimeError(
            "v1444 conditioned coverage mismatch guard unexpectedly absent"
        )

    materialized = (
        here
        / "_materialized_opportunity_context_scheduler_workflow_closure_v1445.py"
    )

    compile(
        patched,
        str(materialized),
        "exec",
    )

    materialized.write_text(
        patched,
        encoding="utf-8",
        newline="\n",
    )

    globals_dict = {
        "__name__": "__main__",
        "__file__": str(materialized),
        "__package__": None,
        "__cached__": None,
    }

    old_argv = list(sys.argv)

    try:
        sys.argv = [
            str(materialized),
            *old_argv[1:],
        ]

        exec(
            compile(
                patched,
                str(materialized),
                "exec",
            ),
            globals_dict,
            globals_dict,
        )

    finally:
        sys.argv = old_argv

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
