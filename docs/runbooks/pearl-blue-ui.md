# Pearl Blue UI 交付与验证记录

任务 1 公共主题与任务 2 模块样式收敛已实现，并通过独立复核与最终门禁。应用版本 `7ba4ed1ce4c0192575c58e94fa95105ef1c644a9` 的前端门禁 1007 项通过；最终测试版本 `bda207248805279bb478c905eef0bb94cf20677a` 完整冒烟 65 项通过（仅修正测试定位，应用相同）；隔离真实 HTTP 19 项通过。分支 `codex/pearl-blue-ui`，已审查基线 `cadcd3f`。本记录区分合成界面、真实 HTTP 与未覆盖范围，不代表全部业务闭环或生产集成已验收。

## 视觉变量与公共组件

`packages/ui/src/theme/palette.ts` 是颜色、间距、圆角、阴影与布局尺寸的唯一视觉来源。`ThemeVariables` 输出全局 `--mmos-*`、`--status-*` CSS 变量，供普通内容和挂载到 `body` 的浮层使用；`enterpriseTheme` 将同一组值交给 Ant Design。模块 CSS 消费这些变量，不另建调色板。保留既有公开组件属性、事件、路由、品牌与状态语义。

| 类别 | 标识与数值 |
| --- | --- |
| 背景与表面 | `background #F4F8FE`、`surface #FFFFFF`、`subtle #F8FBFF`、`sidebar #F7FAFF`、`hover #E9F3FD` |
| 品牌与操作 | `brand #3579F6`、`action #2268E8`、`actionHover #1B57C7`、`actionActive #1748A5`；辅助色 `cyan #2FC6D4`、`purple #7761F5` |
| 文字与边界 | `text #192A46`、`heading #101D33`、`muted #596D8B`、`border #E7EFF9`、`controlBorder #8194B0`、`divider #EEF3FA` |
| 语义状态 | `neutral/blue/green/amber/red/purple/cyan/orange` 各有 `bg/text/border`，保留深色文字；具体值见 `palette.ts` |
| 圆角与间距 | `control/surface/card` 为 `8/12/16px`；`xs/sm/md/lg/xl/xxl` 为 `4/8/12/16/20/24px` |
| 阴影 | 卡片 `0 6px 24px rgba(34,91,170,0.045)`；浮层 `0 12px 40px rgba(25,42,70,0.12)`；焦点 `0 0 0 3px rgba(53,121,246,0.16)` |
| 布局与字号 | 侧栏 `224px`、折叠 `72px`、顶栏 `64px`；基础字号 `14px`、表格 `13px`、页面标题 `24px`；项目紧凑阶段文字至少 `12px` |
| 字体 | 本地字体栈 `Microsoft YaHei UI/PingFang SC/Noto Sans SC/Segoe UI/sans-serif`，没有远程字体 |

公共适配包括 `AppShell` 浅色侧栏、蓝色选中态与移动抽屉；`EntityListPage`、`ObjectDetailPage`、统计卡、筛选区、表格区、商业与审核工作区通过共享 CSS 继承。Ant Design 的 `Button/Input/InputNumber/Select/DatePicker/Layout/Menu/Table/Tabs/Tag/Card/Modal/Drawer/Alert/Descriptions/Form` 使用同源主题值。

主题单测校验正文与状态配色至少 `4.5:1`，控件边界 `#8194B0` 对白底约 `3.09:1`。JSDOM 通过真实 `ConfigProvider` 上下文和根变量验证主题接入；它不能证明浏览器组件计算样式或布局。

## 文件分类

以下路径相对仓库根目录。任务没有修改后端、迁移、契约、依赖、权限、请求、业务字段、校验或业务事件。

