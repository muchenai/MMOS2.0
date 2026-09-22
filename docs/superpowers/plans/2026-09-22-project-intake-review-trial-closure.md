# 项目申请审核与试标闭环实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 完成“需求承接 → 申请提交 → PMO 审核 → 自动创建项目 → 试标结果与复盘”的生产闭环，并将旧项目创建入口收紧为 PMO 专用的二级子项目兼容入口。

**Architecture:** 后端继续使用 Django `annotation` 模块，通过现有申请和试标模型提供数据范围正确的查询与写操作；前端新增聚焦的 `applications` 和 `trials` 功能目录，全部调用 OpenAPI 生成客户端。实施采用纵向切片和 TDD，每个任务形成独立提交，最后用隔离 PostgreSQL 和真实 Django 服务完成 Playwright 验收。

**Tech Stack:** Python 3.13、Django 5.2、Django Ninja、PostgreSQL 18、Pytest、React 19、TypeScript 5.9、Ant Design 6、Vitest、Playwright、pnpm 10.27。

**Spec:** `docs/superpowers/specs/2026-09-22-project-intake-review-trial-closure-design.md`

## Global Constraints

- 不新增 Django App、运行时服务或数据库表；若发现必须新增持久字段，停止当前任务并重新评审 Migration。
- 根项目只能由立项申请审核通过产生；旧 `POST /projects` 只兼容 PMO 创建二级子项目。
- 新流程需求的 `INCOMPLETE`、`AVAILABLE`、`CLAIMED` 状态不能被降级为 `ACTIVE` 后进入旧入口；申请进入 `SUBMITTED` 时需求仍为 `CLAIMED`。
- PM 只能访问自己的申请、项目和试标；PMO 可以管理全部；权限必须由后端实施。
- 申请和试标写操作继续使用 `expected_version`/`version` 乐观锁；409 不得丢弃前端输入。
- 所有前端生产请求使用 `@enterprise-erp/api-client`，禁止手写重复响应类型、Mock 业务数据或使用 localStorage 保存业务事实。
- 不开发试标资源调配、报价、生产、产量、验收、收付款、薪资、飞书审批回调或 Agent 操作。
- 不删除测试、关闭类型检查、改写历史 Migration 或伪造外部服务通过结果。

---

## 文件结构

### 新增文件

```text
apps/web-admin/src/shared/api/result.ts
apps/web-admin/src/shared/resource.tsx
apps/web-admin/src/features/applications/api.ts
apps/web-admin/src/features/applications/ApplicationListPage.tsx
apps/web-admin/src/features/applications/ApplicationDetailPage.tsx
apps/web-admin/src/features/applications/ApplicationReviewPanel.tsx
apps/web-admin/src/features/applications/ApplicationPages.test.tsx
apps/web-admin/src/features/trials/api.ts
apps/web-admin/src/features/trials/TrialDetailPage.tsx
apps/web-admin/src/features/trials/TrialResultForm.tsx
apps/web-admin/src/features/trials/TrialCorrectionForm.tsx
apps/web-admin/src/features/trials/TrialRetrospectiveComplete.tsx
apps/web-admin/src/features/trials/TrialPages.test.tsx
apps/web-admin/src/features/projects/ProjectForms.test.tsx
```

### 修改文件

```text
apps/erp-server/src/modules/annotation/schemas.py
apps/erp-server/src/modules/annotation/api.py
apps/erp-server/src/modules/annotation/use_cases/applications.py
apps/erp-server/src/modules/annotation/use_cases/creation.py
apps/erp-server/tests/test_requirement_intake.py
apps/erp-server/tests/test_project_review.py
apps/erp-server/tests/test_project_v1.py
apps/erp-server/tests/test_project_v1_concurrency.py
apps/web-admin/src/app/navigation.tsx
apps/web-admin/src/app/navigation.test.tsx
apps/web-admin/src/features/projects/api.ts
apps/web-admin/src/features/projects/BusinessPages.tsx
apps/web-admin/src/features/projects/ProjectDetail.tsx
apps/web-admin/src/features/projects/ProjectForms.tsx
apps/web-admin/src/features/projects/useResource.ts
apps/web-admin/src/features/projects/ResourceState.tsx
tests/e2e/project-specs/project-workflow.spec.ts
contracts/openapi/schema.json
packages/api-client/src/generated/schema.d.ts
```

### 删除文件

```text
apps/web-admin/src/features/projects/ApplicationDetail.tsx
```

---

### Task 1: 申请查询投影、筛选和数据范围

**Files:**
- Modify: `apps/erp-server/tests/test_project_review.py`
- Modify: `apps/erp-server/tests/test_requirement_intake.py`
- Modify: `apps/erp-server/src/modules/annotation/schemas.py`
- Modify: `apps/erp-server/src/modules/annotation/api.py`
- Modify: `apps/erp-server/src/modules/annotation/use_cases/applications.py`

**Interfaces:**
- Consumes: `ProjectInitiationRequest.requirement`、`responsible_pm`、`actor`、`project` 及现有 `active_person_id(actor)`。
- Produces: `applications(actor, *, status=None, search="", offset=0, limit=50)`；扩展后的 `InitiationApplicationOut`。

- [x] **Step 1: 编写申请投影与筛选失败测试**

在 `test_project_review.py` 增加以下测试，明确当前有效提交时间取 `details.submissions` 的最后一条：

