# NexERP 全页面视觉推广清单

基线：`f50975f`，隔离分支 `codex/pearl-blue-ui`。方向为已批准的珍珠白、冰蓝光晕、白蓝表面与 `#244ECF → #087BA6` 选中菜单；字体、字段、业务操作、权限、路由和状态语义不变。

## 路由与真实组件盘点（实施前完成）

下表保留视觉推广当时的页面清单。项目出勤旧书签现会转到 PM 月表，现行入口和详情路径请参阅 [PM 月度出勤](attendance-pm-month.md)。

来源为 `app/AppRoutes.tsx`、`features/projects/BusinessPages.tsx`、`requirementSections.ts`、`hr/approvalSections.ts`、`projectStages.ts`、`quotations/QuotationPage.tsx`、`todos/TodoPage.tsx`、`output/OutputPage.tsx`、`attendance/AttendancePage.tsx`。以下路径相对应用根；`:id` 等为原有参数。相同模板的功能分支仍逐项列出。

| 模块 | 路径/状态 | 实际组件/内部功能 | 共享视觉覆盖 | 本批浏览器证据 |
| --- | --- | --- | --- | --- |
| 登录 | 未认证（任意路径） | FeishuLoginPage，加载/SSO开放/未开放/错误/重试 | login-page/card、全局变量 | SSO开放/重试，1440/390/320；其他状态继承未访问 |
| 工作台 | `/` | WorkspacePage，模块筛选及建设状态 | EntityListPage、FilterPanel、Table | 继承，未访问 |
| 账号 | `/account` | AccountPage，身份描述列表 | ObjectDetailPage、Descriptions | 继承，未访问 |
| 设置 | `/settings` | PersonalSettingsPage，原有空态 | ObjectDetailPage | 继承，未访问 |
| 系统 | `/system` | SystemPage、SystemBoundaryTable | ObjectDetailPage、Table | 继承，未访问 |
| 需求 | `/requirements` | RequirementsList 全部 | EntityListPage、统计/筛选/表格 | 继承，未访问 |
| 需求 | `/requirements/available` | 可承接，固定 AVAILABLE | 同上 | 继承，未访问 |
| 需求 | `/requirements/applying` | 承接中，固定 CLAIMING | 同上 | 继承，未访问 |
| 需求 | `/requirements/claimed` | 已承接，固定 CLAIMED | 同上 | 继承，未访问 |
| 需求 | `/requirements/offline` | 已下架，固定 OFFLINE | 同上，保留警告语义 | 继承，未访问 |
| 需求 | `/requirements/new` | RequirementCreate/RequirementForm，原文识别、全部字段、创建动作 | source/fields/actions 主表面 | rollout五宽度；原文识别/空原文校验/输入；原阅读布局回归通过 |
| 需求 | `/requirements/:id` | RequirementDetail/Overview，阅读、编辑、下架弹窗、承接/PMO立项 | focus/content、原表单、Modal | 原阅读布局回归通过，1440/390；未执行提交/下架 |
| 立项 | `/applications` | ApplicationList，阶段切换、草稿/审核/子项目入口 | commercial、统计/表格 | 继承，未访问 |
| 立项 | `/applications/:id` | ApplicationDetail，编辑/选择方式/提交/撤回/改派PM | application-summary/detail-form、Descriptions | 继承，未访问 |
| 子项目 | `/applications/subprojects/new` | SubprojectCreate，选择主项目 | ObjectDetailPage、表单/继承资料 | 继承，未访问 |
| 子项目 | `/applications/subprojects/new/parent/:id` | SubprojectCreate，预选主项目 | 同上 | 继承，未访问 |
| 子项目 | `/applications/pmo/subprojects/new` | SubprojectCreate，PMO入口 | 同上 | 继承，未访问 |
| 项目 | `/projects` | ProjectList，搜索/筛选/列配置/阶段/分页 | 公共列表表面；保留项目布局 | 样板/阅读回归通过；1366/1440/390/320、减少动态效果 |
| 项目 | `/projects/new` | LEGACY ProjectCreate；GRANULAR 原指引页 | ObjectDetailPage、原表单 | 继承，未访问 |
| 项目 | `/projects/:id` | ProjectDetail/Overview，分类资料/人员/产出配置/关联资源/编辑弹窗 | pd-hero/details/process/config | 原样板导航及375px紧凑阶段回归通过；深层配置未访问 |
| 项目 | `/projects/:id/signing` | Overview 客户标识与签单分类 | pd-details、签单字段 | 继承，未访问 |
| 项目 | `/projects/:id/history` | ProjectHistoryPanel，状态记录 | Table/Descriptions | 继承，未访问 |
| 项目 | `/projects/:id/acceptances` | ProjectAcceptances，验收列表/详情/发起 | commercial/Table/Modal | 继承，未访问 |
| 项目 | `/projects/:id/finance` | ProjectFinance，结算汇总/开票/收款/应收及报价 | Table/Descriptions/Card | 继承，未访问 |
| 项目阶段 | `/projects/:id/stages` | ProjectDetail，概览映射 | pd 主表面 | 继承，未访问 |
| 项目阶段 | `/projects/:id/stages/initiation` | 状态记录映射 | Table/Descriptions | 继承，未访问 |
| 项目阶段 | `/projects/:id/stages/trial` | 原概览映射；可访问试标从真实阶段链接进入 | pd 主表面 | 继承，未访问 |
| 项目阶段 | `/projects/:id/stages/quotation` | 原概览映射 | pd 主表面 | 继承，未访问 |
| 项目阶段 | `/projects/:id/stages/execution` | 原概览映射/执行计划与人员操作 | pd 主表面、表单弹窗 | 继承，未访问 |
| 项目阶段 | `/projects/:id/stages/acceptance` | 验收映射 | commercial/Table | 继承，未访问 |
| 项目阶段 | `/projects/:id/stages/settlement` | 财务映射 | Table/Descriptions | 继承，未访问 |
| 项目阶段 | `/projects/:id/stages/closure` | 原概览映射 | pd 主表面 | 继承，未访问 |
| 试标 | `/trials` | TrialsList，四项真实统计/状态筛选/结果操作 | commercial/FilterPanel/Table | rollout五宽度；真实状态选择，未执行结果写入 |
| 试标 | `/trials/:id` | TrialDetail/Overview，结果修订/复盘/人员推荐借调招聘弹窗 | stage-detail、Modal、Descriptions | 原试标阅读布局回归通过；推荐借调招聘未访问 |
| 报价 | `/quotations` | QuotationList，全部/待报价/待审核/结果 | CommercialWorkbench | 继承，未访问 |
| 报价 | `/quotations/:id` | QuotationDetailPage，资料/签单/历史 | commercial/quotation-detail | 原详情分组/事件/历史/来源布局回归通过 |
| 报价 | `/quotations/:id/edit` | QuotationEntryPage/Form，提交原字段 | commercial/表单 | 继承，未访问 |
| 报价 | `/quotations/:id/amend` | QuotationAmendmentPage，修改申请/原因/金额 | commercial/表单 | 继承，未访问 |
| 报价 | `/quotations/:id/amendments/:amendmentId` | QuotationAmendmentReview，前后比较/审核 | ReviewWorkspace/比较表 | 继承，未访问 |
| 报价 | `/quotations/:id/adjustments` | QuotationAdjustmentPage，资金处理/签单关联 | commercial/Modal/Table | 继承，未访问 |
| 报价 | `/quotations/:id/history/:quoteId` | QuotationHistoryPage，历史快照 | commercial/Descriptions/Table | 继承，未访问 |
| 产出出勤 | `/output-attendance` | OutputAttendancePage，按权限选择产出或出勤 | oa 标题/Tabs | pearl-blue 六宽度及选择项目浮层回归通过；出勤页未访问 |
| 产出 | `/outputs` | OutputPage Workspace，筛选/日期/采集/来源配置 | oa-work-card/toolbar/Table | 从统一入口实际渲染同组件；独立URL/采集/来源配置未访问 |
| 产出 | `/outputs/projects/:id` | OutputProjectDetail，项目明细/映射/任务 | ObjectDetailPage、Card/Table/Drawer | 继承，未访问 |
| 产出 | `/outputs/projects/:id/people/:personKey` | OutputPersonDetail，人员明细/补采 | ObjectDetailPage、Table/Modal | 继承，未访问 |
| 产出 | `/outputs/jobs/:id` | OutputJobDetail，任务状态/失败明细 | ObjectDetailPage、Table | 继承，未访问 |
| 出勤 | `/attendance` | AttendanceWorkspace，待办/项目/月度/日期/提报 | common/attendance 布局 | 继承，未访问 |
| 出勤 | `/attendance/submissions/:id` | AttendanceDetail，提报详情/审核/修订 | ObjectDetailPage、Table/Modal | 继承，未访问 |
| 出勤 | `/attendance/projects` | AttendanceList 项目选择/工作区 | ObjectDetailPage、Table/Modal | 继承，未访问 |
| 出勤 | `/attendance/projects/:id` | AttendanceList 指定项目 | 同上 | 继承，未访问 |
| 出勤 | `/attendance/projects/month/:yyyy-mm` | AttendanceList 月份（原正则允许） | 同上 | 继承，未访问 |
| 出勤 | `/attendance/projects/:id/month/:yyyy-mm` | AttendanceList 项目月份 | 同上 | 继承，未访问 |
| 验收 | `/acceptances` | AcceptancePage，筛选/创建项目选择/详情（本地状态） | CommercialWorkbench/Modal | 继承，未访问 |
| 开票 | `/invoices` | InvoiceLedger，开票事项/真实发票，录入/展开/冲销 | EntityListPage/Table/Descriptions/Modal | rollout五宽度、台账搜索及项目筛选翻页按钮窄屏可见；录入/冲销未访问 |
| 回款 | `/receipts` | ReceiptLedger，收款与预收款/应收与逾期/核销/冲销 | EntityListPage/Table/Descriptions/Modal | 继承，未访问 |
| 客户 | `/customers`、`/finance/customers` | MasterDataPage customers，新建/编辑 | EntityListPage/Table/Modal | finance/customers 六宽度、新建弹窗/键盘回归通过；customers别名未访问 |
| 人员 | `/people` | MasterDataPage people，状态/任职/身份预览入口 | EntityListPage/Table/Modal | rollout五宽度+pearl-blue六宽度，搜索与320px标题按钮换行 |
| 人员 | `/people?identity_links=1` | 同列表身份关联预览/批次/应用确认 | person-links、Drawer/Modal | 继承，未访问 |
| 人员 | `/people/:id` | PersonDetailPage，档案/当前任职/历史/关联审批/异动/身份 | ObjectDetailPage/Descriptions/Table | 继承，未访问 |
| 人事审批 | `/hr-approvals`、`/hr-approvals/onboarding` | ApprovalSectionPage，原入职空态 | EntityListPage | 继承，未访问 |
| 人事审批 | `/hr-approvals/probation` | 转正 ApprovalListPage，统计/日期/筛选 | commercial/Table | 继承，未访问 |
| 人事审批 | `/hr-approvals/transfer` | 调岗 ApprovalListPage | 同上 | pearl-blue六宽度及日期浮层回归通过 |
| 人事审批 | `/hr-approvals/resignation` | 离职 ApprovalListPage | 同上 | 继承，未访问 |
| 人事审批 | `/hr-approvals/:instanceCode` | ApprovalDetailPage，元数据/快照/执行与重试 | ObjectDetailPage/Descriptions/Table | 继承，未访问 |
| 人事异动 | `/personnel-changes` | PersonnelChangesPage，类型/状态/日期/执行/处理 | EntityListPage/Table/Modal | 继承，未访问 |
| 人事异动 | `/personnel-changes/:id` | PersonnelChangeDetailPage，证据/有效任职/重试 | ObjectDetailPage/Descriptions/Table | 继承，未访问 |
| 组织 | `/organization` | OrganizationPage，部门树/部门/职位/编辑层级启停弹窗 | EntityListPage/Table/Tree/Modal | 继承，未访问 |
| 同步 | `/directory-sync` | SyncCenterPage，目录预览/批次详情/差异表/映射/账号独立确认/审批配置/执行映射 | EntityListPage/FilterPanel/Table/Descriptions/Modal | rollout五宽度+pearl-blue六宽度，账号标签/无配置空态；批次详情等未访问 |
| 权限 | `/permissions` | PermissionManagementPage，角色/授权/人员查询/目录/变更记录/删除归档；新建编辑/撤销/详情弹窗 | EntityListPage/Table/Descriptions/Modal | rollout五宽度+pearl-blue六宽度，新建角色弹窗/取消；其他标签继承未访问 |
| 审计 | `/audit` | SecurityEventsPage，范围/筛选/安全事件 | EntityListPage/FilterPanel/Table | pearl-blue六宽度通过，合成安全事件可读 |
| 待办 | `/todos` | TodoList，待办审核/项目通知/产出通知/采集任务标签 | EntityListPage/Table | 继承，未访问 |
| 待办 | `/todos/:id` 立项 | TodoDetail，普通立项/子项目（含报价）/只读已处理 | ReviewWorkspace | 普通立项rollout五宽度、退回原因校验；已处理只读回归；子项目未访问 |
| 待办 | `/todos/:id` 报价 | TodoDetail，报价/签单五字段/上传/通过退回 | ReviewWorkspace | 普通/签单阅读及校验回归，1366/1440/390/320通过 |
| 待办 | `/todos/:id` 报价修改 | AmendmentDecision/Comparison | ReviewWorkspace | 继承，未访问 |
| 待办 | `/todos/:id` 验收 | AcceptanceTodo，期间调整/通过退回 | ReviewWorkspace | 原期间校验与阅读布局回归通过 |
| 待办 | `/todos/:id` 出勤 | AttendanceTodo | common/Card/Table | 继承，未访问 |
| 待办 | `/todos/:id` 补采 | OutputBackfillTodo | ObjectDetailPage/Descriptions/表单 | 继承，未访问 |
| 项目配置 | `/project-group-settings` | ProjectGroupSettings，项目群配置/预检/结果 | 标题/Card/Descriptions/Table | 继承，未访问 |
| 通用状态 | 原加载/空/错误/无权限 | PageState/ResourceState/RequirementsListLoading | 同源外壳；语义提示保留 | 继承，未穷举 |

