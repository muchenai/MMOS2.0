# MMOS 2.0 页面视觉参考

本目录保存 2026-09-21 形成的页面原型，只用于参考布局、信息密度、导航层级和交互表达。

## 强制边界

- 不得从生产代码导入本目录文件。
- 硬编码人员、项目、客户、待办数量和经营指标不是业务事实。
- `localStorage`、演示身份切换和前端状态流转不得迁入正式页面。
- 正式页面必须使用 TypeScript、Ant Design、生成的 OpenAPI Client 和后端权限。
- 报价、验收、开票等尚未建设的功能不显示生产导航入口。

## 对应关系

| 视觉参考 | 正式页面 |
| --- | --- |
| `AppShell.jsx` | `packages/ui/src/layout/AppShell.tsx` |
| `OverviewPage.jsx` | 工作台，首期仅展示真实可用数据与快捷入口 |
| `RequirementsPage.jsx` | `/requirements`、`/available-requirements` |
| `InitiationPage.jsx` | 后续阶段的 `/applications` |
| `ProjectMasterPage.jsx` | `/projects`、`/projects/:id` |
| `TrialPage.jsx` | 后端试标列表接口完成后的 `/trials` |
| `TodoPage.jsx` | 后续阶段的 `/todos` |
