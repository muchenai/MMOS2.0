# 项目中心三级导航与需求发起立项 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让普通 PM 从可承接需求详情发起真实立项申请，并交付项目管理下五个三级页面入口。

**Architecture:** 复用 Django 现有承接和申请服务；只为 PM 需求详情和试标列表补充最小只读能力。前端保持 History API 路由、Ant Design 页面模板和 OpenAPI 生成客户端；立项申请、试标读取真实数据，报价、验收、开票只保留空页面。

**Tech Stack:** Python 3.13、Django 5.2、Django Ninja、PostgreSQL 18、React 19、TypeScript、Vite 7、Ant Design 6、Pytest、Vitest、Playwright。

**Spec:** `docs/superpowers/specs/2026-09-24-project-management-navigation-design.md`

## Global Constraints

- 不新增数据库表或 Migration；不实现报价、验收、开票的业务字段、接口或模拟数据。
- 普通 PM 仅可查看状态 `AVAILABLE` 且客户有效的需求详情；响应中不披露 `source_text`。PMO 原文访问不变。
- 发起申请只调用现有 `POST /requirements/{id}/claim`，生成 `EDITING` 申请，不能自动提交审核或创建项目。
- 试标列表须在数据库侧按 `visible_projects(actor)` 过滤、计数与分页；不从一页项目数据在浏览器中过滤。
- 路由/API 变动必须更新 `contracts/openapi/schema.json` 和 `packages/api-client/src/generated/schema.d.ts`。
- 不引入新路由库或前端业务数据缓存；保留服务端权限、版本与幂等校验。
- 并行工作树跑后端测试时，为每次 Pytest 指定独立 `POSTGRES_DB`，避免同名测试库互相删除。

## File Map

| 文件 | 职责 |
| --- | --- |
| `apps/erp-server/src/modules/annotation/use_cases/catalog.py` | PM 需求详情读取范围与原文遮蔽 |
| `apps/erp-server/src/modules/annotation/use_cases/trials.py` | 试标列表的权限过滤和分页 |
| `apps/erp-server/src/modules/annotation/schemas.py` | `TrialListItem`、`TrialPage` 响应契约 |
| `apps/erp-server/src/modules/annotation/services.py`、`api.py` | 试标公开服务与 Ninja 路由 |
| `apps/web-admin/src/features/projects/RequirementsPage.tsx` | PM 详情只读和发起立项 |
| `apps/web-admin/src/features/projects/ApplicationList.tsx` | 立项申请列表 |
| `apps/web-admin/src/features/projects/TrialsPage.tsx` | 试标列表和详情 |
| `apps/web-admin/src/features/projects/ReservedStagePage.tsx` | 报价、验收、开票的空页面 |
| `apps/web-admin/src/features/projects/api.ts` | 使用生成客户端的请求封装 |
| `apps/web-admin/src/features/projects/BusinessPages.tsx` | 业务路由选择，不承载状态 |
| `apps/web-admin/src/app/navigation.tsx`、`router.ts`、`AppRoutes.tsx` | 三级菜单、选中项和顶层路由 |
| `packages/ui/src/layout/AppShell.tsx` | 深链到三级路由时展开全部祖先菜单 |

**执行顺序：** Task 1 → Task 2 → Task 4 → Task 5 → Task 6 → Task 3 → Task 7。先让申请和试标路由具备真实数据，再把三级菜单入口开放给用户；Task 3 位于文件中靠前是为了集中描述导航文件，不表示提前启用未完成页面。

---

### Task 1: PM 可安全读取可承接需求详情

**Files:**
- Modify: `apps/erp-server/src/modules/annotation/use_cases/catalog.py`
- Test: `apps/erp-server/tests/test_requirement_intake.py`

**Interfaces:**
- Consumes: `active_person_id(actor)`、`require_pmo(actor)`、现有 `ProjectRequirement`。
- Produces: `requirement_detail(actor, requirement_id)`；PM 返回结构化详情但 `source_text` 为空，PMO 返回完整详情。

