# 待办页面 UI 优化

## 实现范围

基于 `fd3ceb8`，工作分支 `codex/todo-ui-refinement`。本轮仅修改前端及合成预览数据，没有后端接口、数据库迁移或业务权限修改。

- 审批列表组合事项标题、业务类型和客户，发起人与部门上下排列；待处理省略重复状态和空处理时间，已处理和我发起的按语境展示结果/状态与时间。
- 项目通知和产出通知归入独立通知入口，按需加载、独立分页，保留原有查看范围和标记已读请求。操作按钮不会额外触发行导航。
- 审核详情使用浅灰背景和白色资料区，压低辅助信息权重，去除待办区域渐变和标题装饰；使用明确中文字体回退。
- 短审核表单保留右侧 320px 操作区；需签单的长报价表单采用通栏，原必填验证、上传和提交逻辑保持。
- 已处理事项使用紧凑结论区和展开的历史；待处理默认折叠历史，可处理的重新提交展示最近退回原因。不可读取当前申请的已处理任务继续只使用冻结快照。
- 补采采用同一审核布局，出勤保留宽表和原审核组件，统一页首。验收、报价修改继续使用共享布局及原领域操作。
- 搜索/筛选属于方案第二批，本轮没有增加仅对当前页有效的伪筛选。

## 验证

- Vitest：11 文件，165 项通过。范围为待办、出勤、报价、报价修改及预览 HTTP 边界；不是全前端套件。
- ESLint、TypeScript、浏览器用例 TypeScript 检查通过。
- 生产构建通过，保留现有大分包警告。
- Playwright：3 组通过，验证列表与通知切换、导航、历史展开、立项退回必填、报价与签单必填校验，以及 1440 / 900 / 390 宽度。
- 浏览器使用独立 Vite 合成 HTTP 预览，所有业务写入拒绝，未连接业务库。截图是实际渲染结果，不代表真实后端审批闭环已重新验收。
- 初次回归发现只读历史重复退回原因，已限制提示显示条件后原断言通过；预览产出通知被另一个空 fixture 覆盖已修正。

## 交付

预览地址：`http://127.0.0.1:4196/todos`。仅本机监听，服务启动命令为 `pnpm --filter @mmos/web-admin exec vite --config vite.visual-preview.config.ts --port 4196`。

实际截图位于工作区 `scratch/todo-ui/`，覆盖列表、普通立项、报价、需签单报价及两类通知。相关运行日志为根目录 `todo-regression.log`、`todo-browser-verified.log`、`todo-build-final.log`（忽略文件）。

代码未提交、未合并或推送，业务服务未切换。浏览器截图已实际查看并据此修正背景、排版和聚焦截图状态。
# Local main integration

- Integrated main at 240dff8, retaining signing tasks, project work, operating panels, quote-ready notifications and routing assignment permissions.
- Pre-commit verify:static passed. After integration, TypeScript and ESLint passed after installing the updated locked dependencies.
- Targeted todo suite: 49 tests passed initially; 4 failures were isolated to list test fixtures and the missing approval section heading. After correcting these, both affected files passed all 7 tests.
- Earlier browser and build results below apply to the pre-integration implementation, not the merged main. No unrelated backend suite or full frontend suite was repeated.
- Local merge only; no remote push, database migration or business-service switch.

