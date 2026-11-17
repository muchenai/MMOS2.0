# 项目详情招聘栏目开发方案

> 执行方式：使用 executing-plans 技能逐任务实施，默认在当前会话串行执行；本文件不授权提交、合并、推送或部署。

**Goal:** 在项目详情中增加与基本信息、项目人员、生命周期与风险同级的“招聘”，完成当前项目提报、记录查询及流程进度查看。

**Architecture:** 复用 HR RecruitmentRequest 作为统一招聘事实，项目页面仅承载项目上下文。HR 公开服务负责权限与业务校验，生成的 API Client 负责前端请求。项目栏目与全局招聘台账复用详情和操作组件。

**Tech Stack:** React 19、TypeScript、Ant Design、Django 5.2、Django Ninja、Django ORM；沿用现有 PostgreSQL、Celery 与飞书适配。

**Spec:** 本会话用户确认的位置：项目主库的项目详情内，与基本信息、项目人、生命周期与风险同级；本方案落实上一轮提报列表、项目锁定、详情抽屉和历史保留设计。

## 全局约束

- 本次只写开发方案，尚未实现或执行业务迁移。
- 开发时先核对 codex/develop 工作区状态；存在并行修改则使用独立 detached HEAD 工作树，不嵌套，不为需求创建命名分支。
- main 位于 D:/project/Intelligent Business Analysis Platform，由 4185 热加载使用；实施不得直接改其运行代码。
- 不新增业务模块、不另建招聘事实表、不复制审批流程，不引入 HiUI。
- 页面仅保留必要标题、标签、按钮与错误信息；按钮使用“发起提报”“提交”“查看”等短文案；空状态“暂无招聘提报”。
- 保留现有审批、重提、分配、改派、结束与飞书同步规则。同步成功不等于招聘完成，已结束不等于招满。
- 本次进度仅指现有业务流程；不增加面试、录用、到岗计数，不猜测其口径。

## 事实与缺口

已核对 main：ProjectDetailFields 用分类 Tabs 渲染项目栏目；ProjectDetailOverview 把旧 ProjectRecruitment 放在关联记录与配置中。RecruitmentPage 已有统一列表及详情，但详情未拆为可嵌入组件。RecruitmentRequestForm 的 projectId 仅设置初值，不锁定归属。招聘列表 API 当前没有 project_id 参数。

旧 ProjectRecruitment 查询 recruitment-demands，而全局招聘查询 RecruitmentRequest，二者不能假定已全部迁移；拆入口前必须检查历史覆盖。

## 页面与交互

1. “招聘”放在“项目人员”之后，与“生命周期与风险”同级；沿用横向分类导航。
2. 首次进入栏目才查询当前项目招聘数据；切换项目清除抽屉、分页、请求和表单上下文，避免旧响应覆盖新项目。
3. 栏目列表显示编号、岗位、需求人数、对接 HR、截止日期、状态、操作；支持状态和岗位关键词筛选，服务端分页。
4. 右上角“发起提报”打开现有表单容器，需求归属只读展示当前项目。提交成功刷新列表并打开该提报详情。
5. “查看”打开详情抽屉，顶部显示岗位、人数、HR、截止日期和状态。默认“招聘进度”，另有“提报内容”“操作记录”。关闭保留列表筛选与页码。
6. 时间线只使用真实事件时间和操作人，显示提交、通过或驳回、分配或改派、结束；不能为未发生节点补时间。驳回后显示“修改重提”。
7. 审批、分配、改派等操作沿用后端 capabilities；成功后刷新详情和项目列表，审批动作同时刷新待办。
8. 外部同步明细置于操作记录折叠区，业务状态与同步状态分别显示。

## Task 1：项目查询与提交上下文

**Files:**
- 修改 apps/erp-server/src/modules/hr/recruitment_api.py
- 修改 apps/erp-server/src/modules/hr/recruitment_schemas.py
- 修改 apps/erp-server/src/modules/hr/use_cases/recruitment_requests.py
- 必要时修改 apps/erp-server/src/modules/hr/services.py 的公开包装
- 测试 apps/erp-server/tests/test_recruitment_requests.py

