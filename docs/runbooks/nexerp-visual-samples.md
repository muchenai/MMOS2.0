# NexERP 参考视觉样板交接

最初交付三个真实组件样板：全局导航与背景、项目主库、报价审核。2026-10-21 已扩展独立预览的全部主导航入口；覆盖表见 [全页面推广清单](nexerp-site-rollout.md#独立预览覆盖2026-10-21)。样式采用珍珠白、冰蓝光晕、顶栏斜向光带、线性菜单图标及蓝色选中项。保留 MMOS 品牌和原有字段、权限、路由、业务校验；当前只供视觉确认，尚未部署。

## 打开本地预览

在隔离工作区根目录执行：

```powershell
pnpm --filter @mmos/web-admin exec vite --config vite.visual-preview.config.ts
```

仅监听 `127.0.0.1:4186`，端口被占用时直接失败，不自动换端口。

| 页面 | 本机链接 | 观察重点 |
| --- | --- | --- |
| 项目主库 | <http://127.0.0.1:4186/projects> | 全局背景、导航、列表、筛选、日期弹层、列配置 |
| 试标管理 | <http://127.0.0.1:4186/trials> | 合成试标记录、统计、状态筛选、详情 |
| 需求与编辑 | <http://127.0.0.1:4186/requirements/31> | 原详情、编辑需求、取消编辑；保存被拒绝 |
| 普通报价审核 | <http://127.0.0.1:4186/todos/5> | 提交资料与处理区域、金额精度、通过/退回错误反馈 |
| 需签单报价审核 | <http://127.0.0.1:4186/todos/6> | 五个签单字段、必填校验、文件控件、长表单滚动 |

页面顶部明确显示“视觉样板 · 合成数据 · 写入禁用”，提示固定样本及深层接口限制，保留原三个键盘可达快捷链接。左侧真实主导航提供完整页面入口。提示条随文档排列、窄屏换行，不覆盖业务控件。浏览器关闭不会停止终端中的预览；结束对应终端进程即可停止服务。不得将这个配置作为部署入口。

## 数据和安全边界

专用配置 `apps/web-admin/vite.visual-preview.config.ts` 不合并普通 Vite 配置，不读取项目 `.env`（`envDir:false`），没有后端代理，也没有生产模拟开关。测试夹具仅由测试/预览加载；正常 `pnpm build:web` 使用原配置。2026-10-20 的生产构建隔离检查已通过；2026-10-21 最终生产构建及标识扫描由主任务统一复验，不以旧结果替代。

合成响应来自 `tests/e2e/fixtures/nexerp-preview.ts` 的精确 pathname 表，领域响应拆在 `fixtures/preview/{projects,finance,hr,organization-system}.ts`。保留原五个项目和两个报价审核样本，补齐主导航所需读取及需求、立项、试标、报价详情。关键新增 DTO 用生成 GET 契约做类型约束。合成管理员菜单能力只由预览配置加载，生产权限逻辑未改。不会设置 Cookie，API 响应使用 `Cache-Control: no-store`，中间件不记录凭据或请求正文。

所有 `/api`、`/api/…` 非 GET 方法均返回 HTTP 405，包括上传、审核、退出，以及 OPTIONS/HEAD；响应说明“视觉样板禁止业务写入”。未知 GET API 返回 JSON 404，包括已配置 pathname 后多一个 `/` 的形式，不落入 SPA 页面或真实代理。Vite 内置 CORS 先于插件运行，故专用配置关闭自动 CORS 应答，防止 OPTIONS 提前返回 204。

筛选选择器、日期和输入控件可交互，但查询参数始终返回固定合成数据集。这只验证界面交互与展示，不代表后端搜索、筛选、排序或分页结果通过验收。全部主导航落地页已配置；支持表以外的深层业务接口继续返回 404，页面保留原有错误/拒绝反馈。工作台和入职审批等原有建设说明/空态保持原样。链接中的示例客户、人员、编号、金额、日期均不可当作真实业务数据。

点击普通报价“通过报价”会显示原有错误 UI，处理记录不会新增；签单审核保留确认结果、确认时间、签单凭证的必填及退回原因校验。选择测试文件会收到 405，不产生附件或审批成功记录。此预览不能完成真实登录、上传、审批或其他业务闭环。

## 复验命令和结果

先运行预览服务，再在另一终端执行：

```powershell
pnpm --filter @mmos/web-admin exec vitest run visual-preview.test.ts
pnpm --filter @mmos/e2e exec playwright test --config playwright.visual-preview.config.ts --workers=2
pnpm verify:static
pnpm typecheck
pnpm --filter @mmos/web-admin exec tsc --noEmit --strict --skipLibCheck --target ES2023 --module ESNext --moduleResolution Bundler --types node --jsx react-jsx vite.visual-preview.config.ts visual-preview.test.ts
node apps/web-admin/node_modules/eslint/bin/eslint.js --config apps/web-admin/eslint.config.js tests/e2e/fixtures/preview tests/e2e/fixtures/nexerp-preview.ts tests/e2e/preview-specs/nexerp-site-preview.spec.ts --max-warnings 0
pnpm build:web
```

专用浏览器套件位于 `tests/e2e/preview-specs`，不加入普通真实后端 smoke 套件；它不设置请求拦截，访问运行中的预览中间件。请直接执行 Playwright，不使用会忽略选项的 `pnpm … test -- …` 包装入口。

2026-10-21 预览扩展定向结果：真实 HTTP 18 项通过、专用浏览器 35 项通过（原 4 项边界/控件及新增 31 项导航/详情/设置），独立配置及新规格严格类型检查、定向 ESLint 通过。原上传、审核真实 405 反馈及 320/390px 预览条无溢出检查仍通过。新增截图位于 `scratch/nexerp-rollout/task2/`，桌面 1440×900。完整前端、正常构建及真实后端 smoke 另由主任务统一执行；此处不声明其结果或远端 CI 通过。

2026-10-20 本地结果：14 项真实 HTTP 测试通过、4 项专用浏览器测试通过；共享静态检查（含 lint）、工作区类型检查、正常生产构建通过。独立配置和 HTTP 测试文件另用 `tsc --noEmit` 检查，因为普通 node tsconfig 只包含原 Vite 配置。生产构建仍有现有的 >500 kB chunk 警告；浏览器运行器有现有 `NO_COLOR`/`FORCE_COLOR` 环境警告。没有新增依赖。

Task 1 已验证的 50 项定向组件测试、11 项浏览器测试及减少动态效果证据保留在原报告，本轮不将旧结果冒充重新执行。当前结果是本地定向验证，未执行全量业务 E2E、后端全量测试或远端 CI。

## 截图与验收范围

预览真实响应下的截图保存在隔离工作区 `scratch/nexerp-samples/task2/`（本地证据，不提交二进制文件）：

- `projects-desktop.png`、`projects-390.png`、`projects-320.png`。
- `quotation-compact-desktop.png`、`quotation-compact-390.png`、`quotation-compact-320.png`。
- `quotation-signing-desktop.png`、`quotation-signing-390.png`、`quotation-signing-320.png`。
- `quotation-blocked-write.png`：真实拒绝写入后的错误提示。

已人工对照参考图检查桌面项目、普通审核、错误状态及 320px 项目/签单截图。提示条可见且未覆盖内容；320/390px 没有文档横向溢出，项目宽表保留内部横向滚动，长签单区域可自然滚动。未宣称像素级复刻、全站逐页验收或辅助技术完整审计；参考图中的采购、库存、经营 KPI 和机器人未加入本产品。
