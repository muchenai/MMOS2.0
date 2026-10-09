# 项目主库详情高保真改造

> 按用户确认的页面方案，在当前功能分支实施；不自动提交。测试先行，按组件逐项验收。

## 目标和边界

参考 `D:/tmp/本地平台/src/components/ProjectMasterPage.jsx` 的 ProjectDetail 和对应样式。
使用 React、TypeScript、Ant Design；保留 Django 生成契约、对象权限、旧深链和全部现有业务操作。
不增加数据库字段，不复制原型演示金额、人员或假状态，不恢复签单。
缺失字段明确“暂未接入”，空值“—”；财务分类由 `ProjectOut.can_view_finance` 控制。

## 实施顺序

- [x] 新增 `ProjectDetail.layout.test.tsx`，先验证分类、阶段导航、财务隐藏、动态按需加载失败。
- [x] `ProjectDetail.tsx` 保留请求、路由、编辑弹窗与权限，替换标题栏和摘要布局。
- [x] `detail/ProjectDetailFields.tsx` 管理字段分组和分类切换；使用 ProjectOut，不把历史申请字段冒充当前资料。
- [x] `detail/ProjectDetailOverview.tsx` 组合状态节点、分类、阶段入口、关联记录及原有配置。
- [x] `detail/ProjectRecentActivity.tsx` 在进入视口或用户点击后加载真实历史，403 时清空整个详情。
- [x] `detail/project-detail.css` 仅作用于详情，参照原型双列字段卡、淡紫摘要、连线节点，支持手机单列。
- [x] 运行定向测试和全量 lint/typecheck/Vitest/build；用隔离数据库 Playwright 验证导航、字段、权限与手机宽度并截图。

## 具体断言

```tsx
fireEvent.click(screen.getByRole('tab', { name: '产量与出勤', exact: true }));
expect(screen.getByText('内部产量')).toBeInTheDocument();
expect(screen.queryByRole('tab', { name: '成本与利润' })).not.toBeInTheDocument();
// 报价节点跳转 /quotations/42；不发任何写请求。
// 真实历史样本“样本通过”只在加载成功后显示，拒绝访问后页面及编辑副本清除。
```

验证命令：`pnpm --filter @mmos/web-admin test src/features/projects/ProjectDetail.layout.test.tsx src/app/Projects.test.tsx src/features/projects/ProjectStagePage.test.tsx`、`pnpm lint`、`pnpm typecheck`、`pnpm test:web`、`pnpm build:web`、`pnpm test:e2e:project project-detail-layout.spec.ts`。
不修改原库；E2E 使用现有 runner 的独立临时 PostgreSQL。

## 实施校正和验证记录

- 普通 PM 访问已承接需求详情时，既有 API 返回 404。因此两处来源入口统一导航项目历史并标记“需求快照”，PMO 仍查看当前需求；没有扩大权限。
- 保留概况 / 分期验收 / 开票与回款 / 变更记录路由，以保持现有业务功能和旧深链可用。
- 独立审查发现并修正配置折叠状态耦合、概况遗漏开票及回款状态；均先复现失败测试再修复。
- 原始布局回归先出现 3 项预期失败；新增修复测试先出现 2 项预期失败；来源权限导航先出现 1 项预期失败。
- 定向前端回归 3 文件、22 项通过。首轮全量 310 项通过、1 项旧测试等待超时，单独执行该测试通过；按钮等待上限由 5 秒调整为 10 秒，不更改业务断言。最终 `pnpm test:web` 全量 47 文件、313 项全部通过（312.42 秒）。
- ESLint、TypeScript、生产构建、OpenAPI/客户端一致性检查通过。构建仍有共享大包体积提示；未改依赖或契约。
- 隔离真实 Django/PostgreSQL 浏览器验收：详情布局、报价闭环、验收闭环合计 4 项通过；来源快照修正后详情单测流程再次通过。临时数据库已由 runner 删除并确认不存在。TOS/飞书生产连接不在此次验证范围。
- 1440px 桌面和 390px 手机截图存于忽略目录 `.data/project-detail-ui/`；手机无页面横向溢出，阶段节点可水平滚动。
- 本地 4175 返回 HTTP 200，页面包含 Vite 开发客户端；读取开发模块确认新版详情代码已加载。本次不自动提交推送，保留原有 `scratch/`。
