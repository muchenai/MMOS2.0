# 客户选择框清空修复（2026-10-19）

创建需求及立项申请共用 `RemoteSelect`。组件此前直接比较 `next === excludeId`；清空时两个值都为 `undefined`，误触发排除选项的保护逻辑，未通知表单更新。

仅在显式设置 `excludeId` 时拦截该选项，允许正常传递清空值，并清理已选标签。客户仍为必填项；清空后可重新选择。人员等使用同一组件的选择框同时受益，已有排除本人选项的逻辑保留。

## 验证

- 回归先复现默认未设置 `excludeId` 时清空失败，显式排除其他 ID 时正常；修复后均能清空及重新选择。
- 相关 67 项 Vitest、ESLint、TypeScript、生产构建通过。
- 浏览器回归覆盖创建需求及立项申请的清空、必填校验、重新选择、保存与刷新，并确认修改申请客户不会改写来源需求。
- LEGACY / GRANULAR 两种模式共 4 项 Playwright 通过，独立测试库均已清理。

## 发布

前端基于已发布的 `20261019-project-requirement-id` 源码快照，核对该快照 index.html 与服务器 SHA256 一致，仅覆盖 `RemoteSelect.tsx` 构建。未包含工作区其他页面的待发布改动。

新 release：`/var/www/mmos-public/releases/20261019-customer-clear`。

回退 release：`/var/www/mmos-public/releases/20261019-project-requirement-id`。

无 API、数据库或后端镜像变更。

已切换公网 current，核实公开 index.html 与本次构建 SHA256 一致，入口脚本 HTTP 200，readiness 的数据库与缓存检查正常。
