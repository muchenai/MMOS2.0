# 兼职结算 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. 初稿仅交付方案的状态已被后续实施授权及文末实施记录取代。提交、合并、推送和部署仍分别按用户授权执行。

**Goal:** 在财务中提供兼职结算查询、附件人员明细、项目成本归集和支出关联，直接复用现有审批、人员与日记账能力。

**Architecture:** 以 integration.FinanceApprovalRecord 的 PROJECT_PAYMENT 记录为唯一审批及应付事实；兼职结算是它的增强视图。integration 负责来源同步与固定附件证据，annotation 负责人员明细、身份关联、项目成本及日记账分配；权限、审计和文件基础设施沿用现有模块。新增的是业务缺口，不新增独立付款主表、审批引擎、人员主库或财务服务。

**Tech Stack:** React 19 + TypeScript + Vite + Ant Design；Python 3.13 + Django 5.2 LTS + Django Ninja + Django ORM；PostgreSQL 18 + Redis + Celery；现有 openpyxl、cryptography 和 Django default_storage/TOS。

**Spec:** [需求原文快照，第 8 版](../specs/2026-11-17-part-time-settlement-requirements.md)，来源为[飞书开发交付文档](https://zx6w57w0j34.feishu.cn/docx/OJgidcUenovoWqxpZ9ycidiRnpb)。用户另行明确：“已有的功能直接复用”。

## Global Constraints

- 管理端：React 19 + TypeScript + Vite；页面统一使用 Ant Design，不再引入 HiUI。
- ERP：Python 3.13 + Django 5.2 LTS + Django Ninja + Django ORM。
- 数据与异步：PostgreSQL 18 + Redis + Celery；所有环境统一主版本。
- 跨模块写操作必须调用目标模块 services.py 的公开服务，不得跨模块直接保存对方 Model。
- 数据库变更必须使用 Django Migration；已应用 Migration 不得改写。
- 字段未确认时只建立模块、接口边界、测试底座与文档，不猜测数据库字段和审批流程。
- 不规定未确认的接口协议、数据库物理结构、同步间隔、超时、容量或性能数值。
- 项目付款全部属于兼职付款，不另设付款类型筛选。
- 已通过审批金额、附件及原始业务明细不可人工覆盖；不再业务复审，不按内容去重。
- 只有真实银行支出日记账体现实际支出；审批通过、附件解析、人员关联和成本归集都不生成银行流水。
- 页面只放必要标题、标签、操作和错误；按钮和标签用 2–4 字；空状态一句且不超过 10 字。
- 浏览器验收统一用 ChatGPT 内置浏览器；自动化测试结果与实际浏览器验收分别报告。
- 常规实现使用固定 codex/develop 工作区；若需隔离使用独立 detached worktree，不创建需求专属分支，不嵌套工作树，不并发修改 main。
- 提交、合并、推送、部署分别按用户授权执行。

## 1. 方案基线与判断范围

- 核对日期：2026-11-17。
- 代码核对基线：main 的 `579aad1f81628eb3caa1f43d71d473cd61674c66`，目录 `D:/project/Intelligent Business Analysis Platform`；仅只读检查。
- 文档保存工作区：`C:/Users/Administrator/.codex/worktrees/journal-bank-transfers/Intelligent Business Analysis Platform`，起点 `aef895e04e0f0f347fbe833f69ba9ffc1cd1d8cf`。该旧工作区的代码不是本方案的实现基线。
- 执行前重新核对最新 main/develop 与未提交文件，尤其是银行日记账、报销抵借款和人员库的新增变化。
- 本文的“现有”有代码依据；“建议”是工程设计；第 3 节是尚未定案的业务选择。文档已审批不等于功能已接入或验收通过。
- 复用偏好另见[共享经验](D:/work/agent_knowledge/wiki/experiences/2026-11-17-mmos兼职结算优先直接复用已有功能.md)，以本次用户要求及需求原文为准。

## 2. 直接复用清单与实际缺口

下表所有代码路径相对仓库根目录，依据上述 main 基线核对。

| 能力 | 直接复用 | 本次补齐 |
| --- | --- | --- |
| 项目付款审批事实 | integration/models/finance_approval.py 的 FinanceApprovalRecord | 通过后的字段固定、来源异常诊断；不再建第二份应付 |
| 单条读取、事件更新、重试 | integration/use_cases/finance_approval_reads.py、FinanceApprovalReadJob、现有 Celery/事件入口 | 全量历史分页编排与持久进度；当前客户端只实现单实例 fetch_instance |
| 附件取得与文件存储 | integration/feishu/finance_approval_attachments.py、finance_approval_downloads.py、default_storage | 固定附件条目及原文件、逐附件/逐行解析与断点恢复 |
| 附件下载页面 | FinanceApprovalRecordPage.tsx、ApprovalDetailSections.tsx、SourceApplication.tsx | 抽出可复用内容组件；保留稳定附件条目 ID，不能用筛选后的数组下标代替来源 |
| 外部人员身份及编号 | annotation.models.ExternalWorkSubject、external_output_identity.py 中已有编号逻辑 | 专用证件保存/检索、全局身份判断、财务待关联；不另建人员主库 |
| 支出与付款额度 | CashJournalEntry、CashJournalAllocation、finance_payment_targets.py | 现有追加能力继续使用；补已保存关联的修改与解除 |
| 操作审计、幂等、并发 | CashJournalOperation、CashJournalRevision、公共结算锁、现有审计服务 | 新动作纳入同一机制，避免两个页面各算额度 |
| 项目成本查询 | annotation/use_cases/operations/project_costs.py、aggregation.py、cost_detail.py | 按审批唯一标识保存一次成本事实，与现有产出估算成本明确区分 |
| 权限、路由、表格与搜索 | IAM 能力、现有财务/人员组件、Ant Design、生成 API Client | 人事只读本模块全部数据、受控完整证件查看；不授予整个财务模块 |
| 处理记录 | 来源读取结果、操作审计 | 汇总展示各阶段状态，不新建业务审核流程 |

**不能误当作已有能力的四点：**

1. 当前附件下载会重新取源并检查匹配条目，尚不是“通过时固定原文件”的完整实现；重复相同引用也需要按来源出现位置区分。
2. ExternalWorkSubject 尚无专用身份证字段；不能拿 external_ref 或 contact_info 存身份证。
3. 现有日记账支持追加业务关联，但明确拒绝修改已保存关联；解除和重分配要在原日记账命令中补齐。
4. 当前审批输出的 cost_status 仍为空；现有经营成本主要按产出及单价估算，不能宣称审批成本已可直接入账。

## 3. 已确认并实施的业务口径

用户在实施阶段确认了下列口径，覆盖初稿的待定建议。来源未提供的日期、身份或金额仍保持未知。

| 编号 | 事项 | 已确认方案 | 影响任务 |
| --- | --- | --- | --- |
| D1 | 审批结算成本与估算成本、利润 | 估算与审批结算成本分列，利润暂用原口径，不简单相加或自动替换 | T4、T6、T7 的成本报表验收 |
| D2 | 成本归属期间 | 来源无明确结算期间时按实际审批通过日期归属；通过日期也缺失时保留未知，不取同步时间 | T4 的周期报表 |
| D3 | 人员匹配范围 | 现有外部人员库全部历史身份及合并关系，不按当前项目缩小，不纳入 HR.Person | T3 的匹配范围、身份存储 |
| D4 | 同名异证 | 先待关联，财务确认后关联已有人员或按原 EXT 编号规则新建并关联；不覆盖、合并旧身份 | T3 的分支行为 |

联调时开发需要核实的事实，不额外变成产品审批流程：

- 实际审批定义、总金额/项目/附件控件、状态值、时间字段、币种与附件取得路径。
- 全量接口可访问范围、分页/时间窗口约束；频率、有限重试及超时沿用可配置运行机制，在真实约束核验后记录数值。
- 实际填写的模板：文本证件、金额单元格、文件编码、重复附件的稳定定位方式。
- 当前经营报表中有无已计入的同源审批成本；必须通过审批身份映射核对，不能凭金额和项目相似猜测。
- 附件仍保持原文件和原权限；若真实来源权限无法满足人事“本模块全部附件可读”，需记录缺口并明确配置，不能以扩大其他财务权限解决。

## 4. 页面与用户流程

建议只新增财务菜单“兼职结算”，路由 `/finance/part-time-settlements`。财务审批下原“项目付款”保留现有入口，共享审批 ID、应付金额及支出结果；不在此需求顺带删除导航。

| 页面 | 内容 | 操作 |
| --- | --- | --- |
| 结算记录 | 审批编号、项目、审批状态、审批金额、已付/未付、附件/成本/付款状态 | 搜索、筛选、详情；财务刷新/失败重试 |
| 人员明细 | 姓名、人员编号、脱敏证件、项目、审批编号、明细金额、关联状态 | 搜索、详情；财务处理待关联；财务/人事按需查看证件 |
| 结算详情 | 审批信息、人员明细、支出关联、处理记录 | 下载附件、重试、关联人员；有日记账权限时进入既有“关联管理” |
| 日记账关联管理 | 既有支出与业务分配 | 新增、修改、解除分配；操作后各入口同步显示结果 |

- 主搜索直接输入项目名称、项目编号或审批编号，点击搜索或按 Enter 提交；不再要求先搜后选项目。
- 状态使用明确筛选项，不增加“付款类型”。
- 刷新是需求明确要求的飞书同步操作，财务保留一个入口；不重复设置表格重载按钮。人事没有刷新、重试或关联操作。
- 共享详情内容，不把旧页面整体嵌入新路由。原页自动跳转规则不得把兼职结算/人事访问强制跳回旧财务页。
- 人事即使没有通用财务工作区权限，也能进入本模块；菜单和后端都仅开放本模块。流水展示只提供相关分配及其必要支付信息，不能借此浏览整本日记账。
- 完整证件仅按需请求，支持“查看/隐藏”；关闭、换记录、离开、重新进入均脱敏，不进持久缓存。
- 不增加“发佣”“确认到账”“重审”“生成支出”等入口。

## 5. 数据与模块边界

### 5.1 事实及唯一性

| 事实 | 所属模块 | 复用/新增原则 |
| --- | --- | --- |
| 审批、来源状态、金额、来源项目 | integration | 复用现有 FinanceApprovalRecord；唯一性包含 app_id、tenant_key、source_instance_code，不仅取显示编号或裸实例字符串 |
| 审批通过后的附件清单及原文件证据 | integration | 在现有来源模型/关联数据上扩展固定清单、存储引用和下载结果；保留每次出现的条目 |
| 结算原始明细及技术解析问题 | annotation | 最小新增业务数据；唯一键为审批、固定附件条目、工作表、原始行号 |
| 人员身份、证件、补号与确认 | 人员所属模块 | 复用人员主键和编号；证件存储位置随 D3 定案；来源行仍保留，不靠人员合并明细 |
| 审批成本归集事实 | annotation | 一个审批一份有效成本；复用已存在同源归集，不创建第二份应付 |
| 真实支出和有效业务分配 | annotation | 复用 CashJournalEntry、CashJournalAllocation 和版本/审计/幂等操作 |
| 读取/解析/归集任务状态 | 对应事实所属模块 | 复用租约、任务与失败恢复机制；各阶段单独记录成功，不用一个 completed 覆盖所有结果 |

此表是逻辑设计，不承诺固定表数量或 Migration 编号。T0 定案后按真实迁移图生成新增迁移；不得改旧迁移、猜测历史字段或把本计划中的建议当已存在的表。

### 5.2 固定来源与异步执行

~~~text
飞书项目付款 -> 同一 FinanceApprovalRecord
                  |
                  +-> 审批通过 + 金额/项目明确 -> 审批成本归集
                  |
                  +-> 固定附件清单 -> 下载原文件 -> 解析原始行 -> 人员匹配
                  |
现有银行支出 -----> 有效分配 -----------------> 已付/未付投影
~~~

- 成本和支出资格不等待附件或人员完成。
- 来源读取后，在现有租约/代次/配置版本校验通过的事务中落库；网络下载在事务外，最终写入前再次校验，旧 worker 不得覆盖新结果。
- 审批通过时分别固定已成功取得的金额、项目依据和附件清单。尚未取得的字段保持未知，不能把下载失败当空清单；重试只补缺失。
- 同一固定来源再次出现不同金额、项目依据或附件内容时，保留原成功依据，记录异常；不改成本或分配。
- 附件身份以固定清单中的来源控件、稳定引用及出现序位区分。现有 attachment_reference 已去除临时签名参数，可在验证稳定性的前提下复用；内容散列只作证据，不能跨附件去重。
- 没有稳定来源定位时报告附件定位失败，不挑“看起来一样”的文件替换。
- 成功保存后用 transaction.on_commit 投递 Celery；投递失败和进程中断由持久任务恢复。外部通知/调度失败不能反向伪称 ERP 事务失败。
- 自动任务使用限定来源范围及任务身份，不借用超级管理员或财务登录态。人工入口核验真实用户、权限、数据范围、版本和幂等键。
- integration 通过 annotation.services 发起成本/明细处理；annotation 通过 integration.services 读可信固定来源/文件引用，不导入对方 use_cases。

### 5.3 四种金额保持独立

| 项目 | 验收示例 | 依据 |
| --- | --- | --- |
| 应付 | 10,000 元 | 审批总金额 |
| 项目审批成本 | 10,000 元，仅一次 | 审批总金额 + 来源项目 |
| 附件明细合计 | 9,000 元 | 保留的原始行；部分读取时明确为部分，不冒充完整合计 |
| 已付 / 未付 | 6,000 / 4,000 元 | 有效支出分配 / 审批应付减有效支出分配 |

解除上述 6,000 元分配后，应付与成本保持 10,000 元，已付 0、未付 10,000 元，银行流水及余额不变。这里的“已付”不代表已验证每位兼职到账。

## 6. 开发任务

按任务交付可独立检查的行为。每个任务先补能暴露缺口的行为测试，再实现最小扩展；复杂数据库/权限测试复用当前仓库的合成数据工厂，不照猜测字段创建模型。所有测试只操作隔离测试库。

### Task 0: T0 核验接入及定案业务规则

**文件：** 更新本计划第 3 节；新增 `docs/runbooks/part-time-settlement.md` 记录实际映射、权限范围、历史读取进度和失败恢复方式，不写凭证或真实证件。

**输入/输出：** 输入为来源文档、实际财务配置和 D1–D4；输出为已确认决策、脱敏表单字段样本、可复现的附件取得证据及真实填表样本。

- [x] 核对最新 main/develop、工作区状态与相关已合并功能；记录实施起点。
- [ ] 核验三种审批状态的真实控件、来源币种和时间；未取得的时间标为空。
- [x] 只读验证来源列表分页能力、实际权限范围及全部附件定位；不把配置初始化命令当历史导入。
- [x] 完成 D1–D4 决策，记录成本周期和身份范围的明确含义。
- [ ] 检查已有项目成本事实与历史审批映射；有冲突的条目列为待处理，不按姓名/金额自动归并。
- [x] 在隔离环境建立测试前置：现有财务、HR、PMO、无权账号，已有银行账户与人民币支出，合成人员、重复附件和跨年分页响应。
- [x] 输出验收前置结果；真实附件取不到时如实标记，不能用空模板证明接入成功。

### Task 1: T1 复用审批链路，补全量读取与固定来源

**修改：**
- `apps/erp-server/src/modules/integration/feishu/finance_approval_client.py`
- `apps/erp-server/src/modules/integration/dto/finance_approval_source.py`
- `apps/erp-server/src/modules/integration/use_cases/finance_approval_source.py`
- `apps/erp-server/src/modules/integration/use_cases/finance_approval_reads.py`
- `apps/erp-server/src/modules/integration/models/finance_approval.py`
- `apps/erp-server/src/modules/integration/services.py`、`tasks.py`

**新增：** `apps/erp-server/src/modules/integration/use_cases/finance_approval_history.py`；对应新增迁移由执行时生成。

**测试：** 修改 `apps/erp-server/tests/test_finance_approval_source.py`、`test_finance_approval_records.py`；新增 `test_part_time_source_sync.py`。

**接口边界：**
- 沿用 observe_finance_approval_event、retry_finance_approval_read、process_finance_approval_read_job 的调用链。
- 拟新增公开入口 `start_part_time_history_sync(actor, *, idempotency_key) -> dict`，返回同步任务标识及状态；actor 必须有现有财务读取权限。
- 拟新增任务入口 `process_part_time_history_sync(run_id) -> None`；按已保存配置/游标继续，幂等发现实例后复用原单条读取链路。
- 拟新增可信只读入口 `part_time_source_snapshot(record_id, *, generation) -> dict`，仅内部用；返回来源范围、固定版本、状态、金额、币种、来源项目、本地项目匹配结果、固定附件条目及完整性。失效版本拒绝处理，不返回新旧混合数据。

**动作与验证：**

- [x] 在 source 测试中加入下例。函数复用该测试文件现有 client_for/source_body 与合成凭证 fixture；未知状态先保留到来源 DTO，再由归一化层标记未知且禁止成本/付款。
~~~python
def test_project_payment_preserves_unknown_source_status():
    client, _ = client_for(
        source_body(status="SOURCE_NEW_STATE"),
        definitions={"PROJECT_PAYMENT": DEFINITION},
    )
    source = client.fetch_instance("PROJECT_PAYMENT", INSTANCE)
    assert source.status == "SOURCE_NEW_STATE"
~~~
- [x] 执行该文件，确认新用例因现状拒绝未知状态而失败；原“非字符串状态”测试继续保留。仅对本需求的 PROJECT_PAYMENT 扩展未知枚举处理，其他审批类型保持既有规则。
- [x] 补历史分页测试：跨月跨年、多页、单条失败、重复实例、断点恢复、空页但仍有游标、配置变更、租约丢失。下一页失败不清空已成功数据，游标未结束不能全量成功。
- [x] 在客户端内接入经核实的列表能力，按服务实际窗口分页；不猜协议、不默认只读本月/本年。自动同步复用现有事件入口，并补按配置运行的漏事件恢复。
- [x] 加入来源固定测试：历史首次 APPROVED 与 PENDING 转 APPROVED 同效；固定金额/附件不被新响应覆盖；缺字段只补缺字段；金额/项目成功但附件异常时仍保留可用依据。
- [x] 将固定来源写入与 generation/lease/config 校验放在现有锁和事务内；成本及附件处理在提交后投递，未投递任务可恢复。
- [x] 复跑 source/records/新增 sync 测试，检查其他三类财务审批未改语义。

**交付条件：** 已有与新入口使用同一审批记录；完整扫描有可追溯范围，失败可续读；通过依据不能被重试改写。

### Task 2: T2 固定原文件，解析全部结算附件

**修改：**
- `apps/erp-server/src/modules/integration/feishu/finance_approval_attachments.py`
- `apps/erp-server/src/modules/integration/use_cases/finance_approval_downloads.py`
- `apps/erp-server/src/modules/integration/models/finance_approval.py`
- `apps/erp-server/src/modules/integration/services.py`
- `apps/erp-server/src/modules/annotation/services.py`、`models/__init__.py`

**新增：**
- `apps/erp-server/src/modules/integration/use_cases/finance_approval_archive.py`
- `apps/erp-server/src/modules/annotation/models/part_time_settlement.py`
- `apps/erp-server/src/modules/annotation/use_cases/part_time_settlement_parser.py`
- `apps/erp-server/src/modules/annotation/use_cases/part_time_settlement_import.py`
- `apps/erp-server/tests/test_part_time_settlement_parser.py`
- `apps/erp-server/tests/test_part_time_settlement_import.py`

**接口边界：**
- 拟新增 integration 公开任务 `archive_part_time_attachment(record_id, attachment_id, *, generation) -> None`；只保存固定条目的原字节与存储引用，成功后通知 annotation 处理，不替代 source 列表。
- 拟新增 annotation 公开任务 `import_part_time_attachment(record_id, attachment_id, *, generation) -> None`；通过 integration 公开读取入口获得已归档内容，按来源位置幂等落行。
- 纯解析接口 `parse_settlement_workbook(content: bytes) -> ParsedSettlement`，拟在 parser 文件定义下列返回类型；完整身份只在受控服务内流转，禁止将对象直接作为 API 输出或日志。

~~~python
from dataclasses import dataclass, field
from decimal import Decimal

@dataclass(frozen=True)
class ParsedLine:
    row_number: int
    name: str
    identity_number: str = field(repr=False)
    amount: Decimal
    remark: str

@dataclass(frozen=True)
class ParseIssue:
    row_number: int | None
    column: str | None
    code: str

@dataclass(frozen=True)
class IdentityObservation:
    row_number: int
    name: str
    identity_number: str = field(repr=False)

@dataclass(frozen=True)
class ParsedSettlement:
    sheet_name: str
    lines: tuple[ParsedLine, ...]
    issues: tuple[ParseIssue, ...]
    identities: tuple[IdentityObservation, ...]
    identity_scan_complete: bool
~~~

**动作与验证：**

- [ ] 用合成文件先写下例，确认解析入口尚未实现导致失败；后续用真实模板的脱敏副本补充格式测试。此测试验证原始重复行和行号，不能改为金额去重。

~~~python
from io import BytesIO
from decimal import Decimal
from openpyxl import Workbook
from modules.annotation.use_cases.part_time_settlement_parser import (
    parse_settlement_workbook,
)

def test_parser_retains_original_duplicate_rows_and_positions():
    book = Workbook()
    sheet = book.active
    sheet.title = "打款明细（请在此表填写）"
    sheet.append([
        "自由职业者姓名(必填)", "身份证号(必填)",
        "明细金额(单位:元)(必填)", "备注",
    ])
    # 合成占位身份，仅测试文本保真，不表示有效居民身份。
    row = ["合成人员", "000000000000000000", "12.30", "本次备注"]
    sheet.append(row)
    sheet.append(row)
    sheet.append([None, None, None, None])
    buffer = BytesIO()
    book.save(buffer)
    result = parse_settlement_workbook(buffer.getvalue())
    assert [(line.row_number, line.amount) for line in result.lines] == [
        (2, Decimal("12.30")), (3, Decimal("12.30")),
    ]
    assert result.lines[0].identity_number == "000000000000000000"
    assert result.issues == ()
~~~

- [x] 定位唯一指定工作表，第 1 行按已确认列名映射，第 2 行起读取，跳过完全空白行，不读“填表说明”；不对 1000 行截断。
- [x] 使用 Decimal 保真解析元金额，超过 2 位小数不四舍五入；证件数值化、截断或公式无法可靠取得文本时保留技术错误，不补位、不用科学计数法还原。原文未给证件校验算法，不在此增加真伪审查。
- [x] 单行失败保留工作表/行/列/错误码；有效行正常保存。身份字段可确定但金额失败时，仍通过 identities 保存必要身份观察，纳入同名多证件判断；这些观察与有效行中的证件使用同样的受控存储，不向普通 API 暴露。任何可能影响身份汇总的未读取部分都使 identity_scan_complete 为 false。
- [x] 分离“文件归档成功”“解析完成”“全部身份已扫描”。失败文件与全部空白的成功文件不能用相同状态表达；部分成功的金额合计不得伪装成全量。
- [x] 通过 default_storage 保存原文件；保存中断允许重用同一条目的存储证据，禁止按内容 hash 合并两个条目。下载/解析沿用现有资源保护，有限制时明确失败，不静默截断。
- [x] 加数据库唯一约束，验证两份相同内容附件各一行 -> 首次 2 行、重试 2 行、并发仍 2 行；模拟中断后只补缺行；已成功业务内容不被后续不同字节覆盖。
- [x] 复跑 parser/import 和既有 test_finance_approval_attachments.py，核对受控原文件访问及失败重试。

**交付条件：** 全部附件可追溯、同源重试不增行、不同来源不去重；附件失败不影响已取得的审批金额/项目、成本或支出关联资格。

### Task 3: T3 复用人员身份，补匹配、待关联和受控证件

**前置：** D3、D4 已明确；T2 提供原始来源行、identities 中的可靠身份观察及身份扫描完整性。

**修改：**
- `apps/erp-server/src/modules/annotation/models/execution.py`
- `apps/erp-server/src/modules/annotation/use_cases/external_people.py`
- `apps/erp-server/src/modules/annotation/use_cases/external_output_identity.py`
- `apps/erp-server/src/modules/annotation/models/part_time_settlement.py`
- `apps/erp-server/src/modules/annotation/services.py`
- `apps/erp-server/src/modules/iam/permission_catalog.py`

**新增：**
- `apps/erp-server/src/modules/annotation/use_cases/part_time_settlement_identity.py`
- `apps/erp-server/tests/test_part_time_settlement_identity.py`
- `apps/erp-server/tests/test_part_time_settlement_permissions.py`

**接口边界：**
- 拟新增公开内部任务 `match_part_time_settlement_people(record_id, *, generation) -> None`，使用来源固定版本及完整性，不接受前端传入身份证作为可信依据。
- 拟新增人工服务 `link_part_time_settlement_person(actor, line_id, data) -> dict`，data 只接受目标身份、PMO 确认结果、当前版本、幂等键；不接受修改审批项目、原始姓名、原始金额、原始证件。
- 拟新增 `reveal_part_time_identity(actor, line_id) -> dict`，返回经权限核验的完整号码；列表、搜索候选和普通详情只返回脱敏值。
- 人员创建继续使用 create_external_subject 的编号逻辑，由 annotation.services 对外提供入口；其他模块不得直接导入 external_output_identity。
- 如果 D3 包含 HR，先在 hr.services 增加有明确字段合同的查询/补号服务及独立测试；不能把 HR 表单 JSON 中出现 identity_number 当成已经有可复用的统一证件索引。

**行为矩阵（每行落成独立测试）：**

| 测试名 | 输入和动作 | 必须断言 |
| --- | --- | --- |
| test_exact_identity_reuses_subject_across_approvals | 两次审批多行同一完整证件 | 仅一人员身份，所有来源行保留 |
| test_unique_name_fills_empty_identity_after_complete_scan | 全库唯一同名缺号，全部附件同名仅一证件 | 补号，原人员 ID/编号不变 |
| test_partial_attachment_never_fills_by_name | 另一附件下载失败，当前只有一姓名证件 | 不补号、不基于不完整集合新建来绕过歧义 |
| test_exact_match_can_proceed_during_partial_scan | 附件部分失败，已读行证件准确命中 | 可关联命中人员，其他行继续待处理 |
| test_multiple_names_or_identities_stay_pending | 全库多人同名，或跨附件同名多证件 | 待关联，不覆盖、不自动建人 |
| test_concurrent_identity_creation_is_unique | 两事务同时处理相同证件 | 唯一约束兜底，只一人员；失败方重读并复用 |
| test_concurrent_blank_identity_fill_cannot_overwrite | 两审批同名不同证件同时尝试补同一人 | 只允许一次补空，另一保留冲突 |
| test_manual_link_requires_confirmation_and_same_identity | 无确认/同证件/缺证件/异证件目标分别提交 | 无确认拒绝；同证件关联；确认后可补空；异证件拒绝 |
| test_settlement_does_not_change_roster_or_profile_notes | 导入旧项目付款，人员目前在别项目 | 当前项目、入退场日期、备注、HR 任职不变 |
| test_module_identity_access_is_scoped | 财务/人事/PMO/无权用户请求列表及完整查看 | 财务既有范围；人事本模块全部；PMO/无权拒绝；普通响应无完整号码 |
| test_identity_audit_has_no_sensitive_value | 查看、补号、失败、重复关联 | 审计仅含对象/动作/操作者/时间/结果，不含完整证件或行正文 |

**动作：**

- [x] 先建立矩阵用例及当前失效证据；D4 的两种策略只实现最终选定的一种，不同时保留隐藏开关。
- [x] 按完整证件优先匹配；姓名规则在经确认的全人员范围内判断，不能按操作者可见项目缩小后得出“唯一”。
- [x] 既有 merged_into 等身份先按现有合并规则解析规范身份；多条历史证件冲突要待关联，不能重新造人绕开冲突。
- [x] 无历史需补/待确认对象才新增，只写姓名、证件、既有编号及必要技术来源；未提供业务资料留空。不以导入成功自动升级其他“身份已核实”语义。
- [x] 设计专用证件保存及唯一检索。建议复用现有 cryptography 依赖，以可恢复密文保存完整值、带密钥摘要精确查重；不以普通 hash 代替受控保存。密钥配置、版本与轮换要覆盖，禁止写死密钥、在普通 JSON/日志/公开编号放证件。
- [x] 补号、建人、关联写入使用事务、版本、数据库唯一约束及现有审计；并发失败不丢来源行，重读后明确复用或转待关联。
- [x] 注册模块能力并在后端同时检查角色授权与记录范围；HR 只读不能因可查看全部而获得重试、绑定或现金写权限。
- [x] 运行 identity/permissions 以及 annotation/tests/test_external_people.py；验证未更改原人员库项目范围与在项筛选。

**交付条件：** 同证件一个身份、每条付款来源仍在；待关联是身份问题，不能改变付款、成本或项目归属。

### Task 4: T4 按审批总额归集成本，复用现有成本查询

**前置：** T1 的可信通过来源；D1/D2 的报表口径已定。可分别验收“成本事实一次保存”和“按确认口径进入经营报表”，两项都完成后才声称成本功能交付。

**修改：**
- `apps/erp-server/src/modules/annotation/models/part_time_settlement.py`
- `apps/erp-server/src/modules/annotation/services.py`
- `apps/erp-server/src/modules/annotation/use_cases/operations/project_costs.py`
- `apps/erp-server/src/modules/annotation/use_cases/operations/cost_detail.py`
- `apps/erp-server/src/modules/annotation/use_cases/operations/aggregation.py`
- `apps/erp-server/src/modules/integration/use_cases/finance_approval_records.py`

**新增：** `apps/erp-server/src/modules/annotation/use_cases/part_time_settlement_cost.py`、`apps/erp-server/tests/test_part_time_settlement_cost.py`。

**接口边界：**
- 拟新增公开内部服务 `ensure_part_time_approval_cost(record_id, *, generation) -> None`：通过 integration.services 获取当前可信固定快照；已通过、项目唯一、金额已取得时，以审批唯一身份幂等写成本。
- 拟新增只读服务 `part_time_cost_projection(record_ids) -> dict`：按审批 ID 批量返回成本金额、归集状态、失败诊断和确认后的期间；属于内部投影，最终用户访问由所属查询服务核验。
- 不接受来自前端的成本金额、人工税差或“按附件合计重算”。

**先落测试：**

| 测试名 | 行为 |
| --- | --- |
| test_cost_uses_approved_amount_without_attachments_or_people | 审批 10000，附件失败/人员待关联 -> 项目成本事实 10000 |
| test_pending_rejected_or_unmatched_project_has_no_cost | 审批未通过、金额未取得或项目未唯一匹配 -> 不成功，不造金额 0 |
| test_historical_and_new_approval_share_cost_identity | 首次读历史已通过和后续通过均同一归集规则 |
| test_retry_and_concurrency_write_cost_once | 重复刷新、并发、任务恢复 -> 同审批有效成本只一份 |
| test_committed_cost_is_reused_after_status_update_failure | 成本已保存但任务状态更新中断 -> 重试识别已有事实，不再累计 |
| test_existing_cost_adoption_does_not_double_count | 有可核验同源旧成本 -> 接管原事实，不新记第二份 |
| test_cash_reallocation_never_changes_approval_cost | 分配/修改/解除 -> 只改已付未付，成本金额/项目/期间保持 |
| test_report_does_not_add_estimate_and_approved_cost_twice | 按 D1 的最终口径验证经营总成本及利润；不把两套成本无条件相加 |
| test_cost_period_never_defaults_to_sync_time | 按 D2 的日期字段归属；缺来源日期保留缺口 |

- [x] 测试失败后，先实现审批成本唯一事实及已有归集识别，再连接现有项目成本查询。
- [x] 金额、项目和来源版本在同一事务内核对；已归集同审批与来源不一致时记异常，不覆盖旧成本。
- [x] 成本失败保存原因并允许恢复；不得把失败的归集当付款失败，也不能只把状态置成功而未保存成本。
- [x] 按 D1/D2 调整现有查询，不建立另一份利润计算器；保留现有试做费和产出估算规则中不属于本次结算的部分。
- [x] 复跑新成本测试及受影响项目经营报表测试，对同一项目核对来源金额、成本明细、总额、利润四层一致。

**交付条件：** 审批成本有唯一来源且真实进入已确认的项目成本口径；不受附件/人员/付款进度影响，不重复累计。

### Task 5: T5 在现有日记账补修改、解除分配

**修改：**
- `apps/erp-server/src/modules/annotation/models/cash_journal.py`
- `apps/erp-server/src/modules/annotation/use_cases/operations/cash_commands.py`
- `apps/erp-server/src/modules/annotation/use_cases/operations/cash_business_links.py`
- `apps/erp-server/src/modules/annotation/use_cases/operations/cash_queries.py`
- `apps/erp-server/src/modules/annotation/use_cases/operations/cash_link_facts.py`
- `apps/erp-server/src/modules/annotation/use_cases/operations/cash_adjustments.py`
- `apps/erp-server/src/modules/annotation/cash_schemas.py`、`cash_api.py`、`services.py`
- `apps/erp-server/src/modules/integration/use_cases/finance_payment_targets.py`
- `apps/web-admin/src/features/operations/CashBusinessAllocations.tsx`、`CashRecords.tsx`

**测试：** 新增 `apps/erp-server/tests/test_cash_allocation_changes.py`；回归既有 test_cash_journal.py、test_finance_payment_targets.py、test_cash_link_facts.py、test_cash_adjustments.py、test_expense_loan_offsets.py。

**接口边界：**
- 沿用 cash_append_allocations，不在兼职结算新做“付款确认”接口。
- 拟新增 `cash_change_allocation(actor, entry_id, allocation_id, data) -> dict`。
- 拟新增 `cash_unlink_allocation(actor, entry_id, allocation_id, data) -> dict`。
- data 使用既有版本及幂等键机制，修改包含新的目标审批/金额，解除保留原因和旧引用；返回现有日记账序列化结果。准确 DTO 按已有现金路由模式生成，不另发通用整行修改权限。

**动作与关键断言：**

- [x] 先补服务/API 测试：10000 应付分配 6000；减至 4000；改分到另一有效审批；解除到 0；两边剩余额度和两个审批视图结果一致。
- [x] 再补竞争测试：同一支出分给两个审批、同一审批来自两笔支出、同幂等键重发、同键不同内容、旧版本、并发超限。无权重放也必须被拒绝。
- [x] 复用组织结构锁 -> CashBook 锁 -> 业务行锁的既有顺序；在短事务内校验来源、有效银行支出、币种、权限、现有引用、版本与双方剩余额度。
- [x] 修改时先在同一事务的计算中释放原分配占用，再检查新目标，整体成功才保存；任一步失败保留原有效分配。
- [x] 解除保留可审计历史，优先在原分配模型扩展有效性与既有 Revision 快照，不硬删。迁移须让现有分配保持有效，不改变现金事实。
- [x] 系统性检查所有聚合读取点，统一“有效分配”的定义：日记账未分配余额、审批已付/未付、候选额度、关联详情、退款上限、抵借款占用及报表。不能只在新页面过滤解除记录。
- [x] 已有退款 return_of、冲销、抵扣等引用必须保留并校验净额；会破坏既有依赖的改动明确拒绝，不通过删除引用绕过限制。本次不扩大退款专项。
- [x] 每次修改/解除同时更新版本、有效分配和审计；现金收入、支出、银行账户与余额、审批成本均保持不变。
- [x] 页面调用原日记账能力；跳转或打开现有管理面板时带审批上下文，不克隆一套支出编辑页。
- [x] 回归现金及报销抵借款测试，验证内部转账仍不可关联经营业务，原费用报销/对公付款/借款规则不被 PROJECT_PAYMENT 新页面绕开。

**交付条件：** 原入口与新入口共用一套可审计分配及额度；只改业务关联不会新增、删除或修改真实银行收支。

### Task 6: T6 查询投影、页面、权限与 API 契约

**修改：**
- `apps/erp-server/src/modules/annotation/api.py`、`services.py`
- `apps/erp-server/src/modules/annotation/use_cases/finance_capabilities.py`
- `apps/erp-server/src/modules/integration/use_cases/finance_approval_access.py`
- `apps/erp-server/src/modules/integration/use_cases/finance_approval_records.py`
- `apps/erp-server/src/modules/iam/permission_catalog.py`
- `apps/web-admin/src/app/navigation.tsx`、`AppRoutes.tsx`
- `apps/web-admin/src/features/finance-approvals/FinanceApprovalRecordPage.tsx`
- `apps/web-admin/src/features/finance-approvals/ApprovalDetailSections.tsx`、`SourceApplication.tsx`

**新增：**
- `apps/erp-server/src/modules/annotation/part_time_settlement_api.py`
- `apps/erp-server/src/modules/annotation/part_time_settlement_schemas.py`
- `apps/erp-server/src/modules/annotation/use_cases/part_time_settlement_queries.py`
- `apps/erp-server/tests/test_part_time_settlement_queries.py`
- `apps/web-admin/src/features/part-time-settlements/PartTimeSettlementsPage.tsx`
- `apps/web-admin/src/features/part-time-settlements/PartTimeSettlementDetail.tsx`
- `apps/web-admin/src/features/part-time-settlements/PartTimeSettlementPeople.tsx`
- `apps/web-admin/src/features/part-time-settlements/api.ts`、`access.ts`
- `apps/web-admin/src/features/part-time-settlements/PartTimeSettlementsPage.test.tsx`

**接口边界：**
- 拟新增 `part_time_settlements(actor, *, search, approval_status, read_status, payment_status, offset, limit) -> dict`。
- 拟新增 `part_time_settlement_detail(actor, record_id) -> dict`。
- 拟新增 `part_time_settlement_lines(actor, *, record_id, search, association_status, offset, limit) -> dict`，record_id 允许为空用于人员明细总览。
- 列表分页沿用现有 items/total/offset/limit 契约；record_id 始终是原 FinanceApprovalRecord ID。
- 查询层联合读取来源、原始行、成本和日记账分配，各模块经公开投影提供数据。普通列表/详情不得含完整证件；金额用既有精确字符串序列化。
- 仅在模块专用查询/受控附件入口给予 HR 全量读取。不能调用被旧通用财务角色门禁挡住的入口后再在前端忽略错误，也不能放宽通用 finance_workspace。
- 同步/重试调用 T1/T2 已有链路；人员处理调用 T3；成本状态来自 T4；现金写入只走 T5。

**动作与验证：**

- [x] 后端先测试搜索/筛选/分页、统计总数和模块范围；以财务受限项目、HR 全部项目、PMO/无权账号做列表、详情、附件、完整证件及所有写入口测试。
- [x] 对 HR 关联流水只输出本审批必要的日期/账户/摘要/分配金额；其他审批分配、无关现金记录和账户管理操作不可因本模块权限泄漏。
- [x] 数据库查询按审批 ID 批量取得汇总，避免逐行重新请求飞书或逐条计算成本；过滤之后的 total 与数据范围保持一致。
- [x] 前端先测试搜索按钮与 Enter 触发请求、无需选择项目、切换条件重置分页、旧响应不覆盖新查询、空态与服务端失败。
- [x] 抽取原审批详情的内容组件，复用来源信息、附件、读取结果和支付展示；路由、操作能力由所属页面传入，避免来回跳转。
- [x] 验证 HR 能进入新页面但不能进入无关财务页；财务可重试、关联，HR 无操作按钮且直接请求也拒绝。
- [x] 验证完整证件只在点击后取回；隐藏、换人、关闭、权限变更、重新进入清除显示与组件缓存。不把完整号码放路由、localStorage、sessionStorage 或普通错误。
- [x] 生成 OpenAPI 与 API Client，页面使用生成请求；实际变化已同步至 contracts/openapi 和 packages/api-client，提交留待单独授权。
- [x] 运行新页面及旧 FinanceApprovalsPage、CashJournal、navigation 的相关 Vitest，验证旧入口显示同一审批与额度。

**交付条件：** 功能可从财务菜单到达，HR 权限局限本模块；复用组件和真实服务完成同一条业务链，未增加业务说明段落或重复操作入口。

### Task 7: T7 历史接入、综合回归与交付

**文件：** 更新 `docs/runbooks/part-time-settlement.md`、本计划任务状态；如运行配置增加，更新现有 README、环境示例与 Compose 对应项，不另建部署方式。

- [x] 在隔离库完整执行迁移图，保留已有表/权限 ID/人员 ID/审批 ID/银行记录；检查新约束对历史数据的影响，冲突必须可定位。
- [x] 用固定来源样本跑历史分页、全量重跑、后续事件更新与漏事件恢复；范围不完整时不能写“历史全量完成”。
- [x] 按第 7 节覆盖需求原文第 10 章全部验收案例，记录“通过/不通过”及证据；未执行的不写通过，产品交付仍未验收。
- [ ] 完成第 8 节代码检查和回归；既有失败需在未修改基线复现并单列，不删除断言或放宽权限以让测试通过。
- [x] 用 ChatGPT 内置浏览器验收财务、HR、PMO/无权账号主流程、窄屏、搜索、重复操作、身份证隐藏和日记账返回。内置浏览器不可用时明确记录未验收，不用外部浏览器结果替代。
- [x] 核对全链路未产生自动支出、额外审批、当前项目改派或个人到账推算。
- [x] 交付代码/契约/新增迁移/操作手册/验收记录；用户后续授权提交时才提交，授权合并时再检查最新 main 串行集成。
- [ ] 实际全量接入和运行服务变更按授权安排。关闭新入口/任务不得删除已归档证据、付款关联或成本事实；回滚需要对应版本与迁移兼容，不能删表回滚。

## 7. 需求覆盖与核心验收

| 需求章节 | 交付任务 | 关键证据 |
| --- | --- | --- |
| 1、11 范围及不包含 | 全局约束、T0、T7 | 一审批一事实；无发佣/税费/个人到账/新审批/导出改造 |
| 2 角色权限 | T3、T6 | 财务原范围；HR 本模块全部只读；PMO 仅线下确认；直接请求不能越权 |
| 3 状态流转 | T1–T6 | 审批/附件/人员/成本/付款独立；历史直接落真实状态 |
| 4 审批同步 | T0、T1 | 对应真实控件、跨年分页、未知状态、断点恢复、通过依据固定 |
| 5 附件读取 | T2 | 原始条目不去重；同源行不重复；行错误可定位；未知金额非零 |
| 6 人员资料 | T3 | 全库判断、全附件身份汇总、并发唯一、人工确认、当前在项不变 |
| 7 证件显示 | T3、T6 | 后端脱敏、按需完整查看、隐藏复位、日志无完整值、原附件权限保留 |
| 8 应付与分配 | T5、T6 | 一笔支出多业务/一业务多支出、双方限额、共享额度、修改解除后现金不变 |
| 8 审批成本 | T4 | 10000/9000/6000 示例；历史接管及重试只记一次；符合已确认报表口径 |
| 9 异常审计 | T1–T7 | 成功证据不被失败覆盖；有限恢复；写入原子性；来源状态不被技术状态替代 |
| 10 开发验收 | T7 | 每条原文案例对应测试/浏览器证据，未通过项明确记录 |

必须包含的综合场景：

1. 审批总额 10000、明细 9000、实际分配 6000 -> 成本 10000、应付 10000、已付 6000、未付 4000；附件差异不触发重审或调账。
2. 附件失败且人员待关联 -> 审批金额/项目已明确则成本照常归集、日记账可关联；后补附件不新增成本或现金。
3. 两份不同条目的相同文件、每份一行 -> 初次/重试/并发都恰好两行；同证件只一人员身份。
4. 两附件同名异证，其中一个暂失败 -> 未完成必要身份汇总前不能凭已读文件补空证件。
5. 日记账关联解除 -> 状态允许回退，银行余额和审批成本不变；旧项目付款和新兼职结算同时更新。
6. 来源后续金额/附件异常变化 -> 已成功证据固定，诊断可见，不自动改成本与分配。
7. HR 查看本模块全部审批/金额/附件/相关流水，完整证件按需取得；刷新、人员关联、现金写入全部拒绝。
8. 既有项目产生审批结算成本 -> 现有估算成本不被无条件重复叠加；归属期不取同步时间。

## 8. 验证命令与报告边界

以下保留可复现的检查命令，初稿“当前只写文档”的状态已由实施记录取代。整合后的局部回归、内置浏览器实测、完整回归未通过/超时范围及真实来源限制见[开发验收记录](../../runbooks/part-time-settlement-acceptance.md)。命令在实施工作区根目录运行。

后端使用仓库已有独立临时 PostgreSQL/Redis 测试入口。它运行 check、迁移漂移检查、完整迁移和 Pytest；不得把当前运行服务的业务数据库作为测试库。

~~~powershell
pnpm test:backend --jobs 1 --file tests/test_part_time_source_sync.py --file tests/test_part_time_settlement_parser.py --file tests/test_part_time_settlement_import.py --file tests/test_part_time_settlement_identity.py --file tests/test_part_time_settlement_permissions.py --file tests/test_part_time_settlement_cost.py --file tests/test_cash_allocation_changes.py --file tests/test_part_time_settlement_queries.py
~~~

每个任务开发时只选本任务已创建/改动的测试文件，不把尚不存在的文件当已收集测试。跨现金、权限、人员和成本变更完成后进行完整后端回归：

~~~powershell
pnpm test:backend --jobs 2
pnpm verify:static
pnpm api-client:generate
pnpm contracts:check
pnpm typecheck
pnpm --filter @mmos/web-admin exec vitest run src/features/part-time-settlements/PartTimeSettlementsPage.test.tsx src/features/finance-approvals/FinanceApprovalsPage.test.tsx
pnpm test:web
pnpm build:web
git diff --check
~~~

- API Client 生成前使用本仓库已配置的安全开发/测试环境；不得顺便对运行数据库执行迁移。
- verify:static 包含共享 Python/Ruff 静态入口与 ESLint。只有修改检查工具时额外执行 pnpm verify:test-tools。
- 最终报告分开列局部测试、完整本地回归、指定提交的远端 CI、内置浏览器实际验收、真实来源联调；不能互相代替。
- 实际 Feishu 读取、生产数据迁移、服务更新和历史全量执行的状态必须单列；合成样本通过不等于真实源已接通。

## 9. 交付顺序与方案状态

建议依次交付：

1. **审批基础闭环：** T0–T1，拿到可信且固定的同一审批事实。
2. **附件与人员：** T2–T3，原文件、原始行、人员复用及待关联。
3. **成本与现金：** T4–T5，按确定口径归集成本，补原日记账关联修改/解除。
4. **页面与验收：** T6–T7，共享组件、模块权限、历史联调及完整验收。

这四步属于同一个交付范围，不把“暂缓成本”或“只显示原型”当全部需求完成。D1–D4 已定案并实施；真实指定模板实样和全部历史导入仍按独立验收边界记录。

初稿历史状态为仅形成开发方案及第 8 版需求快照、实现未开始。该状态已由后续实施授权和下方实施记录取代。T1–T7 开发与最终修复已整合，实际浏览器主流程已验证。完整回归的已知失败、超时和真实来源未完成项不计为验收通过。尚未提交、合并、推送或部署。



## 2026-11-17 实施记录

T1–T7 实现及分任务评审已完成，整体评审和浏览器发现的权限投影、重试幂等键、关联资格与人员历史刷新问题已修复并复核。修复整合至 `codex/develop` 后，314 项后端、186 项前端回归通过；后续基线对照发现的三项新权限转换登记遗漏已补齐，追加 56 项权限覆盖回归通过，数量不与此前用例相加。静态/类型/构建/契约/Django/迁移漂移检查通过。代表性历史对象迁移保留与 HR/项目成员/参与日期不变已验证。

完整前端尝试的 45 项失败在未修改基线中复现相同错误；完整后端尝试两分片在历史迁移中超时，不声明全部测试通过。21 项需求证据、完整回归分类和内置浏览器结果统一见[开发验收记录](../../runbooks/part-time-settlement-acceptance.md)。真实填充模板、全部可访问历史导入和运行部署验收仍待执行；这些未完成项不能由合成测试替代。
