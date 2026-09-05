from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.112"

TARGETS = {
    "state_evidence_v1511": {
        "runner_names": [
            "run_forecast_weekly_regime_history_rebuild_v1511.ps1",
        ],
        "artifact_dirs": [
            "forecast_weekly_regime_history_rebuild_v1511_20260822T180300Z",
        ],
        "artifact_files": [
            "forecast_weekly_regime_history_rebuild_summary.json",
            "forecast_feature_training_manifest_v1511.json",
        ],
    },
    "forecast_v148": {
        "runner_names": [
            "APPLY_calibrated_multi_target_forecasting_freeze_v148.ps1",
            "VALIDATE_calibrated_multi_target_forecasting_v148.ps1",
        ],
        "artifact_dirs": [
            "calibrated_multi_target_forecasting_freeze_v148_20260822T105239Z",
        ],
        "artifact_files": [
            "calibrated_multi_target_forecast_replay_summary.json",
        ],
    },
    "opportunity_v1519": {
        "runner_names": [
            "install_forecast_native_opportunity_engine_v1519.ps1",
        ],
        "artifact_dirs": [
            "forecast_native_opportunity_engine_v1519_20260822T224533Z",
        ],
        "artifact_files": [
            "forecast_native_opportunity_engine_install_summary.json",
        ],
    },
    "integration_v1520a": {
        "runner_names": [
            "run_current_opportunity_shadow_integration_v1520a.ps1",
        ],
        "artifact_dirs": [
            "current_opportunity_shadow_integration_v1520a_20260822T225756Z",
        ],
        "artifact_files": [
            "current_opportunity_shadow_integration_v1520a_summary.json",
        ],
    },
}

HISTORY_CANDIDATES = [
    Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/PowerShell/PSReadLine/ConsoleHost_history.txt",
    Path(os.environ.get("APPDATA", "")) / "Microsoft/PowerShell/PSReadLine/ConsoleHost_history.txt",
]

SEARCH_ROOTS_ENV = [
    ("Downloads", lambda repo: Path.home() / "Downloads"),
    ("Repo", lambda repo: repo),
    ("LocalAppData", lambda repo: Path(os.environ.get("LOCALAPPDATA", ""))),
]

MAX_FILES_PER_ROOT = 450_000
MAX_TEXT_BYTES = 12_000_000


