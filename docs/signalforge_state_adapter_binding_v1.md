# SignalForge State Adapter Binding v1

## Accepted boundary

The first six-layer State binding is the existing core composition API:

`signalforge.engines.alignment.regime_asset_options_alignment.build_signalforge_regime_asset_options_alignment`

The existing daily decision workflow already constructs three in-memory sources and calls this API:

- regime source
- asset-behavior source
- option-behavior source

The adapter does not choose among the lower-level regime/behavior engines and does not rewrite them.

## Why the alignment output is the initial State boundary

The alignment call is the point where current SignalForge has already combined the State domains
needed by the downstream strategy-family eligibility layer. That makes it a stable migration seam.

Lower-level State producers remain authoritative within their domains:

- `engines.regime`
- `engines.behavior`
- `engines.options_behavior`

`engines.alignment` remains the composition authority.

## Adapter behavior

`AlignmentStateAdapter`:

1. receives already-resolved in-memory source payloads through `DecisionContext`;
2. invokes the existing alignment builder exactly once;
3. keeps the complete raw alignment artifact unchanged in `MarketState.features`;
4. exposes the symbol-specific alignment item when available;
5. derives only a convenience `MarketState.regime` label;
6. performs no artifact discovery;
7. performs no filtering, ranking, strategy selection, or execution logic.

## Parity definition

Before caller migration, the raw alignment artifact produced through the adapter must be exactly
equal to the result of the direct core alignment call for identical source objects.

This is stronger than comparing only selected fields: the original engine artifact is retained
verbatim.

## Next migration step

After adapter installation and unit validation, add a bounded shadow call in the existing current
decision workflow:

- keep the existing direct alignment result authoritative;
- call `AlignmentStateAdapter` with the same three in-memory source payloads;
- compare the adapter raw artifact to the direct result;
- fail the shadow validation on any mismatch;
- do not change downstream behavior.

Only after shadow parity passes should the workflow switch from direct alignment invocation to the
State adapter.