## 样式与内联展示盘点

全部 18 个 CSS 已扫描。公共：`packages/ui/src/styles.css`、`theme/foundation.css`、`theme/atmosphere.css`、`theme/status-colors.css`、`forms/date-inputs.css`、`data/StageProgress.css`、`data/identity-rows.css`、`pages/commercial.css`、`pages/review-workspace.css`。模块：`app/styles.css`、`features/projects/project-list.css`、`projects/application-detail.css`、`projects/detail/project-detail.css`、`quotations/quotations.css`、`output-attendance/workspace.css`、`attendance/attendance.css`、`person-links/person-links.css`、`project-groups/project-groups.css`。

`palette.ts` 是颜色/光带/表面/边界/阴影唯一事实源，`ThemeVariables.tsx` 发到 `:root`，`tokens.ts` 提供 Ant Design token。语义色、阶段、身份行及日期浮层保留原规则，继承新公共表面；模块只保留结构、密度和必要差异。项目试点标题与表格、报价试点阅读区已合并到公共层。

扫描所有非测试 TSX 的 `style=`：目前以控件宽度、间距、文本换行、隐藏原生文件输入和弹窗最大宽度为主，无独立硬编码装饰色；验收必填证据使用已有 `--status-red-text`。保留这些布局/可访问性/状态值，避免风格推广改变逻辑。文件清单：