| 类别 | 文件与作用 |
| --- | --- |
| 视觉来源与接入 | 新增 `packages/ui/src/theme/palette.ts`、`ThemeVariables.tsx`；调整同目录 `tokens.ts/foundation.css/status-colors.css`；`packages/ui/src/index.ts` 导出；`apps/web-admin/src/app/AppProviders.tsx` 接入 |
| 公共外壳与阅读表面 | `packages/ui/src/layout/AppShell.tsx`、`packages/ui/src/styles.css`、`packages/ui/src/pages/commercial.css`、`review-workspace.css`、`packages/ui/src/data/StageProgress.css` |
| 任务 2 六个 CSS | `apps/web-admin/src/app/styles.css`、`features/attendance/attendance.css`、`features/output-attendance/workspace.css`、`features/project-groups/project-groups.css`、`features/projects/application-detail.css`、`features/projects/detail/project-detail.css`（后五项也位于 `apps/web-admin/src`） |
| 任务 2 两个内联展示值文件 | `apps/web-admin/src/features/settlement/FinanceEditor.tsx` 的分配边框／圆角；同目录 `AcceptanceFormFields.tsx` 的凭证缺失提示色；JSX 差异仅为样式值 |
| 回归验证 | 新增 `apps/web-admin/src/app/PearlBlueTheme.test.tsx`、`tests/e2e/specs/pearl-blue.spec.ts`、`tests/e2e/fixtures/pearl-blue.ts`；既有 `interface-foundation.spec.ts` 更新侧栏／阴影视觉断言，`smoke.spec.ts` 更新背景断言；最终 `quotation-http-submit.spec.ts` 修正重试按钮定位，保留原业务断言 |
| 设计与交付 | `docs/superpowers/specs/2026-10-20-pearl-blue-ui-design.md`、`docs/superpowers/plans/2026-10-20-pearl-blue-ui.md`、本文件 |

既有项目列表、报价、人员身份关联 CSS 已消费共享变量，未重写。产出工作区旧紫色标签线、独立灰底／边框／阴影已收敛；项目阶段字号下限与原有区域内横向滚动同时保留。

相对基线的完整文件清单（含最终测试修正，排除被忽略的日志／截图／代理报告）：

```text
apps/web-admin/src/app/AppProviders.tsx
apps/web-admin/src/app/PearlBlueTheme.test.tsx
apps/web-admin/src/app/styles.css
apps/web-admin/src/features/attendance/attendance.css
apps/web-admin/src/features/output-attendance/workspace.css
apps/web-admin/src/features/project-groups/project-groups.css
apps/web-admin/src/features/projects/application-detail.css
apps/web-admin/src/features/projects/detail/project-detail.css
apps/web-admin/src/features/settlement/AcceptanceFormFields.tsx
apps/web-admin/src/features/settlement/FinanceEditor.tsx
docs/runbooks/pearl-blue-ui.md
docs/superpowers/plans/2026-10-20-pearl-blue-ui.md
docs/superpowers/specs/2026-10-20-pearl-blue-ui-design.md
packages/ui/src/data/StageProgress.css
packages/ui/src/index.ts
packages/ui/src/layout/AppShell.tsx
packages/ui/src/pages/commercial.css
packages/ui/src/pages/review-workspace.css
packages/ui/src/styles.css
packages/ui/src/theme/ThemeVariables.tsx
packages/ui/src/theme/foundation.css
packages/ui/src/theme/palette.ts
packages/ui/src/theme/status-colors.css
packages/ui/src/theme/tokens.ts
tests/e2e/fixtures/pearl-blue.ts
tests/e2e/specs/interface-foundation.spec.ts
tests/e2e/specs/pearl-blue.spec.ts
tests/e2e/specs/quotation-http-submit.spec.ts
tests/e2e/specs/smoke.spec.ts
```

## 执行裁定与验收替代

执行台账记录了两项裁定：

1. 复用已有隔离工作区并固定已审查基线，不引入并发主目录改动。代价是较新的未合流界面行为需在后续集成批次另行验证。
2. 用户已明确确认实施方案后，继续同一会话按批执行与独立复核，不额外暂停要求选择执行方式。各批使用新实施／复核代理顺序工作，遵守文件所有权与隔离端口。

验收证据采用明确替代：共享主题适配覆盖使用该组件／变量的路由；浏览器矩阵限于代表页面与实际状态，既有完整冒烟补充其他路由访问，隔离真实 HTTP 补充关键业务流程。三类证据各自保留边界，不将“共享样式继承”替换为“全部路由逐宽度验收”。客户 Modal 基线焦点问题不纳入纯视觉修复，单列为已知限制。

## 页面适配与证据矩阵

“继承”表示检查过共享组件或变量使用，不等于浏览器验收。任务 2 列仅记录该批 15 项视觉测试；完整冒烟列补充固定版本实际访问的既有用例，不推广为所有状态、所有宽度或完整业务闭环均通过。五档为 `1440/1280/1024/390/375px`，六档额外含 `720px`。

