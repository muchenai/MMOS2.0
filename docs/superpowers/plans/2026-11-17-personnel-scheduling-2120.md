# MMOS 2.12.0 人员换项、借调与实习生调休开发待办计划

> 执行说明。按任务顺序实施，每项完成对应测试和审查后再推进依赖项。执行时使用 executing-plans 技能。下列基线描述保留编制计划时的状态，实施进展及上线门禁见任务 9 与文末完成情况。

## 目标与基线

实现全职预释放、换项、借调归还、实习生公共调休池与恢复、产出核实补办、待办通知和审计闭环。采用既有 React 19、TypeScript、Ant Design、Django Ninja、Django ORM、PostgreSQL、Celery 技术栈。

- 主仓库 `https://github.com/muchenai/MMOS2.0.git`，默认分支 `main`。
- 本次同步提交 `ef6534dca03c5f6f2d1e04caae3e17d345c15642`。
- 原工作分支 `codex/acceptance-deployed-20261116`，原提交 `6e58f645`，另保留 `codex/backup-before-sync-20261117`。
- 原两处跟踪修改和未跟踪招聘计划保存于 stash，消息为 `before remote main sync 20261117`。恢复时按消息定位，stash 序号可能变化。
- 前端参考 `https://github.com/cony657122446-eng/mmos-2-frontend`，提交 `ca6b13fadf31aa974806b8b006406c2ef200ae5b`。
- 参考本地只读副本 `C:/Users/Administrator/AppData/Local/Temp/mmos-frontend-reference-20261117`。
- 需求 `https://zx6w57w0j34.feishu.cn/docx/Ky8Jd8gqAo9vMTxpIZMcsx9rn4d`，依据本聊天已读取的已审批内容。实施开始时核对版本变更。
- 视觉依据为用户提供的在项人员截图，附件 `C:/Users/Administrator/AppData/Local/Temp/codex-clipboard-94b47f68-7106-41a0-98f2-62f6e5b12a75.png`。

## 代码核对结果

本节为编制计划时的源码静态核对。后续实施的本地运行与验收范围见任务 9。

| 已有位置 | 已确认能力 | 本期差距或使用限制 |
| --- | --- | --- |
| `apps/erp-server/src/modules/hr/models/people.py` | Person 稳定 ID、员工号、用工类型、在职状态、EmploymentAssignment 任职历史 | 任职 manager 的业务含义须核验，不能直接作为项目管理 PM 历史 |
| `apps/erp-server/src/modules/annotation/models/execution.py` | ProjectMember 含项目、人员、加入退出时间及有效关系唯一约束 | 需要调配安排、历史归属、调休生效事务及多项目关系处理 |
| `apps/erp-server/src/modules/annotation/use_cases/project_people.py` | 当前项目角色的只读人员候选查询 | 需要人员池、批量筛选及代办权限的专用查询 |
| `apps/erp-server/src/modules/annotation/use_cases/trial_secondments.py` | 试标借调请求、幂等键、候选人、外部资源投递 | 语义绑定试标，需要新增 2.12.0 业务用例，评估可复用的底层机制 |
| `apps/erp-server/src/modules/annotation/models/output_facts.py` | ProjectOutputFact 具备来源记录键、版本、人员、业务日期、确认状态、工时及 Revision | 需要核验有效来源规则，添加流程覆盖检查、补办明细及调休更正 |
| `apps/erp-server/src/modules/annotation/use_cases/project_read_authorization.py` | 项目读取授权与权限快照 | 需要逐动作、所代表 PM、历史原 PM 和可见字段校验 |
| `apps/erp-server/src/modules/annotation/use_cases/project_work_items.py`、`notification_center.py`、`project_notifications.py` | 现有工作事项及通知入口 | 接入前核对其公开服务和状态扩展点，新增调配事件和补办投影 |
| `apps/web-admin/src/app/AppRoutes.tsx`、`navigation.tsx`、`router.ts` | 现有正式路由、菜单、身份能力接入 | 本次未发现人员调配页面和对应路由 |
| `apps/web-admin/src/features/todos/` | 待办工作台和项目通知组件 | 需要确认待办与补办待办分别计数、定位和刷新 |