- app：AuthenticatedApp；auth：FeishuLoginPage；shared：ControlledFileUpload。
- attendance：AttendanceRowEditor、AttendanceWorkspace、AttendanceSubmit、AttendancePage、AttendanceTodo、AttendanceDetail。
- output：OutputDetail、OutputFacts、OutputPage、OutputSourceForm、OutputSyncForm、OutputTasks。
- organization-sync：AccountConfirmation、SyncCenterPage。
- permissions：AuthorizationBindings、AuthorizationHistory、PermissionDeleteDialog、PermissionEditor、PermissionGroups、PermissionManagementPage、PersonSelect。
- hr：ApprovalExecutionMappings、ApprovalExecutionSettings、ApprovalListPage、PersonnelChangeDetailPage、PersonnelChangesPage。
- quotations：QuotationAdjustmentPanel、QuotationAmendmentPage、QuotationPage、QuotationForm。
- settlement：AcceptanceDetailPage、AcceptanceFormFields、AcceptancePage、AcceptanceV2、BillingRequests、FinanceEditor、FinanceLedgers、ProjectAcceptances、SourceSelect、ProjectSelect。
- projects：ApplicationRequirementPicker、AssignmentButton、Fields、MasterDataPage、PmoApplicationPicker、ProjectRecruitment、PmoPmSelect、ProjectList、ProjectOutputConfig、ProjectStageContent、RemoteMultiSelect、RemoteSelect、RequirementListLoading、RequirementsPage、RequirementsList、TrialActions、TrialsPage。
- todos：OutputBackfillTodo、ProjectNotifications。

