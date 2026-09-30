# MMOS Rebrand Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rename the current product display and private distribution packages from Enterprise ERP to MMOS without changing deployment/data identifiers.

**Architecture:** Keep one React-facing `PRODUCT_NAME` constant for the login and authenticated shell; the static HTML title and Django Ninja OpenAPI title use the same literal verified by tests. Rename private npm workspace identifiers and the Python distribution atomically with lockfiles and all active references, while preserving runtime module paths, database defaults, routes, storage prefixes, and historical ADRs.

**Tech Stack:** React 19, TypeScript, Vite, Ant Design, pnpm 10, Python 3.13, Django 5.2, Django Ninja, uv, Vitest, Pytest, Playwright.

**Spec:** `docs/superpowers/specs/2026-09-29-mmos-rebrand-design.md`

## Global Constraints

- User-visible brand is `MMOS`; API documentation title is `MMOS API`.
- Rename root npm package `enterprise-erp` to `mmos`, every private `@enterprise-erp/*` workspace package to `@mmos/*`, and Python distribution `enterprise-erp-server` to `mmos-server`.
- Do **not** rename `erp_server`, database/user `enterprise_erp`, Compose project/images, Celery identifier, TOS prefix, API URLs, environment variable names, or tables.
- Do not blindly replace generic ERP business terminology or rewrite historical ADRs/approved specs.
- Preserve the dirty `main` checkout, its staged/unstaged changes, and the separate `codex/global-breadcrumbs` branch. Work only in `codex/mmos-rebrand` at `.worktrees/mmos-rebrand`, based on `fc3ebc1`.
- No backend migration, database mutation, push, merge, or port-4175 restart in this plan.
- Project engineering gates: frontend ESLint, TypeScript, Vitest, Playwright for the key display flow; backend Ruff, Pytest, `manage.py check`, migration drift check; regenerate OpenAPI and client after title change.
- Baseline in the isolated branch: `pnpm test:web` passed 28 files / 155 tests before implementation; CSS parsing warnings were emitted by the test environment.

## File Structure

- Create `apps/web-admin/src/shared/brand.ts`: export `PRODUCT_NAME = "MMOS"` to React surfaces.
- Modify `apps/web-admin/src/features/auth/FeishuLoginPage.tsx`, `apps/web-admin/src/app/AuthenticatedApp.tsx`, `apps/web-admin/index.html`, and `packages/ui/src/layout/AppShell.tsx`: visible title, logo alt, and generic collapsed fallback.
- Modify `apps/web-admin/src/app/App.test.tsx`, `apps/web-admin/src/app/AppShell.test.tsx`, and `tests/e2e/specs/smoke.spec.ts`: brand regressions.
- Modify root and five workspace `package.json` files, `pnpm-lock.yaml`, active `@enterprise-erp/*` imports, CLI filters in scripts/CI/E2E configuration, and `packages/api-client/README.md`: npm distribution rename.
- Modify `apps/erp-server/pyproject.toml`, `apps/erp-server/uv.lock`, `apps/erp-server/src/erp_server/api.py`, `apps/erp-server/tests/test_openapi_export.py`, and generated `contracts/openapi/schema.json`: Python distribution and API title.
- Modify `README.md` and `AGENTS.md`: current project documentation; leave historical specs/ADRs and runtime identifiers unchanged.

---

### Task 1: Visible MMOS Brand

**Files:**
- Create: `apps/web-admin/src/shared/brand.ts`
- Modify: `apps/web-admin/src/features/auth/FeishuLoginPage.tsx`
- Modify: `apps/web-admin/src/app/AuthenticatedApp.tsx`
- Modify: `apps/web-admin/index.html`
- Modify: `packages/ui/src/layout/AppShell.tsx`
- Modify: `apps/web-admin/src/app/App.test.tsx`
- Modify: `apps/web-admin/src/app/AppShell.test.tsx`

**Interfaces:**
- Produces: `export const PRODUCT_NAME = "MMOS"` from `src/shared/brand.ts`.
- `AppShell` continues to consume the existing `title: string` prop; no product-specific name is introduced into `packages/ui`.