仓库中文关键词和相关文件检索未发现 2.12.0 完整实现。该结论限于本次核对范围，开始新增代码前继续检查同职责服务和迁移，避免重复建设。

## 前端参考采用方式

主要参考文件均相对参考仓库根目录。

- `src/components/PersonnelSchedulingPage.jsx`，包含在项人员、公共池、申请、调休、核实补办和通知日志交互。
- `src/components/personnel-scheduling.css`，包含两栏布局、统计卡及响应式断点。
- `src/data/personnelScheduling.js`，包含 `ownerAt`、`reconcileScheduling`、`reduceScheduling`、`staffingView` 等演示规则。
- `src/data/personnelScheduling.test.js`、`src/data/personnelSearch.test.js`，作为业务场景核对材料。

截图对应呈现要求如下。

- 沿用正式应用外壳，在项目导航中增加在项人员和待分配人员入口。
- 内容区使用浅蓝底、白色圆角卡片、蓝色选中态，标题及信息层级参照截图。
- 顶部四项统计为公开可用全职、调休中实习生、待确认申请、待补办或待核实。宽屏四列，窄内容区两列。
- 五个页签为在项人员、换项／借调申请、调休记录、产出核实与补办、通知与日志。
- 申请列表包含状态筛选、批量处理条、人员／申请、原 PM → 用人 PM、项目／时段及按状态显示的动作。
- 在项列表采用项目与人员两栏，人员池分全职和实习生；窄屏折叠两栏，表格在容器内滚动。
- 只读状态保留业务说明和详情，操作能力来自服务器。截图角色选择及参考代码硬编码 PM、PA 身份仅用于理解演示，正式页面使用 Session 和已授权代表 PM。
- 使用真实 API 替换 `loadScheduling`、`schedulingAction` 和浏览器定时生效逻辑。业务日期任务在服务端执行。
- 页面布局保留参考风格，公共复用组件进入 `packages/ui`，业务组件进入独立 feature 目录。

## 领域边界与约束

建议调配业务归 `annotation`，人员身份由 `hr` 提供，组织任职继续由现有模块拥有。跨模块写入调用目标公开服务。最终模型归属在任务 1 中结合现有职责确认。

- 计划、审批结果、管理归属历史、实际产出及核实结果独立保存。
- 全职预释放保留原归属及项目关系。借调保留原管理 PM。正式换项按批准的最新计划生效。
- 实习生入池时退出全部有效项目关系。调休区间包含开始日、不包含恢复日。
- 有效出勤限定确认状态为“已确认”且实际出勤工时大于 0，并通过身份及来源有效性校验。空值、零小时和已撤回来源进入核实；有效出勤按工作日结束对应实习生调休，项目或 PM 差异另行核实。
- 普通目标项目以最终验收通过判定结束；历史补办允许引用当时有效的已结束项目。
- 批量逐人保存结果，同一人员并发修改、确认、取消、生效、归还和复检须有一致的锁及版本策略。
- 原 PM 确认待办与实际 PM 补办待办分别维护。补办只有全部异常明细解决才能关闭。
- 外部副作用提交后投递，消息有限重试，补发只执行消息操作。
- 既有产出工时和结算公式保持原职责；已结算期间更正提供差异供人工复核。

## 开发待办

### 1. 核验来源、历史与授权

依赖为已同步主线。产出为可审查的字段映射、权限矩阵及模型职责决策。

- [x] 核对 `hr/models/people.py`、`annotation/models/projects.py`、`execution.py`，确认全职、在校实习、往届实习和离职的实际枚举与历史来源。
- [x] 核对 `output_facts.py` 和 `use_cases/output_queries.py` 的有效确认条件、撤回语义、工时单位与版本更新入口。
- [x] 核验业务日期管理 PM、项目 PM 的历史来源。缺失历史标待核实，保留导入来源和确认依据。
- [x] 核验授权助理能够代表的 PM 与项目范围，以及最终验收事实的公开查询入口。
- [x] 在 `docs/domain/personnel-scheduling.md` 记录字段映射、日期时区、状态转换、权限矩阵和跨模块调用边界。来源未确认的字段不凭名称创建映射。
- [x] 形成旧公开池、名单、未完成跨线审批的迁移对照；历史成功记录保持原事实，未完成记录逐项核对。

