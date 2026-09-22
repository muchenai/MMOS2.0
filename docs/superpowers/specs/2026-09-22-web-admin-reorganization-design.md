# ERP 管理端页面整理与 MMOS 2.0 视觉迁移设计

## 1. 文档信息

- 文档状态：待用户评审
- 设计日期：2026-09-22
- 适用范围：`apps/web-admin`、`packages/ui`，以及为页面闭环补充的最小只读后端接口
- 技术基线：React 19、TypeScript 5.9、Vite 7、Ant Design 6、OpenAPI 生成客户端

## 2. 背景与现状

当前管理端已经接入真实登录、权限能力、项目、需求、客户、人员和身份关联接口，但页面导航与信息层级仍偏向工程验证版本。仓库中另有 7 个未跟踪的 MMOS 2.0 `.jsx` 页面：

- `AppShell.jsx`
- `OverviewPage.jsx`
- `RequirementsPage.jsx`
- `InitiationPage.jsx`
- `ProjectMasterPage.jsx`
- `TrialPage.jsx`
- `TodoPage.jsx`

这些文件提供了可参考的布局、信息密度和交互表达，但不能直接进入生产运行时，原因包括：

- 使用硬编码人员、角色、项目与经营数据；
- 使用 `localStorage` 作为业务数据源；
- 在前端模拟权限、审核和状态流转；
- 使用 JavaScript 而非项目规定的 TypeScript；
- 引用了当前未声明的 `lucide-react`、`dayjs` 等依赖；
- 包含报价、验收、开票等当前后端尚未建设的入口。

现有生产前端质量基线也存在明确缺口：TypeScript 在项目申请快照处有 2 个 `unknown` 类型错误，Vitest 有 4 个异步页面测试失败。重构必须先解决这些问题，不能用新页面掩盖旧回归。

## 3. 目标

本次整理要实现：

1. 将 MMOS 2.0 原型作为视觉参考归档，不作为生产逻辑来源。
2. 保留并强化现有真实登录、后端权限、数据范围和审计边界。
3. 将应用导航整理为适合项目经营人员使用的业务信息架构。
4. 使用 TypeScript、Ant Design 和 OpenAPI 生成客户端重新实现页面。
5. 页面只展示真实接口能够提供的数据，不创建伪造 KPI、演示角色或本地业务状态。
6. 控制文件职责与体积，避免重新生成单文件数百行的页面集合。
7. 恢复并保持 lint、typecheck、Vitest、build 和关键 Playwright 流程通过。

## 4. 非目标

本次不做：

- 不建设报价、验收、开票、回款和薪资页面；
- 不引入 React Router、Redux、TanStack Query 或新的前端状态框架；
- 不在前端复制后端权限规则或状态机；
- 不用 `localStorage` 保存业务事实；
- 不自行设计新的项目、试标或审批业务规则；
- 不以视觉重构为由修改已经确认的后端业务语义。

## 5. 方案比较与决策

### 方案 A：一次性替换全部页面

优点是视觉切换快；缺点是回归面大，难以区分视觉问题、权限问题和接口问题，不适合单人维护。

### 方案 B：按业务链路分阶段替换（采用）

先恢复质量基线并整理应用框架，再依次替换需求、申请、项目、试标和基础资料页面。每阶段保持可运行、可回滚和可验收。

### 方案 C：长期保留两套页面

可以降低短期迁移压力，但会产生双路由、双组件和双状态模型，维护成本最高，不采用。

## 6. 信息架构

正式导航按职责分组，条目是否可见由后端 `capabilities` 返回值决定。

### 工作台

- 工作台 `/`
- 我的待办 `/todos`

工作台首期只展示真实可计算的数据和快捷入口。没有可靠聚合接口的指标不展示数字，可使用“进入项目主库”“查看待审核申请”等操作入口替代。

### 项目中心

- 需求管理 `/requirements`：PMO 管理需求主数据。
- 可承接需求 `/available-requirements`：具备项目访问能力的人员查看和承接。
- 立项申请 `/applications`：PM 查看自己的申请，PMO 查看全部并审核。
- 项目主库 `/projects`：PM 查看自己负责的项目，PMO 查看全部项目。
- 试标管理 `/trials`：在后端提供数据范围正确的列表接口后开放。

### 基础资料

- 客户管理 `/customers`
- 人员维护 `/people`
- 身份关联 `/person-links`

### 账号与系统

- 我的账号 `/account`
- 安全审计 `/audit`
- 系统说明 `/system`

报价、验收和开票不显示灰色占位入口，避免让用户误以为功能已经可用。

