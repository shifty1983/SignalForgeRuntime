# June 27 exceptional-attempt amendment erratum: accepted-prefix references

**Status:** unaccepted, prospective clarification for the existing June 27
exceptional-attempt amendment candidate. This erratum changes no accepted
policy, registry, plan, receipt, lease, checkpoint, or source pin.

The existing amendment's phrase “import the verified prefix into its own owned
root and make its checkpoint/accounting recognize that prefix” conflicts with
the isolated successor implementation. The intended contract is reference-only
inheritance:

1. The successor receives the 443 accepted dates as immutable references to
   their original acceptance receipt, bundle, batch manifest, lease/accounting,
   and native checkpoint evidence.
2. It does not copy accepted outputs into a successor-owned root, reconstruct
   or republish any accepted date, transfer ownership, or add inherited dates
   to the successor lease's native accounting/checkpoint ledger.
3. A separate successor lineage view may present the ordered inherited prefix
   alongside successor-owned dates. The view must identify the original
   accounting/lease owner and checkpoint for each inherited date.
4. Only dates executed and accepted under a successor lease are written to its
   native receipt, accounting and checkpoint mechanisms. Those dates continue
   through the original v103 production acceptance lifecycle.
5. The original plan and its 73 source bindings remain unchanged. Any
   successor execution source map must pass the separately accepted source
   qualification and the original v103 physical source-pin checks; this
   erratum does not authorize a source transition.

All other amendment constraints remain unchanged, including preservation of
the original June 27 `FAILED_BLOCKED / UNKNOWN_PHASE` attempt, its identity,
count 1, `max_attempts=1`, and `retry_dates=[]`. This clarification grants no
exception, lease, permit, retry, reconstruction, or continuation authority.