def sha256_file(path: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def safe_text(path: Path, max_bytes: int = MAX_TEXT_BYTES) -> str | None:
    try:
        if path.stat().st_size > max_bytes:
            return None
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


def rel(repo: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(repo.resolve()).as_posix()
    except Exception:
        return str(path)


def all_runner_names() -> set[str]:
    return {
        name.lower()
        for spec in TARGETS.values()
        for name in spec["runner_names"]
    }


def exact_live_name_scan(repo: Path) -> list[dict[str, Any]]:
    needles = all_runner_names()
    rows = []
    seen = set()

    for root_label, fn in SEARCH_ROOTS_ENV:
        root = fn(repo)
        if not root.exists():
            continue

        count = 0
        try:
            iterator = root.rglob("*")
        except Exception:
            continue

        for path in iterator:
            count += 1
            if count > MAX_FILES_PER_ROOT:
                break
            if not path.is_file():
                continue
            if path.name.lower() not in needles:
                continue

            try:
                key = str(path.resolve())
            except Exception:
                key = str(path)
            if key in seen:
                continue
            seen.add(key)

            anchor = None
            for a, spec in TARGETS.items():
                if path.name.lower() in {n.lower() for n in spec["runner_names"]}:
                    anchor = a
                    break

            rows.append({
                "anchor": anchor,
                "root": root_label,
                "path": str(path),
                "repo_relative": rel(repo, path),
                "size": path.stat().st_size,
                "sha256": sha256_file(path),
                "mtime_utc": dt.datetime.fromtimestamp(
                    path.stat().st_mtime, tz=dt.timezone.utc
                ).isoformat(),
            })

    return rows


ZIP_NAME_RE = re.compile(r'(?i)([A-Za-z0-9_.() \-]+\.zip)')


def history_context() -> list[dict[str, Any]]:
    runner_needles = all_runner_names()
    out = []

    for hp in HISTORY_CANDIDATES:
        if not hp.is_file():
            continue
        lines = hp.read_text(encoding="utf-8", errors="ignore").splitlines()
        hit_idxs = []
        for i, line in enumerate(lines):
            low = line.lower()
            if any(n in low for n in runner_needles):
                hit_idxs.append(i)

        windows = []
        for idx in hit_idxs:
            lo = max(0, idx - 30)
            hi = min(len(lines), idx + 35)
            if windows and lo <= windows[-1][1]:
                windows[-1] = (windows[-1][0], max(windows[-1][1], hi))
            else:
                windows.append((lo, hi))

        for lo, hi in windows:
            block_lines = [
                {"lineno": i + 1, "line": lines[i]}
                for i in range(lo, hi)
            ]
            blob = "\n".join(x["line"] for x in block_lines)
            anchors = []
            for anchor, spec in TARGETS.items():
                if any(n.lower() in blob.lower() for n in spec["runner_names"]):
                    anchors.append(anchor)

            zips = sorted(set(m.group(1).strip() for m in ZIP_NAME_RE.finditer(blob)))

            out.append({
                "history_path": str(hp),
                "start_line": lo + 1,
                "end_line": hi,
                "anchors": anchors,
                "zip_mentions": zips,
                "lines": block_lines,
            })

    return out


def artifact_contracts(repo: Path) -> list[dict[str, Any]]:
    rows = []
    for anchor, spec in TARGETS.items():
        for dname in spec["artifact_dirs"]:
            d = repo / "artifacts" / dname
            rec = {
                "anchor": anchor,
                "artifact_dir": rel(repo, d),
                "exists": d.is_dir(),
                "files": [],
            }
            if not d.is_dir():
                rows.append(rec)
                continue

            for fname in spec["artifact_files"]:
                p = d / fname
                f_rec = {
                    "name": fname,
                    "path": rel(repo, p),
                    "exists": p.is_file(),
                    "sha256": sha256_file(p) if p.is_file() else None,
                    "structured_refs": [],
                }
                if p.is_file() and p.suffix.lower() == ".json":
                    text = safe_text(p)
                    if text:
                        try:
                            obj = json.loads(text)
                        except Exception:
                            obj = None
                        if obj is not None:
                            f_rec["structured_refs"] = extract_structured_refs(obj)
                rec["files"].append(f_rec)

            rows.append(rec)
    return rows


def extract_structured_refs(obj: Any) -> list[dict[str, Any]]:
    rows = []

    def walk(v: Any, path=()):
        if isinstance(v, dict):
            for k, vv in v.items():
                kp = path + (str(k),)
                walk(vv, kp)
        elif isinstance(v, list):
            for i, vv in enumerate(v):
                kp = path + (str(i),)
                walk(vv, kp)
        elif isinstance(v, (str, int, float, bool)) or v is None:
            key = ".".join(path)
            blob = f"{key} {v}".lower()
            if any(t in blob for t in (
                "runner", "script", "source", "module", "engine", "version",
                "model", "map", "input", "output", "path", "sha", "contract",
                "decision_date", "feature_history", "forecast", "opportunity"
            )):
                rows.append({
                    "json_path": key,
                    "value": v,
                })

    walk(obj)
    return rows[:1500]


def package_mentions_from_history(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for block in history:
        for item in block["lines"]:
            line = item["line"]
            low = line.lower()
            if (
                ".zip" in low
                or "expand-archive" in low
                or "$rundir" in low
                or "$destination" in low
                or "$runner" in low
                or "join-path" in low
                or "get-childitem" in low
            ):
                rows.append({
                    "anchors": block["anchors"],
                    "lineno": item["lineno"],
                    "line": line,
                })
    return rows


def exact_zip_scan(repo: Path, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    stems = set()
    for block in history:
        for z in block["zip_mentions"]:
            stems.add(Path(z).stem.lower())

    # Add robust package-name stems derived from known runner names.
    stems.update({
        "signalforge_forecast_weekly_regime_history_rebuild_v1_5_11",
        "signalforge_calibrated_multi_target_forecasting_freeze_v1_4_8",
        "signalforge_forecast_native_opportunity_engine_v1_5_19",
        "signalforge_current_opportunity_shadow_integration_v1_5_20a",
        "forecast_weekly_regime_history_rebuild_v1511",
        "calibrated_multi_target_forecasting_freeze_v148",
        "forecast_native_opportunity_engine_v1519",
        "current_opportunity_shadow_integration_v1520a",
    })

    roots = [
        Path.home() / "Downloads",
        repo / "artifacts" / "downloaded_packages",
        repo,
    ]

    rows = []
    seen = set()
    for root in roots:
        if not root.exists():
            continue
        count = 0
        for p in root.rglob("*.zip"):
            count += 1
            if count > 100_000:
                break
            low = p.stem.lower()
            if not any(s in low or low in s for s in stems if len(s) >= 8):
                continue
            try:
                key = str(p.resolve())
            except Exception:
                key = str(p)
            if key in seen:
                continue
            seen.add(key)
            rows.append({
                "path": str(p),
                "size": p.stat().st_size,
                "sha256": sha256_file(p),
                "mtime_utc": dt.datetime.fromtimestamp(
                    p.stat().st_mtime, tz=dt.timezone.utc
                ).isoformat(),
            })
    return rows


def classify_anchor(anchor: str, live: list[dict[str, Any]], artifact: list[dict[str, Any]], history: list[dict[str, Any]]):
    live_rows = [r for r in live if r["anchor"] == anchor]
    art_rows = [r for r in artifact if r["anchor"] == anchor]
    hist_rows = [r for r in history if anchor in r["anchors"]]

    exact_runner = bool(live_rows)
    artifact_present = any(r["exists"] for r in art_rows)
    history_present = bool(hist_rows)

    if exact_runner:
        status = "EXACT_RUNNER_RECOVERED"
    elif artifact_present and history_present:
        status = "EXACT_EXECUTION_CONTRACT_RECOVERED_RUNNER_FILE_MISSING"
    elif artifact_present:
        status = "ARTIFACT_CONTRACT_ONLY"
    elif history_present:
        status = "HISTORY_CONTRACT_ONLY"
    else:
        status = "NOT_RECOVERED"

    return {
        "status": status,
        "exact_runner_count": len(live_rows),
        "artifact_contract_present": artifact_present,
        "history_contract_present": history_present,
        "runner_paths": [r["path"] for r in live_rows],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    live = exact_live_name_scan(repo)
    history = history_context()
    artifact = artifact_contracts(repo)
    package_mentions = package_mentions_from_history(history)
    zips = exact_zip_scan(repo, history)

    status = {
        anchor: classify_anchor(anchor, live, artifact, history)
        for anchor in TARGETS
    }

    complete_contract = all(
        rec["status"] in {
            "EXACT_RUNNER_RECOVERED",
            "EXACT_EXECUTION_CONTRACT_RECOVERED_RUNNER_FILE_MISSING",
        }
        for rec in status.values()
    )

    conclusion = (
        "EXACT_UPSTREAM_EXECUTION_CONTRACTS_RECOVERED"
        if complete_contract
        else "UPSTREAM_EXECUTION_CONTRACT_HAS_GAPS"
    )

    report = {
        "audit": "signalforge_exact_upstream_constructor_recovery_v1_0_112",
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "correction_to_v1111": (
            "v1.0.111 used semantic source ranking and produced false positives, including "
            "its own recovery script as the v1.5.20a integration source. v1.0.112 uses only "
            "exact runner names recovered from operator history plus exact artifact contracts."
        ),
        "targets": TARGETS,
        "anchor_status": status,
        "exact_live_runner_matches": live,
        "powershell_history_context": history,
        "constructor_package_mentions": package_mentions,
        "matching_zip_files": zips,
        "artifact_contracts": artifact,
        "conclusion": conclusion,
        "next_action": (
            "Use these exact contracts to freeze the State-evidence -> Forecast -> Opportunity "
            "integration anchor. Inspect the exact v1.5.20a artifact contract to identify the "
            "physical Stage 01/02/03 inputs and outputs, then define the Opportunity -> "
            "Structure Search Request schema against that real Opportunity output."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"exact_upstream_constructor_recovery_v1112_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)

    report_path = out_dir / "signalforge_exact_upstream_constructor_recovery_v1112.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    lock = {
        "lock_candidate": "state_forecast_opportunity_exact_execution_contract_v1",
        "created_utc": report["created_utc"],
        "anchor_status": status,
        "exact_live_runner_matches": live,
        "artifact_contracts": artifact,
        "matching_zip_files": zips,
        "policy": {
            "preserve": [
                "v1.5.11 feature-history evidence contract",
                "v1.4.8 calibrated multi-target forecast freeze",
                "v1.5.19 forecast-native Opportunity engine",
                "v1.5.20a current State -> Forecast -> Opportunity integration",
            ],
            "not_authorized_for_promotion": [
                "v1.0.111 semantic source rankings",
                "Stage04 feature-native eligibility",
                "Stage05 reconstructed Construction",
                "Variant F / Stage22-24 archaeology",
            ],
            "next_boundary": "Opportunity -> Structure Search Request -> Construction/Search",
        },
    }

    lock_path = out_dir / "signalforge_exact_upstream_execution_contract_lock_candidate_v1112.json"
    lock_path.write_text(
        json.dumps(lock, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print("--- exact upstream constructor recovery v1.0.112 ---")
    print(f"exact live runner matches:    {len(live)}")
    print(f"history contract blocks:      {len(history)}")
    print(f"artifact contract records:    {len(artifact)}")
    print(f"matching retained ZIPs:       {len(zips)}")
    print("mutation:                     none")
    print()

    print("--- exact anchor status ---")
    for anchor, rec in status.items():
        print(
            f"{anchor:24} {rec['status']:52} "
            f"runners={rec['exact_runner_count']}"
        )
    print()

    print("--- exact live runner matches ---")
    if live:
        for row in live:
            print(
                f"{row['anchor']} :: {row['path']} "
                f"sha256={row['sha256']}"
            )
    else:
        print("NONE")
    print()

    print("--- exact operator-history constructor context ---")
    if history:
        for block in history:
            print(
                f"{','.join(block['anchors'])} :: "
                f"{block['history_path']} lines "
                f"{block['start_line']}-{block['end_line']}"
            )
            for item in block["lines"]:
                low = item["line"].lower()
                if (
                    any(n in low for n in all_runner_names())
                    or ".zip" in low
                    or "expand-archive" in low
                    or "$rundir" in low
                    or "$destination" in low
                ):
                    print(f"  {item['lineno']}: {item['line']}")
    else:
        print("NONE")
    print()

    print("--- retained matching ZIPs ---")
    if zips:
        for row in zips:
            print(
                f"{row['path']} size={row['size']} "
                f"sha256={row['sha256']}"
            )
    else:
        print("NONE")
    print()

    print("--- exact artifact contracts ---")
    for rec in artifact:
        print(
            f"[{rec['anchor']}] {rec['artifact_dir']} "
            f"exists={rec['exists']}"
        )
        for f in rec["files"]:
            print(
                f"  {f['path']} exists={f['exists']} sha256={f['sha256']}"
            )
            for s in f["structured_refs"][:80]:
                print(f"    {s['json_path']} = {s['value']}")
    print()

    print(f"conclusion: {conclusion}")
    print(f"lock candidate: {lock_path}")
    print(f"full report:    {report_path}")
    print(
        "next action: freeze the exact upstream execution contract and inspect the "
        "physical v1.5.20a Opportunity output schema for the new Structure Search Request."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
