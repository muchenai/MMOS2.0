# 项目主库详情高保真改造

## 后续调整：当前项目基础资料编辑（2026-10-09）

本节为用户后续确认的增量范围，覆盖下文初版“不增加数据库字段”的限制。

- 当前负责 PM 可以编辑自己项目的基础资料，PMO 可以编辑权限范围内全部项目。项目编号、客户、需求来源、父子关系不在本接口变更；PM 改派及状态变化仍使用专用操作。
- 编辑内容包含名称、业务类型、密级、起止日期、风险等级、终端、客户经理、项目标签、备注、管理文档、关键进展，以及 PA、QA 负责人、代理 PM、带教 PM。用途不再显示或接受修改，历史字段及申请快照保留。
- 四个人员字段为独立 HR 外键，可搜索在职内部人员，也可清空；已有人员离职不妨碍保留其关联并修改其他字段，但不能新增指定离职人员。
- 新增 `GET /api/v1/annotation-projects/projects/{project_id}/people-options`，按当前项目权限判断，不要求普通 PM 拥有全量人员维护权限。PATCH 保留版本冲突、业务审计和结束/作废项目不可编辑限制。
- 新增迁移 `annotation.0044_project_current_basics`。仅从关联申请快照的明确、有效人员 ID 回填，不按姓名匹配；申请快照不修改。新增资料由项目维护，不向原需求反向同步。
- 本地升级前已生成 `.data/backups/project_basics_before_0044_20261009.dump`，并验证归档目录可读。迁移回退删除新增列会丢失升级后填写的资料，不能将反向迁移当作无损回滚；恢复备份前需另存新增数据并明确维护窗口。

> 按用户确认的页面方案，在当前功能分支实施；不自动提交。测试先行，按组件逐项验收。

## 目标和边界

参考 `D:/tmp/本地平台/src/components/ProjectMasterPage.jsx` 的 ProjectDetail 和对应样式。
使用 React、TypeScript、Ant Design；保留 Django 生成契约、对象权限、旧深链和全部现有业务操作。
不增加数据库字段，不复制原型演示金额、人员或假状态，不恢复签单。
缺失字段明确“暂未接入”，空值“—”；财务分类由 `ProjectOut.can_view_finance` 控制。

## 实施顺序

- [x] 新增 `ProjectDetail.layout.test.tsx`，先验证分类、阶段导航、财务隐藏、动态按需加载失败。
- [x] `ProjectDetail.tsx` 保留请求、路由、编辑弹窗与权限，替换标题栏和摘要布局。
- [x] `detail/ProjectDetailFields.tsx` 管理字段分组和分类切换；使用 ProjectOut，不把历史申请字段冒充当前资料。
- [x] `detail/ProjectDetailOverview.tsx` 组合状态节点、分类、阶段入口、关联记录及原有配置。
- [x] `detail/ProjectRecentActivity.tsx` 在进入视口或用户点击后加载真实历史，403 时清空整个详情。
- [x] `detail/project-detail.css` 仅作用于详情，参照原型双列字段卡、淡紫摘要、连线节点，支持手机单列。
- [x] 运行定向测试和全量 lint/typecheck/Vitest/build；用隔离数据库 Playwright 验证导航、字段、权限与手机宽度并截图。

## 具体断言

```tsx
fireEvent.click(screen.getByRole('tab', { name: '产量与出勤', exact: true }));
expect(screen.getByText('内部产量')).toBeInTheDocument();
expect(screen.queryByRole('tab', { name: '成本与利润' })).not.toBeInTheDocument();
// 报价节点跳转 /quotations/42；不发任何写请求。
// 真实历史样本“样本通过”只在加载成功后显示，拒绝访问后页面及编辑副本清除。
```

验证命令：`pnpm --filter @mmos/web-admin test src/features/projects/ProjectDetail.layout.test.tsx src/app/Projects.test.tsx src/features/projects/ProjectStagePage.test.tsx`、`pnpm lint`、`pnpm typecheck`、`pnpm test:web`、`pnpm build:web`、`pnpm test:e2e:project project-detail-layout.spec.ts`。
不修改原库；E2E 使用现有 runner 的独立临时 PostgreSQL。

## 实施校正和验证记录