## 7. 应用框架设计

### 7.1 路由

保留当前轻量 History API 路由，不新增路由依赖。将路径识别、权限条件和页面加载从 `App.tsx` 拆出：

```text
apps/web-admin/src/app/
├── App.tsx                 # 登录态入口
├── AuthenticatedApp.tsx    # 获取能力并组装应用框架
├── navigation.tsx          # 权限驱动的分组导航
├── router.tsx              # 路径匹配和页面选择
└── pages/                  # 账号、系统说明等应用级页面
```

路由模块只做匹配和组件选择，不包含业务请求或状态流转。未知路径和无权路径统一进入明确的 404/403 页面状态。

### 7.2 导航

`packages/ui` 的 `AppShell` 扩展为支持分组和二级条目，但仍接收已经完成权限过滤的导航模型。公共壳组件不调用业务接口，也不判断 PM、PMO 等业务角色。

桌面端使用可折叠深色侧栏，移动端使用抽屉导航。当前路径必须稳定映射到父级导航项，浏览器前进、后退与直接访问深层 URL 均需正确更新。

### 7.3 顶栏

顶栏包含当前模块面包屑、当前登录人和退出操作。待办数量只有在真实接口返回后显示，不使用固定角标。全局搜索首期不实现；原型中的搜索框不作为无效装饰保留。

## 8. 视觉系统

视觉方向是“克制、清晰的运营控制台”，保留原型的深蓝业务壳和紧凑数据表达，不复制其中过度装饰或虚构图表。

### 颜色

- `navy-900 #0f1b33`：主导航背景
- `blue-600 #2563eb`：主操作和选中状态
- `slate-950 #0f172a`：主要文字
- `slate-600 #475569`：辅助文字
- `surface #ffffff`：内容面
- `workspace #f6f8fb`：工作区背景
- `border #dbe3ee`：结构边界

成功、警告、错误继续使用 Ant Design 语义色，不用颜色单独传递状态。

### 字体与密度

继续使用 `Inter, PingFang SC, Microsoft YaHei, system-ui`。页面标题、列表标题、字段标签和表格正文形成四级层次。表格面向 ERP 高频浏览，保持中等紧凑密度；表单保持足够触控高度。

### 结构原则

- 页面标题区只承担标题、说明和主要动作；
- 筛选区与结果区明确分离；
- 状态统计只在数据完整且对当前数据范围有意义时出现；
- 详情页优先展示身份、状态、负责人和来源，再展示扩展资料与历史；
- 空状态说明下一步能做什么，错误状态说明如何重试；
- 动画仅用于抽屉、展开和操作反馈，并尊重 `prefers-reduced-motion`。

## 9. 页面与真实 API 映射

| 页面 | 真实数据来源 | 处理原则 |
| --- | --- | --- |
| 需求管理 | `/requirements`、`/requirements/{id}` | 列表、创建、编辑、提交校验均使用生成客户端 |
| 可承接需求 | `/requirements/available`、`/requirements/{id}/claim` | 承接动作保留幂等键和冲突提示 |
| 立项申请 | `/applications`、`/applications/{id}` 及 submit/withdraw/review | PM 与 PMO 的数据范围完全服从后端 |
| 项目主库 | `/projects`、`/projects/{id}`、history/reassign/void | 不在前端推导额外访问权限 |
| 试标详情 | `/projects/{id}/trial` 及 result/correction/retrospective | 只展示后端允许的动作和状态 |
| 客户管理 | `/customers` | 复用真实分页与编辑接口 |
| 人员维护 | `/api/v1/hr/people` | 只维护人员主库，不模拟账号 |
| 身份关联 | `/api/v1/iam/*` | 员工编号匹配和唯一性由后端校验 |

### 试标列表接口缺口

当前接口只能从单个项目读取试标，不能高效、正确地构建独立试标列表。需要在 `annotation` 模块增加最小只读列表接口：

```text
GET /api/v1/annotation-projects/trials
```

接口必须复用项目数据范围：PM 只返回自己负责项目的试标，PMO 返回全部；支持状态、关键字、分页筛选。它不新增业务状态或写操作。接口完成 OpenAPI 导出后，前端才开放 `/trials` 导航。

## 10. 前端模块结构

业务页面按业务对象拆分，不再把多类页面集中在 `BusinessPages.tsx`：

