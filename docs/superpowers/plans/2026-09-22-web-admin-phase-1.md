# Web Admin Phase 1: Quality Baseline and Application Shell Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Archive the MMOS 2.0 prototypes, restore a green frontend quality baseline, and replace the single-file application shell with a typed, permission-driven, grouped navigation and route structure.

**Architecture:** Keep the existing History API router and OpenAPI-generated client. Separate authentication, navigation construction, path matching, and application-level pages while preserving all current backend authorization and data-range behavior. Extend the shared UI shell to render nested navigation, then apply the approved MMOS-inspired visual tokens without importing prototype business logic.

**Tech Stack:** React 19.2, TypeScript 5.9, Vite 7.3, Ant Design 6, Vitest 4, Testing Library, Playwright, pnpm 10.27.

**Spec:** `docs/superpowers/specs/2026-09-22-web-admin-reorganization-design.md`

## Global Constraints

- Production frontend files use TypeScript; archived `.jsx` files are documentation-only references.
- All business data comes from the generated OpenAPI client; no `localStorage`, hard-coded users, demo roles, fake counts, or fake business records enter production code.
- Do not add React Router, Redux, TanStack Query, `lucide-react`, `dayjs`, or another runtime dependency in this phase.
- Navigation visibility is driven by backend capabilities; authorization remains enforced by the backend.
- Unknown JSON snapshots are narrowed by runtime parsing before field access; do not use `any` or unchecked type assertions.
- 401, 403/404, and 409 behavior from the existing application must remain intact.
- No navigation entry may point to an unimplemented page.
- Each production-code task follows red-green-refactor and ends with a focused commit.
- Preserve the current uncommitted prototype files until Task 1 moves them to the documented reference directory.

---

## File Map

### Archived reference

- `docs/ui-reference/mmos-v2/*.jsx`: the seven current MMOS 2.0 prototypes, excluded from production compilation.
- `docs/ui-reference/mmos-v2/README.md`: visual-reference rules and production-route mapping.

### Application composition

- `apps/web-admin/src/app/App.tsx`: authentication gate only.
- `apps/web-admin/src/app/AuthenticatedApp.tsx`: capability loading, pathname state, shell composition.
- `apps/web-admin/src/app/navigation.tsx`: pure capability-to-navigation transformation and label lookup.
- `apps/web-admin/src/app/router.tsx`: path normalization, active-key selection, and page rendering.
- `apps/web-admin/src/app/pages/AccountPage.tsx`: authenticated user identity display.
- `apps/web-admin/src/app/pages/SystemPage.tsx`: architecture boundary page.

### Shared UI

- `packages/ui/src/layout/AppShell.tsx`: nested desktop/mobile navigation and current-page heading.
- `packages/ui/src/theme/tokens.ts`: approved palette and Ant Design component tokens.
- `packages/ui/src/styles.css`: shell spacing, grouped navigation, responsiveness, focus and reduced-motion behavior.

### Project snapshot boundary

- `apps/web-admin/src/features/projects/model/snapshot.ts`: runtime parser for unknown application snapshot data.
- `apps/web-admin/src/features/projects/model/snapshot.test.ts`: parser tests.
- `apps/web-admin/src/features/projects/ProjectHistory.tsx`: renders parsed requirement snapshots or an explicit unavailable state.

---

### Task 1: Archive the MMOS 2.0 prototypes

**Files:**
- Move: `apps/web-admin/src/app/AppShell.jsx` → `docs/ui-reference/mmos-v2/AppShell.jsx`
- Move: `apps/web-admin/src/app/OverviewPage.jsx` → `docs/ui-reference/mmos-v2/OverviewPage.jsx`
- Move: `apps/web-admin/src/app/RequirementsPage.jsx` → `docs/ui-reference/mmos-v2/RequirementsPage.jsx`
- Move: `apps/web-admin/src/app/InitiationPage.jsx` → `docs/ui-reference/mmos-v2/InitiationPage.jsx`
- Move: `apps/web-admin/src/app/ProjectMasterPage.jsx` → `docs/ui-reference/mmos-v2/ProjectMasterPage.jsx`
- Move: `apps/web-admin/src/app/TrialPage.jsx` → `docs/ui-reference/mmos-v2/TrialPage.jsx`
- Move: `apps/web-admin/src/app/TodoPage.jsx` → `docs/ui-reference/mmos-v2/TodoPage.jsx`
- Create: `docs/ui-reference/mmos-v2/README.md`

