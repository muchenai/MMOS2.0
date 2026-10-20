# NexERP Reference Samples Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** 用户已确认以最新 NexERP 截图为准，先交付全局导航与背景、项目主库、报价审核三个真实组件样板，视觉确认前不推广或部署。

**Architecture:** 保留上一批公共主题与 Ant Design；以 CSS/SVG 装饰层、同源视觉变量和轻量交互实现更接近参考图的层次。预览通过独立 Vite 开发配置提供合成 API，生产应用不增加模拟分支。

**Tech Stack:** React 19、TypeScript、Ant Design 6、Vite 7、现有图标库和 Playwright；不新增依赖。

**Spec:** 本文的「已批准设计」落实用户 2026-10-20 对三个可交互样板的确认；继承 `docs/superpowers/specs/2026-10-20-pearl-blue-ui-design.md` 的功能保留约束，最新图片覆盖其纯色侧栏／背景规定。

## 已批准设计

- 参考图片 `C:/Users/Administrator/AppData/Local/Temp/codex-clipboard-02425d97-de23-447c-8764-830998d165f9.png`：珍珠白、冰蓝光晕、顶栏斜向透明光带、白蓝卡片、统一线性导航图标、蓝色选中项轻渐变／高光。
- 不复制截图的采购、库存、全球订单、机器人、假趋势图或不存在的全局搜索功能。保留 MMOS 品牌、所有现有操作、文字和菜单结构。
- 项目主库：标题层级清晰，搜索／筛选／列配置与列表构成一个连续工作区，表头浅蓝白，行分隔细而可辨，长名和横向滚动保留。
- 报价审核：只针对真实报价待办的展示增加样式标识；提交资料、金额及来源清晰；处理区为浅蓝白独立表面；五个签单字段、真实文件控件、退回／通过校验原样保留。
- 装饰层不占用布局、不接受指针、不暴露给辅助技术；不用背景视频、Canvas、WebGL、第三方字体。顶栏可有一次不超过 3 秒的柔和光带入场，不在表格和表单后持续运动。
- 交互反馈 150–220ms，仅颜色／阴影／透明度，不对每个数据行做入场或抖动；减少动态效果关闭自定义动画。静态回退始终完整。
- 不添加 Motion：样板目前无需新依赖；若未来出现 CSS 无法自然表达的布局转场再评审。

## Global Constraints

- 固定基线 `4539f69`，复用 `codex/pearl-blue-ui` 隔离工作区；主目录、4175／8080、业务数据库不变。
- 不修改 API、迁移、权限、业务校验、事件处理、请求载荷、路由、上传下载、业务数据或依赖锁文件。
- 所有装饰颜色集中于 palette；功能文字保持可读，背景不得盖住输入、点击和 focus ring。
- 项目与报价专项样式必须有范围限定；全局外壳影响其他页面，沿用既有 smoke 检查。
- 测试先 RED 再 GREEN，不删业务断言、不过度 mock 组件、不提高超时或重试。
- 预览仅监听 `127.0.0.1:4186`，明确标记合成数据，所有 API 写请求拒绝且未知读取失败；不代理真实后端，不加载真实凭据。
- 不推送、合并或部署。

### Task 1: 三个样板的真实组件视觉实现

**Files:** `packages/ui/src/theme/palette.ts`、`ThemeVariables.tsx`、`packages/ui/src/layout/AppShell.tsx` 与独立 `atmosphere.css`；`apps/web-admin/src/app/navigation.tsx`；`features/projects/project-list.css`；报价待办现有 `features/todos/TodoPage.tsx`（仅展示 class）及 `features/quotations/quotations.css`；相关真实组件测试、`tests/e2e/specs/nexerp-samples.spec.ts` 和测试专用 `tests/e2e/fixtures/nexerp-preview.ts`。

**Interfaces:** 保持原 AppShell/菜单/项目列表/审核属性及事件；若需 ReviewWorkspace 样式区分，只添加可选 `className?: string` 默认空串，现有使用方不变。测试夹具导出 `nexerpPreviewResponses: Record<string, unknown>`，使用精确 pathname 键；Task 2 预览配置仅消费它，夹具不导入浏览器工具。

- [x] 读取真实组件、参考图片、既有对应测试。测试至少覆盖装饰不可点击／不占布局、减少动态效果、键盘导航和按钮原行为。
- [x] 写 RED 浏览器用例：项目页顶栏／背景有可见但不遮挡的独立装饰层，选中菜单有受控渐变；报价审核独立浅色处理面板。真实组件仍由合成 HTTP 驱动。计算样式不交由 JSDOM 冒充验证。

```ts
await page.goto("/projects");
await expect(page.getByRole("heading", { name: "项目主库", exact: true })).toBeVisible();
await expect(page.locator(".erp-atmosphere")).toHaveAttribute("aria-hidden", "true");
await expect(page.locator(".erp-atmosphere")).toHaveCSS("pointer-events", "none");
await page.getByRole("button", { name: "筛选", exact: true }).click();
await expect(page.getByRole("combobox", { name: "项目状态", exact: true })).toBeVisible();
```

- [x] 实现集中 `atmosphere` 视觉变量与公共装饰层；保留原状态语义色、文字对比与 focus ring。导航仅添加装饰图标，不修改条件、key、层级。
- [x] 项目 CSS 改进标题、滤镜表面、表头、行分隔、分页；不隐藏字段、不增加统计。
- [x] 报价待办限定样式区分资料与审核处理区域；无签单时 1366×768 的通过按钮仍可见；长签单面板自然滚动。
- [x] 运行定向 Vitest、lint、typecheck、浏览器样板和原 interface-foundation/approval-reading 用例。旧纯色视觉断言按批准设计调整，所有操作断言保留。
- [x] 保存桌面、390px、320px、减少动态效果截图；自审后提交本批并独立代码复核。

### Task 2: 安全可交互预览与交付

**Files:** 消费测试专用 `tests/e2e/fixtures/nexerp-preview.ts`；新增 `apps/web-admin/vite.visual-preview.config.ts`；`docs/runbooks/nexerp-visual-samples.md`。

**Interfaces:** 预览数据导出精确 pathname → JSON 响应表，测试与开发预览复用；生产 AppProviders/router/API 不导入它。

- [x] 预览配置以 Vite `configureServer` 在真实代理前拒绝全部非 GET API 请求，未知 API 返回 404；仅返回固定合成会话、权限、项目列表、项目详情、报价待办及筛选候选数据。
- [x] `transformIndexHtml` 插入明确“视觉样板 · 合成数据 · 写入禁用”提示及项目列表／报价审核链接，独立配置端口 4186，host 127.0.0.1，strictPort=true，移除后端代理。不增加生产环境开关。

```ts
if (req.url?.startsWith("/api/")) {
  if (req.method !== "GET") {
    res.statusCode = 405;
    res.end(JSON.stringify({ detail: "视觉样板禁止业务写入" }));
    return;
  }
  // 使用 URL.pathname 精确匹配合成响应，未知接口 404，不 fall through 到代理。
}
```

- [x] 验证 POST 返回405、未知GET返回404；真实页面筛选、列配置、日期、签单验证与导航可用，预览不宣称提交成功。
- [x] 运行 `pnpm lint`、`pnpm typecheck`、定向 Vitest、`pnpm build:web` 和相关 Playwright；范围仅展示变更时不重复后端全量。
- [x] 用浏览器截图人工对照参考，必要时调节视觉样式再复测；预览链接在内置浏览器打开，保留预览供用户确认。
- [x] 记录文件、实际覆盖、截图与未覆盖项；不虚报全部业务验收。