**接口约定：**
- 列表 GET /api/v1/hr/recruitment-requests 新增可选 project_id 正整数查询参数；不传保持全局台账行为。
- options、detail 可增加同名可选 project_id 上下文参数：options 返回当前项目是否可提报；detail 校验请求单属于指定项目。
- RecruitmentSubmit 新增可选 context_project_id 正整数，项目栏目提交必须携带；继承该 DTO 的重提同样使用该上下文。全局入口不传保持兼容。
- 指定上下文时校验项目访问权限，form.ownership_type 必须为 PROJECT，ownership_id 必须等于 context_project_id。重提还必须与原记录 project_id 一致。
- 上下文参数不是授权凭证；项目可见范围、招聘记录可见范围与操作权限均须独立校验。删除上下文参数也不能绕过现有项目可选范围校验。

- [ ] 先增加跨项目隔离测试：创建 A、B 两个项目及各自招聘记录；查询 A 时 items 和 total 均不含 B。
- [ ] 增加非法参数、项目不可访问、项目可访问但招聘记录无权查看的测试。
- [ ] 增加上下文 A 携带归属 B、职能部门归属、对 B 记录重提的拒绝测试；断言记录及历史均未改变。
- [ ] 运行新增测试，确认缺失参数或校验导致失败。
- [ ] 在 _visible(actor) 的权限结果上施加 project_id 过滤；过滤必须早于自动结束扫描、计数、排序与分页，防止查看 A 时处理 B。
- [ ] 增加项目级提报能力输出，区分可查看历史和可新增；已不符合提报条件的项目仍可查看授权历史。
- [ ] 运行上述测试及现有招聘测试，验证全局创建、查询、驳回重提没有回归。

## Task 2：可复用详情及锁定项目表单

**Files:**
- 修改 apps/web-admin/src/features/recruitment/RecruitmentPage.tsx
- 新建 apps/web-admin/src/features/recruitment/RecruitmentRequestDetail.tsx
- 修改 apps/web-admin/src/features/recruitment/RecruitmentEntry.tsx
- 修改 apps/web-admin/src/features/recruitment/RecruitmentRequestForm.tsx
- 修改 apps/web-admin/src/features/recruitment/api.ts
- 扩展相应 RecruitmentEntry、RecruitmentRequestForm、RecruitmentEditor 测试

**组件约定：**
- RecruitmentRequestDetail 接收 requestId、可选 projectId、onChanged；只负责内容与动作，全局页面和项目抽屉分别提供外层容器。
- RecruitmentEntry 增加 onSaved 回调；projectId 存在时使用项目上下文，成功后通知栏目刷新。
- RecruitmentRequestForm 增加 lockedProject 上下文；归属显示只读项目名称，提交归属由上下文显式构造，不依赖禁用控件值。

- [ ] 增加项目固定归属、全局仍可选择、成功回调及重复提交幂等回归测试。
- [ ] 抽取现有详情与分配对话框的共用逻辑，保留版本、幂等键和操作权限检查。
- [ ] 将详情整理为招聘进度、提报内容、操作记录；抽屉内不渲染全局“返回列表”。
- [ ] 接入项目上下文查询、创建及重提。关闭抽屉不刷新整个项目详情，避免丢失栏目选择。
- [ ] 测试审批或改派冲突时展示服务端错误，刷新后重试；失败不能先改为成功状态。

## Task 3：项目同级栏目接入

**Files:**
- 修改 apps/web-admin/src/features/projects/detail/projectDetailGroups.tsx
- 修改 apps/web-admin/src/features/projects/detail/ProjectDetailFields.tsx
- 修改 apps/web-admin/src/features/projects/detail/ProjectDetailOverview.tsx
- 新建 apps/web-admin/src/features/projects/ProjectRecruitmentPanel.tsx
- 扩展 apps/web-admin/src/features/projects/ProjectDetail.layout.test.tsx
- 新建 apps/web-admin/src/features/projects/ProjectRecruitmentPanel.test.tsx

**组件约定：** ProjectRecruitmentPanel 接收 projectId、projectName、onDenied。内部管理当前项目列表、筛选、分页和详情抽屉；API 查询显式带 project_id。

