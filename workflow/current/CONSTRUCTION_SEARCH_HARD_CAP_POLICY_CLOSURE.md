# Construction/Search Hard Search-Cap Policy Closure

Status: **COMPLETE_ACCEPTED**

Decision: `CONSTRUCTION_SEARCH_HARD_CAP_POLICY_DOCUMENTED_COMPLETE_ACCEPTED`

Overall Construction/Search rebuild remains **ACTIVE_UPDATE**.

## Accepted hard search budgets

- Maximum expiry anchors per Forecast horizon: **2**
- Maximum unique expiries per request: **10**
- Maximum ordered multi-time expiry pairs per request: **10**
- Maximum strikes per right per expiry: **24**
- Maximum partner strikes per anchor: **4**
- Maximum leg references per request: **480**
- Maximum candidates per operator per request: **64**
- Maximum candidates per request: **512**
- Maximum candidates globally: **98816**

## Generation governance

Generation must be lazy or streaming. Full Cartesian materialization, all-strike-pair enumeration, all-expiry-pair enumeration, and generate-everything-then-truncate are forbidden. Generation stops when a budget is exhausted.

Search priority is coverage/search scheduling only, not final economic ranking. It may use Forecast-conditioned horizon, move, ATM/delta, and topology coverage. Historical expectancy is not used for search priority. Strategy Family Eligibility has no authority.

## Stage-model preservation

The live workflow remains the granular `04a...04k` stage sequence. This closure does not mutate or reinterpret any existing stage record or stage status. The hard-cap policy is recorded as a workflow-level checkpoint for the replacement Construction/Search rebuild.

## Still not authorized

Topology/operator registry is not yet finalized. Structure enumeration, candidate generation, forecast-conditioned valuation, and advance to Execution/Fill remain unauthorized.

## Next gate

`DEFINE_CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR_REGISTRY_AND_BUDGET_BINDING`
