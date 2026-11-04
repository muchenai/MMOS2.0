# Unified Notification Center Implementation Plan

> Use subagent-driven-development for implementation and focused review.

**Goal:** 待办通知迁入统一铃铛浮层，保留历史阅读状态、权限和异常恢复语义。

**Architecture:** annotation 模块提供统一通知聚合服务和 Ninja API，React 使用 Ant Design Popover，沿用当前刷新及身份失效机制。

**Spec:** `../specs/2026-11-04-unified-notifications.md`

## Tasks

- [x] 后端：授权查询复用，统一身份及分页、类型筛选、去重、阅读状态和批量已读。
- [x] 前端：浮层、过滤、加载更多、点击已读和授权跳转，移除待办通知入口并兼容旧状态。
- [x] 导出 OpenAPI、生成客户端。
- [x] 聚焦回归：历史已读、新故障、reviewer-only、撤权、分页一致性、旧待办缓存、浮层关闭和响应式。
- [x] 独立复核、静态检查、类型检查及隔离数据库验证。

## Decisions

- 优先使用已有来源作为权威记录，不复制所有历史通知到新表。
- 阅读状态和异常恢复状态分别处理，普通动态没有“待处理”故障状态。
- 现有业务通知权限必须保留；不能用新提醒的较窄权限范围吞掉原有通知。

## Validation

- 8 项新增聚合/契约/权限回归通过；另有 14 项既有提醒与产出通知回归通过。首次组合中的两项失败为夹具使用旧骨架项目，与原项目通知范围不符；仅修正夹具后复验通过。
- 59 项前端相关测试及桌面/窄屏 Playwright 浮层交互通过；页面验证使用隔离模拟数据，不代表业务环境已发布。
- `pnpm verify:static`、前端 TypeScript、契约同步及 diff 检查通过；Django 系统检查及迁移漂移检查通过。
- 独立复核发现并修正延迟已读请求的刷新竞态，复审无遗留问题。
- 本轮不新增数据库迁移；原提醒中心迁移和观察进程仍是异常提醒运行的前提。未提交、合并或部署。