- 普通 PM 访问已承接需求详情时，既有 API 返回 404。因此两处来源入口统一导航项目历史并标记“需求快照”，PMO 仍查看当前需求；没有扩大权限。
- 保留概况 / 分期验收 / 开票与回款 / 变更记录路由，以保持现有业务功能和旧深链可用。
- 独立审查发现并修正配置折叠状态耦合、概况遗漏开票及回款状态；均先复现失败测试再修复。
- 原始布局回归先出现 3 项预期失败；新增修复测试先出现 2 项预期失败；来源权限导航先出现 1 项预期失败。
- 定向前端回归 3 文件、22 项通过。首轮全量 310 项通过、1 项旧测试等待超时，单独执行该测试通过；按钮等待上限由 5 秒调整为 10 秒，不更改业务断言。最终 `pnpm test:web` 全量 47 文件、313 项全部通过（312.42 秒）。
- ESLint、TypeScript、生产构建、OpenAPI/客户端一致性检查通过。构建仍有共享大包体积提示；未改依赖或契约。
- 隔离真实 Django/PostgreSQL 浏览器验收：详情布局、报价闭环、验收闭环合计 4 项通过；来源快照修正后详情单测流程再次通过。临时数据库已由 runner 删除并确认不存在。TOS/飞书生产连接不在此次验证范围。
- 1440px 桌面和 390px 手机截图存于忽略目录 `.data/project-detail-ui/`；手机无页面横向溢出，阶段节点可水平滚动。
- 本地 4175 返回 HTTP 200，页面包含 Vite 开发客户端；读取开发模块确认新版详情代码已加载。本次不自动提交推送，保留原有 `scratch/`。

## 2026-10-09 详情展示二次整理

- 范围：仅重排前端展示，不修改接口、数据库、权限或业务状态规则。保留全部分类、字段、操作和旧路由。
- 页面采用紧凑标题及状态、摘要、流程节点、分类资料、关联配置的层级；延续 MMOS 紫色主题。
- “全部”以双列资料分组展示；生命周期与长文本占整行；选中单个分类时卡片全宽，解决原有半宽留白。
- 人员使用统一人物标识；区分“未填写”“暂未接入”和“尚无验收批次”，不将未接入指标展示为零。
- 新增 `projectDetailGroups.tsx` 作为展示投影，集中保留字段及导航定义，不引入新的业务逻辑。
- 测试先复现缺失空值语义、单分类只有半宽两项问题，再实现布局修复。覆盖所有分类、财务权限、原有操作及响应式展示。
- 浏览器测试使用隔离 PostgreSQL 和真实 Django API，不修改本地业务数据；截图保存在忽略目录 `.data/project-detail-ui/`。
- 最终验证：`pnpm verify:frontend` 通过（ESLint、TypeScript、51 文件 / 337 项 Vitest、生产构建）；`pnpm test:e2e:project -- project-detail-layout.spec.ts` 通过（1 项，覆盖各分类全宽、编辑及权限导航、390px 无横向溢出）。独立静态评审无待修复项，`git diff --check` 通过。
- 非阻塞提示：JSDOM 有 CSS 解析和导航能力提示，生产构建仍提示共享包超过 500 kB；未屏蔽检查或修改测试断言绕过。

### 标题旁紧凑状态节点

- 按用户确认，将独立流程区域移入项目名称旁，保留阶段简称、全部状态色、权限判断及原有跳转；悬停和键盘聚焦显示完整状态，空间不足时换行。
- `ProjectCompactStages.tsx` 独立拥有原有历史读取及拒绝访问处理，只在概况显示；不新增接口请求类型，不改状态推导规则。
- 真实后端 Playwright 验证标题区位置、进度条高度、悬停说明、原有导航及390px无页面横向溢出，测试通过；ESLint、TypeScript和生产构建通过。

### 当前项目人员名单

- 分类更名为“基本信息”“项目人员”，分类内容无内层卡片。项目人员改为真实表格：员工编号、姓名、公司职位、项目岗位；一人一行，兼任岗位合并展示。
- 新增只读 `GET /api/v1/annotation-projects/projects/{project_id}/personnel`，通过既有项目访问范围服务校验。复用负责人明确人员关联以及当前有效 ProjectMember，不创建新主库、不修改数据库。
- 成员需 ACTIVE、加入时间已到、退出时间未到；关联借调申请必须 APPROVED。未批准申请不加入名单，借调结束以成员退出记录为准，不推测结束日期。
- 内部人员按 Person ID 合并，姓名和公司职位取当前人员主库；同名不同人不合并。外部成员按外部身份 ID 展示，无员工编号或公司职位时显示“—”。
- 客户经理仍是文本字段，没有可靠人员 ID，不按姓名匹配；原值保留在基本信息中。负责人未指定时不显示占位人员。
- 表格保持项目权限边界；接口失权清空详情；编辑后按项目版本重新加载人员。OpenAPI和TypeScript客户端同步生成。
