# 飞书审批接入实施计划

> **For agentic workers:** Execute task-by-task with tests and checkpoints.

**Goal:** 建立可复用的飞书审批事件接入与人事变更同步底座。

**Architecture:** integration 接收并持久化外部事件，approval 标准化并分发，hr service 执行业务变更。Webhook 只做轻量处理，Celery 异步完成详情查询和业务应用。

**Tech Stack:** Django 5.2、Django ORM、Django Ninja、Celery、PostgreSQL、Pytest。

**Spec:** `docs/superpowers/specs/2026-09-15-feishu-approval-integration-design.md`

## Global Constraints

- 不按姓名或邮箱自动匹配员工。
- 外部事件必须幂等、可重试、可审计。
- HR 业务模型只能由 HR service 修改。
- 不引入 BPMN、消息总线或独立 Agent 服务。

### Task 1: 事件接收底座

**Files:** `apps/erp-server/src/modules/integration/models.py`, `webhooks/feishu_approval.py`, `services/event_ingest.py`, `tests/`

- [ ] 为 event_id 幂等写入编写失败测试。
- [ ] 实现 inbox 模型和服务。
- [ ] 增加验签接口和 webhook 路由。
- [ ] 运行 integration 测试和 Django check。

### Task 2: 审批标准化与分发

**Files:** `modules/approval/`, `modules/integration/feishu/field_mapper.py`

- [ ] 编写审批状态和类型映射测试。
- [ ] 实现标准化对象、审批实例保存和 dispatcher。
- [ ] 运行审批模块测试。

### Task 3: 转正业务闭环

**Files:** `modules/hr/services/probation_service.py`, `modules/approval/handlers/probation.py`

- [ ] 编写员工编号匹配和重复转正测试。
- [ ] 实现转正事务服务、生命周期历史和审计。
- [ ] 运行数据库集成测试。

### Task 4: 其他人事审批

**Files:** `modules/hr/services/onboarding_service.py`, `transfer_service.py`, `department_change_service.py`, `resignation_service.py`

- [ ] 每类审批分别编写状态和生效日期测试。
- [ ] 实现独立 handler/service。
- [ ] 运行完整 HR 测试。

### Task 5: 运维与回写

**Files:** `modules/integration/tasks/`, `docs/runbooks/`

- [ ] 增加失败重试和人工重放。
- [ ] 增加多维表格结果回写适配。
- [ ] 补充运行手册和 Playwright smoke 测试。