```python
def test_application_list_exposes_projection_and_filters_current_submission():
    pmo, _, application_id, submitted = _submitted_application()

    for search in ("审核项目", "审核需求", "审核 PM", "REVIEW-PM"):
        response = pmo.get(
            "/api/v1/annotation-projects/applications",
            {"status": "SUBMITTED", "search": search},
        )
        assert response.status_code == 200, response.content
        assert response.json()["count"] == 1
        row = response.json()["items"][0]
        assert row["id"] == application_id
        assert row["requirement_name"] == "审核需求"
        assert row["responsible_pm_name"] == "审核 PM"
        assert row["responsible_pm_employee_no"] == "REVIEW-PM"
        assert row["applicant_display_name"] == "REVIEW-PM"
        assert row["submitted_at"] == submitted["submitted_at"]
        assert row["project_code"] is None

    assert pmo.get(
        "/api/v1/annotation-projects/applications",
        {"status": "RETURNED"},
    ).json()["count"] == 0
```

在 `_submitted_application()` 返回值中直接使用响应的 `submitted_at`；如果当前响应尚无该字段，本测试应先失败。另补充审核通过后详情返回项目编号：

```python
def test_approved_application_projection_contains_stable_project_code():
    pmo, _, application_id, submitted = _submitted_application()
    approved = pmo.post(
        f"/api/v1/annotation-projects/applications/{application_id}/review",
        {"version": submitted["version"], "decision": "APPROVE"},
        content_type="application/json",
    )
    assert approved.status_code == 200, approved.content
    project = Project.objects.get(pk=approved.json()["project_id"])
    assert approved.json()["project_code"] == project.project_code
```

- [x] **Step 2: 编写数据范围不被筛选扩大测试**

在 `test_requirement_intake.py::test_application_list_is_scoped_to_pm_and_pmo_can_see_all` 末尾增加：

```python
    searched = pm_one.get(
        "/api/v1/annotation-projects/applications",
        {"search": "列表需求2"},
    )
    assert searched.status_code == 200
    assert searched.json() == {"count": 0, "items": []}

    unlinked = _actor("PM-LIST-UNLINKED", permissions=("annotation.view_project",))
    assert unlinked.get("/api/v1/annotation-projects/applications").status_code == 403
```

- [x] **Step 3: 运行测试并确认失败原因**

Run:

```powershell
cd apps/erp-server
uv run pytest tests/test_project_review.py tests/test_requirement_intake.py -q
```

Expected: 新增测试因列表不接受 `status/search`，且响应缺少展示投影字段而失败；既有权限测试继续通过。

- [x] **Step 4: 扩展申请 Schema 和 API 参数**

在 `schemas.py` 定义并使用精确状态类型：

```python
ApplicationStatus = Literal[
    "EDITING",
    "SUBMITTED",
    "RETURNED",
    "APPROVED",
    "WITHDRAWN",
    "CREATED",
]


class InitiationApplicationOut(Schema):
    id: int
    requirement_id: int
    requirement_name: str
    responsible_pm_id: int
    responsible_pm_name: str
    responsible_pm_employee_no: str
    applicant_display_name: str
    status: ApplicationStatus
    version: int
    snapshot: dict
    project_id: int | None
    project_code: str | None
    review: dict | None
    submitted_at: datetime | None
    created_at: datetime
    updated_at: datetime
```

在 `api.py` 将列表路由改为：

```python
@router.get("applications", response={200: InitiationApplicationPage, **ERRORS})
def applications(
    request,
    status: ApplicationStatus | None = None,
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.applications(
        request.auth,
        status=status,
        search=search,
        offset=offset,
        limit=limit,
    )
```

- [x] **Step 5: 实现只读投影、服务端筛选和统一查询集**

在 `applications.py` 引入 `django.db.models.Q`，建立统一查询：

```python
def _application_query():
    return ProjectInitiationRequest.objects.filter(
        requirement__isnull=False,
        responsible_pm__isnull=False,
    ).select_related("requirement", "responsible_pm", "actor", "project")


def _current_submitted_at(application):
    submissions = application.details.get("submissions", [])
    return submissions[-1].get("submitted_at") if submissions else None


def _application_result(application):
    return {
        "id": application.pk,
        "requirement_id": application.requirement_id,
        "requirement_name": application.requirement.name,
        "responsible_pm_id": application.responsible_pm_id,
        "responsible_pm_name": application.responsible_pm.name,
        "responsible_pm_employee_no": application.responsible_pm.employee_no,
        "applicant_display_name": application.actor.display_name if application.actor_id else "",
        "status": application.status,
        "version": application.version,
        "snapshot": application.snapshot,
        "project_id": application.project_id,
        "project_code": application.project.project_code if application.project_id else None,
        "review": application.details.get("last_review"),
        "submitted_at": _current_submitted_at(application),
        "created_at": application.created_at,
        "updated_at": application.updated_at,
    }
```

`_application_for_actor()` 和 `applications()` 均从 `_application_query()` 开始；普通 PM 使用 `responsible_pm_id=active_person_id(actor)` 限定。筛选实现为：

```python
if status:
    query = query.filter(status=status)
search = search.strip()
if search:
    query = query.filter(
        Q(snapshot__project_name__icontains=search)
        | Q(requirement__name__icontains=search)
        | Q(responsible_pm__name__icontains=search)
        | Q(responsible_pm__employee_no__icontains=search)
    )
```

- [x] **Step 6: 运行后端聚焦验证**

Run:

```powershell
uv run pytest tests/test_project_review.py tests/test_requirement_intake.py -q
uv run ruff check src/modules/annotation tests/test_project_review.py tests/test_requirement_intake.py
uv run ruff format --check src/modules/annotation tests/test_project_review.py tests/test_requirement_intake.py
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
```

Expected: 全部成功，Migration 检查显示 `No changes detected`。

