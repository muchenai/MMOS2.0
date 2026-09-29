# Global Route Breadcrumbs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give every existing authenticated ERP page a deterministic breadcrumb hierarchy whose ancestor links navigate to real parent routes.

**Architecture:** A pure resolver in the web app maps normalized paths and authorized menu keys to breadcrumb entries. `AuthenticatedApp` passes those entries to the shared `AppShell`, which renders semantic links and delegates ordinary clicks to its existing `onNavigate` callback. Business pages and backend contracts do not change.

**Tech Stack:** React 19, TypeScript, Vite, Ant Design 6, Vitest/Testing Library, Playwright.

**Spec:** `docs/superpowers/specs/2026-09-29-global-route-breadcrumb-design.md`

## Global Constraints

- Breadcrumbs show only pages with real routes; menu-only groups such as “项目中心” and “项目管理” are omitted.
- Every ancestor has a real `href`, while the current page is labeled with `aria-current="page"` and has no link.
- Use fixed parent routes, never `history.back()`; direct deep links and refresh must yield the same hierarchy.
- Preserve current authorization, sidebar behavior, page return buttons, APIs, and database schema.
- Do not add unsaved-form navigation guards or list filter/pagination restoration in this change.
- Preserve unrelated uncommitted files in the main checkout. Check `git status` before starting; use an isolated checkout if overlap exists.
- Frontend changes require ESLint, TypeScript, Vitest, and a production build. The requirement-create-to-list path also needs a browser check.

## File Structure

- Create `apps/web-admin/src/app/breadcrumbs.ts`: route hierarchy resolver and permission-aware parent filtering.
- Create `apps/web-admin/src/app/breadcrumbs.test.ts`: exhaustive route, direct-link, and permission tests.
- Modify `packages/ui/src/layout/AppShell.tsx` and `packages/ui/src/styles.css`: semantic breadcrumb rendering and visible link states, with no business-route knowledge.
- Modify `apps/web-admin/src/app/AppShell.test.tsx`: real `href`, current-page semantics, ordinary click, and modifier-click checks.
- Modify `apps/web-admin/src/app/AuthenticatedApp.tsx` and `apps/web-admin/src/app/App.test.tsx`: replace the one-label breadcrumb input and verify in-app route updates.
- Modify `tests/e2e/project-specs/project-workflow.spec.ts`: focused real-browser test using existing synthetic PMO fixture.

---

### Task 1: Deterministic Route Hierarchy Resolver

**Files:**
- Create: `apps/web-admin/src/app/breadcrumbs.ts`
- Create: `apps/web-admin/src/app/breadcrumbs.test.ts`

**Interfaces:**
- Consumes: `normalizePath(path)` from `router.ts`; `NavigationItem` from `@enterprise-erp/ui`.
- Produces: `buildBreadcrumbs(path: string, items: NavigationItem[], access: { canCreateRequirement: boolean; canCreateProject: boolean }): BreadcrumbEntry[]`, where `BreadcrumbEntry = { label: string; href?: string }`.

- [ ] **Step 1: Write failing route tests.** Include the full registered route table, not only the screenshot route. Begin with these assertions and add rows for every single-level route in the spec:

```ts
const items = [
  { key: "/", label: "工作台" },
  { key: "project-center", label: "项目中心", children: [
    { key: "/requirements", label: "需求列表" },
    { key: "/projects", label: "项目主库" },
    { key: "project-management", label: "项目管理", children: [
      { key: "/applications", label: "立项申请" },
      { key: "/trials", label: "试标管理" },
    ] },
  ] },
];
const fullAccess = { canCreateRequirement: true, canCreateProject: true };
expect(buildBreadcrumbs("/requirements/new", items, fullAccess)).toEqual([
  { label: "Enterprise ERP", href: "/" },
  { label: "需求列表", href: "/requirements" },
  { label: "创建需求" },
]);
expect(buildBreadcrumbs("/requirements/18", items, fullAccess).at(-1)).toEqual({ label: "需求详情" });
expect(buildBreadcrumbs("/requirements/new", items, { ...fullAccess, canCreateRequirement: false })).toEqual([
  { label: "Enterprise ERP", href: "/" },
]);
expect(buildBreadcrumbs("/projects/new", [{ key: "/", label: "工作台" }], fullAccess)).toEqual([
  { label: "Enterprise ERP", href: "/" },
  { label: "创建项目" },
]);
expect(buildBreadcrumbs("/unregistered", items, fullAccess)).toEqual([
  { label: "Enterprise ERP", href: "/" },
]);
```

- [ ] **Step 2: Run** `pnpm --filter @enterprise-erp/web-admin exec vitest run src/app/breadcrumbs.test.ts --maxWorkers=1`; confirm it fails because `buildBreadcrumbs` is absent.
- [ ] **Step 3: Implement the smallest complete resolver.** Use exact-page labels for `/`, `/requirements`, `/projects`, `/applications`, `/trials`, `/todos`, `/quotations`, `/acceptances`, `/invoices`, `/customers`, `/people`, `/person-links`, `/organization`, `/directory-sync`, `/account`, `/system`, `/audit`, and `/permissions`. For `/requirements/new` and `/projects/new`, require the matching `access` flag. For numeric detail paths under requirements, projects, applications, trials, and todos, use their list path as parent. Traverse nested `items` to verify the parent route is actually navigable; `/todos` is the one header-action exception. Unknown or inaccessible paths return the brand entry only.