验收使用全职、两类实习生、历史 PM 变化、身份缺失四组样本，能够明确给出对应来源或待核实原因。

核验结果见 [领域核验文档](../../domain/personnel-scheduling.md)。勾选表示源码与文档级核验已完成，生产原值、历史完整性、调配代办授权和旧数据清单仍按文档列为待核实。四组样本为匿名合成证据场景，尚未执行生产样本联调。

### 2. 业务记录、权限与幂等基础

2026-11-18 补充确认已纳入本任务。PA 可在自己有管理权限的项目内代原 PM 同意换项，处理后通知 PM 具体操作人和结果；统一实习生业务分类，保留原始人员及合同来源；人员管理 PM 有效期间与各项目工作期间分别保存。实现使用现有项目 PA 关系核验项目范围，不能按 PM 身份扩大至其他项目。

用户进一步明确，公共池主要由 PM／PA 主动释放空转人员，通常一人一个项目。PA 在其有管理权限的项目内与原 PM 同等确认换项，处理后知会 PM。不得增加“具备人员全部项目权限”“强制单项目”或“零产出才能释放”等额外条件。

依赖任务 1。建议新增 `annotation/models/personnel_scheduling.py`、`use_cases/personnel_scheduling_access.py`、`personnel_scheduling_schemas.py`、`personnel_scheduling_api.py`，在现有 `models/__init__.py`、`services.py` 和 API 注册入口接入。迁移号由实施时的迁移图生成。

- [x] 保存预释放、换项或借调申请、逐人明细、管理 PM 有效期间、调休及恢复安排、版本和审计关联。
- [x] 明确申请人请求键、人员安排占用、来源事实版本的唯一约束，以及同一人员操作的锁顺序。
- [x] 为读取、预释放、发起、确认、取消修改、归还、调休提取、补办复检注册独立权限，接入真实 actor 与代表 PM 校验。
- [x] 定义批量响应中的成功、失败、待核实及当前版本，每个人采用独立事务保存业务事实和待办事件。
- [x] 新增 `annotation/tests/test_personnel_scheduling_access.py` 和 `test_personnel_scheduling_models.py`，覆盖无授权 PA、重复请求、失效版本、并发占用及单人失败。

验收为无越权写入、无失败残留占用，重复请求返回同一结果。

### 3. 全职预释放与正式换项

依赖任务 2。新增 `annotation/use_cases/personnel_releases.py`、`personnel_transfers.py`，从公开 `services.py` 暴露操作。

- [x] 实现发布、改期、撤回和可调列表；发布保留关系，撤回保留已有申请，已确认安排占用可用计划。
- [x] 实现跨 PM 发起与原 PM 确认，同 PM 内部调配直接形成计划；本人已发布先撤回。
- [x] 实现已同意未生效的修改、取消及最新版本定时生效。旧任务遇到新版本退出。
- [x] 生效前重验人员状态、项目状态、授权及时间冲突；取消后按预释放有效性和其他安排重算可调状态。
- [x] 在 `annotation/tests/test_personnel_transfers.py` 验证同线跨线、批量混合结果、PM 变化、拒绝重提、修改取消生效并发和历史区间冲突。

验收为计划日之前归原 PM，之后按有效安排切换；产出核实状态独立保留。

### 4. 临时借调与归还

依赖任务 3 的授权、冲突和计划基础。新增 `annotation/use_cases/personnel_loans.py`。