- [x] **Step 7: 提交申请查询后端**

```powershell
git add apps/erp-server/src/modules/annotation apps/erp-server/tests/test_project_review.py apps/erp-server/tests/test_requirement_intake.py
git commit -m "feat: expose scoped application review projections"
```

---

### Task 2: 固化 OpenAPI 与 TypeScript 契约

**Files:**
- Modify: `contracts/openapi/schema.json`
- Modify: `packages/api-client/src/generated/schema.d.ts`

**Interfaces:**
- Consumes: Task 1 的 `ApplicationStatus`、申请查询参数和 `InitiationApplicationOut`。
- Produces: 前端可直接引用的申请列表查询参数与响应类型。

- [x] **Step 1: 导出 Schema 并生成客户端**

Run:

```powershell
pnpm api-client:generate
```

Expected: 命令成功，生成文件包含 `status`、`search`、`requirement_name`、`responsible_pm_name`、`submitted_at` 和 `project_code`。

- [x] **Step 2: 检查契约差异只包含预期增量**

Run:

```powershell
git diff -- contracts/openapi/schema.json packages/api-client/src/generated/schema.d.ts
pnpm contracts:check
pnpm --filter @enterprise-erp/api-client typecheck
```

Expected: 不出现无关路由删除或字段退化；契约检查和类型检查成功。

- [x] **Step 3: 提交契约**

```powershell
git add contracts/openapi/schema.json packages/api-client/src/generated/schema.d.ts
git commit -m "chore: generate application review contract"
```

---

### Task 3: 申请列表与导航入口

**Files:**
- Create: `apps/web-admin/src/shared/api/result.ts`
- Create: `apps/web-admin/src/shared/resource.tsx`
- Create: `apps/web-admin/src/features/applications/api.ts`
- Create: `apps/web-admin/src/features/applications/ApplicationListPage.tsx`
- Create: `apps/web-admin/src/features/applications/ApplicationPages.test.tsx`
- Modify: `apps/web-admin/src/features/projects/api.ts`
- Modify: `apps/web-admin/src/features/projects/useResource.ts`
- Modify: `apps/web-admin/src/features/projects/ResourceState.tsx`
- Modify: `apps/web-admin/src/features/projects/BusinessPages.tsx`
- Modify: `apps/web-admin/src/app/navigation.tsx`
- Modify: `apps/web-admin/src/app/navigation.test.tsx`

**Interfaces:**
- Consumes: 生成客户端的 `InitiationApplicationPage` 和申请列表查询参数。
- Produces: `/applications` 页面；`applicationApi.list(query, signal)`；共享 `result()`、`ApiError`、`useResource()`、`useMutation()` 和 `ResourceState`。

- [x] **Step 1: 编写导航和申请列表失败测试**

在 `navigation.test.tsx` 的 PM 场景增加：

```typescript
expect(serialized).toContain("我的申请");
```

并增加 PMO 标签断言：

```typescript
it("labels the application queue for PMO reviewers", () => {
  const items = buildNavigation({
    capabilities: { ...base, manage_all_projects: true },
    canReadAudit: false,
  });
  expect(JSON.stringify(items)).toContain("立项审核");
  expect(findNavigationLabel(items, "/applications/18")).toBe("立项审核");
});
```

在 `ApplicationPages.test.tsx` 创建列表测试：

```typescript
it("loads the PMO queue with a server-side submitted filter", async () => {
  get.mockResolvedValue({
    data: {
      count: 1,
      items: [{
        id: 7,
        requirement_id: 3,
        requirement_name: "语音需求",
        responsible_pm_id: 9,
        responsible_pm_name: "张三",
        responsible_pm_employee_no: "E009",
        applicant_display_name: "张三",
        status: "SUBMITTED",
        version: 4,
        snapshot: { project_name: "语音试标", purpose: "客户验证" },
        project_id: null,
        project_code: null,
        review: null,
        submitted_at: "2026-09-22T02:00:00Z",
        created_at: "2026-09-22T01:00:00Z",
        updated_at: "2026-09-22T02:00:00Z",
      }],
    },
    response: new Response(),
  });

  render(<ApplicationListPage manageAll navigate={vi.fn()} />);
  expect(await screen.findByText("语音试标")).toBeInTheDocument();
  expect(screen.getByText("张三 · E009")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications",
    expect.objectContaining({
      params: { query: expect.objectContaining({ status: "SUBMITTED" }) },
    }),
  );
});
```

- [x] **Step 2: 运行测试并确认路由与组件缺失**

Run:

```powershell
pnpm --filter @enterprise-erp/web-admin test -- src/app/navigation.test.tsx src/features/applications/ApplicationPages.test.tsx
```

Expected: 因导航尚无申请项且新组件不存在而失败。

- [x] **Step 3: 提取可复用请求和资源状态**

将 `ApiError`、`errorText`、`result` 移到 `shared/api/result.ts`；将现有 `useResource`、`useMutation` 和 `ResourceState` 移到 `shared/resource.tsx`。为避免一次性改写全部项目页面，原文件保留稳定再导出：

```typescript
// features/projects/useResource.ts
export { useMutation, useResource } from "../../shared/resource";

// features/projects/ResourceState.tsx
export { ResourceState } from "../../shared/resource";

// features/projects/api.ts
export { ApiError, errorText, result } from "../../shared/api/result";
import { result } from "../../shared/api/result";
```

`shared/resource.tsx` 直接复用现有实现，并从 `./api/result` 导入 `ApiError`。

- [x] **Step 4: 实现申请 API 和列表页面**

`features/applications/api.ts` 提供：

