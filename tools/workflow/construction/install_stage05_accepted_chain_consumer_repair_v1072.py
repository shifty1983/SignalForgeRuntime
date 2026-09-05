
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.72"

SOURCE_REL = Path(
    "tools/workflow/construction/"
    "run_stage05_construction_preflight_v1069.py"
)
GENERATED_REL = Path(
    "tools/workflow/construction/"
    "run_stage05_construction_preflight_v1072.py"
)
CHAIN_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
V1120_REL = Path(
    "tools/workflow/construction/"
    "run_exact_current_option_chain_materialization_v1120.py"
)
SHARD_ROOT_REL = Path(
    "artifacts/current_run/"
    "05_stage05_accepted_chain_shards_v1072"
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(1024 * 1024)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def atomic_write_json(path: Path, obj: Any):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)


def build_shards(chain_path: Path, shard_root: Path) -> dict[str, Any]:
    manifest_path = shard_root / "accepted_chain_shard_manifest_v1072.json"
    source_sha = sha256_file(chain_path)

    if manifest_path.is_file():
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            existing = None

        if (
            isinstance(existing, dict)
            and existing.get("source_chain_sha256") == source_sha
            and existing.get("decision_date") == "2026-08-27"
            and existing.get("row_count") == 168416
            and existing.get("symbol_count") == 193
        ):
            missing = [
                symbol
                for symbol in existing.get("symbols", [])
                if not (
                    shard_root
                    / f"symbol={symbol}"
                    / "accepted_chain_20260827.jsonl"
                ).is_file()
            ]
            if not missing:
                print(
                    "accepted-chain shards:      reuse "
                    f"{existing['symbol_count']} symbols / "
                    f"{existing['row_count']} rows"
                )
                return existing

    tmp_root = shard_root.with_name(shard_root.name + ".building")
    if tmp_root.exists():
        shutil.rmtree(tmp_root)
    tmp_root.mkdir(parents=True, exist_ok=True)

    handles = {}
    counts = {}
    total = 0
    dates = set()

    try:
        with chain_path.open(
            "r",
            encoding="utf-8-sig",
            errors="strict",
        ) as src:
            for line in src:
                s = line.strip()
                if not s:
                    continue

                row = json.loads(s)
                if not isinstance(row, dict):
                    continue

                symbol = str(
                    row.get("symbol")
                    or row.get("underlying_symbol")
                    or ""
                ).strip().upper()

                if not symbol:
                    raise RuntimeError(
                        f"accepted chain row lacks symbol at row {total + 1}"
                    )

                day = str(
                    row.get("decision_date")
                    or row.get("quote_date")
                    or row.get("observation_date")
                    or ""
                )[:10]

                if day:
                    dates.add(day)

                if symbol not in handles:
                    symbol_dir = tmp_root / f"symbol={symbol}"
                    symbol_dir.mkdir(parents=True, exist_ok=True)
                    handles[symbol] = (
                        symbol_dir / "accepted_chain_20260827.jsonl"
                    ).open(
                        "w",
                        encoding="utf-8",
                        newline="\n",
                    )
                    counts[symbol] = 0

                handles[symbol].write(
                    json.dumps(
                        row,
                        sort_keys=True,
                        separators=(",", ":"),
                        default=str,
                    )
                    + "\n"
                )
                counts[symbol] += 1
                total += 1
    finally:
        for fh in handles.values():
            fh.close()

    symbols = sorted(counts)

    if total != 168416:
        raise RuntimeError(
            f"accepted current-chain row count changed: {total} != 168416"
        )

    if len(symbols) != 193:
        raise RuntimeError(
            f"accepted current-chain symbol count changed: "
            f"{len(symbols)} != 193"
        )

    if dates != {"2026-08-27"}:
        raise RuntimeError(
            f"accepted chain decision-date set changed: {sorted(dates)}"
        )

    manifest = {
        "artifact_type": "signalforge_stage05_accepted_chain_shard_manifest",
        "runtime_version": VERSION,
        "source_chain": str(chain_path),
        "source_chain_sha256": source_sha,
        "decision_date": "2026-08-27",
        "row_count": total,
        "symbol_count": len(symbols),
        "symbols": symbols,
        "symbol_row_counts": counts,
        "source_mutation": False,
    }

    atomic_write_json(
        tmp_root / "accepted_chain_shard_manifest_v1072.json",
        manifest,
    )

    if shard_root.exists():
        shutil.rmtree(shard_root)

    os.replace(tmp_root, shard_root)

    print(
        f"accepted-chain shards:      built "
        f"{len(symbols)} symbols / {total} rows"
    )

    return manifest