- [x] 实现目标项目、开始日和预计归还日申请与原 PM 确认，期间包含首尾日。
- [x] 实现未开始取消、开始生效、借入方当天提前归还和到期结束。
- [x] 归还释放对应占用，结合原预释放是否已撤回和其他安排重算可调；原管理 PM 保留。
- [x] 在 `annotation/tests/test_personnel_loans.py` 验证同日借还、提前归还当日有效次日无效、重复结束、历史借调补办和非重叠后续安排。

验收为 5 小时原项目加 3 小时借入项目保留实际工时，依据覆盖项目与日期，借调结束不重复通知。

### 5. 实习生调休池和恢复

依赖任务 2。新增 `annotation/use_cases/intern_rests.py`。

- [x] 保存未来调休计划，到开始日对当时全部有效项目关系执行退出并保存前任 PM 快照。
- [x] 实现公共池直接提取、原子占用、计划恢复及项目关系建立。
- [x] 输出有效调休日期区间供既有出勤核算公开服务读取，已结算期间输出差异依据。
- [x] 在 `annotation/tests/test_intern_rests.py` 验证两类实习生、未来入池、多项目退出、两 PM 同时提取、零调休日和事务失败恢复。

验收为开始日计入、恢复日排除；提取保存后其他人不可再次领取。

### 6. 产出核实、补办与调休自动更正

依赖任务 3—5 及任务 1 来源映射。新增 `annotation/use_cases/personnel_reconciliation.py` 与 `personnel_backfills.py`，读取已有产出事实及其修订。

- [x] 用业务日期管理 PM 和项目 PM 核对全职产出，检查有效流程覆盖人员、项目、日期与用人 PM。
- [x] 同一连续异常事项聚合明细，关联既有待确认申请；未预释放人员可从异常直接补办。
- [x] 原 PM 确认后复检，覆盖明细通过，其余保留；全部解决或来源修订消除异常后关闭。
- [x] 历史换项分别保存业务生效日与真实确认时间，复检受影响区间，保护后续有效安排。
- [x] 实习生取对应调休段开始后首次有效出勤日期恢复，失效旧计划及领取占用，实际归属差异另行处理。
- [x] 验证已确认正工时触发恢复，未确认、零值、空值、负数、已撤回来源及身份不明均不自动恢复，按领域文档保存对应核实原因。
- [x] 来源修订和撤回触发重核，保留更正历史，避免重复通知和重复核算事件。
- [x] 在 `annotation/tests/test_personnel_reconciliation.py` 覆盖部分小时、晚到来源、不同 PM 出勤、前后两段调休、来源撤回、历史已结束项目及部分异常未解决。

验收为提交补办后仍有待办；19 日出勤将原 21 日恢复提前至 19 日，20 日缺产出不会自动生成新调休。

### 7. 后台执行、待办与通知

依赖任务 3—6。修改 `annotation/tasks.py`、`services.py`，检查并接入现有 `project_work_items.py`、`notification_center.py`、`project_notifications.py` 的可扩展入口。

- [x] 注册日期生效、到期结束、来源复检任务及补偿扫描，记录执行版本、幂等键和失败原因。
- [x] 分别接入原 PM 确认和实际 PM 补办待办，详情使用稳定业务 ID 定位，统计与列表同范围。
- [x] 接入员工、原 PM、接收 PM、PA、QA 的事件通知及助理代办提醒；同事件同接收人去重。
- [x] 到期未承接通知原 PM，无所属项目及归属不明提示 PMO 协调。
- [x] 在 `annotation/tests/test_personnel_scheduling_tasks.py` 验证关闭页面仍生效、任务重放、暂停恢复、消息失败补发及旧任务失效。

验收为消息失败保留成功业务，补发不重复改变关系或生成待办。

### 8. 正式前端与 API 契约

依赖任务 2 的契约，业务页按任务 3—7 分段接入。