- [ ] **Step 1: 写失败测试。** 在 `test_requirement_intake.py` 的 `test_submit_marks_complete_requirement_available_and_pm_can_read_it` 中让创建数据包含 `source_text="只给 PMO 的客户原文"`，提交后增加：

```python
detail = pm.get(f"/api/v1/annotation-projects/requirements/{requirement['id']}")
assert detail.status_code == 200, detail.content
assert detail.json()["name"] == "需求"
assert detail.json()["source_text"] == ""
assert pmo.get(f"/api/v1/annotation-projects/requirements/{requirement['id']}").json()[
    "source_text"
] == "只给 PMO 的客户原文"
assert ProjectRequirement.objects.get(pk=requirement["id"]).source_text == "只给 PMO 的客户原文"
```

  再对当前测试创建的草稿、已承接需求及未绑定员工的用户分别断言不可读取。对于数据不在 PM 范围内的情况使用 `404`，未授权主体使用 `403`。
- [ ] **Step 2: 验证 RED。** 在 `apps/erp-server` 运行 `$env:POSTGRES_DB='erp_nav_req_20260924'; uv run pytest tests/test_requirement_intake.py -x -q`，预期 PM 详情现为 `403`。
- [ ] **Step 3: 最小实现。** `requirement_detail` 中 PMO 走原查询；普通 PM 先检查 active、`annotation.view_project` 与 `active_person_id`，再限定可承接范围。核心分支：

```python
if manages_projects(actor):
    return get_object_or_404(ProjectRequirement, pk=requirement_id, is_legacy=False)
if not actor.is_active or not actor.has_perm("annotation.view_project") or not active_person_id(actor):
    raise PermissionDenied
row = get_object_or_404(
    ProjectRequirement,
    pk=requirement_id,
    is_legacy=False,
    status="AVAILABLE",
    customer__status="ACTIVE",
)
row.source_text = ""  # 仅遮蔽本次响应，不保存数据库
return row
```
- [ ] **Step 4: 验证 GREEN。** 运行同一测试文件，并检查 PMO 原文与数据库原值均未改动。
- [ ] **Step 5: 提交。** `git add` 此任务的实现和测试文件，提交 `feat: allow scoped PM requirement detail`。

### Task 2: 需求详情发起真实立项申请

**Files:**
- Modify: `apps/web-admin/src/features/projects/RequirementsPage.tsx`
- Modify: `apps/web-admin/src/features/projects/BusinessPages.tsx`
- Test: `apps/web-admin/src/features/projects/RequirementsPage.test.tsx`
- Test: `tests/e2e/project-specs/project-workflow.spec.ts`

**Interfaces:**
- Consumes: `api.requirement(id, signal)`、`api.claimRequirement(id, version, idempotencyKey)`。
- Produces: PM 详情的“发起立项申请”动作，成功跳转 `/applications/{id}`。

- [ ] **Step 1: 写失败测试。** 模拟 PM 可承接详情和现有 claim API，验证按钮触发真实接口、导航到申请草稿；检查原文和编辑/提交校验按钮不出现在 PM 页。关键断言：

```tsx
expect(await screen.findByRole("button", { name: "发起立项申请" })).toBeEnabled();
fireEvent.click(screen.getByRole("button", { name: "发起立项申请" }));
await waitFor(() => expect(post).toHaveBeenCalledWith(
  "/api/v1/annotation-projects/requirements/2/claim",
  expect.objectContaining({ body: expect.objectContaining({ version: 1, idempotency_key: expect.any(String) }) }),
));
expect(navigate).toHaveBeenCalledWith("/applications/9");
expect(screen.queryByText("只给 PMO 的客户原文")).not.toBeInTheDocument();
```

  对同一次网络失败后重试，断言 `idempotency_key` 相同；对冲突响应，断言错误显示且不跳转。
  同时在既有 Playwright 合成环境中新建与旧项目创建流程互不冲突的需求，用 PM 浏览器进入详情并发起申请；断言原文不可见，成功后落在状态 `EDITING` 的 `/applications/{id}`。浏览器测试只访问真实本地 Django 服务，不 mock API。
