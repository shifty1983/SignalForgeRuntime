SignalForge Opportunity exact Forecast join binding reconciliation
v1.0.411

Why v1410 blocked
-----------------
v1410 bound Forecast and the physical Forecast sidecar successfully.

It also preserved the intended Construction/Search request collapse:

    193 symbols
    193 symbol/date requests
    5 horizons per request

But its generic Opportunity field binder returned no binding.

That conflicts with previously accepted v1404/v1408 evidence that this exact
Opportunity artifact contains:

    965 rows
    193 symbols
    horizons 5/10/20/40/60
    965 unique join keys
    0 duplicate join keys
    exact 965/965 Forecast match

Therefore v1411 reconciles ONLY the Opportunity key binding.

Method
------
1. Reuse the valid Forecast binding stored by v1410.
2. Rebuild the closed Forecast 2026-08-27 965-key set.
3. Enumerate actual Opportunity scalar paths whose leaf names are plausible:
       symbol / ticker / underlying
       decision_date / date / as_of_date
       horizon_days / horizon / forecast_horizon
4. Profile each candidate path across all 965 Opportunity rows.
5. Keep only candidates that satisfy the expected independent semantics:
       symbol: 965 present, 193 symbols, same symbol set as Forecast
       date: 965 present, all 2026-08-27
       horizon: 965 present, exactly 5/10/20/40/60, 193 rows each
6. Test bounded combinations of those valid paths.
7. Accept ONLY if exactly one binding produces:
       965 unique keys
       0 duplicate keys
       0 invalid rows
       exact set equality with Forecast

If zero or multiple exact bindings survive, v1411 blocks rather than guessing.

No request-contract semantic changes.
No request materialization.
No structure enumeration.
No workflow mutation.

Success
-------
    OPPORTUNITY_EXACT_FORECAST_JOIN_BINDING_RECONCILED_READY

Next
----
    REBIND_V1410_CONSTRUCTION_SEARCH_REQUEST_CONTRACT_WITH_EXACT_OPPORTUNITY_PATHS
