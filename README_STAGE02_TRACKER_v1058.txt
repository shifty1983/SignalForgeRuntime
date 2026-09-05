SignalForge Stage 02 tracker acceptance v1.0.58

Revalidates the completed physical Forecast stage and advances the three current
workflow tracker surfaces only after the gate passes.

Accepted physical evidence:
- decision: FORECAST_FROZEN_V148_READY
- decision date: 2026-08-27
- 02A: 250,239 daily rows, 193 symbols, 1,317 dates
- 02B: 1,232,271 history rows, zero chronology violations
- 02C: 965 forecasts, 193 symbols, 5 horizons
- 02C: zero chronology failures and zero missing forecast fields
- output SHA256 values are physically rechecked

The 02A underlying-price coverage is recorded rather than required to equal
1.0 because the current raw Market authority contains legitimate physical
symbol/date gaps. The acceptance floor is 0.99999.

Tracker transition:
02 Forecast frozen v1.4.8 -> ACCEPTED
03 Opportunity v1.5.19 -> NEXT
accepted_through -> 02_forecast_frozen_v148
next_gate -> RUN_03_OPPORTUNITY_V1_5_19