相对原设计规格与实施计划，最终浏览器验收范围明确收窄：所有使用共享组件／变量的路由继承主题，截图只覆盖代表页面、指定宽度和状态；不能认证全部路由在全部宽度通过。未覆盖项保留在逐页矩阵和交付边界中。

| 页面族 | 共享表面／专项适配 | 任务 2 浏览器证据 | 最终完整冒烟补充与边界 |
| --- | --- | --- | --- |
| 登录与全局导航 | `AppShell/ConfigProvider`；登录卡片使用浮层阴影变量 | `/people` 的 375px 移动菜单；1440/1280/1024px 桌面选中菜单 | 登录壳真实匿名会话；合成授权壳导航与退出；390px 移动账号导航；真实飞书授权未执行 |
| 工作台、账号、设置、系统 | 页面模板、卡片、描述列表和全局主题 | 继承，该批未访问 | `smoke.spec.ts` 访问工作台、我的账号、我的设置、系统说明；未执行五档矩阵 |
| 需求列表／新建／详情 | `EntityListPage/ObjectDetailPage` 与应用 CSS | 继承，该批未访问 | 新建／详情 1440/390px 截图、文字识别、无文档横溢出；列表按需加载；原无意外写入断言保留 |
| 申请／子项目 | `ReviewWorkspace`；继承字段区使用浅色表面／边框／圆角变量 | 继承，该批未访问 | 申请列表汇总 1440px；已处理立项审核 1440/390px；申请详情／子项目完整浏览器闭环未由视觉矩阵证明 |
| 项目列表／详情／阶段 | 共享列表；详情控件圆角、悬停边框、阶段字号 | `/projects/12` 在 375px 验证文字至少 12px、无文档横溢出 | 列表 1440/390px、列配置；阶段鼠标／键盘导航、深链接、刷新、面包屑、历史前后退；详情 390px |
| 试标 | 共享列表／详情／审核表面 | 继承，该批未访问 | 列表汇总与服务端筛选；详情 1440/390px、失败复盘与历史标签页 |
| 报价与调整 | 报价 CSS、商业与审核表面继承变量 | 继承，该批未访问 | 报价详情与审核 1440/390px，审核另有 1366px；金额精度、签单必填与退回校验；提交重试首次失败、修正测试定位后完整冒烟通过，见结果；调整页面未专门访问 |
| 产出与出勤 | 工作区边框／表面／标签／文字／圆角／阴影；原生出勤选择框 | `/output-attendance` 产出标签页六档，项目 Select 浮层五档 | 产出旧紫色回归直接覆盖；出勤提报、编辑及提交未浏览器访问 |
| 验收 | 商业表面；凭证缺失提示用语义红 | 针对组件测试，该批未访问 | 待办审核 1440/390px、验收期间与日期顺序校验；项目验收列表／阶段入口；附件真实 HTTP 结果由控制流程单列 |
| 发票／收款／客户 | 商业表面；`FinanceEditor` 分配边框／圆角 | `/finance/customers` 六档，新建客户 Modal 五档 | 客户测试禁止写入；财务无权访问状态由阶段用例覆盖；发票／收款真实 HTTP 结果单列 |
| 人员、人事审批、人员异动 | 共享列表、统计卡、筛选、表格；人员关联使用变量 | `/people`、`/hr-approvals/transfer` 六档 | 人员详情与身份关联 1440/390px，长姓名、可空工号、只读／拒绝／迟到响应；任职弹窗；其他审批和异动未专门访问 |
| 组织与通讯录同步 | 共享列表／筛选／表格／Modal | `/directory-sync` 六档，明确未配置空态 | 公司岗位、受限部门创建、旧预览拒绝为合成接口用例；无真实同步／导入／飞书人员写入 |
| 权限、审计、待办、项目群设置 | 共享列表／表格／状态；项目群标题说明用变量 | `/permissions` 角色空态、`/audit` 有数据表格六档 | 权限分类、授权分组、删除影响预览／归档；审计姓名；项目群保存重试；报价／立项／验收待办详情；待办列表和其他设置未专门访问 |

## 浏览器矩阵与交互范围