## 验证边界

Task 1 以真实 React 页面 + 明确合成 HTTP 做视觉/布局/表单交互验证；不会把固定样本筛选声称为后端业务筛选验收。深层未访问状态以上明确标注。Task 1 未改预览夹具或配置；Task 2 的独立预览扩展和新增覆盖见下表。

本批专属截图：`scratch/nexerp-rollout/task1`，38张。`trials/requirement/people/todo/finance/permissions/sync` 各1440、1366、720、390、320；登录1440/390/320。720 CSS px 为1440桌面200%缩放的等效重排宽度，并非操作浏览器原生缩放。每个新增业务页还实际启用减少动态效果并确认顶栏动画关闭。既有样板截图在 `scratch/nexerp-samples/task1`，原布局测试截图在 Playwright `test-results/smoke`。

人工查看了试标1440、需求1440/390、人员320、普通待办1366/320、财务320、权限1440、同步320、登录390。财务截图初查发现项目候选翻页控件超出390/320可见区域，已新增坐标回归先失败再修复；最终 `finance-320.png` 显示项目选择及上一页/下一页均在卡片内换行，表格仍独立横向滚动。

## Task 1 定向验证结果

- RED：新增8项真实页面用例，主表面 `background-image: none` 全部预期失败（最初3项定位器问题已修正，再完整观察8项预期失败）。
- GREEN：新增8项 + 原样板/pearl-blue/阅读布局7份规格合计39项通过；最终运行命令见本批报告。
- 定向 Vitest：11文件251项通过，覆盖主题/外壳/需求/立项/试标/报价/财务/HR/权限/同步/待办；追加原 ProjectSelect 2项通过，共12文件253项。
- `pnpm verify:static`：通过（共享Ruff检查范围 + ESLint）；`pnpm typecheck`：通过。未改静态检查工具，未运行工具自测。
- 既有非阻断输出：Node FORCE_COLOR/NO_COLOR 提示；AppShell单元测试的 JSDOM `Not implemented: navigation to another Document`。
- Task 1 当时未执行全量前端、生产构建、完整smoke或后端验证；最终门禁另行记录。本节是本地定向验证，不是远端CI或真实业务闭环验收。

