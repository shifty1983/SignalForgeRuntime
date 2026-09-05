SignalForge Forecast v1332 exact output-sink / row-collection binding
v1.0.379

Why this exists
---------------
v1378 proved that its output-filter placement was syntactically valid, but the
heuristic row-list binder selected:

    blockers

That is not the calibration-panel row collection.

Therefore no further sidecar derivative should execute until the actual output
sink and its row collection are bound from the producer's AST.

v1379 is READ ONLY.

Method
------
1. Bind the exact output filename literal.
2. Bind its enclosing assignment statement.
3. Determine the variable receiving the output path.
4. Trace every later statement in main() consuming that exact output-path
   variable.
5. Inspect serialization calls and write loops.
6. Bind the row collection only from data-flow into the output sink.
7. Explicitly reject `blockers` as a valid row collection.

No sidecar execution.
No producer mutation.
No old-panel mutation.
No Forecast replay.
No workflow/current mutation.

Success:
    V1332_EXACT_OUTPUT_SINK_AND_ROW_COLLECTION_BOUND

Then:
    BUILD_V1380_31_DATE_SIDECAR_USING_EXACT_BOUND_ROW_COLLECTION
