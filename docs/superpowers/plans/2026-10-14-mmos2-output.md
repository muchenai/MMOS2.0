# MMOS 2.0 产出收集分计划

> **For agentic workers:** 使用 executing-plans 逐任务执行，测试通过后分别提交。

**Goal:** 把来源表保存成可同步、可追溯、可按源删除的项目产出事实。
**Architecture:** `integration` 提供只读表格与文件快照；`annotation` 拥有配置、事实、任务和超期业务申请；`approval` 仅维护待办。
**Tech Stack:** 见总计划。
**Spec:** [最新规则及总体验收](2026-10-14-mmos2-delivery.md)。

## Global Constraints

- 缺列不拒绝整表；缺失值不是 0；不能跨项目按姓名合并外部人员。
- 定时同步只处理最近 15 天，配置提交不立即同步，旧配置事实不因更换链接直接删除。
- 缺少稳定人员身份或无法归属的行单独异常；不能猜来源中的个人、父记录或金额。
- 有明确源删除证据才移除对应业务记录与业务历史；最小删除日志不保存被删除事实完整正文。

## Task 1：源定位、配置和缺列校验

**Files:**
- 新建 `apps/erp-server/src/modules/integration/dto/project_tables.py`、`feishu/table_client.py`、`use_cases/project_tables.py`；在本模块 `services.py` 显式导出。
- 新建 `apps/erp-server/src/modules/annotation/models/output_facts.py`、`output_schemas.py`、`output_api.py`、`use_cases/output_sources.py`，调整现有配置模型、`models/__init__.py`、`services.py` 及路由注册。
- 新建 `apps/web-admin/src/features/output/OutputPage.tsx`、`OutputSourceForm.tsx`、`api.ts`；现有项目详情产出配置入口复用同一表单和权限。
- 测试 `integration/tests/test_project_tables.py`、`annotation/tests/test_output_sources.py`、前端 `features/output/OutputSourceForm.test.tsx`。

**Interfaces:**
- `integration.services.resolve_project_table_source(url)` 返回实际资源类型、文档、子表、视图标识，不返回 Token 或用户个人数据。
- `integration.services.read_project_table_source(locator, date_from, date_to)` 返回标准快照 DTO：行及稳定来源键、存在的列、缺失列、完整性、范围和异常；读取适配器不写业务事实。
- `annotation.services.save_output_source(actor, project_id, data)` 返回配置版本、状态、缺列及可同步标记；领域层先校验 PM/PA/开发权限。

- [x] 先写下列行为测试并运行确认失败：

```python
def test_missing_optional_column_does_not_reject_configuration(output_fixture):
    result = output_fixture.configure(headers=["工号", "日期", "姓名", "产出量"])
    assert result["status"] == "CONFIGURED"
    assert "有效产出量" in result["missing_columns"]
    assert output_fixture.sync_jobs_count() == 0
```

`output_fixture` 在本任务的 `annotation/tests/conftest.py` 定义，封装普通 PM、项目、表格快照替身和公开配置服务；不连接真实飞书或业务数据库。

- [x] 为解析器建立包含 Sheets `sheet`、Base `view`、Wiki、歧义视图及非法 URL 的参数化测试，URL 不使用字符串拼接发请求。
- [x] 实现稳定子表定位，缺少参数或无法确定唯一子表则拒绝；先校验再替换配置，同项目校验中只允许一个请求。
- [x] `.xlsx`/`.csv` 经受控文件入口与 Storage 使用；记录逻辑来源和文件版本；新依赖锁定并说明为什么现有运行时不足。
- [x] 添加配置 Migration、标准字段清单及权限目录；新数值字段允许空值。旧 `ProjectWorkRecord` 保持原历史用途，不写外部事实到 `ProjectMember`。
- [x] 补接入弹窗、缺列提示、来源状态、保存成功刷新及权限撤销清理。
- [x] 运行 `uv run pytest src/modules/annotation/tests/test_output_sources.py src/modules/integration/tests/test_project_tables.py`（在 `apps/erp-server`）；前端运行对应 Vitest、ESLint、TypeScript；生成客户端并单独提交。

## Task 2：事实同步、异常和安全删除

**Files:**
- 新建 `annotation/use_cases/output_sync.py`、`output_queries.py`、`output_deletion.py`；扩展模型、任务及服务。
- 新建 `annotation/tests/test_output_sync.py`、`test_output_deletion.py`，前端 `OutputTasks.tsx`、`OutputDetail.tsx`、`OutputPersonDetail.tsx`。

**Interfaces:**
- `annotation.services.execute_output_sync(job_id)` 从任务冻结配置读取，原子保存本次正常事实和异常；返回处理、异常、更新及已核实删除数量。
- `annotation.services.output_person_records(actor, project_id, person_key, query)` 分页返回当前项目的所有正常历史事实，按日期及更新时间倒序。
- `annotation.services.verify_output_source_deletions(job_id)` 只核验本任务对应来源；不可用证据标记待核实，不执行删除。

