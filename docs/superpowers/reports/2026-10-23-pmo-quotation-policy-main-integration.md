# PMO 报价策略合并主线验证

日期：2026-10-23。用户授权本地合并到 `main` 并推送；本轮不包含业务库迁移、真实授权收敛或服务发布。

## 合并范围

- 功能分支 `codex/pmo-quotation-policy`：`a1002e9`，最终功能提交 `3d3ea8a`。
- 初始主线：`643354d`；合并提交 `614ab17`。
- 验证期间新增主线 Logo 提交 `638c698`，以 `92bd9ff` 合并保留。
- 保留主线客户财务资料、验收幂等、项目开票结束状态、离职授权边界及多部门/人员建群配置。
- 审计冲突取两边字段并集；测试冲突同时保留独立报价审核人、验收幂等及菜单异步定位。

## 集成中发现并修复的问题

1. 建群浏览器测试仍引用旧的 CEO / PMO 部门选择器，改用实际多选控件并在选择后关闭弹层；不修改生产建群逻辑。复验又发现合成 PMO 缺少独立的 `submit_application` 权限，仅补测试账号授权，不扩大生产默认角色权限。
2. 主线财务操作刷新项目状态会卸载财务组件，导致首笔差额登记后返回默认标签，连续退款/转预收流程中断。在项目详情中仅保存按项目隔离的标签键，刷新后恢复，并继续按当前权限筛选可选标签；不保留业务数据或编辑副本，不改变撤权清空行为。

财务标签回归先复现 `aria-selected=false` 失败，再通过；真实浏览器连续差额处理随后通过。首次及中间失败日志保留，没有跳过断言或增加超时。

## 本地验证证据

- 后端相关 28 个文件：770 项，**769 通过 / 1 跳过 / 0 失败 / 0 错误**，1401.357 秒。跳过项是 LEGACY 不适用的 granular assigned scope 场景。覆盖报价策略/授权迁移/修改/历史差额、权限与离职边界、子项目、客户、验收、开票结束状态、审批读取及建群钩子；不是全后端运行。
- 合并初版前端全量：100 文件、**1122 项通过**，773.02 秒。在财务标签修复和最新 Logo 合入前完成，不能表述为最终树的全量测试。
- 最终代码 `92bd9ff` 的受影响前端：App、项目详情、财务结束状态、财务页面及差额登记共 5 文件、**61 项通过**，54.84 秒。
- 真实 Chromium：新报价策略在 LEGACY / GRANULAR 各 1 项通过；GRANULAR 验收 1 项、分期财务 2 项取得通过；历史报价修改/撤权 2 项修复后通过；建群 2 项最终复验通过。这是分批证据，不是一次完整 E2E 套件通过。
- 最终统一 Ruff / 格式 / ESLint、TypeScript、生产构建及契约检查通过；构建保留已有大分包警告。
- Django check 通过、Migration 无漂移；完整新迁移图已在 owned 浏览器数据库执行。后续 Logo 和财务标签变更不修改 Python、迁移或 API 契约。
- 检查工具测试：21 项通过。
- 所有本轮浏览器 owned 数据库均已删除并核实不存在；没有连接或迁移业务库。

日志保存在隔离工作区被忽略的 `scratch/pmo-quotation-policy-evidence/`：`main-integration-backend.xml`、`main-integration-frontend.log`、`main-integration-finance-red.log`、`main-integration-e2e-granular.log`、`main-integration-e2e-recheck.log`、`main-integration-groups-final.log`、`main-integration-e2e-legacy.log`、`main-final-focused-web.log`、`main-final-static.log`、`main-final-build.log`。

以上为本地验证，不代表最终提交的远端 CI 已通过。原主目录的未提交改动未纳入此次集成；运行服务不执行重启或切换。
