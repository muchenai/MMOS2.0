# ADR-0001：Django ERP 与独立 Agent

- 状态：Superseded by ADR-0003
- 日期：2026-09-02

## Context

项目需要同时承载表格、表单、权限、审批和跨模块事务，并接入 Agent。当前业务字段和流程尚未确认，优先降低首期开发与单机运维成本。

## Decision

- 管理端使用 React 19 + TypeScript + Vite + Ant Design。
- 业务核心使用 Python 3.13 + Django 5.2 LTS + Django Ninja + Django ORM。
- 数据与异步使用 PostgreSQL 17/18 + Redis + Celery。
- 使用 Django Session 和飞书 OAuth/SSO；Session Cookie 为 HttpOnly。
- 审批在 Django 中建设轻量模块，不引入 BPM 引擎。
- Agent 使用独立 FastAPI + OpenAI Agents SDK 服务，只能调用受控 Tool API。
- 生产文件使用火山引擎 TOS，单服务器 Docker Compose + Nginx 部署；开发可回退到本地文件存储。具体适配决策见 ADR-0002。

## Consequences

- Django ERP 可以统一管理事务、Admin、Session、权限和 ORM Migration。
- ERP 与 Agent 可以独立扩缩容和部署，但需要维护明确的 Tool API 契约。
- 自建审批只适用于线性/条件分支、会签/或签、撤回/驳回等已确认的轻量需求；若未来出现流程建模、复杂补偿、跨系统长事务，再单独评估工作流引擎。
- Celery 使用 Redis 时不能把 Broker 当业务事实；重要任务需由数据库状态和幂等键支持恢复。
- TOS 是当前确定的生产对象存储供应商，Bucket、区域、生命周期和访问策略仍需在部署前确认。

## Superseded

本决策中的独立 Agent 进程已被 [ADR-0003](0003-single-process-assistant.md) 替代；PostgreSQL 17回退表述已被 [ADR-0004](0004-engineering-baseline.md) 的统一 PostgreSQL 18基线替代。其余 Django、Redis、Celery、TOS 和单服务器部署决策继续有效。