- [ ] **Step 1: Write failing brand tests.** Add an unauthenticated case to `App.test.tsx` that mocks a configured unauthenticated session, renders `App`, and checks the visible name and image alt. Add an authenticated case using the existing `authorized` fixture and assert the `.erp-brand` text is `MMOS`. In `AppShell.test.tsx`, render `title="MMOS"` without `logoSrc`, collapse the sidebar, and assert the no-logo fallback. Core assertions:

```tsx
expect(await screen.findByRole("heading", { name: "MMOS" })).toBeInTheDocument();
expect(screen.getByRole("img", { name: "MMOS 标志" })).toBeInTheDocument();
expect(document.querySelector(".erp-brand")?.textContent).toBe("MMOS");
fireEvent.click(screen.getByRole("button", { name: "折叠侧栏" }));
expect(document.querySelector(".erp-brand")?.textContent).toBe("MMOS");
```
- [ ] **Step 2: Run red tests.** `pnpm --filter @enterprise-erp/web-admin exec vitest run src/app/App.test.tsx src/app/AppShell.test.tsx --maxWorkers=1`; the added brand assertions must fail before code changes. Keep the old test fixtures that intentionally pass arbitrary `title` values.
- [ ] **Step 3: Implement minimal brand wiring.** Create `brand.ts` with the export below; import it in `FeishuLoginPage.tsx` (`../../shared/brand`) and `AuthenticatedApp.tsx` (`../shared/brand`). Render the heading and image alt as `PRODUCT_NAME` and `` `${PRODUCT_NAME} 标志` ``; pass `title={PRODUCT_NAME}` to `AppShell`. Change `index.html` `<title>` to `MMOS`. Replace only the no-logo collapsed `"ERP"` fallback in `AppShell` with `title`, leaving Logo rendering and its accessibility behavior intact.

```ts
export const PRODUCT_NAME = "MMOS";
```
- [ ] **Step 4: Run green tests and static checks.** Re-run the two targeted files, then `pnpm typecheck`, `pnpm lint`, `pnpm build:web`, and `git diff --check`. Confirm the visible occurrences in these files no longer contain `Enterprise ERP`; do not rename generic ERP classes or routes.
- [ ] **Step 5: Commit only Task 1 files** with `feat(web): display MMOS brand`.

### Task 2: Private npm Workspace Package Rename

**Files:**
- Modify: `package.json`, `apps/web-admin/package.json`, `packages/ui/package.json`, `packages/api-client/package.json`, `packages/config/package.json`, `tests/e2e/package.json`, `pnpm-lock.yaml`
- Modify: `scripts/check-contracts.mjs`, `Taskfile.yml`, `.github/workflows/baseline.yml`, `tests/e2e/playwright.config.ts`, `tests/e2e/playwright.project.config.ts`, `tests/e2e/run-project-e2e.py`, `packages/api-client/README.md`
- Modify imports in these exact app files: `apps/web-admin/src/app/{AccountPage,AppProviders,AppRoutes,AppShell.test,AuthenticatedApp,PersonalSettingsPage,SystemPage,navigation}.tsx`, `apps/web-admin/src/shared/api/{client,client.test}.ts`, `apps/web-admin/src/shared/presentation/{EnumTag,enumPresentation}.tsx`, `apps/web-admin/src/features/{audit/SecurityEventsPage,auth/useAuthSession,permissions/PermissionManagementPage,system-overview/WorkspacePage,todos/TodoPage}.tsx`
- Modify imports in these exact project files: `apps/web-admin/src/features/projects/{ApplicationDetail,ApplicationList,ApplicationStageTable,AvailableRequirementsTable,BusinessPages,DirectorySyncPage,Fields,MasterDataPage,OrganizationPage,PersonLinksPage,ProjectDetail,ProjectList,RequirementsPage,ReservedStagePage,ResourceState,TrialsPage}.tsx` and `apps/web-admin/src/features/projects/api.ts`

**Interfaces:**
- Produces: `@mmos/web-admin`, `@mmos/ui`, `@mmos/api-client`, `@mmos/config`, `@mmos/e2e`, and root `mmos` package names.
- Consumes: no runtime API change; every old `@enterprise-erp/*` import becomes the matching `@mmos/*` import.

