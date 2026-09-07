# Django Business Modules

每个模块使用相同的轻量结构：`api.py` 定义 HTTP 契约，`models.py` 拥有本模块数据，`services.py` 负责编排和事务，`tasks.py` 提供 Celery 入口，`migrations/` 保存不可改写的迁移历史。

当前运行时仅包含 `iam`、`organization`、`hr`、`annotation`、`payroll`、`approval`、`integration`、`audit` 和 `assistant`。`annotation` 合并项目、成员、批次、分配、产量、工时、质检、返工和交付验收，避免拆成多个只有一名开发者维护的小应用。

`assistant` 不是第二套业务后端。它必须使用当前用户身份和数据范围，并通过目标领域的 `services.py` 完成查询或状态变更。
