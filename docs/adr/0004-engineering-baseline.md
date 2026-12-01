# ADR-0004：固定工程与运行基线

- 状态：Accepted
- 日期：2026-09-03

## Context

仓库已有模块化单体骨架，但缺少固定Node版本、前端Lint、独立健康检查、可复现的OpenAPI客户端生成和可执行CI；PostgreSQL仍存在17/18双版本描述。

## Decision

- Node.js固定为22.21.1，pnpm固定为10.27.0，生产前端镜像使用相同Node版本。
  2026-10-10 的 Node 补丁版本变更见 ADR-0007，当前统一为22.22.2。
- Python固定为3.13.13，uv固定为0.11.14；依赖由`uv.lock`管理。
- Vite升级并固定为7.3.6；PostgreSQL所有环境统一使用18主版本。
- `/health/live`只表示Django进程存活；`/health/ready`实际检查PostgreSQL和Redis。
- OpenAPI快照由Django Ninja导出，TypeScript类型和客户端由仓库脚本生成；CI检查快照是否陈旧。
- Django和Celery复用同一ERP镜像，Celery使用非root用户运行。
- GitHub Actions执行前后端检查、干净数据库迁移、契约检查、镜像构建和Playwright冒烟测试。
  2026-12-01 拆分 Job，各事件的验证范围、Runner 标签和汇总检查见 [CI 运行手册](../runbooks/ci-pipeline.md)。

## Consequences

- 本地、CI和容器使用相同的主要运行版本，依赖和契约差异能在进入业务开发前暴露。
- 就绪检查依赖PostgreSQL和Redis；任一依赖不可用时返回503，不伪装成可服务状态。
- 业务字段和计算规则不属于本ADR，仍需在需求确认后按模块建立Model和Migration。
