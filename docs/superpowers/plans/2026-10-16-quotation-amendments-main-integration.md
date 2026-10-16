# Quotation amendments: main integration

Spec: `docs/superpowers/specs/2026-10-15-quotation-amendments-design.md` (available in feature commit below; merge restores the file).

Goal: merge the accepted quotation feature with current main without removing newer output, attendance, subproject or group-approval functionality; verify the merged tree before publishing main.

## Global Constraints

- Integration workspace: `D:/project/Intelligent Business Analysis Platform/.worktrees/quotation-amendments`; branch `codex/quotation-amendments-main-integration`.
- Pinned main: `5401065555e0d2749a699e9b916bf1ea3ba12f61`; pinned feature: `5367160ce4de2093f96ebd37fa8f78a0f6dfb184`. Preserve both histories through a real merge, not squash/cherry-pick.
- Preserve the approved quotation rules: PM approval/no self-review; explicit direct-modify permission; five independent permission points with no implicit grants; immutable original approval/signing/invoice/receipt facts; chronological cash attribution and shared receipt limits; idempotency/locking and close/reconcile protection; sensitive frontend state cleanup.
- Preserve current main behavior and all tests for output, attendance, subprojects, project-group approval, quotation signing and existing permissions. Catalog expectations must represent the union, not weakened subset assertions.
- Preserve main's explicit read-only boundary for SUBPROJECT quotations confirmed with initiation: no amendment preview/submit/direct-apply or historical adjustment entry for those child quotes. Fence both capabilities and backend writes; do not weaken the upstream all-child-quote-write-paths tests. This merge does not introduce a child-quote repricing workflow.
- Never rewrite existing migration files. Add append-only empty merge migrations for annotation and iam parallel leaves. Full migration graph must work from empty and main-upgrade states.
- Generate contracts and API client from merged source; never hand-pick one generated side.
- Only isolated PostgreSQL 18 at `127.0.0.1:55445` and Redis at `127.0.0.1:55446` may be used. Never connect to business DB 5432 or Redis 6380, migrate business data, restart live services, or edit the main checkout/unrelated untracked CLI specs.
- Toolchain helper: dot-source `D:/project/Intelligent Business Analysis Platform/scratch/local-env.ps1 -TestEnvironment`. Use unique synthetic database names; disable external Feishu/TOS side effects. Preserve original acceptance evidence; this plan owns `.superpowers/sdd/2026-10-16-quotation-amendments-main-integration/` only.
- Git trust must cover exact main and isolated paths, command-scoped. Author when needed: `Drcheng71 <458369123@qq.com>`. No force push, branch cleanup or unrelated changes.

## Task 1: Merge and resolve integration incompatibilities

Work only in the integration workspace and implement this entire task yourself; do not spawn agents or push.

1. Read AGENTS.md and the feature spec using `git show 5367160:docs/superpowers/specs/2026-10-15-quotation-amendments-design.md` before merging. Verify HEAD equals pinned main and tracked tree clean except this new plan.
2. Merge pinned feature with `git merge --no-ff --no-commit 5367160ce4de2093f96ebd37fa8f78a0f6dfb184`. Expected textual conflicts:
   - backend annotation/types.py; approval/api.py and use_cases/todos.py; audit/services.py;
   - tests/test_granular_project_operations.py, test_granular_settlement_catalog.py, test_granular_settlement_migrations.py;
   - frontend projects/detail/ProjectDetailFields.tsx, quotations/QuotationPage.test.tsx, todos/TodoPage.tsx, test/quotationFixture.ts;
   - generated contracts and client;
   - tests/e2e/playwright.project.config.ts and run-project-e2e.py.
3. Resolve each by combining semantics; inspect auto-merged API/models/services, permission catalog/converter/authorization, breadcrumbs, file access, signing and quotation query logic for semantic breakage. Keep new upstream todo union and fixture safety guards alongside quotation amendments. Do not recreate retired monolithic e2e fixture plumbing if upstream extracted modules.
4. Inspect migration graph and add appropriate empty merge migrations (main annotation leaf 0062_projectoutputconfiguration_field_mapping; feature 0051_quotation_amended_zero; iam current main 0022_register_project_group_permission plus feature 0018_register_quotation_amendment_permissions). Check actual dependencies; do not rely on filename numbers as graph order. Add focused tests for integration failures before fixing non-mechanical defects; retain exact five-operation expectations plus current-main additions.
5. Sync locked dependencies if necessary (`pnpm install --frozen-lockfile`, `uv sync --locked --project apps/erp-server`). Run `pnpm api-client:generate` under isolated test environment. Run focused backend quotation/amendment/cash/catalog/converter/migration/todo/signing/e2e-runner safety tests, relevant frontend quotation/todo/project detail tests, workspace lint/typecheck, Ruff/check/drift. Use generated logs under this plan's namespace; list exact commands, counts and warnings. Do not run full backend yet; Task 2 owns one final frozen full run.
6. Self-review no conflict markers, no skipped/deleted assertions, no existing migration content changes, no dirty unrelated main checkout. Commit the merge and integration fixes including this plan, but never push. Write task report including per-conflict resolution rationale, migration leaves, tests and any uncovered risks.

## Task 2: Fresh merged-tree acceptance

After Task 1 review and fixes, freeze source and record HEAD/source SHA256 manifests. Do not spawn agents or push.

1. In a new unique synthetic database on port 55445 verify clean migration and main-to-merged migration path. Do not alter previously applied migrations or use --fake. Check main migration/data-permission invariants and no automatic grants for five new permissions.
2. Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run python manage.py check`, `uv run python manage.py makemigrations --check --dry-run`, and full `uv run pytest --junitxml=<absolute-owned-evidence-path>` from apps/erp-server. Keep one full run for the frozen tree; check source hashes after run. If a failure requires a fix, use systematic debugging/TDD, commit it, record invalidated proof, then rerun covering verification and final full run.
3. Run `pnpm lint`, `pnpm typecheck`, forced web TypeScript project check, `pnpm test:web`, `pnpm build:web`, and `pnpm contracts:check`, preserving real exit codes. Run project quotation-workflow browser flows in LEGACY and GRANULAR and quotation-amendments in GRANULAR with the current runner. Inspect runtime screenshots at desktop/mobile; preserve actual artifacts with a manifest. Run upstream runner safety tests and any specifically affected new todo flows.
4. Record commands, frozen SHA/hash stability, totals/skips/warnings/durations, DB safety and cleanup, and truthful deployment boundary in `docs/superpowers/reports/2026-10-16-quotation-amendments-main-integration.md`. Commit report and any accepted compatibility fixes only; no push. Original feature acceptance cannot stand in for this merged-tree acceptance.

## Publish gate (controller only)

After task reviews and whole-branch review are clean, fetch origin. Require pinned main still matches remote main or integrate the newly advanced main and revalidate affected source; never force-push. Publish only the verified integration commit to main using an ordinary push if authorized by the user's merge request/target preference. Verify remote SHA with ls-remote. Keep current live checkout and services untouched for remote-only mode; do not delete feature branch or evidence.
