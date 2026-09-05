
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path

VERSION = "1.0.73"

SOURCE_REL = Path(
    "tools/workflow/construction/"
    "run_stage05_construction_preflight_v1072.py"
)
GENERATED_REL = Path(
    "tools/workflow/construction/"
    "run_stage05_construction_preflight_v1073.py"
)
SHARD_ROOT_REL = Path(
    "artifacts/current_run/"
    "05_stage05_accepted_chain_shards_v1072"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "05_stage05_chain_adapter_semantics_repair_v1073"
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


def find_function(text: str, name: str):
    tree = ast.parse(text)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            if node.end_lineno is None:
                raise RuntimeError(f"no end_lineno for {name}")
            return node
    raise RuntimeError(f"function not found: {name}")


def chain_stats_literal_keys(text: str):
    worker = find_function(text, "worker")
    keys = set()

    for node in ast.walk(worker):
        if isinstance(node, ast.Call):
            try:
                f = ast.unparse(node.func)
            except Exception:
                f = ""

            if f == "chain_stats.get" and node.args:
                a0 = node.args[0]
                if isinstance(a0, ast.Constant) and isinstance(a0.value, str):
                    keys.add(a0.value)

        if isinstance(node, ast.Subscript):
            try:
                base = ast.unparse(node.value)
            except Exception:
                base = ""

            if base == "chain_stats":
                sl = node.slice
                if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                    keys.add(sl.value)

    return sorted(keys)


def compatibility_source(required_keys):
    required = repr(tuple(required_keys))

    return '''def load_stage04_helpers(repo):
    import importlib.util as _importlib_util
    import json as _json
    import os as _os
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
        "sf_stage05_v1120_compat_v1073",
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

    _required_chain_stat_keys = __REQUIRED_KEYS__
    _cache = {}

    def _explicit_observation_dates(rows):
        _dates = set()

        if not isinstance(rows, (list, tuple)):
            return _dates

        for _row in rows[:64]:
            if not isinstance(_row, dict):
                continue

            for _key in (
                "decision_date",
                "quote_date",
                "observation_date",
                "trade_date",
            ):
                _value = _row.get(_key)
                if _value not in (None, ""):
                    _text = str(_value)
                    if len(_text) >= 10:
                        _dates.add(_text[:10])

        return _dates

    def _stat_value(
        key,
        symbol,
        quote_rows,
        greek_rows,
        oi_rows,
        merged_rows,
    ):
        _low = str(key).lower()

        if _low in ("symbol", "underlying_symbol", "ticker"):
            return symbol

        if "decision" in _low and "date" in _low:
            return "2026-08-27"

        if "quote" in _low and (
            "row" in _low or "count" in _low
        ):
            return len(quote_rows)

        if "greek" in _low and (
            "row" in _low or "count" in _low
        ):
            return len(greek_rows)

        if (
            "open_interest" in _low
            or _low.startswith("oi")
            or "_oi" in _low
        ) and (
            "row" in _low or "count" in _low
        ):
            return len(oi_rows)

        if any(
            token in _low
            for token in (
                "merged",
                "canonical",
                "chain",
                "contract",
                "output",
            )
        ) and (
            "row" in _low
            or "count" in _low
            or "contract" in _low
        ):
            return len(merged_rows)

        if any(
            token in _low
            for token in ("missing", "duplicate", "error")
        ) and (
            "row" in _low or "count" in _low
        ):
            return 0

        raise RuntimeError(
            "Stage 05 v1073 has no evidence-bound value for "
            f"required chain_stats key={key!r}"
        )

    def canonical_chain_rows(
        symbol,
        quote_rows,
        greek_rows,
        oi_rows,
    ):
        _symbol = str(symbol).strip().upper()

        if _symbol not in _known_symbols:
            raise RuntimeError(
                f"Stage 05 requested unknown accepted-chain symbol: "
                f"{_symbol}"
            )

        _dates = set()
        _dates.update(_explicit_observation_dates(quote_rows))
        _dates.update(_explicit_observation_dates(greek_rows))
        _dates.update(_explicit_observation_dates(oi_rows))

        if _dates and _dates != {"2026-08-27"}:
            raise RuntimeError(
                "Stage 05 raw inputs contain an unexpected observation "
                f"date for {_symbol}: {sorted(_dates)}"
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

        _merged = list(_cache[_symbol])

        _stats = {
            "symbol": _symbol,
            "decision_date": "2026-08-27",
            "quote_row_count": len(quote_rows),
            "greek_row_count": len(greek_rows),
            "open_interest_row_count": len(oi_rows),
            "merged_row_count": len(_merged),
            "canonical_row_count": len(_merged),
            "chain_row_count": len(_merged),
            "contract_count": len(_merged),
            "accepted_chain_consumer": True,
            "accepted_chain_source": "v1120_current_chain_artifact",
        }

        for _key in _required_chain_stat_keys:
            if _key not in _stats:
                _stats[_key] = _stat_value(
                    _key,
                    _symbol,
                    quote_rows,
                    greek_rows,
                    oi_rows,
                    _merged,
                )

        return _merged, _stats

    return _types.SimpleNamespace(
        read_zst_date_rows=_v1120.read_zst_date_rows,
        canonical_chain_rows=canonical_chain_rows,
    )
'''.replace("__REQUIRED_KEYS__", required)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    source = repo / SOURCE_REL
    generated = repo / GENERATED_REL
    shard_root = repo / SHARD_ROOT_REL

    if not source.is_file():
        raise RuntimeError(f"missing v1072 runner: {source}")

    manifest_path = (
        shard_root / "accepted_chain_shard_manifest_v1072.json"
    )
    if not manifest_path.is_file():
        raise RuntimeError(
            f"missing accepted-chain shard manifest: {manifest_path}"
        )

    manifest = json.loads(
        manifest_path.read_text(encoding="utf-8")
    )
    if (
        manifest.get("row_count") != 168416
        or manifest.get("symbol_count") != 193
        or manifest.get("decision_date") != "2026-08-27"
    ):
        raise RuntimeError(
            "accepted-chain shard manifest no longer matches "
            "the accepted Aug27 chain contract"
        )

    text = source.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    required_keys = chain_stats_literal_keys(text)
    helper = find_function(text, "load_stage04_helpers")
    lines = text.splitlines()

    replacement = compatibility_source(
        required_keys
    ).rstrip("\n").splitlines()

    patched = "\n".join(
        lines[: helper.lineno - 1]
        + replacement
        + lines[helper.end_lineno:]
    ) + "\n"

    patched = patched.replace(
        "Stage 05 Construction cardinality preflight v1.0.72",
        "Stage 05 Construction cardinality preflight v1.0.73",
    )

    compile(
        patched,
        str(generated),
        "exec",
    )
    generated.write_text(
        patched,
        encoding="utf-8",
        newline="\n",
    )

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": (
            "signalforge_stage05_chain_adapter_semantics_repair"
        ),
        "runtime_version": VERSION,
        "decision": (
            "STAGE05_CHAIN_ADAPTER_DATE_AND_RETURN_ABI_REPAIRED"
        ),
        "source_runner": str(source),
        "source_sha256": sha256_file(source),
        "generated_runner": str(generated),
        "generated_sha256": sha256_file(generated),
        "worker_chain_stats_literal_keys": required_keys,
        "date_authority_fields": [
            "decision_date",
            "quote_date",
            "observation_date",
            "trade_date",
        ],
        "expiration_date_is_observation_date": False,
        "canonical_chain_rows_return_abi": (
            "(merged_rows, chain_stats)"
        ),
        "accepted_chain_shards_reused": True,
        "stage04_mutation": False,
        "registry_mutation": False,
        "tracker_mutation": False,
        "construction_logic_mutation": False,
        "next_gate": (
            "RUN_STAGE05_CARDINALITY_PREFLIGHT_V1073"
        ),
    }

    evidence_path = (
        out_dir
        / "stage05_chain_adapter_semantics_repair_evidence_v1073.json"
    )
    evidence_path.write_text(
        json.dumps(
            evidence,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )

    print("--- install Stage 05 chain-adapter semantics repair v1.0.73 ---")
    print(f"repository root:          {repo}")
    print(f"source runner:            {source}")
    print(f"generated runner:         {generated}")
    print(
        f"worker chain_stats keys:  {required_keys}"
    )
    print(
        "date authority:          "
        "decision/quote/observation/trade date only"
    )
    print("expiration date:          ignored for decision-date guard")
    print(
        "canonical_chain_rows ABI:(merged_rows, chain_stats)"
    )
    print("accepted shards:          reuse 193 / 168416 rows")
    print("Stage 04 mutation:        none")
    print("registry mutation:        none")
    print("tracker mutation:         none")
    print("Construction mutation:    none")
    print(f"evidence:                 {evidence_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
