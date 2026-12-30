# ADR-0007：前端测试 DOM 性能与 Node 补丁基线

- 状态：Accepted
- 日期：2026-10-10

> 后续适用范围（2026-11-12）　保留以下决策背景。Playwright 用于自动化回归。页面、交互与响应式验收按 [项目浏览器约定](../../AGENTS.md#浏览器验收约定2026-11-12) 使用内置浏览器。当前并发度、收集规则和交付命令见 [测试手册](../runbooks/frontend-testing.md)。

## 背景

480 项前端回归在单 worker 下耗时 999 秒。CPU 采样显示大量时间用于
jsdom 27.4.0 的 CSS 选择器匹配与 DOM 计算，而不是请求等待。
29.1.1 在需求表单上加速，但在权限弹窗上出现性能回退；26.1.0 没有明显改善。

## 决策

- 测试 DOM 环境固定为 jsdom 30.1.0，其 DOM、样式与事件性能改进适合现有 Ant Design 测试。
- 保持 Node 22 主版本，将补丁版本固定为 22.22.2，以满足 jsdom 的运行要求。
  `.node-version`、根目录 engines、README 和前端构建镜像同时更新；CI 已读取 `.node-version`。
  pnpm Workspace 的 `useNodeVersion` 为脚本自动准备同版本运行时，不修改系统全局 Node。
- 保留全量测试门禁、两个 workers、原有 15 秒超时、真实 Ant Design 组件和可访问性断言。
- 提供日常受影响用例命令及耗时报告命令，但不以局部通过替代提交/合并时的全量回归。
- 重试测试按稳定业务文案匹配按钮（允许退出动画图标的名称前缀），保留幂等键与请求次数断言。

## 取舍

本地开发者使用 pnpm 脚本即可运行固定版本（首次下载需联网）；直接调用 node 时需自行切换。
升级只涉及 Node 补丁基线和测试依赖，
不修改业务接口、数据库或权限逻辑，不重启既有开发服务。
jsdom 仍没有布局引擎；真实尺寸、响应式布局和完整业务流程继续由 Playwright 验证。

## 依据与验证

- [jsdom 30.1.0 官方发布说明](https://github.com/jsdom/jsdom/releases/tag/v30.1.0)
- [Node.js 22.22.2 官方发布说明](https://nodejs.org/en/blog/release/v22.22.2)
- [pnpm 10 useNodeVersion](https://pnpm.io/10.x/settings#usenodeversion)
- 实测结果与执行命令见 [前端测试说明](../runbooks/frontend-testing.md)。
