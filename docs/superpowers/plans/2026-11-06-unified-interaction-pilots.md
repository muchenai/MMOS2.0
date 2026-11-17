# 批次 2：统一交互试点实施计划

> **For agentic workers:** Use subagent-driven-development or executing-plans. No automatic commits, merges or deployment.

**Goal:** 在产出出勤、报价管理、项目详情完成已确认的统一交互试点。

**Architecture:** 扩展现有 packages/ui 展示组件；业务路由、权限判断仍在 web-admin。复用 useResource/useMutation 和原因输入，不新增后端授权或工作流。

**Tech Stack:** React 19、TypeScript、Ant Design、Vitest、Playwright。

**Spec:** docs/superpowers/specs/2026-11-06-admin-high-priority-design.md §7。

## Global Constraints

- 不改变业务授权和业务流转。
- 公用展示放 packages/ui，权限和业务路由留在业务模块。
- 长名称提供悬停、聚焦和触屏可用的全文及复制入口；不得挤占邻列。
- 整行点击和 Enter 导航；行内控件、修饰键、文本选择不触发跳转。
- 返回保留搜索、筛选、页码及现有排序；不持久化业务数据或敏感搜索内容。
- 403 清除资料且不自动重试；旧请求不得覆盖新页；复用 1000 字原因限制。
- 保留当前七个模拟运行状态未提交文件；局域网 main 和所有后台服务不变。
- 只完成三个试点并验收，再安排验收管理及 HR 推广，不自动扩大页面范围。

## Task 1: 可访问的项目名称与行操作

Files: packages/ui/src/data/ProjectNameCell.tsx、clickableRow.ts、pages/commercial.css；apps/web-admin/src/shared/presentation 下对应测试。

- [x] 先补测试：键盘聚焦/触屏全文、复制不导航、关闭全文、长名保留完整内容；修饰 Enter 不跳转。
- [x] 运行定向 Vitest 确认新增用例失败。
- [x] 扩展兼容接口：`ProjectNameCell({name, subtitle?, icon?, onClick?})`，无 onClick 时仍可查看/复制全文；使用独立控件避免嵌套按钮；既有调用保持可用。
- [x] 限制容器 min-width/width 和省略；完整内容面板自动换行。
- [x] 定向测试通过并输出实现报告/差异供独立审查。

## Task 2: 试点列表返回与项目详情衔接

Files: features/output/OutputPage.tsx、quotations/QuotationPage.tsx、projects/ProjectDetail.tsx，及 shared/navigation 的返回上下文辅助与对应测试。必要时在 AuthenticatedApp 的账号生命周期内保存纯 UI 状态，禁止模块全局无限缓存或 localStorage 业务数据。

- [x] 用实际路由生命周期补失败测试：报价进入项目再返回、产出进入详情返回，搜索/状态/日期/页码恢复；账号切换隔离；直接详情入口有正常默认返回。
- [x] 实现有限的列表导航上下文；URL 仅使用公开枚举/页码，不含原始搜索词或业务正文。导航守卫拒绝时不能改变目的上下文。
- [x] 两试点使用共同名称控件，保持原权限、数量、排序、按钮和 API 参数。
- [x] 项目详情沿用已实现的主操作/更多菜单和完整阶段条；从报价进入时返回正确列表。外部或不合法返回地址拒绝。
- [x] 定向 Vitest 回归通过，独立审查。

## Task 3: 状态一致性及试点验收

Files: features/projects/ResourceState.tsx、useResource.ts（仅发现真实缺口时修改），对应测试；新增试点 Playwright 测试/验收报告。

- [x] 验证加载、空结果、403/401/404、409、迟到请求、防重复提交；有缺口先写失败测试，再最小修复。
- [x] 确认既有原因输入使用统一 Unicode 字数和 1000 上限，不新建计数实现。
- [x] 运行前端 ESLint、TypeScript、相关 Vitest、pnpm verify:static、build:web。
- [x] 使用合成 API 数据浏览器验收桌面和窄屏名称不溢出、全文复制、键盘和返回筛选。仅临时 loopback 测试服务，不操作业务库、不连接正式飞书。
- [x] 汇总试点完成范围、遗留限制、测试证据；整体差异独立审查，保持未提交状态。

## 实施结论

三个试点已完成；验证证据与额外旧套件限制见 ../reports/2026-11-06-unified-interaction-pilots.md。未提交或部署。原因计数核对发现 UTF-16 与后端码点差异，已在八处试点相关输入复用统一配置。手机端发现原生日历快捷项溢出，复用共享 DateRangePicker 并收敛窄屏布局。
