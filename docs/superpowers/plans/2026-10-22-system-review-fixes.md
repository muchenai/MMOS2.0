# System Review Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement task-by-task, with independent reviews.

**Goal:** 修复审查确认的五类权限、撤权和验收财务一致性缺陷。
**Architecture:** 在现有 annotation/iam 服务边界修复授权和事务约束；HR事实不搬迁，前端通过生成客户端提交幂等创建意图。
**Tech Stack:** Django5.2/Ninja/PostgreSQL18/Redis/Celery；React19/TypeScript/AntDesign，不增加依赖。
**Spec:** docs/superpowers/specs/2026-10-22-system-review-fixes-design.md

## Global Constraints

- 只修五项确认缺陷，不扩展未启用的借调适配器或 V2 结项功能。
- 不按姓名/邮箱匹配，不自动建立或覆盖绑定，不跨租户撤权。
- 不合并/推送/部署，不执行原库迁移，不修改真实账号、历史业务记录或飞书数据。
- 不混入主目录并行改动；新增 Migration，不改历史 Migration；前端使用生成客户端。
- 先失败测试再实现；只使用控制器指定的独立测试数据库及 Redis。完整前端套件最后只跑一次，修改后先跑覆盖范围。

## Task 1: 产出读取权限独立

**Files:** annotation/use_cases/output_access.py；按需 output_queries.py/output_workspace.py；annotation/tests 新增 test_output_read_authorization.py；既有 output tests及 docs/runbooks/output-collection.md。路径均为 apps/erp-server/src/modules/。

**Interfaces:** output_scope(actor,sync=False) 只提供读取资格；sync=True只提供同步资格。保留公开服务名及DTO，不给同步者添加VIEW。

- [x] 从主目录 scratch/system-review-20261022/test_project_probe.py 的sync_only案例建立反向正式测试，覆盖两模式。先运行看到正文GET被错误允许。
```python
response = TestClient(router).get(f'/projects/{project.pk}/output-records', auth=sync_actor)
assert response.status_code == 403
assert services.output_workspace(sync_actor, {})['items'][0]['can_sync_permission'] is True
```
- [x] 移除SYNC对读取的并集；检查该入口的真实消费者，确保同步命令本身仍走sync=True，安全任务结果不误要求读取正文。
```python
selected = [scopes.get(SYNC if sync else VIEW, 'none')]
```
- [x] 新测试包含view-only成功/sync拒绝、sync-only禁止records/personrecords/summary/errors、两者成功、scope self与其他项目以及显式deny。
- [x] 运行新增测试、annotation output相关回归；Ruff、Django check、漂移及pnpm verify:static。提交本任务，报告RED/GREEN命令/结果。

## Task 2: 可信离职截止覆盖登录和异步授权

**Files:** iam/use_cases/lifecycle_access.py、business_authorization.py、authorization.py及必要的公开 services.py/既有项目资格查询；integration/use_cases/person_link_execution.py仅必要时改边界；tests/test_approval_lifecycle_pipeline.py、test_person_link_execution.py及新增 test_resignation_authorization_boundaries.py；docs/runbooks 人事执行相关说明。

**Interfaces:** 保留 person_access_ended(user_id) 与 revoke_resigned_person_access(change_id)。公共授权服务在返回权限前检查相同截止；允许批量资格上下文使用同一截止查询，不新增每行N+1。

- [x] 取主目录test_auth_hr_probe.py三项合成诊断，正式测试反向断言，先运行看到会话/Worker错误允许。
```python
assert client.get('/api/v1/iam/session').json()['authenticated'] is False
with pytest.raises(LoginRejected):
    iam.resolve_identity(profile)
assert not FeishuPersonMapping.objects.filter(person=target).exists()
```
- [x] 截止查询统一由可信审批计划产生；找到明确link关联或同租户精确LoginGrant工号的账号。实际撤权沿用grant→user锁顺序、auth_version增长和安全审计，保留身份绑定历史。
- [x] 对无link管理员、正常关联员工、其他租户同工号、不匹配工号、取消计划、已生效计划做边界测试；不引入按姓名兜底。
- [x] 在业务权限新鲜求值前拒绝已截止普通账号（包括超级管理员），并把人员截止事实纳入批量qualification上下文；检查代表人员异步写入路径，在落库前统一校验。集成principal保持独立授权。
- [x] 在截止前确认真实人员关联批次、截止后执行，断言失败且无映射写入；同时验证截止前正常执行以及可信HR集成主体仍能生效离职。
- [x] 运行SSO、IAM授权/性能、HR生命周期、人员关联执行回归及静态/check/漂移。提交并报告证据。

