# HiUI 渐进迁移

日期：2026-11-12。用户最新确认：现有页面继续使用 Ant Design，未来新增功能逐步采用 HiUI。

## 决策

复用现有 React 19 / Vite / pnpm workspace，不新建嵌套 my-app。保留既有菜单、登录、权限、API Client 与业务状态机。不迁移已有页面，不移除 Ant Design。新增功能可采用 HiUI，每页经过验证再推广。

官方 XiaoMi/hiui 的 hiui-design 2.6.2 完整接入 apps/web-admin/.local-context/hiui-design；运行时位于 src/components/hiui-design-runtime。官方运行时属于供应商资产，业务公共组件仍放 packages/ui。不要在受管运行时中添加业务逻辑。官方技能包目前锁定部分 experimental/canary 依赖，按其依赖契约安装并提交 pnpm lock；不能独立升级某个别名组件。

全局技能包括 hiui-design、hiui-page-workflow、hiui-refine 和 ux-walkthrough。技能安装到个人 Codex 目录，项目本地材料进入版本控制，机器绝对路径报告与缓存忽略。

React 19 通过 @hi-ui/patch-for-react 和 postinstall runtime-patch 接入。现有 AntD ConfigProvider 保留；HiUI 页面通过受管宿主桥接。样式采用 HiUI 前缀，禁止为迁移业务页重置 body、html 或全局标题样式。

## 开发入口

在仓库根目录执行：

```sh
pnpm install
pnpm --filter @mmos/web-admin typical-page:ensure -- --no-install
pnpm --filter @mmos/web-admin typical-page:runtime-patch
pnpm --filter @mmos/web-admin typical-page:preflight
```

首次 checkout 的本地报告需重新生成。preflight 必须为 ready-to-generate；不能把 ensure-only 当成接入完成。随后使用 typical-page:brief / typical-page:generate:single 规划正式页面，保留已有路由与数据契约。

## 本地兼容修正

官方 bootstrap-target-project.mjs 的行匹配 `.*(?:\n|$)` 会丢失 Windows CRLF 行正文；本地改成 `[^\n]*(?:\n|$)` 保留原始行。更新上游材料时必须复核此修正及 main.tsx 的 createRoot。Vite schema-types shim 使用 fileURLToPath(import.meta.url) 相对定位，不能提交开发者绝对路径。

## 推进顺序与验收

现有页面保持 Ant Design。未来新增功能优先从普通只读列表/详情开始采用 HiUI，再逐步覆盖表单及复杂交互。每批保留既有字段、权限、提交与异常状态；复杂页面必须回归关键业务闭环。基础接入运行 ESLint、TypeScript、Vitest、生产构建；对迁移页补浏览器检查。提交、合并和运行服务更新单独授权。

“我的账号”试点已按用户最新要求撤回；本次只接入开发基础，不替换现有页面。后续新增 HiUI 页面需建立页面级导航合同，不新增重复菜单。

其他本地兼容修正：CSS 检查器递归检查已安装 workspace 样式的相对 import；依赖检查器向上定位 pnpm-workspace.yaml 并读取同一 workspace 锁文件；删除开源包中指向不存在 @example/runtime-source-package 的可选来源快照占位声明（运行时源码和依赖契约均保留）。这些修正没有跳过实际依赖或样式检查。body 的旧行高移至 .erp-shell / .login-page，减少全局排版渗透。

验证记录：接入 preflight、依赖隔离 9 项、生产构建（包含 TypeScript）、ESLint、Chrome 合成试点账号页检查曾通过；试点随后按用户要求撤回，该结果仅作为兼容探索证据。构建仍提示大块；间接依赖 react-resize-detector 保留旧 React peer 声明，当前由官方 runtime patch 接入，复杂选择器/表格/抽屉须逐页验证后再推广。

最终范围回归：App、AppShell、PearlBlueTheme 三组 Vitest 共 45 项通过。全量测试出现 GranularSettlement 失败后停止；定向复现 invoice-only 用例期望旧全局 invoices 路径，而当前接口使用 projects/{project_id}/settlement/invoices，相关业务文件本次未改。不能声称全量测试通过。
