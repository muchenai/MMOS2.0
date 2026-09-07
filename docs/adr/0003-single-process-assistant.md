# ADR-0003：Assistant并入Django模块化单体

- 状态：Accepted
- 日期：2026-09-03
- 替代：ADR-0001中的独立FastAPI Agent进程

## Context

当前只有一名开发人员，业务范围已收敛到人事、标注项目、薪资、固定轻量审批、集成和审计。独立Agent服务会增加部署单元、服务凭据、网络契约和故障排查成本，但当前没有独立扩缩容需求。

## Decision

- 删除独立FastAPI Agent运行时和对应Compose服务。
- 在Django内新增`assistant`模块，作为未来查询和受控操作入口。
- Assistant使用真实Django用户上下文，复用领域服务、权限、数据范围、审批和审计。
- Assistant不得跨模块直接保存Model，不得成为业务事实来源。
- 当前不引入OpenAI运行时依赖；形成明确Agent用例、模型、数据安全和成本预算后再增加。

## Consequences

- 本地开发和生产只维护Django、Celery、PostgreSQL、Redis、Nginx五类服务；React静态资源由Nginx托管，不单独运行生产容器。
- Assistant与ERP共享发布周期，暂不支持独立扩缩容；这是当前单人开发阶段可以接受的取舍。
- 如果未来出现独立容量、隔离或发布需求，可把`assistant`编排层拆出，但受控领域服务和审计契约保持不变。
