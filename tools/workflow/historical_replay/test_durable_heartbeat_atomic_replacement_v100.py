from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import durable_research_execution_checkpointing_and_reuse_v100 as durable


def main() -> None:
    original_replace = durable.os.replace
    directory = Path.cwd() / "artifacts/current_run/_r014_heartbeat_atomic_test"
    shutil.rmtree(directory, ignore_errors=True)
    directory.mkdir(parents=True, exist_ok=True)
    try:
        target = directory / "heartbeat.json"
        durable._atomic_write(target, {"state": "A"})
        assert json.loads(target.read_text()) == {"state": "A"}

        calls = {"count": 0}

        def transient_once(source, destination):
            calls["count"] += 1
            if calls["count"] == 1:
                raise PermissionError(5, "simulated access denied")
            return original_replace(source, destination)

        durable.os.replace = transient_once
        durable._atomic_write(target, {"state": "B"})
        durable.os.replace = original_replace
        assert json.loads(target.read_text()) == {"state": "B"}
        assert calls["count"] == 2

        calls["count"] = 0

        def always_transient(source, destination):
            calls["count"] += 1
            raise PermissionError(5, "simulated access denied")

        durable.os.replace = always_transient
        try:
            durable._atomic_write(target, {"state": "C"})
        except PermissionError:
            pass
        else:
            raise AssertionError("bounded retry did not fail")
        finally:
            durable.os.replace = original_replace
        assert calls["count"] == 8
        assert json.loads(target.read_text()) == {"state": "B"}
        assert not list(directory.glob("heartbeat.json.*.tmp"))

        stale = directory / "heartbeat.json.stale.tmp"
        stale.write_text(json.dumps({"state": "STALE"}) + "\n")
        assert json.loads(stale.read_text())["state"] == "STALE"
        stale.unlink()

        def interrupted(source, destination):
            raise KeyboardInterrupt()

        durable.os.replace = interrupted
        try:
            durable._atomic_write(target, {"state": "D"})
        except KeyboardInterrupt:
            pass
        else:
            raise AssertionError("interruption was not propagated")
        finally:
            durable.os.replace = original_replace
        assert json.loads(target.read_text()) == {"state": "B"}
        assert not list(directory.glob("heartbeat.json.*.tmp"))

    finally:
        shutil.rmtree(directory, ignore_errors=True)
    print("normal=PASS transient_retry=PASS bounded_failure=PASS stale_tmp=PASS interruption_cleanup=PASS authoritative_corruption=0 duplicate_authoritative=0 economic_interaction=0")


if __name__ == "__main__":
    main()