`pearl-blue.spec.ts` 使用真实生产路由和组件，`fixtures/pearl-blue.ts` 拦截 HTTP：只允许明确配置的 GET；未知接口及全部写请求返回 599 并记录；外部来源 HTTP 中止并记录。每项要求无意外请求、无页面错误，没有访问飞书、TOS 或业务数据库。这一严格拦截规则只适用于新增视觉测试，不套用于全部旧冒烟用例。

| 用例 | 实际尺寸与检查 |
| --- | --- |
| 七个页面族 | `/people`、`/hr-approvals/transfer`、`/directory-sync`、`/finance/customers`、`/permissions`、`/audit`、`/output-attendance` 各在 `1440/1280/1024/390/375/720` CSS px 截图；无文档横溢出；标题与代表正文计算对比度至少 `4.5:1` |
| 200% 等效重排 | 七页的 `720px` 表示 1440px 桌面在 200% 时的等效内容宽度；未操作浏览器界面缩放，其他页不据此声明覆盖 |
| 五档浮层 | 客户 Modal、产出 Select、调岗单日期 DateInput：白色计算背景、位于 `body` 且不在 `main` 内、横纵边界在视口内；客户主按钮及桌面三档选中菜单对比度至少 `4.5:1` |
| 键盘路径 | 客户 Modal 内三次 Tab／Shift+Tab、取消后继续导航；Select／日期 Escape 后保留输入焦点；完整 Modal 焦点约束另有限制 |
| 375px 移动菜单 | `/people` 触发器焦点轮廓、Enter 打开、Escape 关闭／焦点返回、选中菜单对比度；真实 `prefers-reduced-motion: reduce` 匹配与触发器计算过渡时长近零 |
| 专项回归 | 产出标签线 `rgb(34,104,232)`；375px 紧凑项目阶段文字至少 12px、无文档横溢出 |

减少动态效果仅检查上述菜单触发器，不代表每页每个动画。最低执行视口为 375px，设计要求中的 320px 没有本轮浏览器证据。

## 截图与日志

首次完整冒烟生成 105 张 PNG，其中新视觉测试 53 张（七页各六张、五档 Modal／日期各一张、移动菜单一张）。最终通过的重跑同样生成 105 张，另在 `tests/e2e/test-results/pearl-final-rerun/`，没有覆盖首次截图与失败现场。截图是捕获证据，不是像素基线比较；Select 有样式／边界断言，没有独立截图。以下链接为本工作区生成文件，被 Git 忽略，不随提交分发。

| 内容 | 证据链接 |
| --- | --- |
| 产出桌面／手机／200% 等效宽度 | [1440px](../../tests/e2e/test-results/smoke/pearl-blue-page-family-out-e8147-faces-across-viewport-sizes-chromium/family-1440.png)、[375px](../../tests/e2e/test-results/smoke/pearl-blue-page-family-out-e8147-faces-across-viewport-sizes-chromium/family-375.png)、[720px](../../tests/e2e/test-results/smoke/pearl-blue-page-family-out-e8147-faces-across-viewport-sizes-chromium/family-720.png) |
| 手机客户弹窗／日期浮层 | [客户 Modal](../../tests/e2e/test-results/smoke/pearl-blue-body-portals-re-74641--readable-controls-at-375px-chromium/modal-375.png)、[调岗日期](../../tests/e2e/test-results/smoke/pearl-blue-body-portals-re-74641--readable-controls-at-375px-chromium/calendar-375.png) |
| 移动导航 | [375px 键盘与减少动态效果](../../tests/e2e/test-results/smoke/pearl-blue-375px-keyboard--d6a9d-keep-the-mobile-menu-usable-chromium/mobile-menu-375.png) |
| 项目列表 | [桌面](../../tests/e2e/test-results/smoke/interface-foundation-share-bb2e3-ct-list-layout-and-controls-chromium/project-list-desktop.png)、[手机](../../tests/e2e/test-results/smoke/interface-foundation-share-bb2e3-ct-list-layout-and-controls-chromium/project-list-mobile.png) |
| 报价签单审核 | [桌面](../../tests/e2e/test-results/smoke/approval-reading-layout-qu-51e74-mobile-widths-signing-true--chromium/quotation-review-desktop.png)、[手机](../../tests/e2e/test-results/smoke/approval-reading-layout-qu-51e74-mobile-widths-signing-true--chromium/quotation-review-mobile.png) |
| 登录／工作台 | [登录](../../tests/e2e/test-results/smoke/smoke-loads-the-MMOS-shell-chromium/login.png)、[工作台](../../tests/e2e/test-results/smoke/smoke-authorized-layout-navigates-and-logs-out-chromium/workspace.png) |
| 完整报告／日志 | [最终冒烟 HTML](../../tests/e2e/playwright-report/smoke/index.html)、[前端门禁](../../scratch/pearl-blue/final-frontend.log)、[首次完整冒烟](../../scratch/pearl-blue/final-smoke.log)、[修正后完整冒烟](../../scratch/pearl-blue/final-smoke-rerun.log) |