```typescript
import type { components } from "@enterprise-erp/api-client";
import { erpApi } from "../../shared/api/client";
import { result } from "../../shared/api/result";

export type Application = components["schemas"]["InitiationApplicationOut"];
export type ApplicationStatus = Application["status"];
export interface ApplicationQuery {
  status?: ApplicationStatus;
  search: string;
  offset: number;
  limit: number;
}

export const applicationApi = {
  list: (query: ApplicationQuery, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/applications", {
        params: { query },
        signal,
      }),
    ),
};
```

`ApplicationListPage` 使用服务端搜索、状态筛选和分页；PMO 初始 `status="SUBMITTED"`，PM 初始不传状态。表格行点击 `navigate(`/applications/${row.id}`)`，不在浏览器中二次过滤数据范围。

- [x] **Step 5: 接入业务路由和角色化导航**

在 `navigation.tsx` 的 `can_view_projects` 分支加入：

```typescript
{
  key: "/applications",
  label: capabilities.manage_all_projects ? "立项审核" : "我的申请",
}
```

在 `BusinessPages.tsx` 增加 `/applications` 精确路由并传入 `manageAll`。详情路由仍暂用现有组件，下一任务替换。

- [x] **Step 6: 运行前端聚焦验证**

Run:

```powershell
pnpm --filter @enterprise-erp/web-admin test -- src/app/navigation.test.tsx src/features/applications/ApplicationPages.test.tsx src/features/projects/useResource.test.tsx
pnpm --filter @enterprise-erp/web-admin typecheck
pnpm --filter @enterprise-erp/web-admin lint
```

Expected: 全部成功。

- [x] **Step 7: 提交申请列表**

```powershell
git add apps/web-admin/src/shared apps/web-admin/src/features/applications apps/web-admin/src/features/projects apps/web-admin/src/app/navigation.tsx apps/web-admin/src/app/navigation.test.tsx
git commit -m "feat: add scoped application review queue"
```

---

### Task 4: 申请详情与 PMO 审核操作

**Files:**
- Create: `apps/web-admin/src/features/applications/ApplicationDetailPage.tsx`
- Create: `apps/web-admin/src/features/applications/ApplicationReviewPanel.tsx`
- Modify: `apps/web-admin/src/features/applications/api.ts`
- Modify: `apps/web-admin/src/features/applications/ApplicationPages.test.tsx`
- Modify: `apps/web-admin/src/features/projects/BusinessPages.tsx`
- Delete: `apps/web-admin/src/features/projects/ApplicationDetail.tsx`

**Interfaces:**
- Consumes: `ApplicationUpdate`、`ApplicationReview` 和申请详情/提交/撤回/审核路由。
- Produces: `ApplicationDetailPage({ id, manageAll, navigate })`；审核通过后的项目跳转。

- [x] **Step 1: 编写审核动作失败测试**

在 `ApplicationPages.test.tsx` 增加 POST mock 和以下用例：

```typescript
it("requires a return reason and sends the current application version", async () => {
  get.mockResolvedValue({ data: submittedApplication, response: new Response() });
  post.mockResolvedValue({
    data: { ...submittedApplication, status: "RETURNED", version: 5 },
    response: new Response(),
  });
  render(
    <ApplicationDetailPage id={7} manageAll navigate={vi.fn()} />,
  );

  fireEvent.click(await screen.findByRole("button", { name: "退回申请" }));
  fireEvent.click(screen.getByRole("button", { name: "确认退回" }));
  expect(await screen.findByText("请填写退回原因")).toBeInTheDocument();

  fireEvent.change(screen.getByLabelText("退回原因"), {
    target: { value: "请补充试标范围" },
  });
  fireEvent.click(screen.getByRole("button", { name: "确认退回" }));
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      "/api/v1/annotation-projects/applications/{application_id}/review",
      expect.objectContaining({
        body: {
          version: 4,
          decision: "RETURN",
          reason: "请补充试标范围",
        },
      }),
    ),
  );
});
```

再增加：PM 不显示审核按钮；APPROVE 二次确认后跳转 `/projects/{project_id}`；409 后表单和原因仍保留；403 后不再显示申请快照。

- [x] **Step 2: 运行组件测试并确认失败**

Run:

```powershell
pnpm --filter @enterprise-erp/web-admin test -- src/features/applications/ApplicationPages.test.tsx
```

Expected: 因详情与审核组件尚未实现而失败。

- [x] **Step 3: 扩展申请 API 封装**

在 `applications/api.ts` 增加 `detail`、`update`、`submit`、`withdraw` 和 `review`。审核方法签名固定为：

```typescript
review: (
  applicationId: number,
  body: components["schemas"]["ApplicationReview"],
) => result(
  erpApi.POST(
    "/api/v1/annotation-projects/applications/{application_id}/review",
    { params: { path: { application_id: applicationId } }, body },
  ),
),
```

- [x] **Step 4: 实现详情与审核面板**

`ApplicationDetailPage` 复用现有编辑、提交和撤回行为，并增加需求名称、责任 PM、提交时间、审核结果和项目编号。`ApplicationReviewPanel` 只在 `manageAll && status === "SUBMITTED"` 时渲染：

```typescript
export interface ApplicationReviewPanelProps {
  application: Application;
  onReviewed: (application: Application) => void;
  onDenied: (error: Error) => void;
}
```

通过动作使用 Ant Design `Modal.confirm`；退回动作使用具备必填规则的 `Form`。成功响应存在 `project_id` 时显示“查看项目”，由 `navigate` 跳转。`useMutation(state.deny)` 保证 401/403/404 后清除详情；409 只展示错误，不关闭当前表单。

