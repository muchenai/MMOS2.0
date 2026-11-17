# Recover reviewed local remainders

User approved selective integration into local main following the remainder audit. Base: 523cc500. Reuse the isolated customer-company-subjects worktree; branch codex/recover-reviewed-remainders-20261110.

## Approved scope and invariant spec

Recover only missing behavior from old worktrees/snapshot14203a5c: active-customer guards for new subproject selection/save/submit; existing management-link explicit confirmation; Base known blank-column clearing; cross-week incomplete-cutoff recovery; bounded retries for pre-create member reads; batched external-person page reads; bounded directory polling with stale-preview guards; configurable development CSRF cookie name.

Keep main's customer company subjects, approval flow, granular cost/read/write permissions, current output schema and cash/billing rules. Do not restore snapshot's older payroll-manager-only cost policy, old generated contracts or old full README. No new grants or runtime data changes. Keep source worktrees, stash, tags, media and snapshots intact. User authorizes local commits and merge, not remote push/deployment.

## Tasks

1. Recover snapshot backend data/group/query changes, transplant tests first, adapt fixtures/queries to current main, verify focused tests.
2. Recover subproject customer checks and frontend startup/polling/CSRF changes, test invalid drafts, already-submitted approval, existing link confirmation, retry/version/permission boundaries.
3. Review combined changes, run static/type/build, affected frontend/backend tests and relevant browser tests; resolve genuine failures. Commit in coherent batches then merge verified tree into local main. No redundant full-suite repetitions.

## Shared boundaries

Backend snapshot worker owns only output integration, external people, recalculation and their tests. Parent owns subproject code/tests and frontend. Both retain main changes; no full snapshot cherry-pick. Reviewers read only. Test database and Redis are disposable, loopback only, no real Feishu or TOS. API regeneration only if actual contract changes arise.
