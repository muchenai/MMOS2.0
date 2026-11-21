# 项目招聘提报详情页改造实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 项目详情页展示招聘提报列表，点击提报进入独立详情页，并在详情页展示招聘进度与操作记录。

**Architecture:** 复用现有 `recruitmentApi` 和 `RecruitmentRequestDetail`，新增项目作用域详情路由 `/projects/:projectId/recruitment/:requestId`。项目详情中的招聘面板只保留列表和提报入口，详情页通过 `projectId` 查询并提供返回项目招聘页的导航。

**Tech Stack:** React 19、TypeScript、Ant Design 6、Vite、Vitest。

**Spec:** 当前会话确认的“项目详情展示招聘提报，招聘提报详情展示招聘进度”方案。

## Global Constraints

- 管理端统一使用 React 19、TypeScript、Vite 和 Ant Design。
- 页面文案使用简短业务名称，项目详情中的模块名称使用“招聘提报”。
- 不增加后端字段或新的招聘业务模型，复用现有详情接口返回的事件、回写记录和权限能力。
- 保留全局“招聘 → 招聘提报”入口及其现有 `/recruitment-requests/:id` 路由行为。

### Task 1: 项目详情招聘提报列表

**Files:**
- Modify: `apps/web-admin/src/features/projects/ProjectRecruitmentPanel.tsx`
- Modify: `apps/web-admin/src/features/projects/detail/ProjectDetailOverview.tsx`
- Test: `apps/web-admin/src/features/projects/ProjectRecruitmentPanel.test.tsx`

- [x] 从项目详情招聘面板移除“历史记录”折叠区和抽屉详情。
- [x] 保留提报列表、岗位/状态筛选和“发起提报”入口。
- [x] 将编号和“查看”操作导航到 `/projects/${projectId}/recruitment/${requestId}`。
- [x] 新增 `navigate` 参数并覆盖跨项目重新加载与详情导航。

### Task 2: 项目作用域招聘提报详情路由

**Files:**
- Modify: `apps/web-admin/src/features/projects/BusinessPages.tsx`
- Modify: `apps/web-admin/src/app/AppRoutes.tsx`
- Modify: `apps/web-admin/src/app/breadcrumbs.ts`
- Test: `apps/web-admin/src/features/projects/ProjectRecruitmentPanel.test.tsx`

- [x] 在项目通用路由前匹配 `/projects/:projectId/recruitment/:requestId`。
- [x] 复用 `RecruitmentRequestDetail` 并传入 `projectId`，返回按钮回到 `/projects/:projectId`。
- [x] 将新路径纳入业务路由和面包屑，标明项目详情与招聘提报详情层级。

### Task 3: 招聘提报详情页进度视觉层级

**Files:**
- Modify: `apps/web-admin/src/features/recruitment/RecruitmentRequestDetail.tsx`
- Test: `apps/web-admin/src/features/recruitment/RecruitmentPage.test.tsx`

- [x] 在“招聘进度”页签顶部增加当前提报状态、需求人数、对接 HR 和最近提报时间的摘要。
- [x] 保留事件时间线作为招聘进度明细，保留“提报内容”“操作记录”和“回写记录”。
- [x] 为项目作用域详情使用明确的返回文案，不影响全局招聘详情的审批、重提、分配和重试操作。

### Task 4: 验证

- [x] 运行针对项目招聘、全局招聘详情、项目详情布局和面包屑的 Vitest 回归。
- [x] 运行 `corepack pnpm --filter @mmos/web-admin typecheck`。
- [x] 运行 `corepack pnpm --filter @mmos/web-admin lint`。
- [x] 运行 `corepack pnpm --filter @mmos/web-admin build` 和 `git diff --check`。
