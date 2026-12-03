# Explicit bounded GitHub check retries

Implementation plan recorded before code, 3 December 2026.

Add opt-in prepare-retry for one fixed read-only GitHub attempt check. Preserve
all old plans/journals and keep their terminal replay behavior exact. A new v3
service plan binds a flat chain of at most two stopped source tasks, source plan
and journal hashes, the exact original catalog/request/profile/tools/expectation
and the original selected goal if present. Each retry needs a new inspected hash;
there is no automatic loop, fallback or changed remote scope.

Allow FAILED only for explicit transient codes (HTTP 429/500/502/503/504 or a run
not completed) with no recorded output and no artifact. Allow ROLLED_BACK only
after explicit recovery attests removal/absence, no success ever occurred and no
known nontransient FAILED result occurred. Reject active, prepared, successful,
uncertain, known completed-nonsuccess, unowned/output-bearing and over-depth
sources. Brief/terminal/sequence retries and sequence child substitution remain
unsupported; the new service v3 can compose as an ordinary fixed sequence child.

Prepare offline under all source leases; validate exact flat links and snapshots,
original goal/scope and current catalog, then persist a new inspected preview.
Before fresh execution recheck the entire lineage under held leases through both
GETs and result journaling. Each run keeps the existing two-read, zero-model,
zero-remote-write service budget. Completed replay checks local integrity without
ancestor records/network; explicit verify rechecks lineage and current remote
result. Failed retry plans never self-retry. Source records remain unchanged.

Expose journal_hash on service inspection and prepare-retry TASK_ID with required
--expected-plan and --expected-journal. Preparation makes no service/model/action
calls. Retain interruption/recovery behavior and CLI failure exits. Test transient
whitelist, recovery, selected intent, exact lineage and scope, altered snapshots,
depth, leases, sibling previews, sequence composition, replay and no source writes.
Exercise installed synthetic HTTP success/failure and fresh-process inspection;
run full regressions, eight suites, fresh install, budgets, isolated release and
ten CI jobs. Attempt OpenCode review; record quota before verified Git fallback.
No production activation, canonical writes or recovery-history rewriting.

Each stopped source may authorize only one successor. Persist a create-only
retry.json control claim (source plan/journal and successor ID/hash) under its
control lease after the new plan and PREPARED journal are durable. Repeated
preparation returns that existing successor instead of creating sibling attempts.
Every fresh retry run validates all ancestor claims and its own claim binding;
no orphaned preview can execute. A crash before claim publication can leave an
inert orphan; a crash after publication is discoverable through source inspection.
Claims are never removed by task recovery. This bounds the complete supported
chain to the original plus two retries, rather than merely bounding each branch.