- [ ] **Step 2: 验证 RED。** 根目录运行 `pnpm --filter @enterprise-erp/web-admin test -- src/features/projects/RequirementsPage.test.tsx` 和 `pnpm test:e2e:project`，预期没有发起按钮或 PM 详情被路由拒绝。
- [ ] **Step 3: 最小实现。** `BusinessPages` 放行 `can_view_projects` 的需求详情并传 `readOnly={!manage_all_projects}`；`RequirementDetail` 仅 PM 且 `AVAILABLE` 时显示按钮。用组件级 `useRef` 保存 `crypto.randomUUID()`，经 `useMutation` 调用 `api.claimRequirement`，成功导航：

```tsx
const claimKey = useRef(`claim-${id}-${crypto.randomUUID()}`);
const claim = useMutation(state.deny);
const startApplication = () => void claim.run(
  () => api.claimRequirement(row.id, row.version, claimKey.current),
  (application) => navigate(`/applications/${application.id}`),
);
```

  PM 不渲染原文、编辑或提交校验；提交校验必须只在 PMO 分支。
- [ ] **Step 4: 验证 GREEN。** 运行该测试文件及 `pnpm test:e2e:project`，并检查 PMO 编辑及提交校验测试仍通过。
- [ ] **Step 5: 提交。** 提交此任务的前端实现、单元测试及 Playwright 用例，消息 `feat: start application from requirement detail`。

### Task 3: 三级菜单和后续阶段空页面

**Files:**
- Modify: `apps/web-admin/src/app/navigation.tsx`
- Modify: `apps/web-admin/src/app/router.ts`
- Modify: `apps/web-admin/src/app/AppRoutes.tsx`
- Modify: `apps/web-admin/src/features/projects/BusinessPages.tsx`
- Modify: `packages/ui/src/layout/AppShell.tsx`
- Create: `apps/web-admin/src/features/projects/ReservedStagePage.tsx`
- Test: `apps/web-admin/src/app/navigation.test.tsx`
- Test: `apps/web-admin/src/app/router.test.ts`
- Test: `apps/web-admin/src/app/AppShell.test.tsx`
- Test: `apps/web-admin/src/app/App.test.tsx`

**Interfaces:**
- Consumes: `NavigationItem.children` 与 `Capabilities.can_view_projects`。
- Produces: `/applications`、`/trials`、`/quotations`、`/acceptances`、`/invoices` 的导航、选中状态和路由。

- [ ] **Step 1: 写失败测试。** 在导航测试中检查 `project-center` 下 `project-management` 有五个三级项；`activeNavigationKey` 能映射详情路径；AppShell 直接访问三级路由时两个祖先菜单展开；三个预留路由只出现各自标题及空状态，没有提交按钮或记录。关键断言：

```tsx
const items = buildNavigation({ capabilities: base, canReadAudit: false });
const center = items.find((item) => item.key === "project-center");
expect(center?.children?.find((item) => item.key === "project-management")?.children?.map((item) => item.label)).toEqual([
  "立项申请", "试标管理", "报价管理", "验收管理", "开票管理",
]);
expect(activeNavigationKey("/applications/9")).toBe("/applications");
expect(activeNavigationKey("/trials/3")).toBe("/trials");
```
- [ ] **Step 2: 验证 RED。** 根目录运行 `pnpm --filter @enterprise-erp/web-admin test -- src/app/navigation.test.tsx src/app/router.test.ts src/app/AppShell.test.tsx src/app/App.test.tsx`，确认失败来自缺三级入口。
- [ ] **Step 3: 最小实现。** 导航中生成：