## 独立预览覆盖（2026-10-21）

仅在隔离工作区执行专用 Vite 配置，打开 [试标管理](http://127.0.0.1:4186/trials) 或任意下列路径。左侧使用真实生产导航组件及预览专属合成管理员能力，未改生产权限判断。所有主导航落地页均经实际点击验证标题和数据/空态，浏览器无请求拦截。

| 主导航 | 支持的精确页面路径 | 固定样本或原空态 |
| --- | --- | --- |
| 工作台、账号与系统 | `/`、`/account`、`/system`、`/settings` | 原建设进度、合成会话、原系统边界、原个人设置空态 |
| 项目中心 | `/requirements`、`/projects`、`/applications`、`/trials`、`/quotations` | 合成需求 #31、原五项目、合成立项 #9、试标 #14（项目 #12）、报价 #21（项目 #12） |
| 项目管理 | `/output-attendance`、`/acceptances`、`/project-group-settings` | 合成未配置产出项目、验收空表、已验证同步配置原空态 |
| 财务 | `/finance/customers`、`/invoices`、`/receipts` | 合成客户、`SYNTH-INV-002`、`SYNTH-RCP-003`；其余财务标签为空表 |
| 人事管理 | `/people`、`/hr-approvals/onboarding`、`/hr-approvals/probation`、`/hr-approvals/transfer`、`/hr-approvals/resignation`、`/personnel-changes`、`/directory-sync` | 合成人员、原入职空态、转正/调岗/离职/异动空表、原同步未配置说明 |
| 组织管理 | `/organization` | 合成数据部、合成标注员 |
| 系统管理 | `/audit`、`/permissions` | 合成安全事件、空授权状态与原角色配置入口 |
| 顶栏待办 | `/todos`、`/todos/5`、`/todos/6` | 原报价审核普通/需签单样本，拒绝写入 |
| 代表性详情与编辑 | `/requirements/31`、`/applications/9`、`/projects/12`、`/trials/12`、`/quotations/12` | 实际标题及内容；需求详情的“编辑需求/取消编辑”可操作 |

`/customers`、`/hr-approvals` 为原路由别名/默认分区，继承对应页面；未追加专门浏览器用例。其余参数化详情、项目阶段、组织编辑/同步批次/人员异动执行等深层业务不在本次预览支持范围，未知 API 继续 JSON 404。没有模拟业务状态机。所有 API 非 GET（含审核、上传、退出、OPTIONS、HEAD）均 405；查询参数只返回固定样本，不代表真实筛选、翻页、后端授权或业务写入验收。

夹具拆分到 `tests/e2e/fixtures/preview/`，复用 Task 1 精确样本及现有 DTO，单文件均少于 250 行。普通 Vite 入口、生产路由/样式、API 契约和客户端生成文件未变。`envDir:false`、loopback、无代理、无 Cookie、`no-store` 和写入拒绝边界保留。

Task 2 本地定向验证：真实 HTTP 18 项、专用浏览器 35 项通过；新增规格最终以 1440×900 重跑 31 项。严格类型检查覆盖独立预览配置、HTTP 测试及新增浏览器规格，定向 ESLint 通过。截图 `scratch/nexerp-rollout/task2/{试标管理,组织与职位维护,收款台账}-1440.png` 来自真实预览 HTTP，已人工查看试标桌面图；不是全站逐页视觉截图验收。旧浏览器规格另外覆盖 320/390px 的提示条及原样板。

首次实际 HTTP 和无拦截浏览器均复现 `/trials` 404 后补齐为 GREEN。测试期间发现的缺失立项候选接口已明确补齐，页面文案断言按真实组件空态校正；未为测试改动业务组件。完整前端、构建隔离扫描、真实后端 smoke 由主任务统一执行，本节不替代最终门禁或远端 CI 结果。启动/复验命令及服务边界见 [样板运行手册](nexerp-visual-samples.md)。

## 最终验收与交付（2026-10-21）

运行时代码与测试验收版本：`bc7e397`；其后只补本文档和计划完成标记。代码已分批提交到 `codex/pearl-blue-ui`，未推送、合并或部署到原4175服务。

| 检查 | 最终结果 |
| --- | --- |
| `pnpm verify:frontend` | 退出0；ESLint、TypeScript、94文件1025项Vitest及普通生产构建通过 |
| 完整默认 Playwright smoke | 78/78通过，1.6分钟；需要真实HTTP的匿名/CSRF/回调用例连接本任务隔离后端，其余按原测试夹具 |
| 专用预览 Playwright | 最终后台服务上35/35通过，31.4秒；无API请求拦截 |
| 构建产物隔离扫描 | `dist`未包含视觉样板提示、SYNTH样本标识或预览响应表标识 |
| 独立代码复核 | Task1、Task2及全分支通过；两份测试修正另做限定复核通过 |
| 业务边界检查 | 后端、契约、API客户端、依赖配置均无差异；未运行后端全量Pytest、真实飞书/TOS或所有业务闭环 |

首次完整验证暴露的失败及处理均保留证据：

- Smoke旧断言要求内容区纯色；新设计为透明内容区叠加装饰渐变。`ef39b46`改为验证透明层、外壳纯色回退和不可交互装饰层，全部导航/退出断言保留，完整78项复测通过。
- Attendance测试按完整对象比较菜单，新增装饰图标导致失败；`bc7e397`精确比较业务`key/label`列表，原权限和面包屑断言保留。
- Subproject预填测试在完整运行时仍处于加载态，孤立运行通过；同一提交通过受控继承响应和异步`act`显式验证加载到预填，不增加超时/重试，不修改生产逻辑。两文件52项及随后完整1025项通过。

最终完整Vitest耗时364.40秒。现有JSDOM修饰键导航提示和835.10kB主chunk警告保留，不是远端CI通过声明。日志在本地`scratch/nexerp-rollout/{frontend-confirmed,smoke-confirmed,preview-confirmed}.log`。

主任务在内置浏览器确认人员主库与试标列表实际加载，并保留试标预览页。当前预览由独立隐藏后台进程运行，PID36956，日志为`scratch/nexerp-rollout/preview.{stdout,stderr}.log`；仍只监听127.0.0.1:4186。此前子任务会话进程随会话结束退出，因此已替换为独立进程并重跑全部35项预览检查。原4175/8080进程未重启；两个带本任务标签的临时PostgreSQL/Redis容器及其测试数据已清理，业务数据库未动。

### 本次执行取舍

1. 沿用用户已确认方向直接推广，不再重复设计审批；后续视觉意见可能需要局部返工。
2. 继续隔离分支，不吸收主目录同期改动；以后合并时仍需检查集成差异。
3. 预览覆盖所有主导航和代表性详情，不模拟完整后端；未支持的深层状态仍需真实环境验收。
4. 首轮全量失败后追加一次完整前端复测，确保最终有全绿证据；代价是增加一轮测试耗时。