**Interfaces:**
- Consumes: the seven untracked prototype files currently under `apps/web-admin/src/app`.
- Produces: a reviewable visual-reference archive that is outside TypeScript compilation and cannot be imported by production source.

- [ ] **Step 1: Verify the exact source files and destination**

Run:

```powershell
Get-ChildItem -LiteralPath "apps/web-admin/src/app" -Filter "*.jsx" | Select-Object Name,Length
Test-Path -LiteralPath "docs/ui-reference/mmos-v2"
```

Expected: exactly seven `.jsx` files are listed; the destination either does not exist or contains no conflicting files.

- [ ] **Step 2: Move the files using explicit literal paths**

Create `docs/ui-reference/mmos-v2`, then move each of the seven named files with `Move-Item -LiteralPath`. Do not use a wildcard and do not remove any other file from `apps/web-admin/src/app`.

- [ ] **Step 3: Add the archive rules**

Create `docs/ui-reference/mmos-v2/README.md` with this content:

```markdown
# MMOS 2.0 页面视觉参考

本目录保存 2026-09-21 形成的页面原型，只用于参考布局、信息密度、导航层级和交互表达。

## 强制边界

- 不得从生产代码导入本目录文件。
- 硬编码人员、项目、客户、待办数量和经营指标不是业务事实。
- `localStorage`、演示身份切换和前端状态流转不得迁入正式页面。
- 正式页面必须使用 TypeScript、Ant Design、生成的 OpenAPI Client 和后端权限。
- 报价、验收、开票等尚未建设的功能不显示生产导航入口。

## 对应关系

| 视觉参考 | 正式页面 |
| --- | --- |
| `AppShell.jsx` | `packages/ui/src/layout/AppShell.tsx` |
| `OverviewPage.jsx` | 工作台，首期仅展示真实可用数据与快捷入口 |
| `RequirementsPage.jsx` | `/requirements`、`/available-requirements` |
| `InitiationPage.jsx` | 后续阶段的 `/applications` |
| `ProjectMasterPage.jsx` | `/projects`、`/projects/:id` |
| `TrialPage.jsx` | 后端试标列表接口完成后的 `/trials` |
| `TodoPage.jsx` | 后续阶段的 `/todos` |
```

- [ ] **Step 4: Verify the archive boundary**

Run:

```powershell
$runtimeJsx = @(Get-ChildItem -LiteralPath "apps/web-admin/src" -Recurse -Filter "*.jsx")
if ($runtimeJsx.Count -ne 0) { $runtimeJsx.FullName; exit 1 }
rg -n "localStorage|MMOS 2.0|演示身份" apps/web-admin/src
```

Expected: no runtime `.jsx` files and no matching prototype-only strings in production source.

- [ ] **Step 5: Commit the archive**

```powershell
git add -- docs/ui-reference/mmos-v2 apps/web-admin/src/app
git diff --cached --check
git commit -m "docs: archive MMOS frontend references"
```

---

### Task 2: Parse unknown project snapshots before rendering

**Files:**
- Create: `apps/web-admin/src/features/projects/model/snapshot.ts`
- Create: `apps/web-admin/src/features/projects/model/snapshot.test.ts`
- Modify: `apps/web-admin/src/features/projects/ProjectHistory.tsx`

**Interfaces:**
- Consumes: `application.snapshot: Record<string, unknown>` from generated `ApplicationOut`.
- Produces: `parseRequirementSnapshot(snapshot: Record<string, unknown>): RequirementSnapshot | null` where `RequirementSnapshot` is a record containing numeric `version`.

- [ ] **Step 1: Write failing parser tests**

Create `snapshot.test.ts`:

```ts
import { describe, expect, it } from "vitest";
import { parseRequirementSnapshot } from "./snapshot";

describe("parseRequirementSnapshot", () => {
  it("returns the nested requirement when version is numeric", () => {
    const result = parseRequirementSnapshot({
      project_name: "语音项目",
      requirement: { version: 3, name: "语音需求" },
    });
    expect(result).toEqual({ version: 3, name: "语音需求" });
  });

  it.each([
    {},
    { requirement: null },
    { requirement: "invalid" },
    { requirement: { version: "3" } },
  ])("rejects malformed snapshots without throwing", (snapshot) => {
    expect(parseRequirementSnapshot(snapshot)).toBeNull();
  });
});
```

- [ ] **Step 2: Run the parser test and verify RED**

Run:

```powershell
pnpm --filter @enterprise-erp/web-admin exec vitest run src/features/projects/model/snapshot.test.ts
```

Expected: FAIL because `./snapshot` does not exist.

- [ ] **Step 3: Implement the minimal runtime parser**

Create `snapshot.ts`:

```ts
export type RequirementSnapshot = Record<string, unknown> & {
  version: number;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function parseRequirementSnapshot(
  snapshot: Record<string, unknown>,
): RequirementSnapshot | null {
  const requirement = snapshot.requirement;
  if (!isRecord(requirement) || typeof requirement.version !== "number")
    return null;
  return requirement as RequirementSnapshot;
}
```

- [ ] **Step 4: Render the narrowed value and malformed-state guidance**

In `ProjectHistory.tsx`:

```tsx
import { Alert, Descriptions, Divider, Table, Typography } from "antd";
import { parseRequirementSnapshot } from "./model/snapshot";

// Inside ProjectHistory, immediately after application is assigned:
const requirement = parseRequirementSnapshot(application.snapshot);

// Replace direct application.snapshot.requirement access:
{requirement ? (
  <>
    <Typography.Title level={4}>
      原始需求（版本 {requirement.version}）
    </Typography.Title>
    <FieldDetails
      fields={[
        { name: "customer_id", label: "原客户编号" },
        ...requirementGroups.flatMap((group) => group.fields),
      ]}
      values={requirement}
    />
  </>
) : (
  <Alert
    type="warning"
    showIcon
    title="原始需求快照格式不完整"
    description="项目与操作历史仍可查看，请联系管理员检查历史数据。"
  />
)}
```

Do not cast `application.snapshot.requirement` and do not hide the rest of the project history when the nested snapshot is malformed.

- [ ] **Step 5: Verify GREEN and TypeScript**

Run:

```powershell
pnpm --filter @enterprise-erp/web-admin exec vitest run src/features/projects/model/snapshot.test.ts
pnpm --filter @enterprise-erp/web-admin typecheck
```

Expected: parser tests pass and typecheck exits 0.

- [ ] **Step 6: Commit the snapshot boundary**

```powershell
git add -- apps/web-admin/src/features/projects/model apps/web-admin/src/features/projects/ProjectHistory.tsx
git diff --cached --check
git commit -m "fix: validate project history snapshots"
```

---

### Task 3: Make project page tests deterministic under the full suite

**Files:**
- Modify: `apps/web-admin/src/app/Projects.test.tsx`

**Interfaces:**
- Consumes: Testing Library asynchronous queries around lazy-loaded pages.
- Produces: `findPageButton(name: string | RegExp)` with a targeted 5-second lazy-boundary timeout.

The existing evidence is: affected tests pass in isolation, while the complete file and complete suite intermittently fail while the page is still showing its loading skeleton. The default one-second async query deadline is shorter than the lazy Ant Design route initialization under suite load. The fix must wait for observable page readiness; it must not add sleeps or weaken assertions.

- [ ] **Step 1: Reproduce RED at file scope**

Run:

```powershell
pnpm --filter @enterprise-erp/web-admin exec vitest run src/app/Projects.test.tsx --reporter=dot
```

Expected: at least one failure that cannot find `编辑项目`, `新建人员`, or `改派 PM` while the loading skeleton remains visible.

- [ ] **Step 2: Add one targeted page-readiness helper**

Add after `mount()`:

```ts
const findPageButton = (name: string | RegExp) =>
  screen.findByRole("button", { name }, { timeout: 5_000 });
```