- [x] **Step 5: 替换旧详情并删除重复文件**

`BusinessPages.tsx` 改为从 `features/applications/ApplicationDetailPage` 引入详情并传入 `capabilities.manage_all_projects`。删除 `features/projects/ApplicationDetail.tsx`，确保只有一个生产实现。

- [x] **Step 6: 运行申请前端验证**

Run:

```powershell
pnpm --filter @enterprise-erp/web-admin test -- src/features/applications/ApplicationPages.test.tsx
pnpm --filter @enterprise-erp/web-admin typecheck
pnpm --filter @enterprise-erp/web-admin lint
```

Expected: 全部成功，无 `any` 和重复请求类型。

- [x] **Step 7: 提交申请审核页面**

```powershell
git add apps/web-admin/src/features/applications apps/web-admin/src/features/projects/BusinessPages.tsx apps/web-admin/src/features/projects/ApplicationDetail.tsx
git commit -m "feat: add PMO application review actions"
```

---

### Task 5: 项目级试标详情、结果、纠正和复盘

**Files:**
- Create: `apps/web-admin/src/features/trials/api.ts`
- Create: `apps/web-admin/src/features/trials/TrialDetailPage.tsx`
- Create: `apps/web-admin/src/features/trials/TrialResultForm.tsx`
- Create: `apps/web-admin/src/features/trials/TrialCorrectionForm.tsx`
- Create: `apps/web-admin/src/features/trials/TrialRetrospectiveComplete.tsx`
- Create: `apps/web-admin/src/features/trials/TrialPages.test.tsx`
- Modify: `apps/web-admin/src/features/projects/BusinessPages.tsx`
- Modify: `apps/web-admin/src/features/projects/ProjectDetail.tsx`

**Interfaces:**
- Consumes: `GET /projects/{project_id}`、`GET /projects/{project_id}/trial`、`POST /trials/{trial_id}/result`、`correction` 和 `retrospective/complete`。
- Produces: `/projects/:projectId/trial` 页面和项目详情中的“试标管理”入口。

- [x] **Step 1: 编写试标页面失败测试**

在 `TrialPages.test.tsx` 覆盖以下状态：

```typescript
it("records a failed result with complete retrospective material", async () => {
  get.mockImplementation(async (path: string) => path.endsWith("/trial")
    ? { data: inProgressTrial, response: new Response() }
    : { data: trialProject, response: new Response() });
  post.mockResolvedValue({
    data: { ...inProgressTrial, status: "RETROSPECTIVE", result: "FAILURE", version: 2 },
    response: new Response(),
  });
  render(
    <TrialDetailPage projectId={12} canEdit manageAll={false} navigate={vi.fn()} />,
  );

  fireEvent.click(await screen.findByRole("button", { name: "登记失败" }));
  fireEvent.change(screen.getByLabelText("失败原因"), { target: { value: "样本不足" } });
  fireEvent.change(screen.getByLabelText("经验总结"), { target: { value: "预检不足" } });
  fireEvent.change(screen.getByLabelText("改进措施"), { target: { value: "增加预检" } });
  fireEvent.click(screen.getByRole("button", { name: "提交试标结果" }));

  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/trials/{trial_id}/result",
    expect.objectContaining({
      body: expect.objectContaining({
        version: 1,
        result: "FAILURE",
        failure_reason: "样本不足",
        lessons_learned: "预检不足",
        improvement_actions: "增加预检",
      }),
    }),
  ));
});
```

另覆盖：成功结果不发送失败材料；PM 不显示纠正和完成复盘；PMO 在 `SUCCEEDED/RETROSPECTIVE` 可纠正；`RETROSPECTIVE` 可完成复盘；409 保留表单；403 清除项目与试标资料；修订历史按 `revision` 展示。

- [x] **Step 2: 运行试标测试并确认失败**

Run:

```powershell
pnpm --filter @enterprise-erp/web-admin test -- src/features/trials/TrialPages.test.tsx
```

Expected: 因试标页面和 API 尚未实现而失败。

- [x] **Step 3: 实现试标 API**

`trials/api.ts` 从生成类型导出 `TrialOut` 和 `ProjectOut`，提供以下方法：

```typescript
import type { components } from "@enterprise-erp/api-client";
import { erpApi } from "../../shared/api/client";
import { result } from "../../shared/api/result";

type Schema = components["schemas"];
export type Trial = Schema["TrialOut"];
export type TrialProject = Schema["ProjectOut"];

export const trialApi = {
  project: (projectId: number, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}", {
      params: { path: { project_id: projectId } },
      signal,
    })),
  detail: (projectId: number, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/trial", {
      params: { path: { project_id: projectId } },
      signal,
    })),
  recordResult: (trialId: number, body: Schema["TrialResultInput"]) =>
    result(erpApi.POST("/api/v1/annotation-projects/trials/{trial_id}/result", {
      params: { path: { trial_id: trialId } },
      body,
    })),
  correct: (trialId: number, body: Schema["TrialCorrection"]) =>
    result(erpApi.POST("/api/v1/annotation-projects/trials/{trial_id}/correction", {
      params: { path: { trial_id: trialId } },
      body,
    })),
  completeRetrospective: (trialId: number, version: number) =>
    result(erpApi.POST(
      "/api/v1/annotation-projects/trials/{trial_id}/retrospective/complete",
      { params: { path: { trial_id: trialId } }, body: { version } },
    )),
};
```

- [x] **Step 4: 实现三个试标动作组件**

