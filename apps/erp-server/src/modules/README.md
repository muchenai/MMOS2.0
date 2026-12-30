# Django Business Modules

按 [后端规范](../../../../docs/standards/backend/development.md#1-模块职责与开发顺序) 组织模块。路由及拆分入口处理契约，`services.py` 是对外服务入口，复杂实现留在模块内 `use_cases/`。`models.py` 与 `models/` 二选一，任务经服务执行。迁移及其辅助文件按 [迁移规范](../../../../docs/standards/database/migration.md) 保护。

当前运行时仅包含 `iam`、`organization`、`hr`、`annotation`、`payroll`、`approval`、`integration`、`audit` 和 `assistant`。`annotation` 合并项目、成员、批次、分配、产量、工时、质检、返工和交付验收，跨领域协作见 [模块职责](../../../../docs/domain/README.md)。

`assistant` 不是第二套业务后端。它必须使用当前用户身份和数据范围，并通过目标领域的 `services.py` 完成查询或状态变更。