```text
apps/web-admin/src/features/projects/
├── api/
│   ├── client.ts
│   ├── projects.ts
│   ├── requirements.ts
│   ├── applications.ts
│   └── trials.ts
├── pages/
│   ├── requirements/
│   ├── applications/
│   ├── projects/
│   └── trials/
├── components/
│   ├── StatusTag.tsx
│   ├── ResourceState.tsx
│   └── RemoteSelect.tsx
└── model/
    ├── labels.ts
    └── snapshot.ts
```

页面文件负责组合，数据请求、字段定义、展示组件和 JSON 快照解析分别归入明确目录。单个文件达到约 250 行时应检查是否混入多个职责，但不为追求行数机械拆分。

客户、人员和身份关联后续可迁回各自业务 feature；本轮优先保证行为稳定，不做与视觉迁移无关的大规模搬迁。

## 11. 类型与数据边界

- 所有请求和响应类型来自 `@enterprise-erp/api-client`。
- OpenAPI 中的任意 JSON 字段在进入 UI 前必须通过类型守卫或解析函数收窄；禁止直接断言为具体对象。
- 不引入大量 `any`，不复制生成类型。
- 表单草稿只存在组件内存中；刷新页面后是否恢复由后端草稿记录决定。
- 401 清除前端登录态，403 清除当前敏感详情并显示无权访问，409 保留当前编辑内容并要求用户显式刷新。
- 页面按钮可按后端返回的 `can_*` 标志隐藏，但真正授权仍由后端执行。

## 12. 原型归档

原型移动到：

```text
docs/ui-reference/mmos-v2/
```

并增加说明文件，标注：

- 仅用于视觉和交互参考；
- 不作为业务规则、字段、权限或状态机依据；
- 其中的硬编码数据不得进入正式代码；
- 正式页面对应路径和迁移状态。

归档后 `apps/web-admin/src` 中只保留参与正式构建的 TypeScript 文件。

## 13. 实施阶段

### 阶段 1：质量基线与应用框架

- 归档原型；
- 修复 `ProjectHistory` 的快照类型收窄；
- 修复 4 个异步页面测试的真实根因；
- 拆分应用路由和导航配置；
- 升级公共 `AppShell` 和视觉 token。

### 阶段 2：需求与立项申请

- 重做需求列表、详情、创建和承接页面；
- 增加申请列表、详情、提交、撤回和 PMO 审核页面；
- 使用真实待办数据建立 `/todos`。

### 阶段 3：项目主库

- 重做项目列表与详情；
- 整合资料编辑、PM 改派、作废、状态历史和操作历史；
- 保证 PM/PMO 页面能力与后端数据范围一致。

### 阶段 4：试标管理

- 后端补充只读试标列表接口；
- 生成 OpenAPI 客户端；
- 完成试标列表、详情、结果、纠正和复盘页面。

### 阶段 5：基础资料与工作台收口

- 整理客户、人员和身份关联页面；
- 工作台接入真实待办和可可靠计算的数据；
- 补齐响应式、无障碍和关键 Playwright 流程。

## 14. 测试策略

### 单元与组件测试

- 路径匹配和父级导航选中；
- 能力变化对应的导航显隐；
- JSON 快照解析成功与失败；
- loading、empty、403、409 和网络错误；
- 表单提交、冲突保留和显式刷新；
- 试标动作只在后端允许时出现。

### 集成与端到端测试

- 飞书登录后的导航加载；
- PMO：需求创建、发布、申请审核、查看全部项目；
- PM：承接需求、填写申请、查看自己的项目和试标；
- PM 无法通过直接 URL 查看其他 PM 数据；
- 改派后原 PM 的详情立即失效；
- 移动端导航可打开、跳转和关闭。

每阶段至少执行：

```text
pnpm --filter @enterprise-erp/web-admin lint
pnpm --filter @enterprise-erp/web-admin typecheck
pnpm --filter @enterprise-erp/web-admin test
pnpm --filter @enterprise-erp/web-admin build
```

涉及公共 UI 时同步执行 `packages/ui` 的 lint 和 typecheck；涉及 API 时重新生成客户端并执行契约检查。

## 15. 验收标准

- `apps/web-admin/src` 不再包含未接入的 JavaScript 演示页面；
- 所有生产页面使用 TypeScript 和生成 API Client；
- 页面无硬编码人员、角色、业务记录和固定待办数量；
- 导航与按钮显隐依据后端能力，直接 URL 访问也受后端保护；
- 工作台不展示无法追溯来源的经营数字；
- 报价、验收和开票入口在功能实现前不可见；
- lint、typecheck、Vitest 和 build 全部通过；
- 关键 PMO/PM Playwright 流程通过；
- 页面在桌面与移动端均可完成核心操作。
