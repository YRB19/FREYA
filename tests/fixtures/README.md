# Enforcer contract snapshot

`enforcer_contract.py` is a frozen copy of the installed external knowledge
enforcer captured 1 December 2026, with only VAULT_ROOT and RECOVERY_ROOT defaults
replaced by temporary paths. The helper also confines all roots per test run.
It preserves the real scope registry and transition/recovery behavior; it is not
a production fallback and is excluded from the installed package and releases.

Set `FREYA_TEST_ENFORCER_PATH=/absolute/path/to/enforcer.py` to run the same
contract tests against an installed revision. The helper overrides its roots in
memory before any test operations. Never point runtime `FREYA_ENFORCER_PATH` at
this test snapshot. Updating the snapshot requires a diff review against the
external enforcer; passing snapshot tests alone does not validate that service.
