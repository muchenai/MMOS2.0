# MMOS 2.0 项目月度出勤分计划

> **For agentic workers:** 使用 executing-plans，按独立任务验证和提交。

**Goal:** 实现在线/全员/单条出勤提交、时限和人事审批，按月份及岗位保存唯一有效记录。
**Architecture:** 业务数据属于 `annotation`，项目与岗位清单经其查询服务取得；人事审批放内部 `approval` 待办；`payroll` 后续通过公开只读服务取得有效行。
**Tech Stack:** 见总计划。
**Spec:** [最新规则、默认值和总体验收](2026-10-14-mmos2-delivery.md)。

## Global Constraints

- 月度出勤与产出分开保存；不从产出量推算工资天数，不新开作业人员账号。
- 唯一有效键为项目、人员、项目岗位、统计月；历史月份不被当前月份覆盖。
- 已过期月度数据只能按文档月份范围提交；4 日起处理上个月都经过人事审批。
- 缺列跳过，但缺少定位或无法确定岗位的行进入异常。额外金额存在时备注必填；空缺不是 0。

## Task 1：提交、读取和有效记录

**Files:**
- 新建 `annotation/models/monthly_attendance.py`、`attendance_schemas.py`、`attendance_api.py`、`use_cases/monthly_attendance.py`、`attendance_queries.py`、`attendance_roster.py`，显式导出及新增 Migration。
- 新建 `annotation/tests/test_monthly_attendance.py`；新建 `apps/web-admin/src/features/attendance/AttendancePage.tsx`、`AttendanceSubmit.tsx`、`AttendanceRosterForm.tsx`、`api.ts`。
- 调整导航、路由、权限目录；复用产出分计划已提供的 `integration` 表格读取服务。

**Interfaces:**
- `annotation.services.submit_monthly_attendance(actor, data)` 接收项目、统计月、在线来源或全员行、幂等键；返回提交 ID、读取/审批状态和固定提交时间。
- `annotation.services.read_monthly_attendance(submission_id)` 保存行及异常，按时提交成功时更新合法有效行。
- `annotation.services.effective_project_attendance(actor, project_id, month, query)` 返回有权限范围内的当前有效行和来源信息；审批候选不能混入。

- [ ] 先定义 `attendance_fixture`：持久项目/岗位/人员、可控北京时间、表格协议替身和上述服务封装，然后运行以下失败测试。

```python
def test_new_month_does_not_replace_previous_month(attendance_fixture):
    attendance_fixture.submit_effective(month="2026-09", employee_no="E1", role="ANNOTATOR", days="20")
    attendance_fixture.submit_effective(month="2026-10", employee_no="E1", role="ANNOTATOR", days="10")
    assert attendance_fixture.effective_days("2026-09", "E1", "ANNOTATOR") == "20"
    assert attendance_fixture.effective_days("2026-10", "E1", "ANNOTATOR") == "10"
```

- [ ] 提交保存北京时间和岗位清单快照，明确项目来源；同一项目/月待读取或待审批时拒绝重复整单。
- [ ] 在线表使用固定 11 字段，定位表头并跳过说明、空行；缺列提示，不静默将未知列映射为标准列。
- [ ] 人员填补展示完整清单，不允许只挑几个人提交；外部短期兼职不纳入本期月度工资提报，不能自动推断用工性质。
- [ ] 内部员工编号确定人员；同次重复员工行全部异常；项目编号/名称不一致、非法员工类型、非数值天数及金额缺备注都隔离。
- [ ] 多岗位必须明确岗位归属；无可用岗位或源身份不明确的行不可生效。唯一约束保证每键只有一条当前有效行。
- [ ] 至少一行有效可成功；只更新成功人员/岗位，失败行保留旧有效数据并提示未更新；全部失败不修改有效行。
- [ ] 记录来源、提交时间、生效时间、操作者及被替代关系，提供历史查看和分页，不将工资明细写入应用日志。
- [ ] Pytest 检查键和部分成功，Vitest 检查表格读取/完整人员提交/空缺展示/错误保留；生成客户端，按总计划验证并提交。

## Task 2：逾期审批与单条修改

**Files:**
- 新建 `annotation/use_cases/attendance_reviews.py`、`attendance_edits.py`、`tests/test_attendance_reviews.py`、`test_attendance_edits.py`。
- 扩展固定审批类型、待办服务与前端；新建 `AttendanceRowEditor.tsx`、`AttendanceDetail.tsx`、对应测试及 `tests/e2e/project-specs/monthly-attendance.spec.ts`。

**Interfaces:** `review_monthly_attendance(actor, submission_id, data)` 仅人事可执行；`submit_attendance_row_edit(actor, row_id, data)` 保留项目、月份、人员和岗位，按本次提交时间决定是否审批。

- [ ] 测试按时截止及晚审批排序，边界例：9 月提交在 10 月 3 日 23:59:59 直接生效，10 月 4 日 00:00 待人事；读取跨点保持原判断。

```python
def test_rejected_late_edit_keeps_effective_attendance(attendance_fixture):
    original = attendance_fixture.seed_effective(days="20")
    pending = attendance_fixture.submit_late_edit(original, days="18")
    attendance_fixture.reject(pending, reason="材料不足")
    assert attendance_fixture.current(original.key).days == "20"
    assert attendance_fixture.submission(pending).status == "REJECTED"
```

- [ ] 新增固定审批类型 `PROJECT_MONTHLY_ATTENDANCE`；人事独立审核权限与全量月度读取权限；不得复用 PMO 审批资格判断作为人事门槛。
- [ ] 人事只决定通过/驳回，不修改字段或时限；驳回原因必填，正常按时提交不产生审批任务。
- [ ] “最新”按提交时间、生效时间、稳定 ID 排序；较旧申请晚通过不会倒灌覆盖较新行。
- [ ] 单条编辑只允许业务可编辑字段；禁止切换项目、人员、岗位或月份；只覆盖该键，其他人员不动。
- [ ] 单条同键待审批禁止再次提交；整单与单条有重叠待处理键时冲突拒绝，避免审批后互相覆盖。
- [ ] 已驳回重提生成新申请和新任务，原驳回历史不改成功；服务加版本锁、幂等键和先成功结果保护。
- [ ] Playwright 使用真实隔离数据库完成按时提报、单条修改、逾期人事批准和驳回；验证 PA 同权、PMO无默认出勤审批权、旧月份保留；再验证契约与总计划并提交。