```tsx
{
  key: "project-management",
  label: "项目管理",
  children: [
    { key: "/applications", label: "立项申请" },
    { key: "/trials", label: "试标管理" },
    { key: "/quotations", label: "报价管理" },
    { key: "/acceptances", label: "验收管理" },
    { key: "/invoices", label: "开票管理" },
  ],
}
```

  `AppShell` 递归取得当前 key 的所有祖先，受控 `openKeys` 保留用户手动展开并在深链变化时补齐祖先。`ReservedStagePage` 只渲染标题和 Ant Design `Empty`，不发 API 请求。`BusinessPages` 连接 Tasks 4、6 已完成的真实申请与试标页面，并将三个预留路由接到空页面。
- [ ] **Step 4: 验证 GREEN。** 运行本任务测试；手动检查三层菜单在桌面及移动抽屉均可展开。
- [ ] **Step 5: 提交。** 提交导航、空页和测试，消息 `feat: add project management stage navigation`。

### Task 4: 立项申请真实列表

**Files:**
- Modify: `apps/web-admin/src/features/projects/api.ts`
- Modify: `apps/web-admin/src/features/projects/BusinessPages.tsx`
- Create: `apps/web-admin/src/features/projects/ApplicationList.tsx`
- Create: `apps/web-admin/src/features/projects/ApplicationList.test.tsx`

**Interfaces:**
- Consumes: `GET /api/v1/annotation-projects/applications` 返回 `Schema["InitiationApplicationPage"]`，已有 `/applications/{id}` 详情页。
- Produces: 分页的申请列表和申请详情入口；不在前端重做 PM/PMO 数据范围。

- [ ] **Step 1: 写失败测试。** 让生成客户端 mock 对 `applications` 返回以下真实结构的申请；断言列表展示编号、项目名称、状态、更新时间且点击项目名称导航 `/applications/9`，空列表显示“暂无立项申请”。

```tsx
get.mockResolvedValue({
  data: { count: 1, items: [{
    id: 9, requirement_id: 2, responsible_pm_id: 7, status: "EDITING", version: 1,
    snapshot: { project_name: "语音标注试点", purpose: "试标" }, project_id: null,
    review: null, created_at: "2026-09-24T08:00:00Z", updated_at: "2026-09-24T08:00:00Z",
  }] },
  response: new Response(),
});
render(<ApplicationList navigate={navigate} />);
expect(await screen.findByText("语音标注试点")).toBeInTheDocument();
fireEvent.click(screen.getByRole("button", { name: "语音标注试点" }));
expect(navigate).toHaveBeenCalledWith("/applications/9");
```

- [ ] **Step 2: 验证 RED。** 根目录运行 `pnpm --filter @enterprise-erp/web-admin test -- src/features/projects/ApplicationList.test.tsx`，预期缺少组件。
- [ ] **Step 3: 最小实现。** `api.applications({offset,limit}, signal)` 使用生成客户端 GET；`ApplicationList` 用 `useResource` 和 `EntityListPage`/`Table` 显示服务端 `count/items`，快照名称用安全的 `String(row.snapshot.project_name ?? row.snapshot.name ?? "")`，分页 20 条。请求封装：

```tsx
applications: (query: { offset: number; limit: number }, signal: AbortSignal) =>
  result(erpApi.GET("/api/v1/annotation-projects/applications", { params: { query }, signal })),
```

  `BusinessPages` 映射 `/applications`。
- [ ] **Step 4: 验证 GREEN。** 运行该测试文件，并运行现有申请详情相关前端测试。
- [ ] **Step 5: 提交。** 提交列表、请求和测试，消息 `feat: show scoped initiation applications`。

### Task 5: 试标列表真实分页 API

**Files:**
- Modify: `apps/erp-server/src/modules/annotation/schemas.py`
- Modify: `apps/erp-server/src/modules/annotation/use_cases/trials.py`
- Modify: `apps/erp-server/src/modules/annotation/services.py`
- Modify: `apps/erp-server/src/modules/annotation/api.py`
- Test: `apps/erp-server/tests/test_project_trials.py`
- Regenerate: `contracts/openapi/schema.json`
- Regenerate: `packages/api-client/src/generated/schema.d.ts`