Replace only the initial lazy-page readiness calls in the failing tests:

```ts
fireEvent.click(await findPageButton("编辑项目"));
fireEvent.click(await findPageButton("新建人员"));
fireEvent.click(await findPageButton("改派 PM"));
```

Keep all subsequent assertions and mutation assertions unchanged. Do not configure a global timeout.

- [ ] **Step 3: Verify the file repeatedly**

Run:

```powershell
1..3 | ForEach-Object {
  pnpm --filter @enterprise-erp/web-admin exec vitest run src/app/Projects.test.tsx --reporter=dot
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
```

Expected: all 10 tests pass in each of the three runs.

- [ ] **Step 4: Verify the complete frontend test suite**

Run:

```powershell
pnpm --filter @enterprise-erp/web-admin test
```

Expected: all test files pass. CSS parsing warnings from jsdom must be recorded separately and must not be described as test failures.

- [ ] **Step 5: Commit the deterministic test boundary**

```powershell
git add -- apps/web-admin/src/app/Projects.test.tsx
git diff --cached --check
git commit -m "test: stabilize lazy project page assertions"
```

---

### Task 4: Extend the shared shell for grouped navigation

**Files:**
- Create: `apps/web-admin/src/app/AppShell.test.tsx`
- Modify: `packages/ui/src/layout/AppShell.tsx`
- Modify: `packages/ui/src/index.ts`

**Interfaces:**
- Consumes: a nested `NavigationItem[]` and `activeKey` from the application.
- Produces: `NavigationItem` with optional `children`, and `AppShell` with optional `currentLabel`.

- [ ] **Step 1: Write the failing grouped-navigation test**

Create `AppShell.test.tsx`:

```tsx
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AppShell } from "@enterprise-erp/ui";

describe("AppShell", () => {
  it("renders grouped navigation and reports the selected child path", () => {
    const navigate = vi.fn();
    render(
      <AppShell
        title="MMOS 2.0"
        currentLabel="项目主库"
        displayName="测试员工"
        items={[
          { key: "/", label: "工作台" },
          {
            key: "project-center",
            label: "项目中心",
            children: [{ key: "/projects", label: "项目主库" }],
          },
        ]}
        activeKey="/projects"
        onNavigate={navigate}
        onLogout={vi.fn()}
      >
        <p>内容</p>
      </AppShell>,
    );
    fireEvent.click(screen.getByRole("menuitem", { name: "项目主库" }));
    expect(navigate).toHaveBeenCalledWith("/projects");
    expect(screen.getByText("项目中心")).toBeInTheDocument();
    expect(screen.getByText("项目主库", { selector: "strong" })).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run the test and verify RED**

Run:

```powershell
pnpm --filter @enterprise-erp/web-admin exec vitest run src/app/AppShell.test.tsx
```

Expected: TypeScript or runtime failure because `children` and `currentLabel` are not supported.

- [ ] **Step 3: Extend the public navigation type**

Change the shared type to:

```ts
export interface NavigationItem {
  key: string;
  label: string;
  icon?: ReactNode;
  children?: NavigationItem[];
}
```

Add `currentLabel?: string` to the shell props. Convert the nested structure recursively without assigning every node `type: "item"`:

```ts
function toMenuItem(item: NavigationItem): {
  key: string;
  label: string;
  icon?: ReactNode;
  children?: ReturnType<typeof toMenuItem>[];
} {
  return {
    key: item.key,
    label: item.label,
    icon: item.icon,
    children: item.children?.map(toMenuItem),
  };
}
```

Pass `items.map(toMenuItem)` to both desktop and mobile `Menu` instances and add `defaultOpenKeys` for items that own the active child.

- [ ] **Step 4: Add the current-page label without duplicating the page heading**

In the top bar, render:

```tsx
<div className="erp-breadcrumbs" aria-label="当前位置">
  <Typography.Text type="secondary">{title}</Typography.Text>
  {currentLabel && (
    <>
      <span aria-hidden>/</span>
      <Typography.Text strong>{currentLabel}</Typography.Text>
    </>
  )}
