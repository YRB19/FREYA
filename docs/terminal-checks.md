# Bounded repository JSON checks

Implementation plan recorded before code, 1 December 2026.

The next milestone-2 slice adds one fixed terminal profile, `json-validate`.
An operator selects 1–25 JSON files under an explicitly accepted repository
association and inspects an immutable plan before running it. There is no shell,
arbitrary argv, project code execution, model call or canonical operation.

The plan binds the catalog, repository/file identities and hashes, Python
interpreter and fixed worker, and budgets: 64 KB per file, 256 KB total input,
32 KB combined process output, two CPU seconds and five wall seconds. The child
receives only selected bytes on stdin, a minimal environment and an inherited
exclusive task lease. It runs outside the repository. A parent deadline and
process-group cleanup complement worker resource limits and its own alarm.
This is a fixed parser contract, not a general operating-system sandbox.

FREYA independently parses the selected bytes, compares the structured worker
report, checks source/catalog freshness again and reads back `check.json`.
Invalid JSON yields a retained, verified diagnostic report and a FAILED task.
Completed success and failure replay without launching another process.
Interrupted tasks require explicit recovery; recovery removes only an exactly
owned, unchanged report. Unknown artifacts are preserved. No source is edited.
The existing version-1 brief tool contract remains compatible.

Acceptance covers registration and path boundaries, stale inputs/catalog,
interpreter binding, malformed/forged output, time/output ceilings, environment
isolation, process cleanup, concurrent leases, replay, interruption, report
ownership and installed CLI behavior. Run the full existing suite, standalone
suites and the supported Linux/macOS Python CI matrix. Review the diff, attempt
OpenCode review and record any quota blocker before verified Git fallback.
Leave the production PLAN_ONLY daemon, canonical notes and recovery history
unchanged.
