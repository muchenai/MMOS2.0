# Permission Main Integration Implementation Plan

> **For agentic workers:** Use subagent-driven-development for implementation and review; controller performs the already-authorized remote push only after validation.

**Goal:** Merge the five fixed local-main commits into the permission branch, preserve dirty primary files, verify and publish the result to remote main.

**Architecture:** Semantic Git merge with additive migration graph reconciliation, existing IAM public decision services and generated API client. No new permission framework or deployment.

**Tech Stack:** React 19/TypeScript/Vite/Ant Design; Python 3.13/Django 5.2/PostgreSQL 18; Pytest/Vitest/Playwright.

**Spec:** `docs/superpowers/specs/2026-10-10-permission-main-integration.md`.

## Global Constraints

- Work only in `.worktrees/permission-runtime-readiness`; primary main and its six uncommitted files remain untouched.
- Fixed main `39039272dcd55e2028b86885e47263e1b979151e`; fixed permission source `bd26f93a19dddff5956ec52611dce843d34134c4`; remote main initially `54dc1e6d60c4bd8b919dcb20599dba43863f7293`.
- Preserve historical migrations byte-for-byte, Permission/ContentType and login/person-link identity, business status/version/state/amount checks, explicit denies and time boundaries.
- No business database, real grant, service restart, 4175 server, forced push or source-worktree mutation. Only controller may push after review.
- Run complete backend/frontend gates once on merged code; repeats only for concrete changed/failing cases. No timeout increase, sleeps, automatic retries or hidden warnings.

## Task 1: Semantic integration and release verification

**Files:** Merge touches 83 main paths. Ten preflight conflicts: annotation/schemas.py and use_cases/projects.py; frontend ApplicationDetail.tsx, ProjectDetail.layout.test.tsx, ProjectDetail.tsx, ProjectForms.tsx, ProjectLifecycle.test.tsx, ProjectLifecycle.tsx, detail/ProjectDetailOverview.tsx, settlement/AcceptancePage.tsx. Also inspect automatically merged new project-personnel, workflow-summary readers/writers and access.py; add actual annotation merge migration; regenerate contracts/client. Verification report: `docs/runbooks/permission-main-integration-verification.md`.

**Interfaces:** Consume existing public IAM authorization and object capabilities; produce combined current-main business/UI behavior without reopening granular fallbacks. Controller consumes reviewed commit and exact verification results for remote publication.

- [ ] Record clean source HEAD and execute `git merge --no-ff --no-commit 39039272dcd55e2028b86885e47263e1b979151e` in the isolated worktree. Resolve semantic conflicts, not whole-file ours/theirs. Check `git diff --name-only --diff-filter=U` until empty.
- [ ] Review automatic merges for new API permissions, data projections, lifecycle state/optional reasons, UI action flags and event invalidation. Preserve current project editing/personnel requirements and existing exact granular actions. Add meaningful focused regressions for each observed regression before repairing it.
- [ ] Inspect Django migration leaves, add an empty additive merge node (no historic edits). Compare historical Git blobs against both fixed parents. Extend owned verifier as necessary to prove main and permission-source upgrades including LoginGrant/FeishuIdentity/LegacyFeishuIdentity/UserPersonLink rows without outputting secrets. Run fresh full graph/check/drift.
- [ ] Regenerate with `pnpm api-client:generate`, then `pnpm contracts:check`. Run Ruff check/format, `pnpm lint`, `pnpm typecheck`, `pnpm build:web`; use frozen dependencies already installed (update only if lockfile requires).
- [ ] Run full `uv run pytest -o addopts='--strict-markers' -q` in an explicitly absent isolated PostgreSQL18 test DB; run `pnpm test:web` once. Capture totals/exit/status. Keep task-owned database cleanup proofs. Run runner safety and relevant real BOTH-mode project/layout/quotation/acceptance/PMO/retained permission workflows; fixtures must preserve real current contracts.
- [ ] For a concrete failure, inspect its cause then run only covering regressions after a bounded repair. No repeated broad suite loop or weakening permissions/domain assertions to obtain green. Escalate unrelated behavior or new policy decisions.
- [ ] Commit merge and any concrete verification fixes locally. Write exact commands/results, source refs, historical preservation and remaining evidence limits in tracked runbook and ignored task report. Controller reviews and handles push.

## Controller publication gate

- [ ] Confirm review outcomes and required test evidence; no known blocking failure.
- [ ] Re-fetch origin, verify main is still an ancestor of tested HEAD. If remote moved outside tested history, integrate safely or report, never force push.
- [ ] Verify primary HEAD/index/unstaged changes unchanged (report concurrent independent edits instead of altering them).
- [ ] Push tested HEAD to origin/main and update origin/codex/permission-runtime-readiness with explicit refs. Verify remote SHA and report local primary remains untouched.