</div>
```

Do not render a fake search box, notification count, or todo count.

- [ ] **Step 5: Verify GREEN and package boundaries**

Run:

```powershell
pnpm --filter @enterprise-erp/web-admin exec vitest run src/app/AppShell.test.tsx
pnpm --filter @enterprise-erp/ui lint
pnpm --filter @enterprise-erp/ui typecheck
pnpm --filter @enterprise-erp/web-admin typecheck
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit the shared shell contract**

```powershell
git add -- packages/ui/src apps/web-admin/src/app/AppShell.test.tsx
git diff --cached --check
git commit -m "feat: support grouped ERP navigation"
```

---

### Task 5: Extract permission-driven navigation and route matching

**Files:**
- Create: `apps/web-admin/src/app/navigation.tsx`
- Create: `apps/web-admin/src/app/navigation.test.tsx`
- Create: `apps/web-admin/src/app/router.tsx`
- Create: `apps/web-admin/src/app/router.test.ts`

**Interfaces:**
- Consumes: `Capabilities`, `canReadAudit`, pathname, user, and `navigate(path)`.
- Produces: `buildNavigation(context): NavigationItem[]`, `findNavigationLabel(items, path): string`, `normalizePath(path): string`, and `activeNavigationKey(path): string`.

- [ ] **Step 1: Write failing navigation tests**

The tests must prove:

```tsx
import { describe, expect, it } from "vitest";
import { buildNavigation, findNavigationLabel } from "./navigation";

const base = {
  can_view_projects: true,
  can_edit_projects: true,
  manage_all_projects: false,
  manage_customers: false,
  manage_people: false,
  manage_person_links: false,
  person_id: 7,
};

describe("buildNavigation", () => {
  it("shows PM project routes without PMO administration routes", () => {
    const items = buildNavigation({ capabilities: base, canReadAudit: false });
    expect(JSON.stringify(items)).toContain("项目主库");
    expect(JSON.stringify(items)).toContain("可承接需求");
    expect(JSON.stringify(items)).not.toContain("需求管理");
    expect(JSON.stringify(items)).not.toContain("客户管理");
  });

  it("shows independent administrative capabilities", () => {
    const items = buildNavigation({
      capabilities: {
        ...base,
        can_view_projects: false,
        manage_people: true,
        manage_person_links: true,
      },
      canReadAudit: true,
    });
    expect(JSON.stringify(items)).toContain("人员维护");
    expect(JSON.stringify(items)).toContain("身份关联");
    expect(JSON.stringify(items)).toContain("安全审计");
    expect(JSON.stringify(items)).not.toContain("项目主库");
  });

  it("finds a child label for deep detail paths", () => {
    const items = buildNavigation({ capabilities: base, canReadAudit: false });
    expect(findNavigationLabel(items, "/projects/18")).toBe("项目主库");
  });
});
```

- [ ] **Step 2: Write failing route tests**

Create `router.test.ts`:

```ts
import { describe, expect, it } from "vitest";
import { activeNavigationKey, normalizePath } from "./router";

describe("application paths", () => {
  it.each([
    ["/login", "/"],
    ["/projects/12", "/projects"],
    ["/requirements/8", "/requirements"],
    ["/applications/3", "/applications"],
    ["/available-requirements", "/available-requirements"],
  ])("maps %s to %s", (path, expected) => {
    expect(activeNavigationKey(normalizePath(path))).toBe(expected);
  });
});
```

- [ ] **Step 3: Run tests and verify RED**

Run:

```powershell
pnpm --filter @enterprise-erp/web-admin exec vitest run src/app/navigation.test.tsx src/app/router.test.ts
```

Expected: FAIL because the modules do not exist.

- [ ] **Step 4: Implement the pure navigation model**

`buildNavigation` must create only routes already implemented in Phase 1:

```ts
[
  { key: "/", label: "工作台" },
  {
    key: "project-center",
    label: "项目中心",
    children: [
      // PMO only: /requirements
      // project readers: /available-requirements and /projects
    ],
  },
  {
    key: "master-data",
    label: "基础资料",
    children: [
      // manage_customers: /customers
      // manage_people: /people
      // manage_person_links: /person-links
    ],
  },
  {
    key: "system",
    label: "账号与系统",
    children: [
      { key: "/account", label: "我的账号" },
      // audit permission: /audit
      { key: "/system", label: "系统说明" },
    ],
  },
]
```

