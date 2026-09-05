from __future__ import annotations

import argparse
from pathlib import Path

OLD_NAME = "run_stage04_feature_native_eligibility_v1061.py"
NEW_NAME = "run_stage04_feature_native_eligibility_v1062.py"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, required=True)
    args = ap.parse_args()
    repo = args.repo.resolve()

    root = repo / "tools" / "workflow" / "eligibility"
    old = root / OLD_NAME
    new = root / NEW_NAME

    if not old.is_file():
        raise RuntimeError(f"installed v1.0.61 runner missing: {old}")

    text = old.read_text(encoding="utf-8")

    start = text.find("def discover_stream_files(")
    end = text.find("\ndef canonical_chain_rows(", start)
    if start < 0 or end < 0:
        raise RuntimeError(
            "could not locate discover_stream_files block in installed v1.0.61 runner"
        )

    replacement = '''def discover_stream_files(
    root: Path,
    symbols: list[str],
) -> tuple[dict[str, dict[str, Path]], dict[str, Any]]:
    # Bind the certified normalized 2026Q3 physical layout directly.
    normalized = root / "normalized"
    by_symbol: dict[str, dict[str, Path]] = {}
    missing: list[dict[str, str]] = []
    ambiguous: list[dict[str, Any]] = []

    for symbol in symbols:
        item: dict[str, Path] = {}
        for stream in STREAMS:
            path = (
                normalized
                / stream
                / f"symbol={symbol}"
                / "year=2026"
                / "q=3.ndjson.zst"
            )
            if path.is_file():
                item[stream] = path
            else:
                missing.append(
                    {
                        "symbol": symbol,
                        "stream": stream,
                        "expected_path": str(path),
                    }
                )
        by_symbol[symbol] = item

    resolved = sum(len(v) for v in by_symbol.values())
    expected = len(symbols) * len(STREAMS)

    return by_symbol, {
        "binding_mode": "canonical_normalized_partition_path",
        "normalized_root": str(normalized),
        "year": 2026,
        "quarter": 3,
        "resolved_stream_file_count": resolved,
        "expected_stream_file_count": expected,
        "missing": missing,
        "ambiguous": ambiguous,
    }

'''

    text = text[:start] + replacement + text[end + 1:]
    text = text.replace('VERSION = "1.0.61"', 'VERSION = "1.0.62"', 1)
    text = text.replace(
        "--- run current Stage 04 feature-native eligibility v1.0.61 ---",
        "--- run current Stage 04 feature-native eligibility v1.0.62 ---",
    )
    text = text.replace(
        "current Q3 normalized stream discovery is not one-file-per-symbol/stream; ",
        "current Q3 canonical stream binding is incomplete; ",
    )

    new.write_text(text, encoding="utf-8", newline="\n")
    print(f"installed repaired runner: {new}")
    print("repair: canonical normalized partition path binding")
    print("eligibility semantics changed: no")
    print("option-chain semantics changed: no")
    print("tracker mutation: no")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