- [x] 为重放、缺列不清空旧值、内外部身份、日期/数值错误、父子不重复累计写失败测试。

```python
def test_failed_or_partial_source_read_never_deletes_saved_facts(output_fixture):
    output_fixture.sync_complete([{"record_key": "r1", "产出量": "10"}])
    output_fixture.sync_incomplete([])
    assert output_fixture.fact_exists("r1")

def test_confirmed_source_deletion_removes_fact_and_business_history(output_fixture):
    output_fixture.sync_complete([{"record_key": "r1", "产出量": "10"}])
    output_fixture.confirm_deleted("r1")
    assert not output_fixture.fact_exists("r1")
    assert not output_fixture.fact_history_exists("r1")
    assert output_fixture.deletion_audit_count() == 1
```

- [x] Base 使用原生记录键；Sheets/File 不使用行号，生成项目/子项目/人员/工作类型/日期业务键；同次重复业务键全部异常，不自动选择最后一条。
- [x] 原始字段、缺列信息与规范化列分开保存；数值用 Decimal，工号按文本读取；外部姓名只去首尾空白，不模糊匹配。
- [x] 保存父记录来源关系并区分汇总/明细，未知关系不能猜；项目汇总显示不得再加一次已含明细的父记录。
- [x] 对完整分页、同一表页及读权限前提建立删除核验。视图不可见记录必须核验原表，读取失败或权限错误不能作为不存在证明。退役配置不被新源覆盖删除。
- [x] 删除对应业务事实和业务修订，保留操作者、来源标识、数量、时间、原因的操作日志；不能误删共享人员或其他项目记录。
- [x] 人员页面正常待确认/已确认均展示，无可定位工号的外部人员通过项目内姓名键展示；无新增确认或编辑事实按钮。
- [x] 对修改并发、迟到旧任务和失效配置检查来源版本；用数据库事务、任务持久状态和唯一约束避免重复更新。
- [x] 对服务运行 Pytest；前端覆盖筛选、分页、异常和人员详情；生成契约、按总计划验证并独立提交。

## Task 3：调度、超期审核和运行记录

**Files:**
- 调整 `annotation/tasks.py`、`erp_server/settings/base.py`；扩展 `approval/use_cases/business_tasks.py`、`todos.py`、审批 DTO 和前端待办。
- 新建 `annotation/use_cases/output_requests.py`、`tests/test_output_requests.py`；新建 `tests/e2e/project-specs/output-collection.spec.ts` 并登记匹配清单。

**Interfaces:** `annotation.services.request_output_sync(actor, project_id, data)` 返回无需审核的待执行任务或超期待审核申请；`review_output_sync(actor, request_id, data)` 通过后排队，驳回不读源、不改变事实。

- [x] 先测试边界，例如北京时间 2026-10-14：9 月 30 日至 10 月 14 日无需超期审批，9 月 29 日需审批；开发可直执行。
- [x] 使用固定审批类型 `PROJECT_OUTPUT_BACKFILL`，待办审核仍回调本模块公开服务；PMO 不能修改项目或日期。
- [x] 同一项目执行中/待审核禁止再次请求；停用配置终止未执行请求，不中断正在使用冻结配置的工作。
- [x] Beat 设置 Asia/Shanghai，每天 00:00、周五 13:00；任务去重、有限重试、最终失败记录及恢复扫描沿用现有任务样板，不自行发明业务审核时限。
- [x] 通知提交事务后执行，失败不反转同步成功；通知不带人员产出原文或金额明细。
- [x] 用真实隔离 HTTP 完成配置→直接同步→异常→超期待办→PMO通过→刷新，飞书读取由协议替身模拟；再运行总计划验证并提交。

## 第一批实施状态（2026-10-14）

第一批交付时仅任务 1 已完成，实现与验证见 [产出来源接入](../../runbooks/output-source-onboarding.md)。第一批扩展既有配置与变更模型，不保存业务产出事实。

## 第二批实施状态（2026-10-14）

任务 2—3 已实现：独立产出事实、修订、异常、安全删除、主动和定时同步、固定超期审核、恢复扫描及站内通知。用户已确认以“人员类型＝项目汇总”区分汇总行。任务和个人明细使用独立权限，当前来源汇总不重复计算退役来源，通知的任务入口按当前项目数据范围判断。

全量验证结果与运行约束见 [产出同步第二批](../../runbooks/output-collection.md)。最终源码审查与修复复审通过；全量最终门禁通过，本批独立提交。第一批和第二批均未合并或部署到局域网服务。后续月度出勤、子项目立项、审批后建群仍属于后续批次。
