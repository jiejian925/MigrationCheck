---
name: migrationcheck
description: Run MigrationCheck to verify a database migration, compare local CSV or Excel exports, or interpret a validation report. Use offline checks without accounts and configured read-only connections for live evidence.
---

# MigrationCheck validation

1. Identify the source, target, migration batch, and evidence the user needs. Read [the workflow reference](workflows.md) to choose a validation mode.
2. Use the local runner for synthetic checks and approved file comparisons. Use the app for authorized live Ref, Fact, and SQL jobs with existing connection profiles.
3. Report the input scope, expected and actual outcomes, and any incomplete checks. Attach the Excel report and label it as synthetic, export-based, or live evidence. Synthetic checks verify the tool against its fixtures.

For unsupported mappings, use [the optional rule-drafting skill](../skills/canonicalization-rules/SKILL.md) with sanitized types and synthetic examples. Review and test the proposed rule before rerunning.
