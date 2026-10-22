# Multi-project Attendance Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans. Work task-by-task and maintain checked evidence.

**Goal:** 一张月度飞书出勤表可预览确认并安全归入多个项目。

**Architecture:** 一份总批次冻结来源，多份项目子单复用既有审核与有效事实；integration只读解析，annotation授权/确认/生效。

**Tech Stack:** React19/TypeScript/AntDesign、Django5.2/Ninja/ORM、PostgreSQL18/Celery；不增加依赖。

**Spec:** docs/superpowers/specs/2026-10-22-multi-project-attendance-design.md

## Global Constraints

- 同工号同项目全部重复行异常；跨项目允许；不自动求和、不猜名称身份、不创建人员或项目。
- 不改原库、不部署、不推送合并。仅隔离测试数据库与合成夹具，不能记录真实工资数据。
- 原始行号/来源/版本保留；快照版本不一致拒绝。按项目逐项授权，提交/查看/审核分离。
- 确认时间判断逾期；保留现有审核、有效值、并发和历史保护。前端只用生成客户端。
- 每任务先失败测试再实现。提交前 pnpm verify:static；实际测试环境由控制器提供，不自行连接生产数据库执行migrate。

### Task 1: 固定模板只读解析与来源证据

**Files:** integration/dto/project_tables.py, integration/use_cases/project_tables.py, integration/use_cases/attendance_sheet.py (new), integration/services.py, integration/tests/test_attendance_sheet.py (new); 路径均在 apps/erp-server/src/modules/。

**Interfaces:** 新公开 integration.read_attendance_sheet_source(locator) -> ProjectTableSnapshot。只接受SHEETS；返回11列标准中文字段；ProjectTableRow新增默认 source_row:int|None；Snapshot新增默认 revision:str、content_digest:str，旧构造兼容。准确行号在读取块填充时保留，不按过滤后index猜。允许更新ATTENDANCE既有模式别名但不改变OUTPUT行为。

- [ ] 写失败测试：合成3行表头、带星号换行的11列、空行后有效记录、未知/重复表头、版本漂移、两块读取和sheet选定、旧OUTPUT兼容。
```python
result = services.read_attendance_sheet_source(ProjectTableLocator('SHEETS','doc','sheet'))
assert result.headers[0] == '员工编号'
assert [r.source_row for r in result.rows] == [4, 6]
assert result.revision == '802'
```
- [ ] 运行 uv run --locked pytest src/modules/integration/tests/test_attendance_sheet.py -q，记录预期RED。
- [ ] 显式表头归一：去必填星号与换行空白，规范全半角括号；额外金额带I/K列提示使用明确别名白名单。关键列员工编号/成员/项目编号/所在项目必须有；其他缺列维持缺失语义。不得把工资正文或公式错误变0。
- [ ] 在不修改产出读取的前提下返回一致版本快照和实际source_row；限额和分页完整性失败为安全错误码。
- [ ] 运行新测试、既有test_project_tables及其他相关integration表格测试、Ruff；pnpm verify:static后仅提交本任务文件，写报告和RED/GREEN证据。

### Task 2: 批次预览确认与项目子单后端

**Files:** annotation/models/attendance_batch.py (new), models/monthly_attendance.py, models/__init__.py, migrations/new; annotation/attendance_batch_schemas.py、attendance_batch_queries.py、use_cases/attendance_batches.py及按职责拆分的batch_read/batch_confirm文件；attendance_api.py、services.py、tasks.py、use_cases/monthly_attendance.py（小型同模块复用入口）；tests/test_attendance_batches*.py；contracts/openapi及packages/api-client生成文件。

**Interfaces:** POST /attendance/batches {month,source_url,idempotency_key}; GET /attendance/batches?offset&limit; GET /attendance/batches/{id}; GET /attendance/batches/{id}/rows?project_id&offset&limit&errors_only; POST /attendance/batches/{id}/preview {version,role_choices}; POST /attendance/batches/{id}/confirm {version,idempotency_key,exclude_errors,confirmed_name_project_ids,role_choices}。role_choices键为源行号字符串，服务器验证其归属与可选岗位。API/services同名公开入口 create_attendance_batch/read_attendance_batch/preview_attendance_batch/confirm_attendance_batch/list_attendance_batches/attendance_batch_detail/attendance_batch_rows。输出使用明确Ninja DTO而非任意JSON；Task3以生成契约为准。

