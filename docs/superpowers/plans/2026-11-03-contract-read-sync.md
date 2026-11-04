# Contract Read Synchronization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking. No production synchronization during development.

**Goal:** 将飞书合同默认视图的 40 个字段同步为公司范围内的财务只读查询，排除 65 个月份费用列。

**Architecture:** integration 负责来源、白名单过滤、分页和任务协调；annotation 负责合同投影和权限查询。按稳定源 ID 幂等更新，保留失败前成功值，不产生任何财务交易。

**Tech Stack:** Django 5.2/Python 3.13/PostgreSQL 18/Celery，React 19/TypeScript/Ant Design，现有飞书适配器。

**Spec:** D:/work/agent_knowledge/output/2026-11-03-contract-read-sync-design.md（用户已确认）；飞书文档 Tg0jd9WbkowkVJxIc2acAgm2n8g，第 74 版合同章节。

## Global Constraints

- 2026-11-03 后续明确确认：当前可见源元数据只返回35字段，先接入可读字段；规范40字段保留，缺失5项标记“源字段未提供”，不填零不推算。缺少合同扫描件附件、合同月数、月均费用、预算科目、本月费用不阻止其余字段同步；真实字段映射以只读预检报告为准。

- 每周调度，具体星期/时间未确认；保存和启用前要求显式配置，不凭空设默认执行时刻。
- 不更新飞书源、不补传附件、不新增编辑删除合同、不执行 OCR/AI、不重算公式、不影响项目成本/票款/日记账。
- 月份费用字段 2026-08费用至2031-12费用共65项全部排除；非月份命名公式字段仍保留。
- 源空值保留缺失，不填0；附件三字段独立；单价/数量/工位数保留文本。
- 不迁移业务库、不启用真实调度；仅隔离样本验证。不得复制生产合同正文到测试仓库。

## 文件边界及新增服务

- 新增 `integration/use_cases/contract_fields.py`：固定规范及过滤，禁止原始 JSON 持久化。
- 新增 `integration/use_cases/contract_sync.py`：分页、状态机、generation、防重入与有限重试。
- 新增 `integration/models/contract_sync.py`，在现有 models/__init__.py 显式导出来源及任务模型。
- 新增 `annotation/models/contract_read.py`，显式导出合同只读投影模型；不删改 legacy_finance.CompanyContract。
- 新增 `annotation/use_cases/contracts.py`、`annotation/contract_api.py`，由现有路由组注册。
- 新增 `integration/contract_api.py` 管理来源配置和同步任务，通过 services 调用。
- 修改两模块 services.py、integration/tasks.py、权限目录及能力查询。
- 新增 `apps/web-admin/src/features/contracts/{ContractsPage.tsx,ContractDetail.tsx,ContractSyncPanel.tsx}`；修改 app/navigation.tsx 和实际路由注册入口。
- 测试：`integration/tests/test_contract_fields.py`、`test_contract_sync.py`；`annotation/tests/test_contract_read.py`；前端对应测试。

原计划公共服务（具体实现以代码和生成契约为准）：
- `filter_contract_fields(raw: dict, mapping: dict[str,str]) -> dict`：mapping 是规范字段名到真实源 ID，返回规范字段名键的白名单数据。
- `integration.services.request_contract_sync(actor, *, source_id, idempotency_key) -> dict`。
- `integration.services.execute_contract_sync(job_id: int) -> str`。
- `annotation.services.apply_contract_source_row(*, source_id, source_record_id, generation, values) -> str`。
- `annotation.services.mark_contract_scan_complete(*, source_id, generation, seen_record_ids) -> int`。
- `annotation.services.list_contracts(actor, *, search, contract_type, status, offset, limit) -> dict`。
- `annotation.services.get_contract(actor, *, contract_id) -> dict`。

## Task 1: 固定白名单与源元数据预检

- [ ] 使用 lark-doc 读取原文合同章；使用 lark-base 的 URL 解析与字段元数据命令核实文档引用的合同表、默认视图及字段 ID。仅读取结构，不导入合同记录；权限不足按 lark-shared 流程，不换身份绕过。
- [x] 写入以下 40 个规范名常量，结合实际元数据保存配置映射；无证据不填写虚构 ID：

```python
CONTRACT_FIELDS = (
    '合同编号', '申请编号', '合同名称', '合同类型', '合同扫描件',
    '双签合同附件', '合同附件（超链接）', '申请事由', '工位数', '合同状态',
    '签订日期', '合同开始日期', '合同到期日期', '甲方名称', '乙方名称',
    '甲方银行账户信息', '乙方银行账户信息（含账号、开户行、名称）', '单价',
    '数量（面积/台数等）', '合同总金额', '标的物（项目/用途/地点）',
    '合同主要条款（付款周期/单价/计价方式/付款周期及方式等）',
    '负责人', '创建人', '创建时间', '最后更新时间', '合同期', 'AI提取结果',
    '合同扫描件附件', '人工已复核', '智能文档处理错误', '智能文档处理文件ID',
    '智能文档处理状态', '合同月数', '月均费用', '预算科目', '本月费用',
    '采购发生月份', '采购发生金额', '是否物资采购',
)
```