**Interfaces:**
- Consumes: `visible_projects(actor)`、`ProjectTrial`。
- Produces: `services.trials(actor, offset=0, limit=50)` 与 `GET /api/v1/annotation-projects/trials`；响应 `TrialPage`。

- [ ] **Step 1: 写失败测试。** 在现有 `_approved_trial()` 基础上创建一条无项目的历史试标，验证 PMO/负责 PM 仅看到真实关联项目的试标，外部项目用户看到空列表；`limit=1&offset=1` 的总数保持数据库过滤后的总数。关键断言：

```python
pmo, pm, project, trial = _approved_trial()
ProjectTrial.objects.create(project=None)
response = pm.get("/api/v1/annotation-projects/trials?offset=0&limit=1")
assert response.status_code == 200, response.content
assert response.json()["count"] == 1
assert response.json()["items"][0]["project_id"] == project.pk
assert response.json()["items"][0]["trial_id"] == trial.pk
```

- [ ] **Step 2: 验证 RED。** 在 `apps/erp-server` 运行 `$env:POSTGRES_DB='erp_nav_trial_20260924'; uv run pytest tests/test_project_trials.py -x -q`，预期新路由为 `404`。
- [ ] **Step 3: 最小实现。** `TrialListItem` 定义 `trial_id, project_id, project_code, project_name, status, result, started_at, updated_at`；`TrialPage` 定义 `count` 与 `items`。查询必须先过滤、后计数和切片：

```python
rows = ProjectTrial.objects.filter(project__in=visible_projects(actor)).select_related(
    "project"
).order_by("-id")
return {
    "count": rows.count(),
    "items": [
        {
            "trial_id": row.pk, "project_id": row.project_id,
            "project_code": row.project.project_code,
            "project_name": row.project.project_name,
            "status": row.status, "result": row.result,
            "started_at": row.started_at, "updated_at": row.updated_at,
        }
        for row in rows[offset : offset + limit]
    ],
}
```

  通过 `services.py` 导出，`api.py` 增加 `@router.get("trials", response={200: TrialPage, **ERRORS})`。
- [ ] **Step 4: 验证 GREEN。** 运行 `test_project_trials.py`，执行 `uv run python manage.py check` 和 `uv run python manage.py makemigrations --check --dry-run`；根目录执行 `pnpm api-client:generate`。
- [ ] **Step 5: 提交。** 提交后端、测试、OpenAPI 快照和生成客户端，消息 `feat: list scoped project trials`。

### Task 6: 试标真实列表和只读详情

**Files:**
- Modify: `apps/web-admin/src/features/projects/api.ts`
- Modify: `apps/web-admin/src/features/projects/BusinessPages.tsx`
- Modify: `apps/web-admin/src/app/AppRoutes.tsx`
- Create: `apps/web-admin/src/features/projects/TrialsPage.tsx`
- Create: `apps/web-admin/src/features/projects/TrialsPage.test.tsx`

**Interfaces:**
- Consumes: Task 5 的 `TrialPage`、现有 `GET /projects/{project_id}/trial` 的 `TrialOut`。
- Produces: `/trials` 列表与 `/trials/{project_id}` 只读详情。

- [ ] **Step 1: 写失败测试。** Mock 试标列表返回一项，断言项目名称/试标状态可见并跳转详情；详情只调用项目试标接口，展示结果修订历史且不存在结果登记、更正或复盘提交按钮。

```tsx
expect(await screen.findByText("合成试标项目")).toBeInTheDocument();
fireEvent.click(screen.getByRole("button", { name: "合成试标项目" }));
expect(navigate).toHaveBeenCalledWith("/trials/12");
expect(screen.queryByRole("button", { name: "登记结果" })).not.toBeInTheDocument();
```