Remove a group when its `children` array is empty. Do not include `/applications`, `/todos`, or `/trials` yet because their list pages are Phase 2 or Phase 4 deliverables.

`findNavigationLabel` recursively searches exact keys first, then uses `activeNavigationKey` so `/projects/18` resolves to “项目主库”.

- [ ] **Step 5: Implement path normalization and route rendering**

Export these pure functions:

```ts
export function normalizePath(path: string) {
  return path === "/login" ? "/" : path.replace(/\/$/, "") || "/";
}

export function activeNavigationKey(path: string) {
  if (/^\/projects(?:\/|$)/.test(path)) return "/projects";
  if (/^\/requirements(?:\/|$)/.test(path)) return "/requirements";
  if (/^\/applications(?:\/|$)/.test(path)) return "/applications";
  if (path === "/available-requirements") return path;
  return path;
}
```

Add an `AppRoutes` component that contains the current page selection from `App.tsx`. Ensure the business-path matcher includes `/available-requirements` and `/applications/:id`. Keep unsupported list paths forbidden.

Use this explicit routing order so a detail route cannot be swallowed by its list route:

```tsx
interface AppRoutesProps {
  path: string;
  capabilities: Capabilities;
  user: Schema["SessionUser"];
  canReadAudit: boolean;
  navigate: (path: string) => void;
}

export function AppRoutes({
  path,
  capabilities,
  user,
  canReadAudit,
  navigate,
}: AppRoutesProps) {
  if (path === "/") return <WorkspacePage />;
  if (path === "/account") return <AccountPage user={user} />;
  if (path === "/system") return <SystemPage />;
  if (path === "/audit")
    return canReadAudit ? <SecurityEventsPage /> : <PageState state="forbidden" />;
  if (
    /^\/(projects|requirements|available-requirements|applications|customers|people|person-links)(\/|$)/.test(
      path,
    )
  )
    return (
      <BusinessPages
        path={path}
        capabilities={capabilities}
        navigate={navigate}
      />
    );
  return <PageState state="forbidden" />;
}
```

Import `Schema` and `Capabilities` from the existing project API boundary. `SessionUser` is the generated authenticated user DTO; do not introduce a second user type.

- [ ] **Step 6: Verify GREEN**

Run:

```powershell
pnpm --filter @enterprise-erp/web-admin exec vitest run src/app/navigation.test.tsx src/app/router.test.ts
pnpm --filter @enterprise-erp/web-admin typecheck
```

Expected: all tests and typecheck pass.

- [ ] **Step 7: Commit navigation and route boundaries**

```powershell
git add -- apps/web-admin/src/app/navigation.tsx apps/web-admin/src/app/navigation.test.tsx apps/web-admin/src/app/router.tsx apps/web-admin/src/app/router.test.ts
git diff --cached --check
git commit -m "refactor: extract ERP navigation and routes"
```

---

### Task 6: Split authenticated composition from `App.tsx`

**Files:**
- Create: `apps/web-admin/src/app/AuthenticatedApp.tsx`
- Create: `apps/web-admin/src/app/pages/AccountPage.tsx`
- Create: `apps/web-admin/src/app/pages/SystemPage.tsx`
- Modify: `apps/web-admin/src/app/App.tsx`
- Modify: `apps/web-admin/src/app/App.test.tsx`
- Modify: `apps/web-admin/src/app/Projects.test.tsx`

**Interfaces:**
- Consumes: authenticated session from `useAuthSession`, navigation utilities from Task 5, and `AppRoutes`.
- Produces: an `App.tsx` authentication gate and `AuthenticatedApp` responsible for capability loading and shell state.

- [ ] **Step 1: Add failing composition assertions**

Extend `App.test.tsx` so an authorized capability response asserts:

```ts
expect(await screen.findByText("工作台")).toBeInTheDocument();
expect(screen.getByText("账号与系统")).toBeInTheDocument();
expect(screen.getByRole("menuitem", { name: "我的账号" })).toBeInTheDocument();
```