- [ ] 增加同级栏目位置测试，确保不是一级侧边菜单或关联配置下的折叠项。
- [ ] 增加延迟加载测试：未进入招聘前不请求招聘列表；进入后只查询当前项目。
- [ ] 接入招聘分类和 categoryContent，沿用既有首次挂载机制；权限变化后清除不可访问内容。
- [ ] 实现项目列表、提报回调和详情抽屉；页码、筛选及空状态正确处理。
- [ ] 测试切换 A 到 B 后 A 的迟到响应不污染 B，抽屉不能保留 A 的记录。
- [ ] 无提交权限隐藏“发起提报”；无查看权限不能因项目可见而显示招聘数据。保留只提报能力的合法使用路径，避免 options 可用但 list 拒绝导致整个提报入口消失。

## Task 4：旧入口与历史兼容

**Files:**
- 修改 apps/web-admin/src/features/projects/detail/ProjectDetailOverview.tsx
- 核对 apps/web-admin/src/features/projects/ProjectRecruitment.tsx 及引用
- 核对 apps/erp-server/tests/test_recruitment_import.py
- 核对 docs/recruitment-request-rollout.md

- [ ] 只读核对旧 recruitment-demands 与统一请求的映射及外部记录 ID，形成数量和未匹配清单，不输出敏感人员资料。
- [ ] 已完整覆盖时移除旧执行招聘表单与重复列表入口；未覆盖时在新招聘栏目保留“历史记录”只读入口，迁移前不丢失访问路径。
- [ ] 不自动按名称合并旧记录、不补造历史审批、不重新向飞书创建记录。
- [ ] 保留全局招聘列表及既有详情链接；试标入口不在本次移除范围。
- [ ] 清理确认无引用的前端旧组件；不删除历史数据库表、记录或兼容接口。

## Task 5：契约、验证与交付

- [ ] 执行 pnpm api-client:generate，更新 contracts/openapi 和 packages/api-client；执行 pnpm contracts:check。
- [ ] 执行 pnpm verify:static、pnpm typecheck、pnpm test:web、pnpm build:web。
- [ ] 后端执行锁定环境 Ruff 检查、招聘专项 pytest、python manage.py check、python manage.py makemigrations --check --dry-run；复用仓库测试数据库预检，不指向业务库。
- [ ] Playwright 验证：项目详情进入招聘、发起并绑定项目、提交后查看详情、审批分配后刷新、关闭抽屉返回原列表。
- [ ] Playwright 或接口测试覆盖越权、跨项目 ID、驳回重提及历史只读路径；模拟飞书外部副作用，不真实发送招聘需求。
- [ ] 更新交付记录，区分局部测试、本地全量检查及指定提交远端 CI；未运行不报通过。
- [ ] 用户明确授权后再提交、集成 main 和更新服务，各步骤分别执行；默认不推送或部署。

## 验收标准

1. 项目详情可见同级“招聘”，无需进入关联记录与配置。
2. 当前项目列表及 total 不出现其他项目记录。
3. 从栏目提交的请求正确绑定当前项目，篡改归属被后端拒绝。
4. 详情展示真实审批与分配时间线；已结束显示原因，不误标为招满。
5. 操作权限与原流程一致，项目访问权限不会扩大招聘可见范围。
6. 提交、审批、改派、重提后列表与详情一致，关闭抽屉保留筛选。
7. 历史招聘数据仍可查看，全局台账和旧详情链接可用。
8. 不增加数据库业务字段或执行数据迁移；若历史核对发现需迁移，形成独立核对清单后处理。

## 自检

已覆盖栏目位置、项目锁定、服务端分页筛选、详情复用、权限交集、真实进度、历史兼容及验证门禁。业务状态与外部同步分开；实际招聘成果统计不属于此次范围。方案尚未实施，本文不代表任何测试已通过。

## 实施结果（2026-11-12）

已在独立 project-recruitment-tab 工作树实现并完成专项验收。详见 ../../project-recruitment-tab-verification.md。历史数据采用只读兼容入口，未访问或迁移业务库；全量前端检查因已确认的结算基线失败停止，不能标为全量通过。未提交、合并或部署。
