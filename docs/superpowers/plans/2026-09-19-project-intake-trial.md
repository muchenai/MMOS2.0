# 项目需求承接、立项审核与试标开发计划

> **执行说明：**本文件为待评审开发方案，尚未开始实现。确认后使用 `executing-plans` 技能按任务逐批执行和验收；若用户选择并行子任务，再使用 `subagent-driven-development`。未勾选项不代表已完成。

**目标：**在现有 ERP 中交付“PMO 录需求 → PM 承接 → 独立申请 → PMO 审核 → 试标结果与复盘”的可用闭环，并分阶段接入推荐、借调和招聘。

**架构：**沿用 Django 模块化单体，业务状态由 `annotation` 拥有；固定审核记录归 `approval`、招聘需求归 `hr`、外部通信归 `integration`。复用现有身份、数据权限、编号、业务审计和前端基础，不新建项目主库或独立服务。

**技术栈：**React 19 + TypeScript + Vite + Ant Design；Python 3.13 + Django 5.2 LTS + Django Ninja + Django ORM；PostgreSQL 18、Redis、Celery；Django Session/CSRF、飞书 SSO、TOS、Docker Compose/Nginx；Pytest、Vitest、Playwright。

**需求依据：**[飞书原文](https://zx6w57w0j34.feishu.cn/docx/I9sAdMTL4oPGKRxnOXncdei8n2g)，revision 69；[需求与仓库差异基线](../specs/2026-09-19-project-intake-trial-baseline.md)，包含 39 张嵌入表格读取记录、现状证据及 D01～D14 决策项。

**版本与状态：**方案 v0.3，2026-09-19，已按最新要求移除“白名单”和“项目招募不使用”两个业务字段及其专属配置逻辑；稳定编号、阶段时间、PA/QA 可后补规则保留，其余决策仍待评审。本文路径均相对仓库根目录。新路径为拟新增，不表示已经存在。

### 本次确认的规则

1. 项目编号永久稳定，客户变更不改号；不要求客户前缀+日期+流水号。新格式建议使用不含业务含义的全局流水（如 PRJ00000001），此格式仅为建议；历史编号原样保留。
2. 不再要求手填一个笼统“项目起始日期”，按生命周期事件自动记录各阶段时间，并保留每次承接、退回、撤回、重提和结果更正的历史。
3. PA、QA 负责人非必填，不阻止提交或审核通过，允许后续补充；人员角色单选/多选仍需确认。
4. “白名单”和“项目招募不使用”本期不建设，不增加对应模型字段、DTO、表单、校验或后补入口，也不换名引入同义开关。移除字段不等于取消需求原文中的内部推荐、借调及必要时招聘流程。
5. 空闲内部人员和其他项目人员一样，均须先形成借调请求；批准后才能加入试标项目。
6. 招聘到位人员必须先进入 ERP 人员主库，再按稳定人员标识关联；禁止按姓名匹配，招聘确认不会直接创建项目成员。

## 全局约束

- 仅在现有 `iam / organization / hr / annotation / payroll / approval / integration / audit / assistant` 模块内开发。
- 保留原库、物理表名、已应用迁移、历史业务数据、身份和权限关联；使用新增 Django Migration。
- 未确定字段不猜类型和枚举；未明确的业务规则设阶段门，不以程序默认值冒充业务确认。
- API 仅做路由和 DTO；调用本模块公开 `services.py`，跨模块写入必须经目标模块服务。
- 业务事务写主记录、状态历史、审核/操作记录；外部请求在提交后由 Celery 处理，不放在数据库行锁内。
- 后端统一权限、数据范围、版本和幂等校验；不依赖按钮隐藏或 Redis 锁保证数据正确。
- 保持未验签飞书审批回调入口隔离。本期 PMO 审核是 ERP 本地固定审核，不顺带启用飞书审批事件。
- 不开发报价、执行产量、质检返工、交付验收、收付款、薪资、招聘内部流程、推荐算法、Agent 操作。
- 每批包含接口、页面、契约、测试和操作说明。禁止只建表后宣布功能完成。
- 保留工作区已有改动，分阶段评审差异；本计划不授权自动提交、合并或发布到真实环境。

---

## 1. 总体结论与开发顺序

**推荐“增量改造、分段交付”，不是重写整个项目，也不是只加状态选项。** 新文档改变了旧 V1 的发起人、审核、必填字段和申请生命周期，必须先收敛这些差异。

| 阶段 | 用户拿到的功能 | 开始条件 | 完成门槛 |
| --- | --- | --- | --- |
| P0 规则与迁移基线 | 确认版本、状态、字段和兼容方案 | 本计划评审 | 阻塞前两批的规则有明确结论；只读预检报告可用 |
| P1 需求池 | PMO 草稿/补充/开放，PM 可查看可承接需求 | D01、D05、D13 的需求部分确认 | 四项校验、角色隔离、批量操作和锁定测试通过 |
| P2 承接与申请 | PM 抢占需求、填写独立申请、提交/撤回 | D02～D04、D08、D09 确认 | 并发单赢家、申请不污染原始需求、重新承接留历史 |
| P3 PMO 审核 | 审核通过/退回/重新提交，自动进入试标 | P2 通过，审核规则冻结 | 审核与项目/试标状态原子一致，无旧创建旁路 |
| P4 试标闭环 | 结果登记、失败复盘、结束、PMO 纠正 | D06、D07、D13 的材料部分确认 | 系统时间不可手改、失败不能重试、审计完整 |
| P5 人员与招聘本地闭环 | 推荐请求记录、借调请求、试标招聘记录及接口状态 | D10、D11 确认 | 本地业务和适配器契约测试通过；无配置明确显示未接入 |
| P6 外部系统真实联调 | 推荐真实返回、借调/招聘真实回传和重试 | 对方提供协议、测试环境和鉴权资料 | AC-API 真实环境用例通过，异常/重复/乱序均可追溯 |
| P7 综合验收与发布 | 完整上线包、操作手册、迁移/回滚演练记录 | 对应交付范围通过 | 真实 ERP E2E、权限回归、迁移演练、发布检查通过 |

交付切片：P1 是需求登记试用版；P3 是立项审核试用版；P4 是本地试标试用版；P5 是外部接口待联调版。**只有 P6 完成才可声称外部集成验收通过。** P7 的基础回归和演练可在 P6 等待外部环境时开展，但最终报告必须标明缺项。

单人开发建议每阶段单独演示和验收；不要同时铺开薪资、产量和招聘内部系统。不以未经估算的固定日期承诺上线；P0 后根据字段数量、历史数据和对接方响应给出排期。

## 2. 目标业务流程

```mermaid
flowchart TD
    A[PMO 保存需求草稿] --> B[提交四项校验]
    B -->|不完整| C[待补充：展示缺失字段]
    C -->|补充后重校验| B
    B -->|完整| D[可承接需求池]
    D --> E[PM 承接：事务锁定需求]
    E --> F[复制需求生成独立申请]
    F --> G[PM 补充并提交]
    G --> H[PMO 固定审核]
    H -->|退回| F
    F -->|撤回并保留历史| D
    H -->|撤回或强制撤回| D
    H -->|通过| I[试标中：系统记开始时间]
    I --> J[空闲池推荐]
    J -->|无合适人员| K[其他项目人员推荐]
    K -->|选中跨项目人员| L[借调请求和结果]
    K -->|无合适人员：PM 提报| M[试标招聘需求和回传]
    I --> N[PM 登记结果：系统记结束时间]
    N -->|成功| O[试标成功：本期停止推进]
    N -->|失败且有复盘材料| P[试标失败与复盘处理]
    P -->|完成复盘| Q[项目结束：不重新试标]
```

说明：人员推荐/借调/招聘是试标中的资源处理支线，不直接改项目主状态。先进行内部推荐，跨项目人员仍受借调限制；无合适人员时由 PM 提报招聘，不自动创建招聘需求。是否必须人员到位才允许登记结果由 D10 确认；上图不擅自增加该前置条件。复盘独立状态及执行人由 D06 确认。

### 2.1 三类状态分开管理

以下编码为技术建议，P0 冻结后才能进入迁移。

| 对象 | 建议状态 | 权威含义 |
| --- | --- | --- |
| 需求 | DRAFT / INCOMPLETE / AVAILABLE / CLAIMED | 原始需求是否完整、是否被占用；“可承接”和“待承接”统一为 AVAILABLE |
| 申请 | EDITING / SUBMITTED / RETURNED / APPROVED / WITHDRAWN | 单次申请工作流；强制撤回作为操作类型和原因保留，不覆盖旧轮次 |
| 项目 | APPLYING / TRIAL / TRIAL_SUCCEEDED / TRIAL_FAILED / RETROSPECTIVE / CLOSED | 项目业务阶段；RETROSPECTIVE 是否独立依 D06。D02 若采用撤回后复用项目，需要额外 WAITING_CLAIM 状态 |
| 推荐请求 | PENDING / RUNNING / SUCCEEDED / FAILED / NOT_CONFIGURED | SUCCEEDED 且空候选才叫“无结果”；网络错误不是无结果 |
| 借调请求 | PENDING / APPROVED / REJECTED / WITHDRAWN / EXPIRED | 是否允许候选人加入，不能据此修改项目主状态 |
| 招聘需求 | DRAFT / PENDING_SEND / RECEIVED / PROCESSING / PERSON_CONFIRMED / ARRIVED / CLOSED / SUBMIT_FAILED | 项目侧处理进展，不代表完整招聘生命周期 |

需求列表中的“待审核/已退回/试标中”建议由关联申请/项目派生展示，避免三个表各复制一套阶段而相互覆盖。新流程保留旧枚举用于读取历史记录，旧状态不自动转换为新审核事实。

### 2.2 为什么不开放通用状态修改接口

“审核通过”“提交失败结果”“完成复盘”分别有不同前置条件、资料和副作用。提供对应命令，由服务校验，不开放 `PATCH status` 任意跳转。前端只显示服务器返回的可执行操作。

## 3. 权限设计

| 操作/范围 | PMO | 当前承接 PM | 其他 PM | 外部系统 |
| --- | --- | --- | --- | --- |
| 草稿/待补充原始需求 | 管理 | 不可见 | 不可见 | 不可见 |
| 可承接需求 | 查看及未锁定时维护 | 可查看/承接 | 可查看/承接 | 不可见 |
| 已锁定原始需求 | 只读，不能绕过锁改字段 | 只读 | 不开放申请私有内容 | 不可见 |
| 申请工作稿 | 查看；代办入口需显式记录责任 PM | 编辑/提交/撤回，受状态限制 | 不可见 | 不可见 |
| 审核 | 通过/退回/强制撤回 | 不允许 | 不允许 | 不允许 |
| 项目/试标详情 | 全量 | 本人当前负责 | 无关项目不可见 | 最小接口投影 |
| 首次登记结果 | 按代录规则 | 允许 | 不允许 | 不允许 |
| 更正结果 | 原因必填，受关闭边界限制 | 不允许 | 不允许 | 不允许 |

- PM 身份必须同时满足显式权限、有效用户、有效关联内部人员；不能仅靠 `active_person_id` 非空认定 PM。
- 现有 `annotation.manage_all_projects` 可继续代表 PMO，但新增 `view_available_requirements / claim_requirement / review_initiation / record_trial_result / correct_trial_result / request_trial_resources` 等细粒度权限，统一初始化为角色模板；不自动给所有用户提权。
- 原 PM 在撤回、重新承接或改派后不再因旧申请参与人身份获得当前项目详情。是否能看自己的旧申请快照采用 D02 权限决策，默认不开放；PMO 保留历史查询。
- PMO/PM 兼具身份不能通过通用资料编辑或旧“改派”接口绕过本期申请归属锁定、审核和自审限制。
- 列表、详情、历史、选项、材料下载和深链接全部做数据范围校验。客户选项给 PM 的是最小 ID/名称投影，不开放客户维护或金额信息。
- 父子项目继续最多两级，不继承访问范围。申请“主项目名称”若代表父项目，应使用受控关联及允许的摘要，不能据文字自动寻找项目。
- Session/HttpOnly/CSRF 沿用，新增外部回调使用独立服务身份和最小作用域，不能伪造 PM Session。

## 4. 模块和文件边界

### 4.1 保持模块化单体

```text
React 功能页面 → Ninja 路由 → annotation.services
                                ├─ 需求、申请、项目、试标用例
                                ├─ approval.services：固定单节点审核记录
                                ├─ hr.services：试标招聘需求
                                ├─ audit.services：不可变业务操作记录
                                └─ integration.services：外部请求、收件箱、重试
                                             ↓
                                        Celery / 外部系统
```

项目申请的业务状态和审核结果派生由 annotation 控制；approval 保存审核实例、轮次和动作事实，不直接保存 Project。用户操作入口先调用 annotation，事务中调用 approval 的公开服务，再更新本模块业务。未来外部借调事件经 integration 验证后调用 annotation 公开应用服务；禁止模块相互导入内部 dispatcher/use_cases。

### 4.2 拟调整文件（不提前建立空壳）

| 路径 | 本期职责与处理 |
| --- | --- |
| `apps/erp-server/src/modules/annotation/api.py` | 保留总 Router 和已有导入入口；逐批挂载子路由 |
| `.../annotation/routes/requirements.py`、`applications.py`、`trials.py` | 拟新增对应薄路由，路径前缀仍在 `/api/v1/annotation-projects/` 下 |
| `.../annotation/schemas.py` | 保留兼容 DTO 导出；新 DTO 放 `dto/requirements.py`、`applications.py`、`trials.py`，不创建同名 schemas 包 |
| `.../annotation/models/projects.py` | 现有需求/项目/申请模型增量改造，不新建重复主表 |
| `.../annotation/models/trials.py` | P4 将 ProjectTrial 类移入此文件并扩展；显式导出，保留 `project_trial` |
| `.../annotation/models/trial_resources.py` | P5 必要的推荐请求、候选/试标参与关联、借调请求；先核对可复用的现有成员模型 |
| `.../annotation/services.py` | 显式导出公开用例，不堆实现 |
| `.../annotation/use_cases/requirements.py`、`applications.py`、`reviews.py`、`trials.py`、`trial_resources.py` | 按用户动作分文件；复杂查询另放 `queries.py`，避免一个文件包揽全部流程 |
| `.../annotation/use_cases/access.py`、`creation.py`、`status.py` | 扩展范围校验，复用编号；收口旧创建与状态旁路 |
| `.../approval/models.py`、`services.py`、`use_cases/project_review.py` | 固定审核结构和公开服务，保留既有人事审批行为 |
| `.../hr/models/recruitment.py`、`services.py`、`use_cases/trial_recruitment.py` | 复用 recruitment_demand，项目侧仅经服务创建/更新 |
| `.../integration/services.py`、`tasks.py`、`models/sync.py`、`adapters/trial_resources.py` | 外部适配接口、可靠投递、验签收件和错误处理；不在 API 中写业务状态 |
| `apps/web-admin/src/features/projects/RequirementsPage.tsx` | PMO 需求管理及开放需求入口，复用已有字段和加载状态组件 |
| `.../projects/requirements/`、`applications/`、`trials/` | 随阶段新增表单、列表、详情和操作弹窗；页面不手写生成客户端已有类型 |
| `.../projects/api.ts`、`BusinessPages.tsx`、`ProjectDetail.tsx` | 生成客户端调用、角色入口和项目详情串联 |
| `contracts/openapi/schema.json`、`packages/api-client/src/generated/schema.d.ts` | 每批 API 变更后脚本生成 |
| `docs/runbooks/project-intake-trial.md` | P1 起逐批补充使用、状态、权限和上线说明 |

上表省略号均指同列已写出的同级完整前缀，不作为实际创建路径。不设机械行数限制；一个文件出现两种独立业务职责时拆分，且不同时保留同名文件和目录包。

## 5. 数据改造方向与迁移安全

### 5.1 基于原表扩展

| 原表/对象 | 建议新增或结构化内容 | 约束及历史处理 |
| --- | --- | --- |
| `project_requirement` | pricing_method、需求状态、创建/更新人、当前承接人/时间、版本 | 不完整草稿允许空；AVAILABLE/CLAIMED 必须四项齐全。不要给历史行默认一个虚假计价方式 |
| `project_initiation_request` | requirement、责任 PM、申请状态、可编辑业务字段、提交版本、撤回信息 | 保留原 snapshot 为初始来源快照；提交时再冻结快照，不拿可变 JSON 冒充历史 |
| `project` | 新流程标识/当前申请关联、经批准的资料、业务阶段 | 稳定编号保留，当前指针必须指向本项目申请；客户/资料仅在明确业务动作下原子生效 |
| `approval_instance / approval_task / approval_action` | 固定 PROJECT_INITIATION 审核的关联、轮次、状态、操作者/时间/原因、提交快照 | 已有外部人事审批 JSON 保留；新审核用结构化约束，不靠 details 查找保证唯一性 |
| `project_trial` | project、approved_application、状态/结果、开始/结束时间、复盘内容、版本 | 一次批准只建一条有效试标；无有效关联的历史骨架先报告，不自动对号入座 |
| `project_status_history` | 复用现表写状态转移 | 初始状态、审批进入试标、结果、复盘、结束逐条保留；不重写旧状态记录 |
| 试标资源请求/参与关联 | 推荐来源/请求状态/候选标识、借调关系及结果 | 有查询/幂等需求才结构化；试标选中不等于正式执行成员，不提前污染人员归属 |
| `recruitment_demand`（hr） | type=TRIAL、project/application/trial 关联、人数、要求、外部标识、处理状态 | EXECUTION 不开放；建立关联一致性和类型约束，通过 hr 服务写入 |
| `integration_inbox_event` | provider、event key、correlation、处理结果、尝试次数等必要结构 | 事件唯一不能只依赖不同系统可能重号的裸 event_id；组合来源键、载荷指纹和事件版本 |

D02 选择复用稳定项目时：将申请的 Project OneToOne 改为 ForeignKey；每项目/需求最多一个有效申请，历史允许多条。先修改读取 `project.initiation` 和 `ProjectHistory.application` 的代码为历史集合+当前申请，再切数据约束。若选择审核通过才创建项目，则在同一阶段评审新的编号和关联方案，不能混用两种设计。

当前 `project_v1_required_links` 要求非历史项目 pm 非空，序列化也直接访问 `project.pm.name`。若撤回清空 PM，必须一起调整按流程/状态判断的约束、DTO 可空性和查询，不可只把 pm 设为 null。

### 5.2 申请字段落地清单

源 §5.4 列出 22 个字段；按用户最新确认移除两个业务字段，并将原“起始日期”替换为阶段时间记录。当前保留字段范围如下：

| 字段组 | 原文字段 | 落地要求 |
| --- | --- | --- |
| 系统标识 | 立项申请标识、项目标识、项目编号、项目需求标识、项目状态 | 系统维护，只读，关联受后端约束 |
| 来源与基础资料 | 项目名称、主项目名称、客户、客户经理、任务类型、终端、密级 | 复制到申请后独立保存；客户为 FK；其余类型/必填由 D04 逐项确认 |
| 阶段时间（替代原起始日期） | 需求添加、承接、提交、审核、试标开始、成功/失败、复盘完成、项目结束时间 | 服务端按实际事件写带时区时间；不开放手填时间，不把旧 date 值伪装为真实事件 |
| 人员角色 | PM、PA、QA 负责人、代理 PM、带教 PM | PM 为责任人；PA/QA 非必填、可后补；角色引用对象与单/多人另行确认；填入角色不自动授权 |
| 业务控制/标签 | 风险等级、项目标记 | 确认选项、类型及必填规则；关联集合不逗号拼接 ID |

计价方式属于原需求四项必填，必须随来源快照带入申请，即使 §5.4 未再次列出。需求其余已有字段继续保留；申请字段变化与初始快照可对照。

### 5.2.1 生命周期时间与后补资料

| 时间节点 | 触发动作 | 保留规则 |
| --- | --- | --- |
| 需求添加时间 | 第一次保存需求 | 原始创建时间不变 |
| 需求承接时间 | 每一次成功承接 | 按申请轮次分别记录，不覆盖前任承接时间 |
| 提交/退回/撤回时间 | 对应动作成功 | 每次追加事件，不能只保留最后一次 |
| 审核通过/开始试标时间 | PMO 审核通过事务 | 同一服务端时间，重复请求不再次改写 |
| 试标成功/失败时间 | 对应结果登记成功 | 无复盘材料导致失败登记被拒绝时，不记录为已失败 |
| 复盘完成/项目结束时间 | 对应业务动作通过 | 独立记录，不借用 updated_at |
| 结果更正时间 | PMO 有原因更正结果 | 新增更正事件及前后值，保留原结果及其发生时间 |

以现有需求创建时间、申请/审核动作、项目状态历史和业务审计为事件事实来源，提供统一时间线查询，不为了展示再造一套重复日志。重复阶段按申请轮次展示，阶段耗时由同轮有效事件计算；节点未发生时为 null，不填当前时间或 0。计划日期若将来需要，须另设明确名称，不与实际发生时间混用。

PA/QA“允许后补”不能只停留在草稿表单可空：审核通过后也要有受控补充入口，保留版本校验和前后值审计，不重写已提交/已审核快照。建议由当前 PM/PMO 操作、终态只读，具体授权及终态例外仍需评审；该建议不会自动放开所有项目资料编辑。

### 5.3 必须有的数据库与事务约束

- 有效申请的需求唯一：PostgreSQL 条件唯一约束限制 EDITING/SUBMITTED/RETURNED/APPROVED；撤回后释放，已批准仍占用。本规则与“一需求将来多个项目”的兼容决策一起评审。
- 幂等唯一按操作者/命令/键建立；同键同载荷返回同结果，同键不同载荷 409。不能只在前端 disable 按钮。
- 编号一经生成永久不变，客户变更不重编；新编号不再强制客户前缀/日期。格式确认后采用数据库序列或事务锁定的全局计数器及唯一约束，禁止 `max+1`；新旧编号空间冲突须预检，旧日流水和历史编号保留。
- 所有竞争操作先按统一锁顺序获取关联对象，再复核状态、权限、版本。先识别当前已有客户/需求/人员/项目锁顺序，设计完整顺序并用并发测试验证，不随意在旧锁链中插锁。
- 审核通过：校验当前申请和提交版本 → 写审核结果 → 更新项目生效资料/状态 → 建试标/开始时间 → 写历史/审计，全部在一个数据库事务。
- 审核与撤回竞争必须只有一个胜者；不能撤回已通过的申请再开放需求。
- 业务 ID 关联不能只藏在 JSON；FK、索引和同需求/项目一致性共同校验。仅冻结快照、外部非查询扩展可用 JSON。
- 输入带 `version`；旧页面修改/审核使用旧版本返回 409，不自动覆盖。
- 建议内部仍存 UTC 带时区时间，界面沿用 Asia/Shanghai 业务时区，不取运行机器本地日期。新编号不需要由日期推导，阶段时间独立记录。

### 5.4 迁移顺序

1. **只读预检**：实际迁移图、数据量、旧 ACTIVE/CREATED/WAITING_TRIAL、孤立 JSON、缺客户/PM/编号前缀及有效申请冲突。
2. **扩展结构**：新增可空字段和必要索引，不改历史迁移；历史记录打明确流程版本，不拿 is_legacy 任意隐藏正常旧 V1 数据。
3. **经业务确认的回填**：有来源才填；缺失清单人工处理，不能虚构审核或试标时间。
4. **约束与切流**：确认回填报告后加条件唯一/Check/FK；新 API/页面切换，不开放两条并行建项目通道。
5. **演练与发布**：恢复副本验证升级、历史查询、权限 ContentType、完整迁移图和回退策略，再安排真实停写窗口。

当前工作区有 `0009_project_status_machine.py`，尚未核实是否已应用。先查迁移图，后续编号由 Django 生成；不可先占用 0009 或把它删掉替换。本轮不执行上述数据库操作。

## 6. API 与服务契约草案

以下均为拟新增/调整，不是现有可调用接口。所有返回 DTO 纳入 Ninja OpenAPI；前端通过生成客户端调用。

公共约定：ID 为正整数；有数据修改的命令携带 expected version/幂等键；错误区分 403 权限、404 范围外对象、409 状态/版本/幂等冲突、422 字段无效。推荐/招聘外部超时返回本地请求的真实失败状态，不冒充已成功处理。

| 方法及相对路径（前缀 `/api/v1/annotation-projects/`） | 公开服务（拟定） | 关键输入/输出 |
| --- | --- | --- |
| GET/POST/PATCH `requirements` 及 `requirements/{id}` | `list_requirements` / `save_requirement_draft` | 查询范围/分页；草稿允许空字段，输出缺失项和可用动作 |
| POST `requirements/{id}/submit` | `submit_requirement` | version、idempotency_key；输出 INCOMPLETE 或 AVAILABLE |
| POST `requirements/batch-update`、`requirements/batch-delete` | `batch_update_requirements` / `batch_delete_requirements` | 明确 ID+各版本；逐项事务与结果，不静默吞掉失败 |
| DELETE `requirements/{id}` | `delete_requirement` | version、reason；仅允许无下游的草稿/待补充，按 D05 |
| POST `requirements/{id}/claim` | `claim_requirement` | version、idempotency_key；PM 自动取身份，PMO 代办另带责任 PM |
| GET/PATCH `applications/{id}`；GET `applications` | `application_detail` / `save_application` / `list_applications` | 当前申请及冻结来源；独立字段、version |
| POST `applications/{id}/submit` | `submit_application` | version、idempotency_key；输出 SUBMITTED 及提交轮次 |
| POST `applications/{id}/withdraw` | `withdraw_application` | version、reason、idempotency_key；PMO 代办审计独立记录 |
| POST `applications/{id}/review` | `review_application` | decision=APPROVE/RETURN、version、reason、idempotency_key |
| GET `projects/{id}/trial` | `trial_detail` | 当前试标、开始/结束时间、可执行动作、资源请求摘要 |
| POST `trials/{id}/result` | `record_trial_result` | SUCCESS/FAILURE、version、复盘材料；不能提交开始/结束时间 |
| POST `trials/{id}/retrospective/start`、`complete` | `start_retrospective` / `complete_retrospective` | 按 D06 冻结的动作；完成需合格材料及有效版本 |
| POST `trials/{id}/correction` | `correct_trial_result` | PMO、version、reason、修正值；保留旧值及首次结束时间 |
| POST `trials/{id}/recommendations`、`secondments`、`recruitment-demands` | `request_trial_recommendation` / `request_trial_secondment` / `request_trial_recruitment` | source/候选/人数要求；创建本地请求，异步处理 |
| POST `resource-requests/{kind}/{id}/retry` | `retry_trial_resource_request` | kind 允许值校验、version、幂等键；仅失败且可重试请求 |
| GET `projects/{id}/history` | 扩展现有 `project_history` | 申请轮次+审核动作+状态历史+业务审计；不泄露无关项目 |

公共服务约定为 `service(actor: User, object_id: int, command: Mapping[str, object]) -> dict[str, object]`，列表/详情用显式过滤参数；内部对 command 用对应 StrictSchema 校验。避免直接信任外部 dict。批量接口必须限制每批上限，建议初值 50 并记录配置，最终通过 P0 评审；导出不在本期。

`approval.services` 拟提供 `open_project_review(actor, application_id, submission_version, snapshot)`、`decide_project_review(actor, review_id, decision, reason)`；`hr.services` 拟提供 `create_trial_recruitment(actor, project_id, application_id, trial_id, command)` 和受控回传服务。跨模块调用不导入彼此用例内部代码。

旧 `POST projects` 对新流程需求拒绝直接创建；是否保留仅处理旧 V1 的入口由 P0 决策。旧 `PATCH projects`、改派和作废接口必须按照流程版本收紧，不能成为申请客户/PM/状态的后门。

## 7. 分阶段任务与验收

### 通用执行节奏

每个任务采用：写失败测试 → 确认失败原因 → 最小实现 → 定向测试 → 契约/前端联调 → 本批回归 → 演示与评审。以下测试名为拟新增测试目标，不声称已经存在或通过。每次发布/提交只纳入本批明确文件，保留其他草稿。

### P0：冻结规则及真实基线

**交付：**可执行的字段矩阵、状态转移表、兼容/回填清单和权限决策。

**文件：**更新本计划与配套基线；后续新增 `docs/domain/project-intake-trial.md`；检查现有 `docs/domain/project-lifecycle.md`、`apps/erp-server/src/modules/annotation/use_cases/preflight.py` 及 `migrations/`，不改已应用迁移。

- [ ] 对 D01～D05、D14 的剩余事项逐项确认；按移除两个业务字段、替换起始日期后的范围冻结申请字段和计价方式字典。
- [ ] D03 的客户变更不改号已确认；仅确认新编号格式/分配时机及 D02 项目身份复用方案，给出撤回后项目状态及 PM 可空规则。
- [ ] 核对未提交状态机改动与目标流程，记录保留/扩展/只读兼容范围，不擅自覆盖。
- [ ] 在明确环境下运行只读 `project_v1_preflight`、`showmigrations`、`migrate --plan`，记录实际结果；不输出数据库口令/身份明细。
- [ ] 补“新流程预检”的测试：历史有缺失不得自动编造，冲突计数和脱敏 ID 必须可追踪。
- [ ] 冻结一份迁移前/后状态映射，每个旧状态都有保留策略，未确认记录保持原状并阻止进入新动作。

**门槛：**不能把本文件的“推荐”直接当成已确认字段执行迁移。无需等外部招聘协议即可进入 P1，但 P2 的阻塞项必须先确认。

### P1：需求池垂直闭环

**主要文件：**`annotation/models/projects.py`、`dto/requirements.py`、`routes/requirements.py`、`use_cases/requirements.py`、`use_cases/access.py`、`services.py`、`api.py`；前端 `RequirementsPage.tsx`、`requirements/RequirementForm.tsx`、`requirements/AvailableRequirementsPage.tsx`。

**测试文件：**新增 `apps/erp-server/tests/test_requirement_intake.py`；新增前端 `requirements/RequirementForm.test.tsx`；E2E 新增 `tests/e2e/project-specs/intake-trial.spec.ts` 的需求部分。

**接口产物：**保存草稿、提交校验、补充重校验、列表详情、删除/批量维护、开放需求最小投影，为 P2 提供可承接且版本明确的需求。

- [ ] 写测试覆盖：空草稿可存；缺客户提交得到 INCOMPLETE 和 missing_fields；补齐变 AVAILABLE；已完整需求清空客户失败且原值不变；PM 写需求为 403。
- [ ] 执行定向测试确认是行为缺失而非环境错误后，再新增字段/迁移和服务实现。
- [ ] 原子执行“保存+重校验”；使用状态条件校验而非数据库全局 NOT NULL 阻止草稿。
- [ ] 实现 PMO 的草稿、待补充、已开放分页列表和 PM 只读开放需求池；失效、锁定、缺失字段提示明确。
- [ ] 按 D05 实现草稿/待补充删除；有正式流程关联则拒绝；批量补充/修改/删除返回每项成功或失败和原因。
- [ ] 每批刷新 OpenAPI/生成客户端；前端收到 409 保留用户输入并提示重新核对，不静默重试覆盖。
- [ ] 执行后端目标测试、前端目标测试及基础回归；演示 AC-001～005、031～032。

**完成标准：**PMO 可以日常登记并清理未完成需求，PM 只能看完整开放需求，没有越权编辑入口。

### P2：并发承接与独立申请

**主要文件：**`annotation/models/projects.py`、`use_cases/creation.py`、`use_cases/applications.py`、`dto/applications.py`、`routes/applications.py`、`services.py`；前端 `applications/ApplicationList.tsx`、`ApplicationForm.tsx`、`ApplicationDetail.tsx`、`ProjectHistory.tsx`。

**测试文件：**新增 `test_project_applications.py`、`test_project_claim_concurrency.py`；扩展现有 `test_project_v1_concurrency.py` 的锁顺序回归；新增 `ApplicationForm.test.tsx`。

**输入/产物：**消费 P1 的 AVAILABLE 需求；产出责任 PM、稳定身份、来源快照、可编辑工作稿和可重复提交但不重复创建的申请。

- [ ] 先写两个 PM 同时承接、同一 PM 双击、同键不同载荷、未关联人员承接、PMO 代办和越权读取测试。
- [ ] 在真实 PostgreSQL 上执行并发测试；线程/连接分别进入事务，禁止 SQLite 或顺序执行冒充并发。
- [ ] 在一个事务内检查权限/版本、锁需求、建申请和来源快照、按 D02/D03 分配项目身份和编号、写审计；任意一步失败全部回滚。
- [ ] 申请工作稿只更新申请字段；提交冻结快照及版本。用户从来不能传任意项目状态、创建人或责任 PM 覆盖身份。
- [ ] 实现提交/撤回/强制撤回；释放有效占用但保留旧申请及撤回原因，新承接必须新申请 ID。
- [ ] 处理旧 OneToOne 读取、前端单条 `application` 展示和约束；新流程不能通过旧 `POST projects` 绕过。
- [ ] 页面提供“发起立项”“保存申请”“提交审核”“撤回”，不复用旧“PMO 直接创建并指派”的误导文案。
- [ ] 验证客户变更/撤回不重编已有项目编号；PA/QA 为空不阻止提交，移除人工填写笼统起始日期的要求；已移除业务字段不进入表单和 API 契约。
- [ ] 验收 AC-006～010、013～014、033、036、040；批量操作不得绕过锁定。

**参考测试断言合同：**在上述测试文件构造两个有 PM 权限且人员绑定有效的用户、一个 AVAILABLE 需求。调用 `claim_requirement` 后再调用 `save_application` 修改名称，刷新原需求，断言原名称未变；并发两个 `claim_requirement` 的最终结果是一条有效申请和一个 409。事务中模拟审计异常，断言项目、申请、历史均没有新增半成品。测试数据必须合成。

### P3：固定 PMO 审核与进入试标

**主要文件：**`approval/models.py`、`approval/services.py`、`approval/use_cases/project_review.py`；`annotation/use_cases/reviews.py`、`models/projects.py`、`models/trials.py`；前端 `applications/ReviewQueue.tsx`、`ReviewActions.tsx`。

**测试文件：**新增 `test_project_review.py`、`test_project_review_concurrency.py`；保留并运行现有 `modules/approval/tests/test_dispatcher.py` 及回调隔离测试。

**输入/产物：**消费 SUBMITTED 申请及冻结版本；产出固定审核事实、APPROVED/RETURNED 状态和唯一 ProjectTrial。

- [ ] 先写非 PMO 审核拒绝、旧版本审核 409、重复通过只有一条试标、审核与撤回竞争只能一个成功的测试。
- [ ] approval 结构化保存单节点审核轮次/动作；业务领域状态仍由 annotation 更新。不引入审批表达式、动态分支或可视化设计器。
- [ ] 退回必须说明原因，PM 可修改原申请后重新提交；每次提交快照及审核意见独立保留。
- [ ] 通过事务使用同一个服务端时间写审核通过与试标开始时间；创建试标失败必须回滚审核及主项目状态。
- [ ] 拦截已有旧编辑/改派/作废操作对新申请流程的绕行；自审规则按 D09 执行。
- [ ] 前端审核列表展示提交人/责任 PM、来源与修改差异、轮次及意见，不能在审核页直接修改申请内容。
- [ ] 按确认后的授权提供 PA/QA 后补接口与详情页入口；通过版本和审计记录修改，不回写审核快照，不因补负责人自动授予项目访问权。
- [ ] 通过后跳转试标页；尚未实现的人员接口显示未接入，不生成虚假成功记录。
- [ ] 验收 AC-011～012、015～016、034 和 AC-PRJ-006～007；更新运维说明本地审核与飞书审批的区别。

### P4：试标结果、复盘和纠正

**主要文件：**`annotation/models/trials.py`、`use_cases/trials.py`、`dto/trials.py`、`routes/trials.py`、`project_status.py`、`use_cases/status.py`；前端 `trials/TrialDetail.tsx`、`TrialResultForm.tsx`、`RetrospectiveForm.tsx`。

**测试文件：**新增 `test_project_trials.py`、`TrialResultForm.test.tsx`，扩展 `intake-trial.spec.ts`。

**输入/产物：**消费 P3 的试标和开始时间；产出结果、首次结束时间、复盘和不可变更正历史。

- [ ] 先写成功登记系统记时、失败无材料拒绝、PM 重复改结果拒绝、手传时间字段拒绝、结果和项目状态原子一致测试。
- [ ] 增加失败原因、经验总结、改进信息的明确承载；D13 若采用附件，下载先检查项目范围再经 Storage 取文件，禁止永久公开 TOS URL。
- [ ] 按 D06 完成失败/复盘/结束动作；没有材料不能登记失败，更不能结束；不提供重试标按钮或可绕过的后端命令。
- [ ] PMO 更正须提供原因和 expected version；保留首次试标结束时间，另记纠正时间和原/新值；成功改失败仍需合格复盘材料。
- [ ] 时间线展示需求添加、每次承接/审核和试标成功/失败等真实节点；重复提交、重新承接及纠正结果不覆盖之前的事件时间；历史 date 字段不回填成未经证实的时间点。
- [ ] 已结束项目依 D07 不重开；界面明确当前结果、历史结果和更正说明，不能把更正审计藏在通用系统日志里。
- [ ] 成功后只显示“试标成功，后续报价未开放”，不自动写成 QUOTING。
- [ ] 验收 AC-025～030、035、039；所有外部系统身份不能调用结果/纠正接口。

### P5：推荐、借调、试标招聘的本地能力

**主要文件：**`annotation/models/trial_resources.py`、`use_cases/trial_resources.py`、`hr/models/recruitment.py`、`hr/use_cases/trial_recruitment.py`、双方 `services.py`；`integration/adapters/trial_resources.py`、`services.py`、`tasks.py`、`models/sync.py`；前端 `trials/TrialResources.tsx`。

**测试文件：**新增 `test_trial_resources.py`、`test_trial_recruitment.py`、`modules/integration/tests/test_trial_resource_adapter.py`。

**输入/产物：**消费有效试标与项目权限，产出可追踪的本地请求、明确接口状态和最小外部契约。尚无真实端点时不能宣称推荐/招聘实际可用。

- [ ] 写无权限调用、跨项目候选伪造、未批准借调不能加入、重复结果不重复关联、无接口配置不假称“无候选”的测试。
- [ ] 推荐先空闲池，明确空结果才进入其他项目；超时/鉴权失败显示失败原因，不触发错误业务判断。
- [ ] 内部候选查询校验有效人员和项目范围；无合适人员时展示 PM 提报招聘入口，不自动发起外部请求，不增加本期已取消的人员来源限制开关。
- [ ] 保存候选来源及稳定标识，展示所需最小个人信息；不暴露来源项目敏感详情。推荐过期需重新查询，不用陈旧快照直接确认到位。
- [ ] 借调只建立申请与返回结果边界，不建设对方审批流。approved 与人员关联写入同一事务，不能重复加入。
- [ ] annotation 调 hr 服务建 TRIAL 招聘需求；人数/要求/项目/申请/试标一致，外部返回没有员工号也不能按姓名自动入人员主库。
- [ ] 本地请求先持久化，再 `on_commit` 投递；补偿任务扫描待投递记录，处理“数据库已提交但消息投递失败”的窗口，不只依赖一次 Celery 调用。
- [ ] 失败请求保留，有限重试、手动重试、最后错误码/时间可查；不记录 Token、完整候选隐私或原始敏感载荷。
- [ ] 未配置适配器返回明确 NOT_CONFIGURED，重试动作禁用并给出配置说明。假数据适配器只用于测试，不能在生产中伪装为真实人才系统。
- [ ] 模拟验证 AC-017～024、037～038、AC-API-001～010 的协议行为，并在报告标为“契约测试，不是实际对接”。

### P6：外部联调

**主要文件：**P5 适配器实现及 `integration` 的接收路由、收件箱服务；新增 `docs/runbooks/trial-resource-integration.md`，更新集成测试。

**需对方提供：**推荐/借调/招聘各系统负责人、测试 URL、认证方式与凭证交付渠道、请求/返回样例、事件 ID/版本语义、稳定人员标识、限流、超时和重试约定；无需在聊天或 Git 中粘贴密钥。

- [ ] 先将实际协议与 P5 契约对齐，确认 provider+external_request_id+event_id 的命名空间；事件重放和乱序有确定规则。
- [ ] 接收端先认证/验签、时效及重放检查，后落收件箱，再调用业务服务；绝不因“已有飞书回调”就直接复用未验签对外入口。
- [ ] 重复相同事件返回幂等结果；相同事件 ID 不同载荷进入冲突处理，不静默覆盖。未知外部请求关联、缺字段、已结束项目均记录可见异常，不推进业务。
- [ ] 发送超时结果不明时复用同一幂等键查询/重试，不新建第二条招聘需求；以对方事件版本控制乱序，不能仅按到达时间覆盖。
- [ ] 实测推荐有结果/无结果/接口失败、借调批准/拒绝、招聘到位/关闭/失败及重复回调，保存脱敏关联 ID 和结果证据。
- [ ] 外部不可用时明确列为阻塞项，P1～P4 可独立验收，但不能将 P6 打勾。

### P7：整体验收、升级与交付

**主要文件：**`tests/e2e/project-specs/intake-trial.spec.ts`、`tests/e2e/run-project-e2e.py`、`apps/erp-server/tests/test_intake_trial_migrations.py`、新运维文档；按新增实际命令更新 `README.md` 和相关 CI。

- [ ] 运行完整工程校验；迁移漂移必须为零，OpenAPI 再生成没有无法解释的差异。
- [ ] 用非超级用户 PMO、PM-001、PM-002 和专用外部身份完成验收；Session 合成身份仅在隔离测试工具，不新增生产测试登录后门。
- [ ] 演练“草稿→补齐→双 PM 抢占→修改申请→退回重提→通过→成功”和“失败→缺材料拒绝→复盘→结束不能重试”。
- [ ] 演练撤回重新承接后的旧 PM 失权、父子摘要隔离、旧 URL/API 越权、无 CSRF 写入被拒绝，以及同时审核/撤回。
- [ ] 恢复副本上跑完整迁移：旧项目/申请/编号和审计数量不丢失，历史权限关联不变，骨架数据未伪造。
- [ ] 确认 Compose 启动会执行 migrate；真实升级须先备份并验证恢复、停写、执行完整迁移、初始化权限模板、检查健康和烟测，再开放新流程。
- [ ] 失败先关闭新写入并前向修复；已有新数据时不盲目反向迁移删字段。恢复备份需评估并确认备份后的数据损失。
- [ ] 交付代码/迁移清单、命令结果、未解决项、角色操作手册、外部联调报告。用户未授权时不自行合并 main 或发布。

## 8. 测试方法与真实命令

本节命令依据当前仓库脚本核对；**本轮只编写计划，没有执行下列测试或升级。** 实施时先核对脚本未变化，再记录逐条真实结果。

### 8.1 工程基础（仓库根目录）

```powershell
pnpm install --frozen-lockfile
uv sync --project apps/erp-server --locked --dev
pnpm verify:frontend
pnpm verify:backend
pnpm api-client:generate
pnpm contracts:check
git diff -- contracts/openapi/schema.json packages/api-client/src/generated/schema.d.ts
docker compose -f deploy/compose/compose.yaml config --quiet
pnpm test:e2e
uv run --project apps/erp-server python tests/e2e/test_runner_safety.py
pnpm test:e2e:project
```

`verify:frontend` 当前依次执行 lint/typecheck/Vitest/build；`verify:backend` 执行 Ruff check/format、Django check、makemigrations --check --dry-run、Pytest。前后端新增测试放入现有发现目录。修改契约后的 diff 是本批预期变化，不要求它与旧版本完全相同；重复生成后应稳定。

### 8.2 只读数据库预检（后端目录、核实目标后）

```powershell
Set-Location apps/erp-server
uv run python manage.py project_v1_preflight
uv run python manage.py showmigrations
uv run python manage.py migrate --plan
```

这些命令不等于已升级。真实 `migrate --noinput` 只在 P7 授权发布窗口执行；测试在独立 PostgreSQL 18 数据库完成。

### 8.3 每批定向测试（后端目录；对应测试文件完成后执行）

```powershell
uv run pytest tests/test_requirement_intake.py
uv run pytest tests/test_project_applications.py tests/test_project_claim_concurrency.py
uv run pytest tests/test_project_review.py tests/test_project_review_concurrency.py
uv run pytest tests/test_project_trials.py
uv run pytest tests/test_trial_resources.py tests/test_trial_recruitment.py
uv run pytest tests/test_intake_trial_migrations.py
```

首次编写失败测试时记录预期规则为何失败，而不是把依赖安装失败算作 TDD 红灯。修复后跑定向测试和全量回归。前端以 `pnpm test:web` 执行，关键 E2E 加入现有 project-specs 并复用专项 runner。

### 8.4 关键断言示意（P2 测试内，变量由该测试构造）

```python
before_name = requirement.name
claimed = services.claim_requirement(
    pm_actor,
    requirement.id,
    {"version": requirement.version, "idempotency_key": "claim-case-001"},
)
application = services.save_application(
    pm_actor,
    claimed["application_id"],
    {"version": claimed["version"], "project_name": "申请侧修订名称"},
)
requirement.refresh_from_db()
assert requirement.name == before_name
assert application["project_name"] == "申请侧修订名称"
```

上述 service 名称和响应键为第 6 节拟定契约，不是当前仓库已实现的函数。测试必须先建立真实合成用户、角色权限、人员绑定、完整 AVAILABLE 需求，不用 superuser 绕过权限。

并发测试复用 `tests/test_project_v1_concurrency.py` 已有多连接辅助方法；同时创建返回“一成功、一冲突”，最终按数据库查询断言恰好一条有效申请。还要模拟写审核/审计失败，验证事务全部回滚。

## 9. 需求到验收的覆盖矩阵

| 原文章节/案例 | 开发阶段 | 必须留下的证据 |
| --- | --- | --- |
| §1 范围、§2 权限 | P0～P7 | 权限矩阵、API 越权测试、范围外功能无入口 |
| §3 状态与流程 | P0、P2～P4 | 冻结状态图、命名命令、不可跳转测试 |
| §4；AC-REQ-001～008；AC-001～006 | P1/P2 | 草稿、缺失字段、只读需求池、批量维护、并发单赢家 |
| §5；AC-PRJ-001～009；AC-007～014 | P2/P3 | 来源快照独立、退回重提、撤回新申请、固定审核 |
| §6；AC-TRIAL-001～013；AC-015～030 | P3～P6 | 试标时间、资源支线、失败复盘、结果纠正 |
| §7；AC-DATA-001～010；AC-031～040 | P1～P7 | 单一权威数据、关联一致、历史轮次、幂等、迁移 |
| §8；AC-ERR-001～011 | P1～P6 | 异常不改状态、失败保留可重试、操作审计 |
| §9 验收准备/拒收条件 | P7 | 非超级用户与真实 ERP/PostgreSQL E2E，未测项明确 |
| §10；AC-API-001～010 | P5/P6 | P5 mock 契约报告；P6 真实外部请求/回调结果分别记录 |

评审不得只看页面截图：至少核对 API、数据库状态/约束、历史审计和权限失败路径。接口预留、mock 通过、真实服务联通是三个不同交付状态。

## 10. 当前立即可做的下一步

1. 编号永久不变、客户变更不改号已确认。P0 剩余优先确认 **新编号格式/生成时机、撤回后的项目身份复用及保留字段类型**；阶段时间自动记录、PA/QA 非必填及两个业务字段移除均已纳入，不再询问已移除字段的类型。
2. 同时统一“可承接/待承接”与需求/申请/项目状态口径，确定草稿/待补充删除规则。
3. 确认后从 P1 开发需求池，不先做人才推荐算法，也不先搭完整招聘系统。
4. 每完成一批演示一个真实可操作闭环；P3 后即可试用立项审核，P4 后验证内部试标，再处理外部联调。

执行方式可选“当前会话按阶段顺序执行”，或在用户明确选择后拆分子任务。无论采用哪种方式，P0 阻塞项未确认前不编造字段、不变更原库。

## 11. 本次文档自审结果

- 已读取正文和 39 张嵌入表，覆盖原文十章及 AC-001～040，并映射模块级验收编号。
- 已区分仓库已有功能、JSON 骨架、工作区未提交状态机和拟开发能力。
- 已标明原文冲突，不将 PMO 审核、重新承接项目身份、角色代办等推荐决策伪装成既定事实。
- 已考虑旧创建/改派/修改接口旁路、撤回后 PM 可空约束、OneToOne 迁移、历史编号与旧状态读取。
- 已将批量需求维护、原始需求独立、复盘、外部未配置/重复/乱序/结束后回调纳入计划。
- 仅新增本计划与配套基线；未修改业务代码、原始飞书内容、现有 Migration 或业务数据库。
