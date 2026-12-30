# Product Scope

> 这是 2026-09-03 的范围收敛记录。下文单人开发假设和招聘等排除项反映当时阶段。当前已有 [招聘提报](../../apps/erp-server/src/modules/hr/use_cases/recruitment_requests.py) 和 [人员调配](personnel-scheduling.md) 等专项内容。新增工作按最新已确认需求、[模块职责](README.md) 与 [协作约定](../standards/common/change-delivery.md) 判断，不据旧清单否定已交付功能或推定整个领域已开放。

## In scope

- 员工档案、入职、转正、调岗、调部门、离职和人员历史。
- 标注项目、项目成员、批次、工作分配、产量、工时、质检、返工和交付验收。
- 薪资数据采集、试算、核算、复核、锁定和历史记录。
- 固定轻量审批。
- 受 ERP 身份、权限、数据范围和审计约束的 Assistant / Agent。

## Out of scope

- 招聘过程管理。
- 通用资源池与独立排班系统。
- 银行代发、个税申报、社保公积金申报和财务凭证。
- 客户、合同、开票、应收、回款等完整财务或 CRM 系统。
- BPMN、可视化工作流设计器、复杂会签/或签、动态分支和表达式引擎。
- 微服务、事件总线和 Kubernetes。

## Assumptions

- 当前只有一名开发人员，优先使用显式模块、同步领域服务和少量可恢复的 Celery 任务。
- 业务字段和状态流转未确认前，不创建猜测性的 Model 或 Migration。