- [x] 新增 `apps/web-admin/src/features/personnel-scheduling/PersonnelSchedulingPage.tsx`、`api.ts`、`access.ts`、`personnel-scheduling.css`。
- [x] 按职责拆出 `PersonnelLists.tsx`、`SchedulingRequests.tsx`、`InternRestRecords.tsx`、`ReconciliationPanel.tsx`、`SchedulingActionModal.tsx`，复用既有 Ant Design 和页面状态组件。
- [x] 更新 `app/AppRoutes.tsx`、`navigation.tsx`、`router.ts`、`breadcrumbs.ts`。建议正式入口 `/project-people` 和 `/project-intern-pool`，详情通过稳定业务 ID 定位。
- [x] 实现截图的统计卡、五页签、浅蓝白卡风格、只读提示、状态过滤和逐人批量结果。数字来自真实授权查询。
- [x] 实现多关键词搜索、字段交集筛选、分页及跨页选择。全选搜索结果通过服务端查询范围确定对象，提交前展示实际办理对象。
- [x] 查询、项目、人员池或状态筛选变化清空旧选择；翻页保留同查询范围合法选择。
- [x] 拖动只打开带入项目的表单，确认后提交。提供等效按钮；本人已发布只撤回，在项实习生先调休再提取。
- [x] 更新 `features/todos/TodoPage.tsx` 的人员调配入口，分别展示确认与补办数量，操作后刷新相关详情、列表和统计。
- [x] 运行 `pnpm api-client:generate`，前端请求经 `packages/api-client` 生成方法，401 清理当前身份及敏感缓存。
- [x] 添加 feature 内 Vitest 用例，覆盖角色限制、跨页批选、过滤清空、批量部分成功、旧详情失效、加载失败和空结果。

验收使用截图相近窄内容宽度及宽屏。表格仅容器内滚动，关键动作可用，界面权限与 API 一致。

### 9. 数据升级与最终验收

依赖全部任务。

- [x] 新增 `docs/runbooks/personnel-scheduling.md`，记录来源配置、调度、通知、旧数据预检、恢复与上线核对步骤。
- [x] 实现项目成员、试标推荐及试标借调的只读预检，保留原始事实，列出缺失证据及处理方式。
- [ ] 取得真实旧系统导出及未结跨线审批清单，逐条核对原 PM、类型、日期及状态，演练并经授权执行可追溯迁移。
- [x] 准备本地合成 PM1、PM2、授权及未授权 PA、PMO、人事，以及有效、缺失、重复、修订产出样本。
- [x] 按后续确认补齐换项及实习恢复生效日详情的只读出勤核实，缺行独立待核实，暂不新增催办。历史正式换项由所选证据核定截止，无借调归还日。
- [x] 将需求第 13 章全部 50 条映射到用例与证据，记录缺口；自动化核对已结束项目历史补办。
- [x] 使用 ChatGPT 内置浏览器验收截图布局、两条待办入口和三个端到端业务流程，按仓库 AGENTS.md 记录证据。

## 验证命令与通过条件

以下为完整验证入口。本地专项、内置浏览器实测及尚待通过的门禁见[人员调配上线与验收手册](../../runbooks/personnel-scheduling.md)。

```powershell
pnpm verify:static
pnpm verify:frontend
pnpm api-client:generate
pnpm contracts:check
pnpm verify:backend
```

`verify:backend` 已包含 Python 静态检查、后端测试前置检查、Django check、迁移漂移和 pytest。分阶段可先执行新增测试文件，最终执行以上完整适用检查。命令失败记录实际原因，不放宽静态规则。界面实际验收使用内置浏览器，自动化结果与实际浏览器结果分别报告。完整远端 CI 按最终提交另行核对。

## 当前完成情况

- [x] 拉取主仓库远端最新 main 并同步本地，保留旧提交和修改备份。
- [x] 固定主仓库与前端参考提交，核对核心模型、服务、路由及演示页面。
- [x] 对照业务需求整理差距、前端参考要求及依赖顺序。
- [x] 完成人员调配应用代码、只读旧数据预检、第 13 章逐条对照、三个内置浏览器业务闭环及历史补办。
- [ ] 核实生产来源映射及历史授权、真实 SSO、通知和核算；按手册补验未通过条款。
- [x] 在隔离环境完成数据库迁移、人员调配专项测试和内置浏览器流程验收。
- [ ] 完成指定提交的完整远端 CI。