def locate_function_span(text: str, name: str):
    tree = ast.parse(text)

    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            if node.end_lineno is None:
                raise RuntimeError(
                    f"Python AST did not expose end_lineno for {name}"
                )
            return node.lineno, node.end_lineno

    raise RuntimeError(f"function not found: {name}")


def compatibility_function_source() -> str:
    return """def load_stage04_helpers(repo):
    import importlib.util as _importlib_util
    import json as _json
    import os as _os
    import re as _re
    import types as _types
    from pathlib import Path as _Path

    _repo = _Path(repo).resolve()
    _v1120_path = (
        _repo
        / "tools"
        / "workflow"
        / "construction"
        / "run_exact_current_option_chain_materialization_v1120.py"
    )

    if not _v1120_path.is_file():
        raise RuntimeError(
            f"accepted v1120 current-chain producer missing: {_v1120_path}"
        )

    _spec = _importlib_util.spec_from_file_location(
        "sf_stage05_v1120_compat",
        _v1120_path,
    )

    if _spec is None or _spec.loader is None:
        raise RuntimeError(
            f"could not load accepted v1120 producer: {_v1120_path}"
        )

    _v1120 = _importlib_util.module_from_spec(_spec)
    _spec.loader.exec_module(_v1120)

    if not hasattr(_v1120, "read_zst_date_rows"):
        raise RuntimeError(
            "accepted v1120 producer lacks read_zst_date_rows"
        )

    _shard_root = _Path(
        _os.environ.get(
            "SF_STAGE05_ACCEPTED_CHAIN_SHARD_ROOT",
            str(
                _repo
                / "artifacts"
                / "current_run"
                / "05_stage05_accepted_chain_shards_v1072"
            ),
        )
    )

    _manifest_path = (
        _shard_root
        / "accepted_chain_shard_manifest_v1072.json"
    )

    if not _manifest_path.is_file():
        raise RuntimeError(
            f"Stage 05 accepted-chain shard manifest missing: "
            f"{_manifest_path}"
        )

    _manifest = _json.loads(
        _manifest_path.read_text(encoding="utf-8")
    )
    _known_symbols = frozenset(
        str(x).upper()
        for x in _manifest.get("symbols", [])
    )

    if len(_known_symbols) != 193:
        raise RuntimeError(
            "Stage 05 accepted-chain shard manifest symbol count is not 193"
        )

    _cache = {}

    def _visit(value, symbols, dates, depth=0):
        if depth > 5 or value is None:
            return

        if isinstance(value, dict):
            for _key in (
                "symbol",
                "underlying_symbol",
                "ticker",
                "underlying",
            ):
                _candidate = value.get(_key)
                if _candidate not in (None, ""):
                    _candidate = str(_candidate).strip().upper()
                    if _candidate in _known_symbols:
                        symbols.add(_candidate)

            for _key in (
                "decision_date",
                "quote_date",
                "observation_date",
                "date",
                "day",
            ):
                _candidate = value.get(_key)
                if _candidate not in (None, ""):
                    _text = str(_candidate)
                    if len(_text) >= 10:
                        dates.add(_text[:10])

            for _idx, _child in enumerate(value.values()):
                if _idx >= 24:
                    break
                _visit(_child, symbols, dates, depth + 1)
            return

        if isinstance(value, (list, tuple, set, frozenset)):
            for _idx, _child in enumerate(value):
                if _idx >= 32:
                    break
                _visit(_child, symbols, dates, depth + 1)
            return

        _text = str(value)

        _match = _re.search(
            r"(?:^|[\\\\/])symbol=([^\\\\/]+)",
            _text,
            flags=_re.IGNORECASE,
        )
        if _match:
            _candidate = _match.group(1).strip().upper()
            if _candidate in _known_symbols:
                symbols.add(_candidate)

        _upper = _text.strip().upper()
        if _upper in _known_symbols:
            symbols.add(_upper)

        _date_match = _re.search(
            r"\\b(20\\d{2}-\\d{2}-\\d{2})\\b",
            _text,
        )
        if _date_match:
            dates.add(_date_match.group(1))

    def canonical_chain_rows(*args, **kwargs):
        _symbols = set()
        _dates = set()

        for _arg in args:
            _visit(_arg, _symbols, _dates)

        for _value in kwargs.values():
            _visit(_value, _symbols, _dates)

        if len(_symbols) != 1:
            raise RuntimeError(
                "Stage 05 compatibility canonical_chain_rows could not "
                "infer exactly one accepted symbol from the existing call "
                f"shape; inferred={sorted(_symbols)} "
                f"dates={sorted(_dates)}"
            )

        _symbol = next(iter(_symbols))

        if _dates and _dates != {"2026-08-27"}:
            raise RuntimeError(
                "Stage 05 compatibility canonical_chain_rows received an "
                f"unexpected decision date for {_symbol}: {sorted(_dates)}"
            )

        if _symbol not in _cache:
            _path = (
                _shard_root
                / f"symbol={_symbol}"
                / "accepted_chain_20260827.jsonl"
            )

            if not _path.is_file():
                raise RuntimeError(
                    f"accepted Stage 05 chain shard missing for "
                    f"{_symbol}: {_path}"
                )

            _rows = []

            with _path.open(
                "r",
                encoding="utf-8-sig",
                errors="strict",
            ) as _fh:
                for _line in _fh:
                    _s = _line.strip()
                    if not _s:
                        continue
                    _row = _json.loads(_s)
                    if isinstance(_row, dict):
                        _rows.append(_row)

            if not _rows:
                raise RuntimeError(
                    f"accepted Stage 05 chain shard empty for {_symbol}"
                )

            _cache[_symbol] = _rows

        return list(_cache[_symbol])

    return _types.SimpleNamespace(
        read_zst_date_rows=_v1120.read_zst_date_rows,
        canonical_chain_rows=canonical_chain_rows,
    )
"""