- [ ] **Step 2: 验证 RED。** 根目录运行 `pnpm --filter @enterprise-erp/web-admin test -- src/features/projects/TrialsPage.test.tsx`，预期组件缺失。
- [ ] **Step 3: 最小实现。** 在 `api.ts` 用生成客户端加入 `trials(query, signal)` 与 `trial(project_id, signal)`：

```tsx
trials: (query: { offset: number; limit: number }, signal: AbortSignal) =>
  result(erpApi.GET("/api/v1/annotation-projects/trials", { params: { query }, signal })),
trial: (project_id: number, signal: AbortSignal) =>
  result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/trial", {
    params: { path: { project_id } }, signal,
  })),
```

  列表沿用 `EntityListPage`、`useResource`、服务端分页和状态标签；详情沿用 `ObjectDetailPage`、`Descriptions` 显示 `TrialOut` 与 `revisions`，只读，不提交任何修改请求。`AppRoutes` 增加 `trials` 业务路径识别，`BusinessPages` 将 `/trials` 和 `/trials/{project_id}` 映射到真实页面。
- [ ] **Step 4: 验证 GREEN。** 运行新页面测试和导航测试，检查无权或已失权时 `ResourceState` 不保留旧详情。
- [ ] **Step 5: 提交。** 提交真实试标页面与测试，消息 `feat: show read-only trial management pages`。

### Task 7: 契约和全量验收

**Files:**
- Verify: `contracts/openapi/schema.json`、`packages/api-client/src/generated/schema.d.ts`
- Verify: Tasks 1–6 的所有变更

**Interfaces:**
- Consumes: Tasks 1–6 的需求详情、申请、试标与导航实现，以及 Task 2 已验证 RED/GREEN 的浏览器用例。
- Produces: 完整质量门执行记录，无新增业务功能。

- [ ] **Step 1: 核对浏览器闭环。** 复跑 Task 2 新增的真实 E2E，并确认它仍验证 PM 点击需求、看不到原文、发起申请、进入申请草稿：

```ts
await pm1.page.goto("/requirements");
await pm1.page.getByRole("button", { name: "合成申请需求" }).click();
await expect(pm1.page).toHaveURL(/\/requirements\/\d+$/);
await expect(pm1.page.getByText("只给 PMO 的客户原文")).toHaveCount(0);
await pm1.page.getByRole("button", { name: "发起立项申请" }).click();
await expect(pm1.page).toHaveURL(/\/applications\/\d+$/);
await expect(pm1.page.getByText("EDITING", { exact: true })).toBeVisible();
```

- [ ] **Step 2: 核对契约。** 根目录执行 `pnpm api-client:generate` 和 `pnpm contracts:check`，确认生成结果不产生额外漂移。
- [ ] **Step 3: 全量验证。** 根目录执行 `pnpm --filter @enterprise-erp/web-admin lint`、`typecheck`、`test`、`build`、`pnpm test:e2e:project`；在 `apps/erp-server` 执行 `uv run ruff check .`、`uv run ruff format --check .`、`uv run python manage.py check`、`uv run python manage.py makemigrations --check --dry-run`，并用独立 `POSTGRES_DB` 运行 `uv run pytest -q`。逐项记录真实结果，失败不伪装为通过。
- [ ] **Step 4: 核对收尾。** 执行 `git diff --check`、`git status --short`，记录所有未解决问题；不自动推送或合并，除非用户另外要求。

## Self-review

- Spec 的需求详情、申请列表、试标列表/详情、三级导航、三个空页面分别对应 Tasks 1–6；E2E 在 Task 2 先红后绿，契约和全量质量门对应 Task 7。
- `TrialListItem` 字段在后端、客户端和页面中一致；页面路由试标详情以 `project_id` 为参数，API 使用现有 `/projects/{project_id}/trial`。
- 不引入报价、验收、开票的业务表或操作；不把“发起立项申请”误写为“提交审核”。
