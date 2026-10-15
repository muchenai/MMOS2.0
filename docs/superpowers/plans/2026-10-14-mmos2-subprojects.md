# MMOS 2.0 子项目立项分计划

> **For agentic workers:** 使用 executing-plans，按任务测试、审查和提交。

**Goal:** 项目经理选择主项目、填写子项目名称和报价，PMO 一次审核后直接运行。
**Architecture:** 扩展已有立项请求和 Project 的明确类型；在 `annotation` 专用用例中处理继承与创建，审批仍经公共服务。内嵌报价最终投影为已生效报价，不能建立第二条待审核报价。
**Tech Stack:** 见总计划。
**Spec:** [最新用户确认及总体验收](2026-10-14-mmos2-delivery.md)。

## Global Constraints

- 只有 PM 可发起/维护/撤回，PA不能处理；主项目详情入口只对该项目 PM 开放，新建入口可选择其他 PM 的主项目。
- 子项目 PM 为发起人；主项目资料只读继承；报价重新填写且与申请一起审核。
- 不创建假需求、假成功试标，也不设置 `is_legacy=True` 规避约束。

## Task 1：类型、继承快照及草稿

**Files:**
- 扩展 `annotation/models/projects.py`、`models/quotations.py`、现有立项 DTO 和客户端契约；新建 `subproject_schemas.py`、`subproject_api.py`、`use_cases/subproject_applications.py`、`subproject_queries.py`。
- 测试 `annotation/tests/test_subproject_applications.py`、`test_subproject_migrations.py`；前端新建 `features/subprojects/SubprojectForm.tsx`、`SubprojectDetail.tsx`、`api.ts`，调整现有立项入口和项目详情。

**Interfaces:**
- `annotation.services.subproject_parent_options(actor, query)` 仅返回创建所需的主项目摘要；不能为选择父项目而放开他人完整项目/财务读取。
- `annotation.services.subproject_inheritance(actor, parent_id)` 返回可继承业务字段、版本及只读快照。
- `annotation.services.save_subproject_application(actor, data)` 保存草稿；请求包含父项目、名称、内嵌报价、版本/幂等信息；不接受前端篡改 PM、客户或继承字段。

- [x] 在 `subproject_fixture` 中定义 PM、另一主项目 PM、PA、父项目和公开服务封装，运行失败测试。

```python
def test_child_pm_is_creator_and_quote_is_not_inherited(subproject_fixture):
    application = subproject_fixture.save_by_other_pm(name="新子项目", quotation=None)
    assert application.responsible_pm_id == subproject_fixture.creator_person_id
    assert application.parent_id == subproject_fixture.parent_id
    assert application.quotation is None
    assert application.snapshot["customer_id"] == subproject_fixture.parent_customer_id
```

- [x] Migration 新增明确 `ORDINARY`/`SUBPROJECT` 类型及父项目关系，历史默认普通；项目必需链接约束按类型分支，普通类型仍要求需求。
- [x] 复用现有 `ProjectInitiationRequest`，草稿无需求合法；查询、DTO、待办快照区分类型。不能仅放宽所有申请/项目的必填条件。
- [x] 父项目关系不许自指/循环；选择实际存在、资料可读取且非作废的主项目，并验证创建权限；历史主项目可作为只读继承来源，新子项目必须有明确新类型。详情入口固定父项目，服务端核验入口归属。
- [x] 主项目业务资料只读展示；保存草稿可缺新名称/报价；提交时必须补齐。更换父项目重新加载继承字段，新名称/报价保留。
- [x] 保存并保留继承快照、主项目版本和人员角色；父项目改变导致展示与提交快照不一致时返回冲突，要求刷新继承预览后重提。
- [x] 报价沿用计价方式、CNY单价和既有精度；不预填主项目旧报价，不引入工资或利润计算。
- [x] Pytest 覆盖迁移和权限；Vitest 覆盖两入口/只读继承/报价重填/错误保留；生成契约、总计划验证并提交。

## Task 2：一次审核、创建运行项目及查询兼容

**Files:**
- 新建 `annotation/use_cases/subproject_reviews.py`、`tests/test_subproject_reviews.py`、`test_subproject_read_compatibility.py`。
- 调整现有普通申请/创建公开入口、项目查询投影、报价查询、项目历程和待办类型分派；新建 `tests/e2e/project-specs/subproject-initiation.spec.ts`。

**Interfaces:** `submit_subproject_application(actor, id, data)`、`withdraw_subproject_application(actor, id, data)`、`review_subproject_application(actor, id, data, task_id=None)` 均经 `annotation.services`；通过结果包含新项目 ID、报价确认值及成功事件幂等标识。

- [x] 测试一次通过、重复批准、撤回竞争、原创建人重提以及未授权 PA。

```python
def test_one_review_creates_operating_child_without_trial_or_quote_todo(subproject_fixture):
    application = subproject_fixture.submit_valid()
    result = subproject_fixture.approve(application)
    assert result.project.status == "OPERATING"
    assert result.project.pm_id == subproject_fixture.creator_person_id
    assert subproject_fixture.trial_count(result.project) == 0
    assert subproject_fixture.quote_todo_count(result.project) == 0
```

- [x] 提交保存最终继承资料、报价和人员快照，生成一条 PMO 待办；待审核不可编辑，撤回/退回关闭旧待办。
- [x] 通过在一个事务内创建项目编号、Project、状态历史、已生效报价和审批记录；不得调用会启动试标的普通创建路径。
- [x] `ProjectQuote` 新增明确来源及立项来源关系，约束要求普通报价关联试标、子项目报价关联该已通过申请；不得整体删除现有普通报价必需关系约束。
- [x] 报价查询对合法子项目读取已确认报价，需求/试标可空；报价修改页面不能为子项目再发起独立报价审批。
- [x] 项目主库、摘要、历史、人员、验收源报价、财务投影及状态节点识别子项目；无需求时不展示无效需求跳转，非适用阶段清晰标记。
- [x] PMO拒绝理由必填，通过只一次点击；自审继续遵循现有拒绝规则；加行锁、版本及幂等约束防止并发双创建。
- [x] 事务成功后发布立项通过事件供建群分计划消费；此时建群尚未启用也不影响子项目运行。
- [x] Playwright 真实 PM/PA/PMO会话验证全过程及普通流程回归；运行迁移、契约、总计划验证后提交。

## 2026-10-15 完成记录

本分计划按后端基础、审核与兼容、前端及真实HTTP/browser三段完成；各段独立审查和最终整批审查均已通过。新增明确类型、只读继承及预览冲突校验，一次PMO审批原子生成进行中的子项目、生效报价和稳定成功事件；普通流程继续使用原约束。撤回原因必填、已撤回可重新查找/打开/提交，保留历史。

后端完整分区回归后，仅修正新增字段/权限的精确测试预期并通过301项相关测试；最终响应边界修复通过214项相关测试。前端全量673项通过，局部修复后38项通过。正式普通及子项目浏览器回归LEGACY8项、GRANULAR9项通过；最终扩展撤回列表流程两模式各2项通过。Ruff、Django检查、迁移漂移、ESLint、TypeScript、构建、契约均通过。完整口径与实施裁定见[实施记录](../../runbooks/subproject-initiation.md)。

本批按总计划在功能分支独立提交，未合并、推送、业务库迁移或局域网部署；下一批自动建群及最终联调部署仍待执行。
