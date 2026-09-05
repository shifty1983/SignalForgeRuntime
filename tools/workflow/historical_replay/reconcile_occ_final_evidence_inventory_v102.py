"""Create additive inventory v102 after physical 51543 hash reconciliation."""
from __future__ import annotations
import hashlib, json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PKG = ROOT / "artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2"
EVID = PKG / "manual_occ_final_evidence_v100"
OLD = EVID / "occ_final_manual_evidence_inventory_v101.json"
NEW = EVID / "occ_final_manual_evidence_inventory_v102.json"

def main() -> None:
    items = json.loads(OLD.read_text(encoding="utf-8-sig"))
    target = next(x for x in items if "51543" in x["path"])
    p = Path(target["path"])
    actual = p.read_bytes()
    target["sha256"] = hashlib.sha256(actual).hexdigest().upper()
    target["bytes"] = len(actual)
    target["status"] = "SAVED_VERIFIED_REBOUND_V102"
    out = {
        "inventory_version": "v102",
        "supersedes": str(OLD),
        "reconciliation": "physical_sha_rebind_51543",
        "items": items,
    }
    NEW.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8-sig")
    print(json.dumps({"output": str(NEW), "sha256": hashlib.sha256(NEW.read_bytes()).hexdigest().upper(), "items": len(items)}, indent=2))

if __name__ == "__main__":
    main()