- [ ] **Step 1: Verify the red packaging checks.** Before editing, run `pnpm --fail-if-no-match --filter @mmos/ui typecheck` and `pnpm --fail-if-no-match --filter @mmos/api-client typecheck`; both must fail with no matching project. The `--fail-if-no-match` flag is necessary because plain `pnpm --filter` exits zero when no project matches. Record this as the package-identity regression baseline, not a failing application test.
- [ ] **Step 2: Change manifests and active references.** Set the exact names listed in Interfaces; change `apps/web-admin/package.json` workspace dependency keys to `@mmos/api-client` and `@mmos/ui`. Change every `@enterprise-erp/` import in the enumerated app files to `@mmos/` with a literal mechanical rewrite, preserving all other content. Update root `pnpm --filter` scripts, `Taskfile.yml`, CI, E2E configs/runner, and contract-check filter to `@mmos/*`; change the contract-check temporary directory prefix to `mmos-contracts-`. Update `packages/api-client/README.md` to `@mmos/api-client`. Preserve CI's `enterprise_erp` database service credentials. For each changed TypeScript file the intended substitution is exactly:

```diff
-import { AppShell, PageState } from "@enterprise-erp/ui";
+import { AppShell, PageState } from "@mmos/ui";
```
- [ ] **Step 3: Regenerate npm lock and links.** Run `pnpm install --lockfile-only`, then `pnpm install --frozen-lockfile`; do not hand-edit dependency versions. Confirm `pnpm --filter @mmos/ui typecheck`, `pnpm --filter @mmos/api-client typecheck`, `pnpm typecheck`, `pnpm lint`, and `pnpm build:web` pass. `rg -n --fixed-strings '@enterprise-erp/' apps packages tests scripts .github Taskfile.yml` should return no active references.
- [ ] **Step 4: Review the diff for accidental runtime renames.** `git diff --check`; inspect `git diff -- package.json apps/web-admin/package.json pnpm-lock.yaml .github/workflows/baseline.yml` and verify CI database credentials remain `enterprise_erp`. Run `pnpm --filter @mmos/e2e exec playwright test --list` to confirm the renamed E2E workspace resolves.
- [ ] **Step 5: Commit only Task 2 files** with `build: rename private npm packages to MMOS`.

### Task 3: Python Distribution and OpenAPI Title

**Files:**
- Modify: `apps/erp-server/tests/test_openapi_export.py`
- Modify: `apps/erp-server/src/erp_server/api.py`
- Modify: `apps/erp-server/pyproject.toml`
- Modify: `apps/erp-server/uv.lock`
- Generate: `contracts/openapi/schema.json` and `packages/api-client/src/generated/schema.d.ts` (commit the latter only if its generated content changes)

**Interfaces:**
- Produces: installed Python distribution `mmos-server`; `api.get_openapi_schema(path_prefix="/api/v1")["info"]["title"] == "MMOS API"`.
- Preserves: import package `erp_server`, API `service` field `erp-server`, endpoint URLs, Django settings path, and database defaults.
- Consumes: Task 2's `@mmos/api-client` package filter for generation and contract checks.

- [ ] **Step 1: Write failing backend tests.** In `test_openapi_export.py`, extend the existing subprocess export test (add `import json`) and add a distribution metadata test. Do not assert or modify API paths:

```python
from importlib.metadata import version

schema = json.loads(output.read_text(encoding="utf-8"))
assert schema["info"]["title"] == "MMOS API"

def test_installed_distribution_is_mmos_server():
    assert version("mmos-server") == "0.1.0"
```
- [ ] **Step 2: Run red tests.** From `apps/erp-server`, run `uv run pytest tests/test_openapi_export.py -q`; the title and distribution-name assertions should fail before implementation.
- [ ] **Step 3: Implement metadata-only rename.** Set `NinjaAPI(title="MMOS API")` in `api.py` and `[project].name = "mmos-server"` in `pyproject.toml`. Run `uv lock --offline` followed by `uv sync --locked` to update the project entry in `uv.lock`; do not rename `src/erp_server`, service response strings, or database settings. From repository root run `pnpm api-client:generate`, then `pnpm contracts:check`; inspect the OpenAPI diff and ensure `info.title` is the only intentional schema change.
- [ ] **Step 4: Run green backend gates.** From `apps/erp-server`: `uv run ruff check .`, `uv run ruff format --check .`, `uv run python manage.py check`, `uv run python manage.py makemigrations --check --dry-run`, and `uv run pytest`. From root run `pnpm contracts:check` and `git diff --check`. If a command fails, record the exact error and repair only a failure caused by this task.
- [ ] **Step 5: Commit only Task 3 files and generated outputs** with `build(api): rename MMOS distribution and docs title`.

