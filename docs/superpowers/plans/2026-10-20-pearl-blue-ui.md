# Pearl Blue UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 在不改变业务行为的前提下，将现有 ERP 全站统一为珍珠白科技蓝。

**Architecture:** 继续使用 Ant Design ConfigProvider 与 @mmos/ui。共享 token 为唯一视觉事实来源，公共组件先升级，各模块只修改样式及必要展示 class。保留全部路由、数据和事件处理。

**Tech Stack:** React 19.2、TypeScript 5.9、Ant Design 6、Vite 7.3.6、现有 Vitest/Playwright。

**Spec:** `docs/superpowers/specs/2026-10-20-pearl-blue-ui-design.md`（用户已确认）。

## Global Constraints

- 不修改后端、迁移、API 契约、权限判断、请求、业务字段、表单校验、时间/金额含义、上传下载及事件处理。
- 保留菜单层级、深链接、整行点击与行内操作、人员多选和选中标签、日期整框交互、所有重要字段和按钮。
- 不新增依赖、模拟 KPI、路由、业务数据或新的组件框架。现有品牌和 logo 不变。
- 固定已审查基线 cadcd3f；不追入并发主线变动、不覆盖主目录未提交改动，不操作 4175/8080 和业务数据库。
- 只使用独立 4186 前端/隔离测试服务；视觉用合成 API 数据不等于真实集成验收。
- 阴影和旧颜色断言可随已批准视觉修改，业务断言不删、不弱化，不提高重试或超时。
- 纯色浅色侧栏/蓝色选中态、普通文字对比度≥4.5:1；320px以上无文档横溢出，宽表自身可滚动。
- 一次最终前端全量回归；任务内运行针对测试。提交每批可审核改动，不推送、合并或部署。

## Files and interfaces

- `packages/ui/src/theme/palette.ts`：新增集中 palette、spacing/radius/shadow/layout 与语义状态定义；提供 `pearlBlueTokens`。
- `packages/ui/src/theme/ThemeVariables.tsx`：新增纯展示 style 输出，导出 `ThemeVariables`，根 CSS 变量从 palette 产生，兼容 `--mmos-*`/`--status-*`；全局变量可供 portal 使用。
- `packages/ui/src/theme/tokens.ts`：保留 `enterpriseTheme: ThemeConfig` 公开导出，引用同一 token。
- `packages/ui/src/theme/foundation.css`、`status-colors.css`、`styles.css`、`pages/*.css`、`data/*.css`、`forms/*.css`：只消费 token 和布局规则。
- `packages/ui/src/layout/AppShell.tsx`、`apps/web-admin/src/app/AppProviders.tsx`：只视觉接入，不改事件与权限。
- `apps/web-admin/src/app/styles.css`、各 `features/**/*.css`：收敛模块覆盖；少量 JSX 仅改 style/className。
- `apps/web-admin/src/app/PearlBlueTheme.test.tsx`、`tests/e2e/specs/pearl-blue.spec.ts`：新主题行为/浏览器覆盖。
- `docs/runbooks/pearl-blue-ui.md`：最终变量、文件清单、页面矩阵与测试证据。

### Task 1: 全局主题、公共组件与壳

Consumes：原有 ThemeConfig、AppShell 和 PageTemplates API。Produces：ThemeVariables、pearlBlueTokens、保留全部旧导出；各页面从现有 CSS 变量得到新视觉。

- [x] 先写主题真实渲染测试，使用 AppProviders/实际 Button、Tag、Select、DateInput、Modal，不 mock Ant Design。测试键盘、菜单、禁用/加载与 portal 主题；保留 AppShell 原测试。

```tsx
render(<AppProviders><Button type="primary">保存</Button></AppProviders>);
expect(screen.getByRole("button", { name: "保存" })).toBeEnabled();
// 使用浏览器 computed style 补充断言背景/前景对比度；JSDOM 不冒充 CSS 布局验证。
```

