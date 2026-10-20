# NexERP 全页面视觉推广实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** 将用户已确认的 NexERP 样板风格及深蓝到青蓝菜单选中态应用到全部现有页面，保持全部业务能力不变。

**Architecture:** 沿用 `packages/ui` 的同源 token、Ant Design 和 CSS。全站表面规则集中于公共样式，模块只保留结构、密度和必要差异。独立 4186 预览继续使用明确标注的合成数据；不接入真实后端。

**Tech Stack:** 当前锁定的 React/TypeScript/Vite/Ant Design；不新增依赖。

**Spec:** 用户 2026-10-21 明确要求“以这个风格修改所有的页面”，沿用 `2026-10-20-nexerp-visual-samples.md` 的已批准设计及菜单渐变确认；本计划只扩展覆盖面，不重新定义业务或视觉方向。

## Global Constraints

- 复用 `codex/pearl-blue-ui` 隔离工作区。保留本次已批准但未提交的 palette 菜单渐变和对应浏览器回归，不改其他工作区、4175/8080 或业务数据库。
- 无 API、契约、迁移、权限、字段、验证、处理函数、路由、文件逻辑或依赖变更；允许新增展示 class，禁止结构重写导致字段丢失。
- 深蓝到青蓝菜单渐变沿用 `#244ECF → #087BA6`，白色文字；语义状态标签保持成功/警告/失败等原含义，不能全改成蓝色。
- 继续使用珍珠白、冰蓝背景、斜向光带、轻高光和浅色表面；不增加假 KPI、图表、机器人、采购/库存功能或未实现的搜索。
- 仅顶栏一次900ms装饰入场；不增加持续动画、行入场、Canvas/WebGL、字体/CDN。减少动态效果仍关闭自定义动画。
- 表格只能局部横向滚动；不为了美观隐藏列、操作、校验、来源或历史。320/390px 可操作；审核长表单正常页面滚动。
- 新预览数据只用于测试/专用配置，未知API继续404，所有非GET继续405；不读取 `.env`，不代理后端，不设置 Cookie。不能把固定样本查询声称为业务查询完成。
- 测试先观察RED再实现；不删业务断言、不关闭类型检查或增大重试/超时。分批定向验证，最终仅一次全量前端门禁。
- 分批提交可审核代码；不推送、合并或部署到原服务。

## Task 1: 全站样式归一与页面清单

**Files:** `packages/ui/src/styles.css`、`theme/foundation.css`、`theme/atmosphere.css`、`theme/tokens.ts`、`pages/commercial.css`、`pages/review-workspace.css`；`apps/web-admin/src/app/styles.css`；实际扫描出的 `features/**/*.css`。必要 TSX 仅 display class。新增 `tests/e2e/specs/nexerp-rollout.spec.ts` 与独立测试夹具；交付 `docs/runbooks/nexerp-site-rollout.md` 页面覆盖表。

**Consumes:** 已确认的 `pearlBlueTokens.atmosphere`、全局 CSS变量及现有页面组件。
**Produces:** 公共统一表面规则；页面路径/组件/样式/浏览器证据清单，不依赖新API。

- [x] 读取 `AppRoutes.tsx`、`BusinessPages.tsx`、各模块内部路径分发、全部 CSS 与独立内联展示值，列出所有路由模板及模块归属。不同功能页不得因共享模板而漏列。
- [x] 覆盖：登录、工作台、账号/设置/系统、需求及子栏目/新建/详情、立项/子项目、项目列表/详情/阶段/人员产出配置、试标、报价/调整/签单、产出出勤、验收、开票/回款、客户、人事审批/人员/异动/身份预览、组织、同步、权限、审计、待办及项目配置。
- [x] 先新增真实组件浏览器RED：至少试标列表、需求表单、人员列表或详情、普通待办审核、财务、权限/同步页面的主表面仍为旧样式时失败。