- [x] 写失败测试：

```python
from modules.integration.use_cases.contract_fields import CONTRACT_FIELDS, filter_contract_fields

def test_allowlist_drops_unknown_and_monthly_expenses():
    assert len(CONTRACT_FIELDS) == 40
    result = filter_contract_fields(
        {'name_id': '样例合同', '2026-08费用': 99, 'unexpected': 'sensitive'},
        {'合同名称': 'name_id'},
    )
    assert result == {'合同名称': '样例合同'}
```

- [x] 使用隔离的 Python 虚拟环境和纯测试配置确认字段测试红灯；未使用原计划的 `pnpm test:backend` 命令。
- [x] 实现过滤为白名单映射的交集投影，未知键不进入结果；配置验证拒绝重复源 ID、未知规范键、错误类型。额外测试65列全排除，同时保留本月费用、月均费用和合同月数。
- [x] 对附件/人员/超链接的嵌套数据显式投影必要属性，不能因为顶层白名单而保存无限制子结构。类型不符抛安全错误码，不把原始值写日志。

## Task 2: 模型与只读权限

- [x] 写数据库测试：公司/来源/源记录身份唯一，同名不同 ID 可共存，generation 过期拒绝，源空值不补零，旧合同骨架未被修改。
- [x] 新增 typed 合同投影及受控 whitelist snapshot；源字段专门分组序列化，不允许 arbitrary JSON 进入公开输出。来源配置关联现有应用凭据引用，不保存新明文令牌。
- [x] 来源/任务模型保存映射版本、视图、启停、下次运行、运行 generation、成功/失败计数和安全错误码；新迁移由当前叶节点生成。
- [x] 合同完整查看、配置管理、同步/重试和任务记录查看分别授权并检查公司范围；PM/PMO 不因项目权限自动获得合同权限。
- [x] 写越权测试：列表、详情、附件、同步任务和猜测 ID 均由服务端拒绝；源负责人不自动授权。

## Task 3: 分页读取和任务一致性

- [x] 使用合成适配器写测试：第一页正常第二页异常、单行失败、同名不同源、重复任务、源删除、映射改动并发、附件无法访问。
- [x] 请求层传白名单字段；接口不支持时适配层立即过滤。禁止保存完整响应及月度字段原值到日志、错误详情或任务参数。
- [x] 来源锁和数据库 generation 一起控制任务；分页重复 token 判失败，设置请求超时、页数与总记录上限以有界终止。重试配置必须有限，配置未完成不启用调度。
- [x] 每条经 annotation.services 应用；匹配唯一源身份与 generation。正常行更新，异常行保留上次成功数据并记录安全原因；重复重试不重复新增。
- [x] 完整扫描且无异常才调用 mark_contract_scan_complete；局部失败不得将未扫描记录标缺失。缺失仅表示本次未读取到，不修改合同状态、不删除。
- [x] 任务恢复与人工重试保留同一逻辑任务身份，重试幂等；旧 generation 不得晚到覆盖新快照。财务统计和收支表无任何写入。

## Task 4: API、页面与验证

- [x] 新增列表/详情 GET 与受限来源配置、手动同步接口，不新增合同业务 CRUD。
- [x] 列表列按原文：编号、名称、类型、甲乙方、合同状态、签订/开始/到期日、金额、负责人。按编号/名称搜索，类型/状态筛选，分页在权限过滤之后。
- [x] 详情展示40字段，按原文8组组织；3类附件独立，空值“未提供”。源超链接只允许安全协议，附件仅受控下载或源授权入口，显示失败而非绕过源权限。
- [x] 同步面板显示更新时间及计数，错误脱敏；用户无法修改合同业务字段。
- [x] `pnpm api-client:generate`；前端使用生成客户端，不手写重复 DTO。
- [x] Vitest 覆盖空值、40字段、65列排除、状态原样、403 清理、失效数据提示；隔离库相关 pytest、Ruff、Django check、迁移漂移和权限测试。
- [ ] Playwright 财务只读列表/详情/筛选/附件失败与无权限流程，保存运行截图。运行 `pnpm verify:static`、`pnpm typecheck` 和相关前端测试。
- [x] 实际源映射未核实或可见范围不足时，不宣称真实同步验收通过。上线单独确认每周时间并备份迁移；本计划执行不启动业务同步。

## 执行状态与验证（2026-11-03）

只读元数据预检可见 35 个来源字段，另 5 个规范位置标记“源字段未提供”；65 个月份费用列排除。实现已用隔离合成数据验证：相关后端组合 576 项、合同 API 11 项、前端组合 95 项通过；合同 403 时序修复后另跑合同相关 57 项。隔离浏览器成本 4 项、合同 1 项通过并保存截图。这些不是完整测试或真实来源验收；上方未勾选的混合项含尚未完成的真实环境操作。

真实应用身份字段可见范围、ACL、首次同步及每周时间仍待核实；未执行真实同步、权限授予、业务库迁移、服务发布、提交或远端 CI。
