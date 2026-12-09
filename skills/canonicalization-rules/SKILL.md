---
name: canonicalization-rules
description: Draft a Migration Check column rule when built-in canonicalization needs an explicit type, strictness, or null marker. Use after a run reports an unresolved column mapping or fails to convert a value.
---

# Draft a column rule

1. Identify the source and target types and the intended migration behavior. Use synthetic values to represent one pair that should match and one pair that should differ. Keep credentials, real records, and connection details out of the input.
2. Check whether an existing rule can express the behavior. A rule can set type, strict, and null. For columns whose time zone is required, set the source or target time zone in the job. If precision or semantics have already been lost, record the limitation or request a new export.
3. If the user chooses model assistance, prepare a local JSON file using source_type, target_type, reason, and synthetic_examples. Ask the user to set MIGRATION_MODEL_ENDPOINT, MIGRATION_MODEL_NAME, and MIGRATION_MODEL_TOKEN in their local environment. Run from the source project after setting up its Python environment:

   ```powershell
   .\.venv\Scripts\python.exe -m migration_check.rule_draft metadata.json
   ```

4. Review the resulting rule and cases with the user. The command verifies that the cases agree with the app's actual rules. After approval, add the rule under the source column name in Comparison options and rerun the job. An unsupported response stays unresolved.
