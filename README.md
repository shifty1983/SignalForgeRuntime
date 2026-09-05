# Workflow ledger encoding repair

The previous ledger was corrupted because a PowerShell double-quoted here-string
interpreted Markdown/backslash content and Unicode tree glyphs were not preserved
cleanly in the local display.

This repair:

- uses ASCII-only tree characters;
- writes the ledger from a literal single-quoted PowerShell here-string;
- preserves Windows paths exactly;
- does not modify workflow artifacts or canonical data.

Run `tools\workflow\repair_workflow_ledger.ps1`.