Add one test that pushes `/available-requirements`, returns `can_view_projects: true`, and expects the “可承接需求” page title rather than the forbidden state.

- [ ] **Step 2: Run the focused tests and verify RED**

Run:

```powershell
pnpm --filter @enterprise-erp/web-admin exec vitest run src/app/App.test.tsx
```

Expected: grouped navigation and `/available-requirements` assertions fail against the old composition.

- [ ] **Step 3: Extract application-level pages**

Move the existing account `Descriptions` into `AccountPage({ user })` and move the system description plus `SystemBoundaryTable` into `SystemPage`. Keep the current Chinese text so existing tests continue to prove the system boundary.

- [ ] **Step 4: Extract authenticated composition**

`AuthenticatedApp` must:

1. load `api.capabilities` with `useResource`;
2. track `window.location.pathname` and subscribe only to `popstate`;
3. expose `navigate(path)` using `history.pushState`;
4. build navigation only after capabilities load;
5. pass `activeNavigationKey(path)` and `findNavigationLabel(...)` to `AppShell`;
6. render `AppRoutes` inside the existing `Suspense` fallback;
7. retain current logout and auth-error behavior.

`App.tsx` must contain only the auth hook, unauthenticated `FeishuLoginPage`, and authenticated handoff:

```tsx
export function App() {
  const auth = useAuthSession();
  if (auth.loading || !auth.session?.authenticated || !auth.session.user)
    return (
      <FeishuLoginPage
        loading={auth.loading}
        session={auth.session}
        error={auth.error}
        onLogin={auth.login}
        onRetry={() => void auth.refresh()}
      />
    );
  return <AuthenticatedApp key={auth.session.user.id} auth={auth} />;
}
```

- [ ] **Step 5: Verify route and security regressions**

Run:

```powershell
pnpm --filter @enterprise-erp/web-admin exec vitest run src/app/App.test.tsx src/app/Projects.test.tsx
pnpm --filter @enterprise-erp/web-admin typecheck
```

Expected: authentication, 403/404 clearing, 409 preservation, navigation, and route tests all pass.

- [ ] **Step 6: Commit the composition split**

```powershell
git add -- apps/web-admin/src/app
git diff --cached --check
git commit -m "refactor: split authenticated web composition"
```

---

### Task 7: Apply the approved MMOS-inspired shell styling

**Files:**
- Modify: `packages/ui/src/theme/tokens.ts`
- Modify: `packages/ui/src/styles.css`
- Modify: `apps/web-admin/src/app/styles.css`
- Modify: `tests/e2e/specs/smoke.spec.ts`

**Interfaces:**
- Consumes: grouped `AppShell` from Task 4 and the approved palette from the spec.
- Produces: responsive desktop/mobile shell behavior verified by Playwright.

- [ ] **Step 1: Add failing E2E shell assertions**

In the authorized layout test, return capabilities with `can_view_projects: true` and `manage_all_projects: true`, then assert:

```ts
await expect(page.getByText("项目中心")).toBeVisible();
await page.getByText("项目中心").click();
await expect(page.getByRole("menuitem", { name: "项目主库" })).toBeVisible();
await expect
  .poll(() =>
    page
      .locator(".erp-content")
      .evaluate((element) => getComputedStyle(element).backgroundColor),
  )
  .toBe("rgb(246, 248, 251)");
```

In the mobile test, navigate to `/`, click “打开导航”, verify “账号与系统” is visible in the drawer, select “我的账号”, and verify employee number `E001` is visible and the drawer is closed.

- [ ] **Step 2: Run the smoke test and verify RED**

Run:

```powershell
pnpm test:e2e
```

Expected: the workspace background assertion fails because the old shell uses `rgb(248, 250, 252)` instead of the approved `rgb(246, 248, 251)`. Grouped navigation assertions may already pass because Task 4 established behavior before visual styling.

- [ ] **Step 3: Apply exact theme tokens**

Use these base values in `enterpriseTheme`:

```ts
colorPrimary: "#2563eb",
colorSuccess: "#15803d",
colorWarning: "#b45309",
colorError: "#b91c1c",
colorText: "#0f172a",
colorTextSecondary: "#475569",
colorBgLayout: "#f6f8fb",
colorBorder: "#dbe3ee",
borderRadius: 8,
controlHeight: 40,
```

