SignalForge Forecast v1332 exact artifact output-root binding
v1.0.382

Why
---
v1381 failed before execution because it assumed the frozen v1332 producer had
a variable literally named:

    summary_path

It does not.

Do not guess another evidence filename/path variable.

v1382 is read-only and binds the producer's actual output-root semantics from
the already AST-valid v1380 ephemeral derivative.

It inventories:
    path/directory assignments in main()
    exact out_dir/output-root candidate
    all paths derived from that output root
    panel_path
    filesystem write/open/mkdir calls
    path-variable dependencies of those sinks

The goal is to safely redirect the producer's entire non-panel evidence/output
root into a new artifact directory while retaining the v1380 sidecar panel
redirect.

No sidecar execution.
No old v1332 artifact mutation.
No producer mutation.
No workflow/current mutation.

Success next gate:
    BUILD_V1383_CLI_RECOVERY_BY_REDIRECTING_EXACT_OUTPUT_ROOT