`TrialResultForm` 支持 SUCCESS/FAILURE；FAILURE 时三个复盘文本必填。`TrialCorrectionForm` 由当前结果自动选择相反结果，原因必填，并在改为 FAILURE 时要求完整材料。`TrialRetrospectiveComplete` 使用二次确认，只传当前版本。

所有表单成功后把最新 `TrialOut` 交给父组件更新；409 不关闭表单，401/403/404 调用父组件 `onDenied`。

- [x] **Step 5: 实现详情页面和修订历史**

`TrialDetailPage` 并行读取项目和试标，展示项目编号、状态、试标时间、当前结果和 `revisions`。动作规则固定为：

```typescript
const canRecord = canEdit && trial.status === "IN_PROGRESS" && !trial.result;
const canCorrect = manageAll && ["SUCCEEDED", "RETROSPECTIVE"].includes(trial.status);
const canComplete = manageAll && trial.status === "RETROSPECTIVE" && trial.result === "FAILURE";
```

- [x] **Step 6: 接入项目详情和路由**

在 `ProjectDetail.tsx` 中仅当项目状态属于 `TRIAL`、`TRIAL_SUCCEEDED`、`RETROSPECTIVE` 或 `TRIAL_FAILED` 时显示“试标管理”。在 `BusinessPages.tsx` 中先匹配 `/projects/(\d+)/trial`，再匹配项目详情，并传入 `canEdit` 与 `manageAll`。

- [x] **Step 7: 运行试标前端验证**

Run:

```powershell
pnpm --filter @enterprise-erp/web-admin test -- src/features/trials/TrialPages.test.tsx
pnpm --filter @enterprise-erp/web-admin typecheck
pnpm --filter @enterprise-erp/web-admin lint
```

Expected: 全部成功。

- [x] **Step 8: 提交试标页面**

```powershell
git add apps/web-admin/src/features/trials apps/web-admin/src/features/projects/BusinessPages.tsx apps/web-admin/src/features/projects/ProjectDetail.tsx
git commit -m "feat: add project trial management UI"
```

---

### Task 6: 收紧旧创建接口并保留二级子项目兼容能力

**Files:**
- Modify: `apps/erp-server/tests/test_project_v1.py`
- Modify: `apps/erp-server/tests/test_project_v1_concurrency.py`
- Modify: `apps/erp-server/src/modules/annotation/use_cases/creation.py`
- Create: `apps/web-admin/src/features/projects/ProjectForms.test.tsx`
- Modify: `apps/web-admin/src/features/projects/ProjectForms.tsx`
- Modify: `apps/web-admin/src/features/projects/ProjectList.tsx`
- Modify: `apps/web-admin/src/features/projects/BusinessPages.tsx`

**Interfaces:**
- Consumes: 旧 `ProjectCreate.parent_id` 可空契约；现有 `create_project()` 幂等和锁实现。
- Produces: 缺少 `parent_id` 时稳定返回 409；合法根父项目仍可创建唯一二级项目。

- [x] **Step 1: 将 V1 测试夹具改成受控的根项目基线**

在 `setup_project` 创建客户和需求后，使用 ORM 建立仅供测试的根项目，再把 `parent_id` 写入兼容请求：

```python
    from modules.annotation.models import Project

    root = Project.objects.create(
        project_code="COMPAT-ROOT-0001",
        project_name="兼容根项目",
        requirement_id=requirement.json()["id"],
        customer_id=customer.json()["customer_id"],
        pm=person,
        purpose="兼容子项目父级",
        status="WAITING_TRIAL",
        is_legacy=False,
        business_type="文本",
        confidentiality_level="内部",
    )
    payload = {
        "project_name": "测试子项目",
        "requirement_id": requirement.json()["id"],
        "purpose": "首批试标",
        "pm_id": person.pk,
        "parent_id": root.pk,
        "idempotency_key": "first",
    }
```

按以下方式更新受基线根项目影响的精确断言：

- `test_create_is_immediate_atomic_and_idempotent`：最终 `Project.objects.count()` 从 1 改为 2；创建申请和状态历史仍只断言新子项目各一条。
- `test_old_create_rejects_staged_requirement_on_idempotent_replay`：最终项目数从 1 改为 2，申请数仍为 1。
- `test_old_create_rejects_available_claimed_and_submitted_intake_states` 和 `test_project_invalid_parameters_never_create`：先记录 `baseline_projects`，每个拒绝动作后项目数保持该基线。
- `test_create_audit_failure_rolls_back_everything`：先记录三个模型的基线计数，异常后逐一断言不变。
- `test_simultaneous_first_idempotency_key_creates_once`：项目总数从 1 改为 2，兼容创建申请仍为 1。

父子限制测试直接使用 `payload["parent_id"]` 所指根项目，再尝试以已创建子项目为父项目验证第三级被拒绝。`test_parent_void_and_child_creation_cannot_both_succeed` 和 `test_child_creation_and_parent_reassignment_have_consistent_lock_order` 直接加载夹具根项目，不再调用旧接口创建一个所谓父项目。

- [x] **Step 2: 编写根项目绕过和幂等重放失败测试**

在 `test_project_v1.py` 增加：

```python
def test_compat_create_requires_parent_and_rejects_root_idempotent_replay(admin, setup_project):
    from modules.annotation.models import Project, ProjectInitiationRequest

    _, _, _, payload = setup_project
    baseline_projects = Project.objects.count()
    root_payload = {**payload, "parent_id": None, "idempotency_key": "root-bypass"}

    first = post(admin, BASE + "projects", root_payload)
    second = post(admin, BASE + "projects", root_payload)

    assert first.status_code == second.status_code == 409
    assert "根项目必须通过承接和审核流程创建" in first.json()["detail"]
    assert Project.objects.count() == baseline_projects
    assert not ProjectInitiationRequest.objects.filter(idempotency_key="root-bypass").exists()
```