```ts
import type { NavigationItem } from "@enterprise-erp/ui";
import { normalizePath } from "./router";

export type BreadcrumbEntry = { label: string; href?: string };
export type BreadcrumbAccess = {
  canCreateRequirement: boolean;
  canCreateProject: boolean;
};

const BRAND: BreadcrumbEntry = { label: "Enterprise ERP", href: "/" };
const PAGE_LABELS: Record<string, string> = {
  "/requirements": "需求列表", "/projects": "项目主库",
  "/applications": "立项申请", "/trials": "试标管理",
  "/todos": "待办中心", "/quotations": "报价管理",
  "/acceptances": "验收管理", "/invoices": "开票管理",
  "/customers": "客户管理", "/people": "人员主库",
  "/person-links": "身份关联", "/organization": "组织与职位维护",
  "/directory-sync": "飞书通讯录导入", "/account": "我的账号",
  "/system": "系统说明", "/audit": "安全审计",
  "/permissions": "权限管理",
};
const DETAIL_ROUTES = [
  { pattern: /^\/requirements\/\d+$/, parent: "/requirements", label: "需求详情" },
  { pattern: /^\/projects\/\d+$/, parent: "/projects", label: "项目详情" },
  { pattern: /^\/applications\/\d+$/, parent: "/applications", label: "申请详情" },
  { pattern: /^\/trials\/\d+$/, parent: "/trials", label: "试标详情" },
  { pattern: /^\/todos\/\d+$/, parent: "/todos", label: "待办详情" },
] as const;

function hasMenuRoute(items: NavigationItem[], route: string): boolean {
  return items.some((item) => item.key === route ||
    (item.children ? hasMenuRoute(item.children, route) : false));
}

function canVisit(items: NavigationItem[], route: string): boolean {
  return route === "/todos" || hasMenuRoute(items, route);
}

export function buildBreadcrumbs(
  path: string, items: NavigationItem[], access: BreadcrumbAccess,
): BreadcrumbEntry[] {
  const route = normalizePath(path);
  if (route === "/") return [BRAND, { label: "工作台" }];
  if (route === "/requirements/new") {
    if (!access.canCreateRequirement || !canVisit(items, "/requirements")) return [BRAND];
    return [BRAND, { label: PAGE_LABELS["/requirements"], href: "/requirements" }, { label: "创建需求" }];
  }
  if (route === "/projects/new") {
    if (!access.canCreateProject) return [BRAND];
    if (!canVisit(items, "/projects")) return [BRAND, { label: "创建项目" }];
    return [BRAND, { label: PAGE_LABELS["/projects"], href: "/projects" }, { label: "创建项目" }];
  }
  const detail = DETAIL_ROUTES.find(({ pattern }) => pattern.test(route));
  if (detail) {
    if (!canVisit(items, detail.parent)) return [BRAND];
    return [BRAND, { label: PAGE_LABELS[detail.parent], href: detail.parent }, { label: detail.label }];
  }
  const label = PAGE_LABELS[route];
  return label && canVisit(items, route) ? [BRAND, { label }] : [BRAND];
}
```

- [ ] **Step 4: Re-run the targeted test** and confirm all table cases pass, including trailing-slash normalization, unauthorized create routes, and unknown paths.
- [ ] **Step 5: Commit** only `breadcrumbs.ts` and `breadcrumbs.test.ts` with `feat(web): map route breadcrumb hierarchies`.

### Task 2: Semantic Clickable Breadcrumbs in Shared Shell

**Files:**
- Modify: `packages/ui/src/layout/AppShell.tsx`
- Modify: `packages/ui/src/styles.css`
- Modify: `apps/web-admin/src/app/AppShell.test.tsx`

**Interfaces:**
- Consumes: `breadcrumbs?: Array<{ label: string; href?: string }>` from the app; existing `onNavigate(key: string)` callback.
- Produces: a `nav` named `当前位置`, ancestor `<a href>` elements, and a non-link final element with `aria-current="page"`.

- [ ] **Step 1: Write failing shell tests.** Pass `breadcrumbs={[{ label: "Enterprise ERP", href: "/" }, { label: "需求列表", href: "/requirements" }, { label: "创建需求" }]}` to `AppShell`. Assert the first two elements are links with exact `href`, the final label is not a link and has `aria-current="page"`; click “需求列表” and assert `onNavigate("/requirements")`; Ctrl-click it and assert no `onNavigate` call. Keep existing sidebar assertions.
- [ ] **Step 2: Run** `pnpm --filter @enterprise-erp/web-admin exec vitest run src/app/AppShell.test.tsx --maxWorkers=1`; confirm the new test fails because the shell does not render breadcrumb links.
- [ ] **Step 3: Add the optional `breadcrumbs` prop.** Keep `currentLabel` as a fallback for existing callers/tests. Render the supplied list inside `<nav className="erp-breadcrumbs" aria-label="当前位置">`; render ancestors as anchors and the last entry as current text. Intercept only unmodified left clicks:

