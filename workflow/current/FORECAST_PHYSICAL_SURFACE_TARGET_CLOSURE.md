# Forecast Physical Surface + Forward Target Closure

**Status:** COMPLETE / ACCEPTED  
**Documented by:** v1.0.315  
**Accepted evidence:** `C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\04_physical_surface_semantic_closure_v1314\physical_surface_semantic_closure_v1314.json`  
**Accepted evidence SHA-256:** `a6b4df6724b92d8fc87dd2d72b7525c24d45321859bd2f32bc382ed5ee057879`

## Closure decision

`PHYSICAL_SURFACE_SEMANTICS_AND_FULL_15_KEY_TARGETS_CLOSED`

This closes only the **Forecast physical historical surface + forward-target sublayer**. The overall Forecast stage remains **ACTIVE_UPDATE**.

## Accepted physical Forecast coordinates

| Canonical coordinate | Physical meaning |
| --- | --- |
| `atm_iv_30d` | near-30D ATM IV level; forward target is signed ATM IV-level change |
| `skew_25delta` | near-expiry 25Δ put IV minus 25Δ call IV; forward target is signed skew change |
| `atm_term_slope` | annualized far-minus-near ATM IV slope; forward target is signed term-slope change |

The existing Forecast fields `skew_forecast` and `term_structure_forecast` remain **nonphysical descriptors**. They are not direct IV coordinates and are not repurposed.

## Accepted historical physical authority

Canonical panel:

`C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\04_physical_surface_semantic_closure_v1314\historical_physical_surface_panel_canonical_v1314.jsonl`

Accepted coverage:

- rows: **250,239**
- symbols: **193**
- dates: **1,317**
- date range: **2021-06-01 through 2026-08-27**
- 2026-07-10: **193** surface rows
- 2026-08-27: **193** surface rows
- finite canonical skew rows: **250232**
- finite canonical term-slope rows: **250231**

No Greek reread was required for closure.

## Accepted semantic evidence

- v1193 physical skew orientation is put-side 25Δ IV minus call-side 25Δ IV.
- v1291 annualized term-slope identity was proven exactly across **250,231 / 250,231** finite rows with maximum absolute difference **0**.
- v1195 `surface_from_rows` remains the canonical surface semantic owner.
- v1220 `build_forward_targets(rows)` remains the canonical forward-target owner.

v1220 canonical coordinate mapping:

```text
atm_iv_30d      -> atm_iv_change
skew_25delta    -> skew_25delta_iv_change
atm_term_slope  -> atm_term_slope_change
```

## Accepted forward-target authority

Canonical forward-target artifact:

`C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\04_physical_surface_semantic_closure_v1314\historical_physical_surface_forward_targets_canonical_v1314.jsonl`

The target contract contains exactly **15 nested target roots**:

- 3 physical coordinates
- 5 calendar-day horizons: 5, 10, 20, 40, 60

Target generation completed with **0 blockers**.

Forward observations retain the previously accepted chronology rule: first available observation on or after the requested calendar horizon, with the accepted bounded tolerance.

## v220 and diagnostic archaeology disposition

v220 is retained only as a historical **semantic/schema reference**. Its numeric values are not required to match the current 193-symbol physical authority.

The v1302-v1312 investigations remain useful diagnostic provenance, but they are **not closure authorities** and do not supersede v1314.

## Downstream contract

Construction/Search consumes this closed physical Forecast contract. Construction must not invent or reinterpret physical Forecast semantics.

This closure does **not** authorize Opportunity, Construction/Search, Execution/Fill, or Portfolio advancement.

## Next Forecast work

The next Forecast sublayer is:

`historical_v148_replay_performance_and_materialization`

Required governance remains:

`CLOSE -> DOCUMENT -> MARK ACCEPTED -> ADVANCE`