def generate_runner(source: Path, generated: Path) -> dict[str, Any]:
    text = source.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )
    start, end = locate_function_span(text, "load_stage04_helpers")
    lines = text.splitlines()
    replacement = compatibility_function_source().rstrip("\n").splitlines()

    patched_lines = lines[: start - 1] + replacement + lines[end:]
    patched = "\n".join(patched_lines) + "\n"

    patched = patched.replace(
        "Stage 05 Construction cardinality preflight v1.0.69",
        "Stage 05 Construction cardinality preflight v1.0.72",
    )

    compile(patched, str(generated), "exec")

    generated.parent.mkdir(parents=True, exist_ok=True)
    generated.write_text(
        patched,
        encoding="utf-8",
        newline="\n",
    )

    return {
        "source_runner": str(source),
        "source_sha256": sha256_file(source),
        "generated_runner": str(generated),
        "generated_sha256": sha256_file(generated),
        "replaced_function": "load_stage04_helpers",
        "replacement_line_start": start,
        "replacement_line_end": end,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    source = repo / SOURCE_REL
    generated = repo / GENERATED_REL
    chain = repo / CHAIN_REL
    v1120 = repo / V1120_REL
    shard_root = repo / SHARD_ROOT_REL

    for label, path in (
        ("accepted Stage 05 v1069 runner", source),
        ("accepted Aug27 current chain", chain),
        ("accepted v1120 producer", v1120),
    ):
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    manifest = build_shards(chain, shard_root)
    patch = generate_runner(source, generated)

    evidence = {
        "artifact_type": "signalforge_stage05_accepted_chain_consumer_repair",
        "runtime_version": VERSION,
        "decision": "STAGE05_ACCEPTED_CURRENT_CHAIN_CONSUMER_REPAIR_INSTALLED",
        "accepted_chain_manifest": manifest,
        "patch": patch,
        "stage04_mutation": False,
        "registry_mutation": False,
        "tracker_mutation": False,
        "construction_logic_mutation": False,
        "read_zst_date_rows_authority": (
            "run_exact_current_option_chain_materialization_v1120.py"
            "::read_zst_date_rows"
        ),
        "canonical_chain_rows_authority": (
            "accepted 2026-08-27 v1120 current-chain artifact, "
            "symbol-sharded for Stage 05 consumption"
        ),
        "next_gate": (
            "RUN_STAGE05_CARDINALITY_PREFLIGHT_WITH_ACCEPTED_CHAIN_CONSUMER"
        ),
    }

    evidence_path = (
        shard_root
        / "stage05_accepted_chain_consumer_repair_evidence_v1072.json"
    )
    atomic_write_json(evidence_path, evidence)

    print("--- install Stage 05 accepted-chain consumer repair v1.0.72 ---")
    print(f"repository root:       {repo}")
    print(f"source runner:         {source}")
    print(f"generated runner:      {generated}")
    print(f"accepted chain:        {chain}")
    print(f"accepted chain rows:   {manifest['row_count']}")
    print(f"accepted chain symbols:{manifest['symbol_count']}")
    print(f"shard root:            {shard_root}")
    print("read_zst_date_rows:    accepted v1120 implementation")
    print("canonical_chain_rows:  accepted current-chain symbol shard")
    print("Stage 04 mutation:     none")
    print("registry mutation:     none")
    print("tracker mutation:      none")
    print("Construction mutation: none")
    print(f"evidence:              {evidence_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