Keep the existing Chinese/system font stack. Set the layout sider and dark menu background to `#0f1b33`, selected item to `#2563eb`, table header to `#f7f9fc`, and primary button shadow to none.

- [ ] **Step 4: Implement disciplined shell layout**

Update shared styles so:

- sidebar remains sticky at desktop widths and hidden below 768px;
- top bar uses a white surface and `#dbe3ee` bottom border;
- breadcrumbs use one line and truncate safely;
- content uses 24px desktop and 12px mobile horizontal spacing;
- grouped navigation indentation remains visible in collapsed and expanded states;
- keyboard focus remains a 2px visible outline;
- reduced-motion behavior remains intact;
- no fixed-width content causes horizontal document overflow at 390px.

Do not copy prototype selectors wholesale. Keep selectors under the existing `erp-` namespace.

- [ ] **Step 5: Verify E2E GREEN and capture screenshots**

Run:

```powershell
pnpm test:e2e
```

Expected: all smoke tests pass and Playwright writes desktop/mobile artifacts without horizontal overflow.

- [ ] **Step 6: Verify package checks**

Run:

```powershell
pnpm --filter @enterprise-erp/ui lint
pnpm --filter @enterprise-erp/ui typecheck
pnpm --filter @enterprise-erp/web-admin lint
pnpm --filter @enterprise-erp/web-admin typecheck
```

Expected: all commands exit 0.

- [ ] **Step 7: Commit the visual shell**

```powershell
git add -- packages/ui/src/theme/tokens.ts packages/ui/src/styles.css apps/web-admin/src/app/styles.css tests/e2e/specs/smoke.spec.ts
git diff --cached --check
git commit -m "style: align ERP shell with MMOS reference"
```

---

### Task 8: Run the Phase 1 quality gate

**Files:**
- Verify only; no file changes are expected.

**Interfaces:**
- Consumes: all Phase 1 commits.
- Produces: evidence that the frontend baseline and application shell are ready for Phase 2 page migration.

- [ ] **Step 1: Verify no prototype runtime files remain**

```powershell
$runtimeJsx = @(Get-ChildItem -LiteralPath "apps/web-admin/src" -Recurse -Filter "*.jsx")
if ($runtimeJsx.Count -ne 0) { $runtimeJsx.FullName; exit 1 }
git status --short
```

Expected: no runtime `.jsx` files and no unexpected uncommitted changes.

- [ ] **Step 2: Run the complete frontend gate**

```powershell
pnpm verify:frontend
```

Expected: workspace lint, workspace typecheck, all web Vitest tests, and production build exit 0.

- [ ] **Step 3: Verify contracts did not drift**

```powershell
pnpm contracts:check
```

Expected: “OpenAPI snapshot and TypeScript client are up to date.”

- [ ] **Step 4: Run smoke E2E once more from a clean process**

```powershell
pnpm test:e2e
```

Expected: all Playwright smoke tests pass. This synthetic-session smoke is not evidence that real Feishu SSO has been tested.

- [ ] **Step 5: Inspect the final diff and history**

```powershell
git status --short
git log --oneline -8
git diff --check dfa0815..HEAD
```

Expected: clean working tree, the focused Phase 1 commits listed above, and no whitespace errors relative to the approved design commit `dfa0815`.

---

## Phase 1 Completion Boundary

Phase 1 is complete only when:

- the seven prototypes are archived outside runtime source;
- the snapshot type error is fixed through runtime narrowing;
- the full frontend test suite passes without arbitrary sleeps;
- grouped, permission-driven navigation is active;
- `/available-requirements` is reachable through the authenticated router;
- `App.tsx` no longer owns route, navigation, account, and system-page responsibilities;
- the approved shell palette and responsive behavior are applied;
- lint, typecheck, Vitest, build, contract check, and smoke E2E all pass.

After this boundary, create a separate Phase 2 plan for real requirement, application, and todo page redesign. Do not add `/applications` or `/todos` navigation entries before those pages are backed by real API behavior.