```tsx
onClick={(event) => {
  if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  onNavigate(entry.href!);
}}
```

  Preserve the existing separator and add `.erp-breadcrumbs a:hover`, `.erp-breadcrumbs a:focus-visible` styles so links are visibly interactive and keyboard focus is visible.
- [ ] **Step 4: Re-run the shell tests** and `pnpm typecheck`; confirm the old sidebar tests still pass.
- [ ] **Step 5: Commit** these three files with `feat(ui): render navigable breadcrumbs`.

### Task 3: Wire the Resolver into the Authenticated App

**Files:**
- Modify: `apps/web-admin/src/app/AuthenticatedApp.tsx`
- Modify: `apps/web-admin/src/app/App.test.tsx`

**Interfaces:**
- Consumes: `buildBreadcrumbs(path, items, { canCreateRequirement, canCreateProject })` from Task 1 and `AppShell.breadcrumbs` from Task 2.
- Produces: path-driven breadcrumbs that update alongside page content and sidebar selection.

- [ ] **Step 1: Add an integration regression test.** Start at `/requirements/new` with `manage_all_projects: true` and `can_view_projects: true`, and mock session/capabilities/todo/list responses. Assert the breadcrumb displays “创建需求”; click its “需求列表” link; assert `window.location.pathname === "/requirements"` and the list heading appears. Also cover `popstate` from `/requirements/9` to `/projects` to ensure the displayed hierarchy changes with the route.

```tsx
const breadcrumb = await screen.findByRole("navigation", { name: "当前位置" });
fireEvent.click(within(breadcrumb).getByRole("link", { name: "需求列表" }));
expect(window.location.pathname).toBe("/requirements");
expect(await screen.findByRole("heading", { name: "需求列表" })).toBeInTheDocument();
```

- [ ] **Step 2: Run** `pnpm --filter @enterprise-erp/web-admin exec vitest run src/app/App.test.tsx --maxWorkers=1`; confirm the new test fails on the missing breadcrumb link.
- [ ] **Step 3: Replace the old `currentLabel` expression** with `breadcrumbs={buildBreadcrumbs(path, items, { canCreateRequirement: Boolean(capabilities.data?.manage_all_projects), canCreateProject: Boolean(capabilities.data?.can_direct_create_project) })}`. Retain `findNavigationLabel` for any remaining non-breadcrumb use; remove its import if none remains.
- [ ] **Step 4: Re-run the app and resolver tests**; verify route, sidebar selection, and current label all update after click and `popstate`.
- [ ] **Step 5: Commit** the two files with `feat(web): connect breadcrumbs to app routes`.

### Task 4: Browser Acceptance and Final Verification

**Files:**
- Modify: `tests/e2e/project-specs/project-workflow.spec.ts`

**Interfaces:**
- Consumes: existing `asRole(browser, "pmo")` fixture and authenticated `/requirements/new` page.
- Produces: a browser-level regression proving that the parent breadcrumb changes the real URL and page.

- [ ] **Step 1: Add a focused Playwright test** using the existing `asRole` helper. The test performs no database writes:

```ts
test("requirement create breadcrumb returns to the requirement list", async ({ browser }) => {
  const pmo = await asRole(browser, "pmo");
  try {
    await pmo.page.goto("/requirements/new");
    const breadcrumb = pmo.page.getByRole("navigation", { name: "当前位置" });
    await expect(breadcrumb.getByText("创建需求", { exact: true })).toBeVisible();
    await breadcrumb.getByRole("link", { name: "需求列表" }).click();
    await expect(pmo.page).toHaveURL(/\/requirements$/);
    await expect(pmo.page.getByRole("heading", { name: "需求列表" })).toBeVisible();
  } finally {
    await pmo.context.close();
  }
});
```

- [ ] **Step 2: Run** `pnpm test:e2e:project --grep "requirement create breadcrumb"` and confirm the browser test passes against the runner's isolated synthetic database.
- [ ] **Step 3: Run final frontend gates:** `pnpm lint`, `pnpm typecheck`, `pnpm test:web`, and `pnpm build:web`. If the full Vitest suite is flaky, report the exact failing case and separately re-run all changed test files; do not claim full-suite success without evidence.
- [ ] **Step 4: Inspect** `git diff --check`, staged paths, and `git status -sb`; ensure unrelated pre-existing changes were not staged. Commit the Playwright test with `test(web): cover breadcrumb parent navigation`.

## Handoff

The plan is complete when the route matrix, semantic link tests, app navigation test, browser regression, and frontend gates have been checked against the spec. No backend migration or API client regeneration is expected.
