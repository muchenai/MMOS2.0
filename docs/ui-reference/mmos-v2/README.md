# MMOS 2.0 页面视觉参考

本目录保存 2026-09-21 形成的页面原型，只用于参考布局、信息密度、导航层级和交互表达。

## 强制边界

- 不得从生产代码导入本目录文件。
- 硬编码人员、项目、客户、待办数量和经营指标不是业务事实。
- `localStorage`、演示身份切换和前端状态流转不得迁入正式页面。
- 正式页面必须使用 TypeScript、Ant Design、生成的 OpenAPI Client 和后端权限。
- 生产导航以 [现有菜单](../../../apps/web-admin/src/app/navigation.tsx)、[路由](../../../apps/web-admin/src/app/AppRoutes.tsx) 和当前授权为准。布局与交互查 [现行 UI 规范](../../standards/frontend/ui-standards.md)。

## 原型形成时的对应关系（历史）

| 视觉参考 | 正式页面 |
| --- | --- |
| `AppShell.jsx` | `packages/ui/src/layout/AppShell.tsx` |
| `OverviewPage.jsx` | 工作台，首期仅展示真实可用数据与快捷入口 |
| `RequirementsPage.jsx` | `/requirements`、`/available-requirements` |
| `InitiationPage.jsx` | 后续阶段的 `/applications` |
| `ProjectMasterPage.jsx` | `/projects`、`/projects/:id` |
| `TrialPage.jsx` | 后端试标列表接口完成后的 `/trials` |
| `TodoPage.jsx` | 后续阶段的 `/todos` |
