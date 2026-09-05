SignalForge Forecast v1332 31-date additive calibration panel sidecar
v1.0.378

This is the narrow reconciliation of the v1377 static patch-placement failure.

v1377 failure
-------------
The output filename literal is embedded inside a multi-line Python expression.
v1377 inserted executable filter statements immediately before the literal
line, which placed statements inside that expression. ast.parse() correctly
rejected the ephemeral derivative before execution.

No v1377 derivative executed.
No sidecar was accepted.
No old v1332 panel mutation occurred.
No frozen producer mutation occurred.
No v1314 target mutation occurred.

v1378 fix
---------
The output literal is resolved to its enclosing AST statement. The exact
31-date output filter is inserted BEFORE the complete enclosing statement,
never inside the expression.

The patched derivative is then ast.parse() validated before it is written or
executed.

All other v1377 safety rules remain unchanged:
- exact frozen producer SHA
- exact 31 additive dates derived from v1256 -> v1358
- unique target patch if required
- unique output literal
- unique row-list binding
- old 0.979 GiB v1332 panel untouched
- original producer untouched
- v1314 targets untouched
- no full panel rebuild
- no historical Forecast replay
- no workflow/current mutation

Success:
V1332_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_READY