- [x] 先运行新增对比度/主题接入用例并记录 RED，再实现。
- [x] palette：bg #F4F8FE、surface #FFFFFF、soft #F8FBFF、sidebar #F7FAFF、brand #3579F6、action #2268E8、text #192A46、heading #101D33、muted #596D8B、cyan #2FC6D4、purple #7761F5、border #E7EFF9、divider #EEF3FA。输入边框使用独立可辨识色。现有语义状态深色文字保留，来自统一palette。
- [x] radius control8/surface12/card16，间距4/8/12/16/20/24，卡片轻阴影；常规正文14/表格13/标题24–26。不加入远程字体或大渐变。
- [x] ThemeVariables 用 React `<style>{cssText}</style>`（固定内部 token，无 HTML 注入），保持 root 全局变量可达；foundation 不再重复声明 HEX 值。
- [x] AppShell 浅色 Menu、224px侧栏/72px折叠、64px顶部；移动抽屉浅色，保持所有原回调/状态和键盘逻辑；品牌不改。
- [x] 统一 Button/Input/Select/DatePicker/Table/Tabs/Tag/Card/Modal/Drawer/Alert/Descriptions token 与公共列表、统计卡、审核布局；不变更公共 props/业务组件。
- [ ] 针对测试、lint/typecheck、已有界面 smoke；截图项目列表/立项/报价审核/移动菜单；代码复核后提交本批。

Task 1 evidence: focused theme/shell/navigation/date Vitest 37/37; `pnpm typecheck` and `pnpm verify:static` passed. Control border `#8194B0` has 3.09:1 contrast on white; ordinary text/status combinations are tested at ≥4.5:1. JSDOM reads the real ConfigProvider context and root variables, while browser CSS/layout validation remains separate. Controller ran 7 representative browser layout cases; screenshots are in `scratch/pearl-blue/foundation`. Final shared smoke, independent review and whole-site regression are tracked by the controller.

### Task 2: 全模块样式收敛

Consumes：Task1 的语义 CSS 变量与原组件API。Produces：全部模块使用一致主题，不新增业务接口。

- [ ] 读取 spec 页面矩阵，逐项记录主要容器、嵌套组件和独立样式。未渲染页面不能记为浏览器验收通过。
- [ ] 项目：app/styles.css、projects/application-detail.css、detail/project-detail.css、project-list.css、project-groups/project-groups.css、output-attendance/workspace.css、attendance/attendance.css。清理旧紫色/灰底、统一边距/圆角/控件边框，长文本可换行，详情不增加套框。紧凑状态节点最低12px，必要时本区域横向滚动。
- [ ] 商业：quotations/quotations.css、公共commercial/review样式、FinanceEditor/AcceptanceFormFields 的内联硬编码改为变量；原报表/附件/签单/核销/验证均不改。
- [ ] 人事/组织/权限/审计/工作台：依赖公共主题的页面不强行重写；identity-rows/person-links样式统一；原状态和内容保持。不更改“待业务开发”说明，作为原有内容待确认项。
- [ ] 对独立样式使用真实组件和有长文本/人员/日期/状态的代表页面测试；只允许展示断言更新。必要className变更不得改 handlers、props语义或字段顺序。
- [ ] 针对性 Vitest/Playwright、lint/typecheck；复核后提交本批。

### Task 3: 全站验收与交付

Consumes：全部合并在当前功能分支的UI改动。Produces：可审核的验收矩阵与截图，完整测试结果。

- [ ] 修改旧 interface-foundation 视觉断言，保留规则识别、列配置、无意外写请求和无溢出断言。
- [ ] 扩展 pearl-blue.spec.ts，覆盖登录、项目/需求/申请/试标/报价/验收/财务/HR/同步/组织/权限/审计/账号；使用合成API，按实际路由/组件请求构造，不模拟整个业务组件。
- [ ] 桌面1440/1280/1024、手机390/375；200%等效缩放和reduced-motion；表格仅自身横滚，菜单/日期/下拉/弹窗交互可用。

```ts
await page.setViewportSize({ width: 390, height: 844 });
expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
await page.getByRole("button", { name: "打开导航" }).click();
await expect(page.getByRole("navigation", { name: "移动端导航" })).toBeVisible();
```

- [ ] 固定最终代码运行 `pnpm lint`、`pnpm typecheck`、`pnpm test:web`、`pnpm build:web` 和现有完整 smoke；无服务/数据条件时明确阻塞，不伪造通过。
- [ ] 用现有独立 runner 执行项目创建、人员多选、报价签单、验收附件等关键真实HTTP流程；业务库不得用于写测试。只读核验diff无后端/契约变更。
- [ ] 独立代码复核；修复后只补跑覆盖改动的测试，最终记录准确版本。
- [ ] 写交付runbook：文件清单、token、公共组件、每个页面适配及证据、截图、未覆盖项、bundle警告；保持分支待用户决定合并/部署。