任务 1 截图在 `scratch/pearl-blue/foundation/`，任务 2 副本在 `scratch/pearl-blue/modules/`。任务 2 已人工查看产出手机布局、调岗日历、移动菜单、客户弹窗；最终验证再次查看这四张 375px 截图。控制流程另查看 `scratch/pearl-blue/modules/pearl-blue-page-family-peo-db097-faces-across-viewport-sizes-chromium/family-1440.png`，确认浅色外壳与人员表格可读、未见裁切。

## 已知焦点限制

客户表单条件挂载 `MasterForm`，取消调用 `setEdit(undefined)`，相关 `MasterDataPage.tsx` 与基线 `cadcd3f` 一致。诊断运行发现客户 Modal 关闭未恢复触发器焦点；从最后控件连续 Tab 还可出现 `document.activeElement` 为 BODY。已检查锁文件的既有 Ant Design／rc-dialog，未升级依赖。

通过范围是明确的内部键盘路径和取消后继续导航；完整 Modal 焦点陷阱与自动焦点返回没有认证或修复，需要独立交互变更及复核。

## 分批验证记录

| 检查 | 实际结果 |
| --- | --- |
| 任务 1 RED | 四项预期失败：全局变量缺失、主题／浮层紫色、深色菜单；边界色另有 RED：`#A8B8CE` 对白底约 `2.02:1` |
| 任务 1 Vitest | 主题／外壳／导航／日期四文件 37/37；真实 Modal 浮层夹具完善后主题 4/4 再通过 |
| 任务 1 浏览器 | 控制流程代表布局 7/7；基础界面三项跨运行通过；项目阴影 alpha 量化曾导致一次失败，仅将断言按 `1/255` 量化范围修正后重新运行 1/1 通过 |
| 任务 2 RED | 2/2 预期失败：产出标签仍为 `rgb(102,85,213)`、项目紧凑文字小于 12px |
| 任务 2 新视觉规格 | 独立前端 4186，15/15，约 21s |
| 任务 2 Vitest | 五个实际文件 57/57：`OutputAttendancePage/AcceptanceV2/Settlement/ProjectFinance/ProjectGroups`；所列 `ProjectDetail.test.tsx` 不存在且未收集，不声明该文件覆盖 |
| 分批静态检查 | 各批 `pnpm lint`、`pnpm typecheck`、`pnpm verify:static`、`git diff --check` 通过；新 E2E 两文件显式 ES2022／Bundler／react-jsx／node 类型 `tsc --noEmit` 通过 |

## 最终固定版本门禁

执行日期 2026-10-20（Asia/Shanghai），Node `22.22.2`、pnpm `10.27.0`。开始前工作区干净，应用 HEAD 为 `7ba4ed1ce4c0192575c58e94fa95105ef1c644a9`。本验证任务不修改应用或测试。

前端一次执行 `pnpm verify:frontend`，顺序为 `pnpm lint`、`pnpm typecheck`、`pnpm test:web`、`pnpm build:web`。本验证任务首次完整冒烟执行：根目录点载 `scratch/pearl-blue/test-env.ps1`，再运行 `pnpm --filter @mmos/e2e test --workers=2`。脚本清除真实飞书／TOS／数据库等进程环境，固定本任务 PostgreSQL `55791`、Redis `55792`，使用已迁移 `pearl_ui_smoke` 测试库。`E2E_BASE_URL` 未设置，现有配置启动前端 `4173` 与后端 `18080`，不复用已有服务。测试定位修正后，控制流程使用同一隔离环境再跑完整冒烟，输出到独立目录。

