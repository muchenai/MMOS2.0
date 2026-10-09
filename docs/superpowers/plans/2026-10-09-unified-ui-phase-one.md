# MMOS 统一样式第一批实施计划

> 执行方式：当前会话按 `executing-plans` 逐项实现，阶段结束核对，不自动派发子代理。

**Goal:** 全局框架、项目主库和立项申请形成可确认的统一视觉样板。

**Architecture:** 保留 React + Ant Design，以公共主题和小型局部样式文件统一视觉，不修改请求、权限和业务服务。

**Tech Stack:** React 19、TypeScript、Ant Design 6、Vite、Vitest、Playwright。

**Spec:** `docs/superpowers/specs/2026-10-09-unified-ui-design.md`

## 全局约束

- 保留所有真实功能及原有删除决定，不增加原型模拟功能。
- 侧栏 248px/72px；品牌紫 `#6250d7`；正文 14px，辅助信息不小于 12px。
- 页面 CSS 不承担数据加载或权限职责；不引入新 UI 框架。
- 不将全局样式堆叠为无边界覆盖，组件专属样式限定作用域。

## 1. 全局主题与框架

文件：`packages/ui/src/theme/tokens.ts`、`packages/ui/src/styles.css`、`packages/ui/src/layout/AppShell.tsx`。

- [ ] 记录当前桌面及窄屏截图作为对比。
- [ ] 调整主题主色、文字层级、控件高度、表格密度与菜单颜色；CSS 调整深色渐变、导航间距、工作区和卡片边界。
- [ ] 移动导航沿用同一品牌色，保留抽屉关闭、折叠和头像菜单行为。
- [ ] 执行现有 AppShell/导航相关测试和浏览器检查，不用源码字符串断言冒充视觉测试。

## 2. 项目主库样板

文件：`apps/web-admin/src/features/projects/ProjectList.tsx`、公共页面模板及项目列表相关样式。

- [ ] 保留 FilterPanel 的语义及可访问名称，在列表作用域调整工具栏、图例、表格和分页布局。
- [ ] 不改列定义及数据范围，只处理排列与视觉。
- [ ] 浏览器在 1440px 和 390px 检查：页面无整体水平溢出，表格自身允许滚动，筛选与列配置可操作。
- [ ] 执行列表与列配置相关 Vitest，若新结构影响行为则先补失败测试。

## 3. 立项申请样板

文件：`apps/web-admin/src/features/projects/ApplicationDetail.tsx`；新增局部 `application-detail.css`。

- [ ] 将内联网格改为限定作用域的三列/两列/一列规则，概要区与编辑区建立明确视觉分组。
- [ ] 保留表单 name、校验及提交处理，人员选择沿用 RemoteSelect。
- [ ] 执行 `pnpm --filter @mmos/web-admin exec vitest run src/features/projects/ApplicationDetail.test.tsx src/features/projects/RemoteSelect.test.tsx`。
- [ ] 浏览器检查搜索选择、保存及必填提示；禁止对真实申请执行审核或提交作为视觉测试。

## 4. 验收与样板确认

- [ ] `pnpm --filter @mmos/web-admin lint`
- [ ] `pnpm --filter @mmos/web-admin typecheck`
- [ ] `pnpm build:web`
- [ ] `git diff --check`
- [ ] 提供实际截图与变更范围，说明未验证项和原有失败，等待用户确认后进入第二批页面推广。

## 本轮执行记录

- 已实现公共主题、深色渐变侧栏及移动端同色导航。
- 已实现项目主库列表专属样式、立项申请响应式表单及摘要区。
- 未修改 API、权限、表单提交逻辑或数据库。
- lint、typecheck、build 通过；AppShell、ApplicationDetail、RemoteSelect 共 17 项测试通过。
- 构建仍提示主包超过 500 kB，本轮不扩大范围做拆包。
- 内置浏览器访问 4175 项目主库时显示登录页，未绕过登录；登录后桌面与窄屏截图验收尚未完成，不能宣称视觉验收通过。
- 当前分支 `codex/unified-ui-phase-one`，尚未提交或推送。
