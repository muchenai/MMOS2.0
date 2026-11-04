# Reminder Center Implementation Plan

> **For agentic workers:** Use subagent-driven-development to implement and review the tasks below.

**Goal:** 让相关人员从页头直接看到可处理的业务异常，并准确追踪恢复状态。

**Architecture:** annotation 持久提醒、实时权限过滤及独立周期核对；React 页头使用轻量计数和分页抽屉。

**Tech Stack:** Django / Ninja / PostgreSQL / React / TypeScript / Ant Design，复用现有依赖。

**Spec:** `../specs/2026-11-04-reminder-center.md`

## Tasks

- [x] 后端：新增提醒与阅读状态模型及迁移，提供列表、计数、单条/全部已读 API。
- [x] 来源：实现同源去重、当前权限检查、同步日期覆盖恢复、计算失败与岗位成本提醒。
- [x] 运行：独立管理命令和 Compose 服务，每分钟核对，无需 Worker 正常才可启动。
- [x] 前端：铃铛、分类抽屉、分页、处理链接、已读操作及可见时低频计数。
- [x] 契约：导出 OpenAPI 并生成客户端。
- [x] 验证：聚焦权限撤销、重复扫描、部分恢复、旧成功/新失败、已读独立性和轮询取消。
- [x] 静态检查、类型检查、迁移漂移检查及跨层复核。

## Decisions

- 使用独立监测进程而非仅依赖 Celery 定时任务；否则 Worker 故障时无法生成提醒。
- 后端扫描可重入且有界；重复扫描不能让相同事件反复提醒。
- 当前任务仅开发和验证，不自动提交、合并或替换运行中的 main 服务。

## Verification

- 隔离 PostgreSQL/Redis 组合回归 56 项：首次最终组合 55 通过、1 项测试夹具使用旧骨架项目而失败；修正夹具后相关核心文件 9 项全通过。生产权限逻辑未因测试放宽。
- 前端提醒 Vitest 7 项通过，独立模拟 API 的 Playwright 桌面/窄屏交互 1 项通过；这不代表真实登录环境已部署。
- `pnpm verify:static`、`pnpm verify:test-tools`（67 项）、前端 TypeScript、契约同步检查通过。
- Django 系统检查及迁移漂移检查通过。新增迁移仅在隔离测试库验证，未应用共享业务库。
- 独立代码复核发现的剩余原因刷新、相关发起人、周报再次失败及大组恢复进度问题均已修正并加入回归。