```ts
await page.goto("/trials");
await expect(page.getByRole("heading", {name:"试标管理",exact:true})).toBeVisible();
await expect(page.locator(".commercial-work-card")).toHaveCSS("background-image", /linear-gradient/);
// 对实际页面表面断言；每页测试保留导航/筛选或原表单交互，不mock整个组件。
```

- [x] 将项目样板的标题层级、蓝白表面、细边界、轻阴影推广至公共列表、统计卡、审核阅读/处理区、卡片、表格、描述列表、弹窗/抽屉；嵌套内容不重复套卡片。
- [x] 删除或收敛与共用样式冲突的试点专用展示覆盖，保留模块布局。登录页也使用同源背景，不修改SSO提示或流程。
- [x] 所有装饰值使用已有palette；需要新增值时仍放同一事实源。已有独立CSS依赖公共变量的可不改，覆盖表明确“继承”。
- [x] 运行主题/外壳/需求/申请/试标/报价/财务/HR/权限相关定向Vitest、lint/typecheck、实际新浏览器规格及旧阅读布局。不执行全量前端或后端。
- [x] 桌面1366/1440、390/320、缩放等效720、减少动态效果；保存截图并人工检查。确实未访问的深层状态标记未访问。
- [x] 填写覆盖清单、文件和实际验证，提交本批，独立复核。

## Task 2: 扩展安全预览导航与样本覆盖

**Files:** `tests/e2e/fixtures/nexerp-preview.ts`，按模块拆分小文件（每文件避免超过250行）；`apps/web-admin/vite.visual-preview.config.ts`、`visual-preview.test.ts`；`tests/e2e/preview-specs`；两份相关runbook。

**Consumes:** Task1样式及路由清单；原精确pathname合成响应表。
**Produces:** 所有主导航列表/工作台/账号设置可进入的安全预览，明确声明深层业务与固定样本限制。

- [x] 配置仅合成管理员能力和菜单；不得改变生产权限逻辑。复用现有真实DTO形状及测试fixture，不能用“所有未知GET返回空列表”的兜底。
- [x] 为全部主导航落地页添加明确合成响应，优先修复当前用户打开的 `/trials`。按项目、人事、财务、组织系统拆分夹具；数据确实未实现的页面保留其原有空态说明。
- [x] 增加代表性详情/编辑样例用于风格查看；无法支持的深层API仍404，提示条或交付清单说明支持范围。不建设模拟业务状态机或成功写入。
- [x] 先真实HTTP和无拦截浏览器RED验证未配置入口，补齐后GREEN；主导航点击可进入并出现正确标题和数据或明确空态；未知GET404、POST/上传405、无Cookie/no-store仍必须通过。
- [x] 不改普通Vite入口或生产打包导入图；确认产物不含预览提示与合成标识。预览测试目录继续与默认smoke隔离。
- [x] 若Vite配置热更新导致预览重启，仅控制本任务4186PID；其他服务不变。保留预览供用户确认。
- [x] 静态/类型检查、针对预览测试；更新说明并提交，独立复核。

## Task 3: 固定版本验收与交付

**Files:** runbook、计划勾选；仅必要缺陷修复。

- [x] 固定最终运行时代码，执行 `pnpm verify:frontend`，包含lint、typecheck、全量Vitest和生产build；明确保留非阻断警告。
- [x] 运行完整现有smoke。需要真实后端的匿名/CSRF用例使用本任务独立PostgreSQL18/Redis和隔离测试设置；不能指向业务库。预览套件单独运行。
- [x] 对全分支改动独立复核，特别检查权限/字段/事件没有变化，所有页面样式落在统一token上。
- [x] 将“共享样式覆盖”“浏览器实际访问”“真实业务闭环”分别报告，不将合成预览冒充真实业务验收；本轮未改后端，不自动执行生产迁移。
- [x] 截图人工复核并在内置浏览器打开当前用户关心的试标页，再提供其他模块链接。
- [x] 保存实际版本、文件、测试和已知限制；清理仅本任务临时测试资源，保留4186预览，不推送/合并/部署。