- [ ] 写RED真实数据库测试：preview不写有效值；2项目同工号分组成功；同项目重复全部异常；确认无有效行拒绝；未知/无权项目不能泄露ERP数据；name差异明确确认；多岗位不自动取首个。
```python
batch = services.create_attendance_batch(actor, payload)
assert EffectiveMonthlyAttendance.objects.count() == 0
result = services.confirm_attendance_batch(actor, batch['id'], confirm)
assert len(result['submissions']) == 2
assert EffectiveMonthlyAttendance.objects.filter(month='2026-09-01').count() == 2
```
- [ ] 新增总批次和候选持久化、项目子单nullable FK，新增Migration；冻结来源和摘要，保留所有解析行包括异常，工资字段不可进通用审计。
- [ ] 异步读取使用on_commit投递、有限重试、租约防迟到及可恢复派发；先独立全表读取，再匹配项目+月份人员；用批量查询避免每行数据库查询。不向无权项目查询回显名称/人员。
- [ ] preview允许基于冻结快照补选岗位并生成新版本，不读源表、不写有效值；项目改名/岗位变更等确认前变化409要求重新预览。只SUBMIT不返回数值；VIEW按项目控制；其他用户不能靠batch_id读取整表。批次历史为本人批次，项目审核者继续看子单。
- [ ] confirm锁批次并按project_id排序锁项目，权限/人员关系/旧值约束二次校验，明确排除错误和名称确认，原子创建项目子单。通过同模块共用业务入口复用_normalize/_validate_retained_rows/_apply_rows/open_attendance_review，而不是伪造ROSTER整员或再次读飞书；不复制整套生效逻辑。全部重复行在任何选择之前标错。
- [ ] 子单kind=WHOLE、source_kind=ONLINE并关联batch；submitted_at统一为确认时刻；快照保存源表名与真实项目名，允许已确认名称差异但不能绕过其他project_mismatch。旧单据不变。对旧单项目接口/单条编辑/审核做回归。
- [ ] 追加幂等重试、任务重复/丢失/失败恢复、过期租约、预览读取权限撤销、确认并发和原子失败、过期版本、确认跨截止日、逾期两个独立审核/自审、历史不倒灌、旧行保留测试。
- [ ] 运行定向pytest、Django check、migration漂移、Ruff、pnpm api-client:generate、pnpm verify:static；提交后写完整证据报告。没有运行原库迁移。

### Task 3: 整表提报页面、批次历史及完整验收

**Files:** apps/web-admin/src/features/attendance/AttendanceBatchSubmit.tsx、AttendanceBatchDetail.tsx、AttendanceBatchHistory.tsx (new)及测试；AttendanceWorkspace.tsx、AttendancePage.tsx、AttendanceDetail.tsx、api.ts、presentation.ts、attendance.css；tests/e2e/project-specs/attendance-batch.spec.ts、playwright.project.config.ts及必要的既有隔离runner/fixtures适配；docs/runbooks/monthly-attendance.md。

**Interfaces:** 只调用Task2生成客户端，不手写重复请求/响应类型；批次详情可先使用工作区内Drawer，不新增全局路由也不得破坏旧提交链接。保留原AttendanceSubmit供单项目人工/兼容在线。刷新任务状态复用useResource，不加入用户已经要求删除的手工刷新按钮。

- [ ] RED组件测试：默认在线整表无项目选择；月份/链接解析，分组显示，异常确认、多岗位、名称差异；人工填补仍有项目选择；失败保留输入；401/403清敏感内容和忽略迟到响应。
```tsx
expect(screen.queryByRole('combobox', {name:'提报项目'})).not.toBeInTheDocument();
await user.click(screen.getByRole('button', {name:'解析出勤表'}));
expect(await screen.findByText('存在重复工号，请修正源表')).toBeVisible();
```
- [ ] 新在线组件用Steps/Alert/Table/Select/Checkbox和共享Month日期控件，项目分组只展示后端授权内容。解析后输入修改清空旧预览，重复点击有pending锁，重试沿用相同幂等键；预览错误不误显成功。
- [ ] 批次列表/详情展示单次来源、人数与行数区别、待审核/已生效/异常子单；有读取权限才显示子单详情入口。确认后刷新待办，能关闭返回再打开已提交批次而不重复提交。
- [ ] 真实HTTP Playwright在owned独立PG数据库执行整表两项目确认、跨项目同人、重复异常与旧值保留、逾期HR子单审核；只替代飞书协议与业务时钟，不伪造权限/ORM/HTTP。不修改真实飞书数据。
- [ ] pnpm verify:static、pnpm typecheck、相关Vitest、build和后端定向回归；最后全前端Vitest一次，更新runbook明确真实机器人读取尚未验收、未部署。提交仅本任务文件并报告。
