SignalForge profile full v1120 universe and bind
Forecast-conditioned search dimensions v1.0.422

Prerequisite
------------
v1421:
    FULL_V1120_168416_CONTRACT_UNIVERSE_BOUND_TO_193_REQUESTS_ACCEPTED

Purpose
-------
Measure the actual shape of the full 168,416-contract / 193-symbol universe,
then bind the coordinate system the replacement Construction/Search engine is
allowed to use.

This stage defines DIMENSIONS, not hard numeric caps.

Profiled universe dimensions
----------------------------
Time / expiry:
    actual available DTE values
    contracts per symbol
    expirations per symbol
    distinct DTEs per symbol
    alignment of actual expiries to Forecast horizons:
        5 / 10 / 20 / 40 / 60 days
    exact, nearest, same-or-later, same-or-earlier, and bracketing coverage

Strike:
    raw strike
    underlying-price / spot path if producer exposes one
    normalized log-moneyness when spot coverage is sufficient
    Forecast-move-relative moneyness using producer-native
    expected_absolute_move
    delta as an optional additional coordinate when available

Important:
    expected_absolute_move remains the producer-native nonnegative expected
    move magnitude. It is NOT reinterpreted as E|R|.

Right:
    calls and puts remain available
    direction does not pre-eliminate one side

Forecast conditioning:
    probability_up
    expected_return
    expected_absolute_move
    upside_tail
    downside_tail
    drawdown_before_upside
    realized_volatility
    implied_volatility_change
    skew_forecast
    term_structure_forecast

Physical volatility surface remains separate:
    atm_iv_change
    skew_25delta_iv_change
    atm_term_slope_change

Opportunity:
    characterization/context only
    may influence search priority later
    may NOT gate strategy family
    may NOT select strategy
    may NOT construct structures

Multi-time:
    calendars/diagonals use ordered:
        front DTE < back DTE
    rather than one-time settlement

Topology:
    defined conceptually as Construction-native search operators
    NOT Strategy Family Eligibility
    registry/operator budgets are NOT bound here

Hard caps
---------
Still deliberately unbound:
    expiry count cap
    strike count cap
    topology/operator budget
    per-request candidate budget
    global candidate budget

No structures are enumerated.

Success
-------
    FULL_V1120_PROFILED_AND_FORECAST_CONDITIONED_SEARCH_DIMENSIONS_BOUND_ACCEPTED

Next
----
    DECLARE_PRESPECIFIED_HARD_SEARCH_CAP_POLICY_FROM_V1422_DISTRIBUTIONS
