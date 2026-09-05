"""Build additive contract-level OCC authority input without assumptions."""
from __future__ import annotations
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PKG = ROOT / "artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2"
SRC = PKG / "occ_manual_authority.jsonl"
OUT = PKG / "occ_final_physical_authority_input_v100.jsonl"

def main() -> None:
    rows = []
    for line in SRC.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        row.update({
            "authority_path": "UNRESOLVED",
            "product_class_authority": None,
            "standard_adjusted_classification": "unresolved",
            "premium_strike_multiplier": None,
            "multiplier": None,
            "deliverable_semantics": None,
            "physical_authority_status": "PENDING_AUTHORITATIVE_PRODUCT_CLASS_OR_CONTRACT_ECONOMICS",
            "normative_specification_source": None,
            "memo_detail_source": None,
            "no_default_multiplier": True,
        })
        rows.append(row)
    rows.sort(key=lambda r: str(r["contract_identifier"]))
    if len(rows) != 1757 or len({r["contract_identifier"] for r in rows}) != 1757:
        raise ValueError("required_contract_identity_invariant_failed")
    OUT.write_text("".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in rows), encoding="utf-8")
    print(json.dumps({"output": str(OUT), "rows": len(rows)}, indent=2))

if __name__ == "__main__":
    main()