### Task 4: Current Documentation and Final Acceptance

**Files:**
- Modify: `README.md`
- Modify: `AGENTS.md` (project heading only)
- Modify: `tests/e2e/specs/smoke.spec.ts`

**Interfaces:**
- Consumes: Tasks 1–3's MMOS UI, `@mmos/*` workspaces, `mmos-server`, and `MMOS API` OpenAPI snapshot.
- Produces: current usage instructions and a browser regression for the visible name.

- [ ] **Step 1: Record the existing smoke mismatch.** With Task 1's UI brand already set to MMOS, run `pnpm test:e2e --grep "loads the ERP shell"` before editing `smoke.spec.ts`; its old `Enterprise ERP` heading assertion must fail. This proves the browser test still describes the previous name.
- [ ] **Step 2: Update browser smoke assertions.** In `tests/e2e/specs/smoke.spec.ts`, rename the first test to `loads the MMOS shell`, change its login heading expectation to `MMOS`, and assert the browser title. In the existing `authorized layout navigates and logs out` test, after the synthetic session loads, assert the visible `.erp-brand` contains `MMOS`. Keep the synthetic session, route checks, and logout checks unchanged:

```ts
await expect(page).toHaveTitle("MMOS");
await expect(page.getByRole("heading", { name: "MMOS" })).toBeVisible();
await expect(page.locator(".erp-brand")).toContainText("MMOS");
```

Run `pnpm test:e2e --grep "loads the MMOS shell|authorized layout navigates and logs out"`; both should pass with Tasks 1–3 in place.
- [ ] **Step 3: Update current docs precisely.** Change README's title to `# MMOS`, illustrative root tree label to `mmos/`, and old npm package filter in its Playwright command to `@mmos/e2e`. Retain `test_enterprise_erp` as the actual compatibility test database name and add a sentence that database/user names are intentionally unchanged. Change only the first heading of `AGENTS.md` to `# MMOS Engineering Rules`; keep engineering rules, history, and ADR content untouched.
- [ ] **Step 4: Run complete cross-system checks.** `pnpm install --frozen-lockfile`, `pnpm lint`, `pnpm typecheck`, `pnpm test:web`, `pnpm build:web`, `pnpm contracts:check`, and focused browser smoke for anonymous and authenticated branding. Run backend gates from Task 3 if its final commit changed after its last run. Report full-suite timeouts separately from focused test results; do not claim a red suite green.
- [ ] **Step 5: Audit old names with a scoped search.** Run `rg -n -i 'Enterprise ERP|@enterprise-erp|enterprise-erp-server|"name": "enterprise-erp"' apps packages tests scripts .github README.md AGENTS.md package.json Taskfile.yml contracts/openapi/schema.json`; expect no active brand or package names. Separately verify the preserved `enterprise_erp`, `erp_server`, Compose image/project, and TOS prefix still match the spec. Run `git diff --check`, inspect `git status -sb`, and confirm no dirty-main changes were staged or copied into this worktree.
- [ ] **Step 6: Commit only Task 4 files** with `docs: complete MMOS rebrand guidance and smoke check`.

## Handoff

The plan is complete when current UI/API/docs and private package names consistently use MMOS, old names remain only in explicit compatibility runtime identifiers or historical records, generated contracts and lockfiles are current, and verification has been reported accurately. Keep the branch/worktree for an explicit integration decision; do not push, merge, migrate data, or restart the main checkout's service by implication.