| 命令 | 退出码／结果／耗时 |
| --- | --- |
| `pnpm verify:frontend` | 退出 0；ESLint、TypeScript 通过；Vitest 93 文件／1007 项全部通过，473.56s；Vite 构建 7.60s；整条命令墙钟 507.77s |
| `pnpm --filter @mmos/e2e test --workers=2` | 退出 1；64 通过、1 失败，Playwright 1.7m，墙钟 100.84s；新增视觉规格 15/15 |
| `pnpm --filter @mmos/e2e test --workers=2 --output=./test-results/pearl-final-rerun`（控制流程，`bda2072`） | 退出 0；65/65 通过，1.3m；原始失败证据保留，完整套件恢复通过 |
| `pnpm test:e2e:project project-detail-layout.spec.ts subproject-initiation.spec.ts quotation-workflow.spec.ts acceptance-v2.spec.ts`（控制流程） | 退出 0；LEGACY 9/9，2.1m；GRANULAR 10/10，3.7m，共 19 项；本任务未重复运行 |
| `pnpm verify:static` | 退出 0；锁定 Ruff 检查／格式检查与全量前端 ESLint；[完整日志](../../scratch/pearl-blue/final-static.log) |

前端门禁没有错误，但保留两项提示：既有 AppShell 面包屑测试打印 JSDOM 的 `Not implemented: navigation to another Document`，断言仍通过；Vite 报部分压缩后分包大于 500 kB，主分包 `index-DFTMTFr_.js` 为 832.83 kB、gzip 266.74 kB。该提示未通过调高阈值或改变拆包配置隐藏。

门禁开始版本为 `7ba4ed1`；运行期间新提交 `bda207248805279bb478c905eef0bb94cf20677a` 仅变更 `tests/e2e/specs/quotation-http-submit.spec.ts`（4 行新增、1 行删除），应用运行时代码相同。因此前端全量结果对应固定应用版本，不重复整条前端门禁；测试修正独立复核通过，随后完整 E2E 套件重新通过。

真实 HTTP 日志为 [real-http.log](../../scratch/pearl-blue/real-http.log)。runner 验证 PostgreSQL 18 后建立两个本任务随机库，迁移与 Django 系统检查均通过，迁移漂移检查显示 `No changes detected`；每轮结束删除所属随机库并验证不存在。LEGACY／GRANULAR 均覆盖项目详情响应式字段、子项目创建及角色选择、退回／重提／撤回／通过、报价草稿与独立审核、签单校验与真实受控文件上传、执行启动及权限撤销；GRANULAR 额外覆盖 V2 最终验收、附件、暂停后的阶段流转与财务零额确认。文件走隔离 runner 的测试存储，不代表真实 TOS。完整后端测试没有重跑。

控制流程已完成运行时代码及测试修正的独立复核，最终门禁已完成；生产 CSS／TSX 范围检查未发现调色板之外新增的硬编码颜色。

首次完整冒烟失败为 `quotation-http-submit.spec.ts` 提交重试分支：模拟首次 500 后错误提示出现、单价保留，第二次精确定位“提交项目报价”按钮点击在 30s 超时。现场表单与按钮已恢复可用，隐藏的加载图标仍贡献 `loading` 可访问名称，导致精确名称匹配失败；不是业务提交仍处于等待状态。基础主题代理完成诊断后，仅在 `bda2072` 将测试定位改为精确操作文字，保留请求次数、幂等键、金额精度、错误恢复及导航断言，未提高超时／重试、未修改应用。保留 [失败现场](../../tests/e2e/test-results/smoke/quotation-http-submit-quot-7d8d6-d-retries-with-the-same-key-chromium/error-context.md)；修正后结果单列，不能删除首次失败历史，也不据此认证整个站点的可访问性。

## 交付边界

尚无完整远端 CI 结果；未执行真实飞书 SSO、真实 TOS、生产同步、部署、推送或合并。合成界面测试不等于业务写入成功。未覆盖页面状态、320px、浏览器界面 200% 缩放、全页减少动态效果、客户 Modal 完整焦点约束均保留。

验证期间保留控制流程拥有的 4186 预览与容器；结束后控制流程按归属标签校验移除本任务 PostgreSQL／Redis 容器及合成测试卷，并按命令行路径校验停止 4186 预览进程（PID 39296）。清理后确认没有 4186 监听或所属容器；原有 4175／8080 未改动，业务数据库未读写。移除的合成测试数据可由隔离 runner 重建；本地日志与截图保留。后端未修改，本轮不声明重新执行全量后端测试。