现有 `test_old_create_rejects_available_claimed_and_submitted_intake_states` 的请求继续携带合法 `parent_id`，证明状态边界独立于父级校验。

- [x] **Step 3: 运行后端测试并确认旧入口仍接受根项目**

Run:

```powershell
cd apps/erp-server
uv run pytest tests/test_project_v1.py tests/test_project_v1_concurrency.py -q
```

Expected: 新增根项目拒绝测试失败；更新后的合法子项目测试应保持通过。

- [x] **Step 4: 在所有幂等返回路径之前拒绝缺失父项目**

在 `create_project()` 完成 `validated(ProjectCreate, data)` 后立即增加：

```python
if not data["parent_id"]:
    raise HttpError(409, "根项目必须通过承接和审核流程创建")
```

随后将父项目加载从条件分支改为必执行逻辑。状态校验、父项目行锁、两级限制、无效状态校验、幂等哈希和审计保持不变。这样历史成功的根项目幂等键也不能在新规则下重放成 200。

- [x] **Step 5: 编写并运行子项目表单失败测试**

`ProjectForms.test.tsx` 验证父项目必填和文案：

```typescript
it("requires a parent and labels the compatibility action as child creation", async () => {
  render(<ProjectCreate onCreated={vi.fn()} />);
  expect(screen.getByText(/根项目必须从需求承接和审核流程创建/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "创建子项目" }));
  expect(await screen.findByText("请选择父项目")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});
```

Run:

```powershell
cd ../..
pnpm --filter @enterprise-erp/web-admin test -- src/features/projects/ProjectForms.test.tsx
```

Expected: 当前文案和可选父项目导致测试失败。

- [x] **Step 6: 将前端入口改为 PMO 专用子项目创建**

在 `ProjectForms.tsx`：

- 信息提示改为“该入口仅用于创建二级子项目；根项目必须从需求承接和审核流程创建”；
- `parent_id` 增加 required 规则和“请选择父项目”；
- 提交按钮改为“创建子项目”。

在 `BusinessPages.tsx` 将 `/projects/new` 页面标题改为“创建子项目”。项目列表中的入口若当前显示“新建项目”，同步改为“创建子项目”，路径保持不变以降低迁移范围。

- [x] **Step 7: 运行后端和前端聚焦回归**

Run:

```powershell
cd apps/erp-server
uv run pytest tests/test_project_v1.py tests/test_project_v1_concurrency.py tests/test_project_review.py tests/test_project_review_concurrency.py -q
uv run ruff check src/modules/annotation tests/test_project_v1.py tests/test_project_v1_concurrency.py
uv run ruff format --check src/modules/annotation tests/test_project_v1.py tests/test_project_v1_concurrency.py
cd ../..
pnpm --filter @enterprise-erp/web-admin test -- src/features/projects/ProjectForms.test.tsx
pnpm --filter @enterprise-erp/web-admin typecheck
pnpm --filter @enterprise-erp/web-admin lint
```

Expected: 全部成功。

- [x] **Step 8: 提交旧入口收口**

```powershell
git add apps/erp-server/src/modules/annotation/use_cases/creation.py apps/erp-server/tests/test_project_v1.py apps/erp-server/tests/test_project_v1_concurrency.py apps/web-admin/src/features/projects
git commit -m "fix: restrict legacy project creation to children"
```

---

### Task 7: 真实项目闭环 E2E 与全量质量门

**Files:**
- Modify: `tests/e2e/project-specs/project-workflow.spec.ts`
- Modify: `docs/superpowers/plans/2026-09-22-project-intake-review-trial-closure.md`（仅勾选已完成步骤和记录真实阻塞）

**Interfaces:**
- Consumes: Tasks 1–6 的真实 Django API、管理端页面和隔离 PostgreSQL 启动器。
- Produces: 新主线真实浏览器验收证据；最终无模型漂移和无未预期契约差异的工程基线。

- [x] **Step 1: 重写主项目 E2E 为新闭环**

将旧测试中 PMO 直接创建根项目的部分替换为以下真实页面流程：

```text
PMO 创建客户
PMO 创建含计价方式的需求并提交开放
PM1 在可承接需求页承接
PM1 在申请详情填写项目名称和用途并提交
PMO 在立项审核列表打开申请并审核通过
PM1 打开生成的项目和试标页面
PM1 登记失败结果并填写三项复盘材料
PMO 完成失败复盘
验证项目状态为试标失败且状态历史完整
```

测试通过页面提取生成的申请 ID 和项目 ID，不硬编码数据库主键。保留当前用例中的 CSRF 真实写拒绝、越权详情不可见、改派后立即失权和 401 清理敏感页面断言；这些断言所需项目使用新审核流程生成。

- [x] **Step 2: 在同一 E2E 中验证兼容子项目入口**

PMO 另建一个保持 `ACTIVE` 的兼容需求，进入“创建子项目”，选择上一步生成的根项目并创建二级项目。断言：

```typescript
await expect(page.getByRole("button", { name: "创建子项目" })).toBeVisible();
await expect(page.getByLabel("父项目", { exact: true })).toBeVisible();
await expect(page).toHaveURL(/\/projects\/\d+$/);
```

同时通过 API 发送无 `parent_id` 的旧创建请求，断言 409，确保页面限制和后端限制一致。

- [x] **Step 3: 运行聚焦前后端测试**

Run:

```powershell
cd apps/erp-server
uv run pytest tests/test_requirement_intake.py tests/test_project_review.py tests/test_project_review_concurrency.py tests/test_project_trials.py tests/test_project_trials_concurrency.py tests/test_project_v1.py tests/test_project_v1_concurrency.py tests/test_project_status.py tests/test_model_ownership.py -q
cd ../..
pnpm --filter @enterprise-erp/web-admin test
```

Expected: 全部成功。

- [x] **Step 4: 重新生成并确认契约稳定**

Run:

```powershell
pnpm api-client:generate
git diff --exit-code -- contracts/openapi/schema.json packages/api-client/src/generated/schema.d.ts
pnpm contracts:check
```

Expected: 生成后无差异，契约检查成功。

- [x] **Step 5: 执行后端完整质量门**

Run:

```powershell
cd apps/erp-server
uv run ruff check .
uv run ruff format --check .
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
uv run pytest
```

Expected: 全部成功；Migration 检查为 `No changes detected`。

- [x] **Step 6: 执行前端完整质量门**

Run:

```powershell
cd ../..
pnpm --filter @enterprise-erp/web-admin lint
pnpm --filter @enterprise-erp/web-admin typecheck
pnpm --filter @enterprise-erp/web-admin test
pnpm --filter @enterprise-erp/web-admin build
```

Expected: 全部成功。

- [x] **Step 7: 执行真实 PostgreSQL 项目 E2E**

Run:

```powershell
pnpm test:e2e:project
```

Expected: 启动器创建临时 `erp_e2e_*` 数据库、执行迁移和真实浏览器测试后删除该数据库；申请审核、试标、权限和兼容子项目用例全部成功。若本地 PostgreSQL 不可用，必须记录为真实阻塞，不能以 Mock 结果替代。

- [x] **Step 8: 检查工作区并提交 E2E**

Run:

```powershell
git diff --check
git status --short
```

确认没有 `.tmp`、凭证、测试数据库导出或非预期生成文件后执行：

```powershell
git add tests/e2e/project-specs/project-workflow.spec.ts docs/superpowers/plans/2026-09-22-project-intake-review-trial-closure.md
git commit -m "test: cover project intake review and trial closure"
```

- [x] **Step 9: 最终审查提交范围**

Run:

```powershell
git log --oneline --decorate -8
git status --short --branch
```

Expected: 计划内提交清晰可追溯，工作区干净；未执行或受环境阻塞的检查在交付报告中明确列出。

## 2026-09-22 执行记录

- Tasks 1–6 已按各任务报告和独立审查结果完成；复选框按真实实现同步。
- E2E 中客户由现有客户资料管理员创建，PMO 负责需求和审核，不扩大角色权限。两个根项目均通过需求承接及审核产生：主项目用于失败复盘，第二个活动项目用于改派失权；兼容子项目在主项目仍处于试标中时创建，符合终态不可作为父项目选项的现有规则。
- 真实 E2E 暴露并修复作废前置检查缺陷：`ProjectTrial` 已有明确项目外键，原全表存在性判断却把其他项目的试标当成当前项目的下游。经范围裁定，仅对试标改为检查目标项目及未回填关联的记录；其他历史 JSON 下游仍执行原保守规则。预检报告相应只报告未关联试标，并保留旧数据库尚无 `project_id` 列时的只读兼容行为。新增用例先观察到 2 项预期失败，修复后相关 5 项及 V1/迁移回归 41 项通过。
- 前端默认并发预算在本机 20 逻辑核下为 19 workers，完整质量门两次出现已有异步测试超时；单文件 4 项及 `--maxWorkers=2` 全量 93 项均通过。经范围裁定，在既有 `vite.config.ts` 中固定 2 workers，保留所有断言、默认超时、文件并行和测试隔离。
- 外部飞书授权、TOS 上传及真实审批回调未纳入本次联调；项目 E2E 使用隔离 PostgreSQL、真实 Django 与 Chromium，只有离线身份和外部适配器配置为合成测试环境，不代表真实外部服务已验收。

本轮验证结果：

| 检查 | 实际结果 |
| --- | --- |
| 计划指定后端聚焦测试 | 207 项通过；随后新增作废/预检回归由完整后端测试覆盖 |
| OpenAPI 导出、TypeScript Client 生成及契约检查 | 通过，生成文件无差异 |
| 后端完整质量门 | Ruff、259 文件格式检查、Django check、Migration 漂移检查通过；371 项 Pytest 通过 |
| 配置后标准前端 `test` | 16 文件、93 项通过，未附加 worker 参数 |
| 前端 `lint`、`typecheck`、`build` | 全部通过 |
| E2E 文件独立 TypeScript 检查 | 通过，响应类型引用生成契约 |
| 真实 PostgreSQL 项目 E2E | 2 项通过，运行器确认删除所属临时数据库 |
| 既有日志噪声 | Vitest 仍输出 jsdom CSS stylesheet 解析提示；未关闭日志或测试以隐藏 |

## 最终审查修复记录

- 整分支审查发现并复现了申请审核迟到响应丢失、试标旧版本响应覆盖新版本、提交态申请缺少撤回入口，以及申请列表缺少申请编号和时间列。
- 修复提交：`f00ce95 fix: close application and trial lifecycle races`。申请审核 mutation 提升到按申请 ID 键控的详情页；试标按 `trial_id` 和版本号单调合并；撤回权限与编辑权限分离；列表补齐申请编号、提交时间和更新时间。
- 修复范围独立复审结论为 Approved；聚焦回归 57 项、完整前端 107 项、后端 371 项和真实 PostgreSQL + Chromium E2E 2 项均通过。