## Task 3: 验收创建幂等与差额护栏

**Files:** apps/erp-server/src/modules/annotation/models/acceptance.py、migrations/0070_acceptance_creation_idempotency.py（新增，不改0069）、acceptance_schemas.py、use_cases/acceptance_v2.py/acceptances.py；apps/web-admin/src/features/settlement/AcceptanceV2.tsx及API引用/测试；contracts/openapi、packages/api-client；apps/erp-server/tests/test_acceptance_v2.py、test_quotation_adjustments.py、新增test_acceptance_creation_idempotency.py及tests/e2e/project-specs/acceptance-v2.spec.ts；docs/runbooks相应验收说明。

**Interfaces:** V2 create必须携带idempotency_key（最大64，非空），V1不强制。AcceptanceBatch新增空默认creation_key/creation_hash或等价同模块请求表，由数据库保证actor+key唯一（历史空键不参与）。外层通用Create DTO可保持optional，服务端V2分支明确422缺键。输出DTO不必新增字段。

- [x] 先写HTTP/真实ORM失败测试：相同actor+key+body只产生一条且相同ID；不同内容或项目同键409；不同key同内容可独立创建；缺key V2为422；V1不受影响；两线程同键创建只有一条；失败不残留幂等占位。
```python
first = post(pm, '/api/v1/annotation-projects/acceptances', {**payload, 'idempotency_key':'create-1'})
retry = post(pm, '/api/v1/annotation-projects/acceptances', {**payload, 'idempotency_key':'create-1'})
assert retry.json()['acceptance_id'] == first.json()['acceptance_id']
assert AcceptanceBatch.objects.filter(project=project).count() == 1
```
- [x] 使用规范化业务内容指纹，不把key本身或生成序号/默认标题纳入意图；校验当前授权后重放。用现有同模块幂等锁模式与数据库约束处理跨项目同键并发，不依赖前端pending锁。迁移不为历史记录伪造键、不改历史行。
- [x] 前端显式创建意图ref保存content/key，未知响应重试同键；内容变化新意图、明确成功后新建换键；失败保留输入。同步更新所有实际V2创建入口及合成夹具，不用全局测试请求拦截偷偷补字段。重新生成客户端。
- [x] 先写OPEN差额后修改金额的失败测试：100开票→修订80→普通编辑120应409且金额/版本/差额均不变；同金额非金额字段仍可编辑；无差额正常编辑、既有修订流程可用。
```python
if data['amount'] != batch.amount and QuotationAdjustment.objects.filter(batch=batch, status='OPEN').exists():
    raise HttpError(409, '存在未完成的报价差额，请通过报价修订修改验收金额')
```
- [x] 保留已开票下限约束；对OPEN差额已造成目标低于票款的合法过渡状态，普通非金额资料修改不能被旧下限条件误拦。所有写入仍在项目/批次锁事务内。
- [x] 前端新增真实组件测试模拟创建响应丢失、同键重试和明确新建换键；补真实HTTP关键场景，不模拟权限/ORM。运行后端验收/财务回归、静态/check/漂移/客户端生成/typecheck/Vitest/build。最终全前端一次，完整分支审查后交付未部署代码。

## 完工记录

五项定向修复已完成任务级审查及整分支审查，代码到 `327601c`。完整验证结果、初始失败及定向复测、两项实施裁决和部署前提见 [修复验证记录](../reports/2026-10-22-system-review-fixes.md)。本轮仅保留隔离分支；未合并、推送或部署，原库未迁移。
