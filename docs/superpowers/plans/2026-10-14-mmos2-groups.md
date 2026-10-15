# MMOS 2.0 立项审核通过自动建群分计划

> **For agentic workers:** 使用 executing-plans，按任务验证和提交；真实建群需单独用户授权的联调步骤。

**Goal:** PM 提交立项经 PMO 通过后，只创建一个完整成员的飞书群，失败保持业务成功。
**Architecture:** `annotation` 产生提交人员快照及审核通过事件；`integration` 拥有建群请求和外部调用结果，提供只读查询与异步创建公开服务；`organization`/`hr` 通过公开查询取得真实部门人员及飞书身份。
**Tech Stack:** 见总计划；优先使用已锁定的 lark-oapi 或已有 httpx 适配风格，不新增独立机器人服务。
**Spec:** [确认规则及总体验收](2026-10-14-mmos2-delivery.md)。

## Global Constraints

- 触发范围为 PMO 人工批准 PM 提交的普通/需求承接/子项目申请；现有 PMO 直接立项不新增触发。
- 群成员为申请人员、CEO、PMO部门全部成员和机器人；完整识别、去重后才请求建群。
- 没有名义成功；失败、超时均可见，不回退项目；本期不自动重试、不发群消息、不维护后续成员变更。

## Task 1：配置、快照及审核事件接入

**Files:**
- 新建 `integration/models/project_groups.py`、`dto/project_groups.py`、`use_cases/project_groups.py`、`feishu/project_group_client.py` 及 Migration；在本模块 `services.py` 导出，任务经服务调用。
- 调整 `annotation/use_cases/applications.py` 和子项目服务的提交/批准钩子；通过 organization/hr 公开查询快照成员，不跨模块保存人员关系。
- 测试 `integration/tests/test_project_groups.py`、`annotation/tests/test_project_group_hooks.py`；前端在项目详情“关联记录与配置”展示结果。

**Interfaces:**
- `integration.services.schedule_project_group_creation(application_kind, application_id, approval_round, snapshot)` 建立一个持久请求并在事务提交后排队。
- `integration.services.project_group_result(actor, project_id)` 返回 `PENDING`/`RUNNING`/`SUCCEEDED`/`FAILED`/`UNKNOWN` 技术结果、群标识和可展示原因；不增加业务“待建群”状态。
- `integration.services.execute_project_group_creation(request_id)` 处理一次有效请求；客户端返回成功/失败/未知结果，不能将超时当成明确未创建。

- [x] 建立 `group_fixture`，提供真实本地审批对象、已配置CEO和部门、身份映射及飞书客户端替身，运行失败测试。

```python
def test_duplicate_approval_delivery_creates_group_once(group_fixture):
    first = group_fixture.schedule_same_approval()
    second = group_fixture.schedule_same_approval()
    assert first.request_id == second.request_id
    group_fixture.execute(first)
    group_fixture.execute(second)
    assert group_fixture.external_create_count() == 1
```

- [x] 用明确配置选择 CEO 人员和 PMO 部门映射，审批角色不能由该部门身份隐式获得；配置缺失只导致建群失败。
- [x] 提交时冻结申请人员及入群范围；飞书身份必须使用允许租户的可信映射，不按姓名绑定登录账号或抢占身份。
- [x] 群名以客户、主项目名（空则项目名）、项目编号拼接，默认分隔符采用当前应用展示的 ` · `；这是显示默认，不改变命名值完整性要求。
- [x] 群名任一部分缺失、任一成员身份缺失则整个请求失败，不创建缺少人员的群；机器人使用正确应用身份加入，不假造普通人员账号。
- [x] 普通与子项目通过服务均在数据库事务成功后创建持久请求；唯一键使用业务类型、申请、审核轮次，重复事件返回同一请求。
- [x] 存量已通过申请不批量补建群；存量待审申请没有完整提交成员快照时明确记录建群失败，不能用猜测身份补成成功或影响审批通过。
- [x] 项目详情按项目访问权限显示结果、最终群名和错误原因；不向未授权人员返回其他项目群信息。
- [x] Pytest 覆盖成员完整性/配置/重复事件和无触发场景；Vitest 覆盖结果状态；生成契约并提交。

## Task 2：外部调用、未知结果及联调

**Files:** 扩展本任务客户端、服务、`integration/tasks.py`、建群测试；在子项目 Playwright 文件加入外部替身断言和 UI 结果刷新。

- [x] 测试失败不回退批准项目：

```python
def test_group_failure_keeps_approved_project(group_fixture):
    project, request = group_fixture.approve_pm_application()
    group_fixture.fail_external_call(request)
    assert group_fixture.project(project).status == project.status
    assert group_fixture.application_status(request) == "APPROVED"
    assert group_fixture.result(request).state == "FAILED"
```

- [x] Worker 加数据库租约与状态检查，重复消费不能再调用建群；外部请求具有稳定请求标识，使用平台提供的幂等能力。
- [x] 若所用飞书接口不能提供可靠幂等或查询结果，超时标记 `UNKNOWN` 并停止自动再建；只能核对原请求结果，不能盲目二次创建。
- [x] 已成功群ID、成员和名称持久保存；未完成事务或退出任务不能伪装成成功。状态恢复仅恢复结果核验，不重试失败建群。
- [x] 自动测试通过替身验证调用协议、完整成员、审批后才调用、重放和超时；真实群创建不混入隔离自动测试。
- [ ] 上线前检查应用读取通讯录、读取表格、建群及成员权限和机器人能力，实际权限以官方接口与应用已发布权限为准，不假设公司全量可见。
- [ ] 经用户另行授权，选定一个联调项目及成员范围建真实群并回读验证；未经授权不执行该步骤。
- [x] 验证普通立项进入试标、子项目直接运行、建群失败均不改变这两条状态路径；完成总计划门禁并提交。

## 第五批实施记录（2026-10-15）

开发及隔离验证完成；独立后端、前端任务审查通过，整批审查后修复测试的首屏假设、保存刷新竞态及跨用例数据干扰。正式 LEGACY 11 项、GRANULAR 9 项浏览器回归通过；前端全量 694 项通过；后端完整回归及唯一旧固定数量预期的修复验证见 [实施记录](../../runbooks/project-groups.md)。最终定向复审结果一并记入该记录。

提交人员范围按用户最新确认：选定 PM、PA、QA、代理 PM、带教 PM 和实际发起人，排除手填客户经理，再合并配置 CEO、PMO 部门人员和机器人。真实应用权限核实、真实群创建、业务库升级及局域网部署留到第六批；上面两个未勾选条目为明确保留的真实联调步骤，本批不以替身测试冒充完成。
