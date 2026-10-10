# 前端测试与性能说明

## 日常使用

在仓库根目录执行：

| 场景 | 命令 | 范围 |
| --- | --- | --- |
| 日常编辑后快速检查 | `pnpm test:web:changed` | Vitest 按未提交改动和模块依赖选择受影响用例 |
| 指定页面回归 | `pnpm --filter @mmos/web-admin test src/features/projects/GranularPermissions.test.tsx` | 指定测试文件 |
| 提交、合并与 CI | `pnpm verify:frontend` | ESLint、TypeScript、全部 Vitest、构建 |
| 查看测试耗时 | `pnpm test:web:profile` | 全部 Vitest，并输出 JSON 报告 |

受影响测试没有匹配到用例，不代表全量测试通过。修改依赖、测试底座、共享配置，或发布前，运行完整回归。
修改 Vitest 配置会触发全量运行，即使使用 `--changed` 也不会跳过这种底座变更。
CI 的默认全量检查保持启用；`test:web` 不筛选用例，不增加重试，不延长 15 秒超时。

## 耗时报告

`pnpm test:web:profile` 同时显示测试文件进度，并将结果写到
`scratch/test-results/frontend.json`。该目录已被 Git 忽略。
报告包含用例名称、执行状态、开始及结束时间，可定位慢测试。
性能对比应使用相同用例、同一机器和相同 worker 数量，并避免同时执行其他全量测试。

## 2026-10-10 优化

CPU 采样发现需求创建测试主要耗时在 jsdom 27.4.0 的 CSS 选择器匹配与 DOM 操作。
固定测试依赖到 **jsdom 30.1.0**，同步 pnpm 锁文件；Node 22 补丁基线更新到 **22.22.2**。
pnpm Workspace 的 `useNodeVersion` 自动为仓库脚本使用该运行时，首次下载需联网；
可以执行 `pnpm node --version` 检查，不修改全局 Node，也不重启现有 4175/8080 服务。
直接运行 `node` 或 `pnpm exec` 时应自行确认系统 Node 版本；日常优先使用表格中的 pnpm 脚本。
jsdom 30.1.0 的 Node 要求为 `^22.22.2 || ^24.15.0 || >=26.0.0`。
29.1.1 在部分表单上加速，但造成弹窗性能回退；26.1.0 没有明显改善，因此均未采用。

同机、单 worker、完全相同的三个需求创建权限用例实测：

| 指标 | 优化前 jsdom 27.4.0 | 优化后 jsdom 30.1.0 |
| --- | --- | --- |
| 总耗时 | 25.38 秒 | 7.99 秒 |
| 测试交互耗时 | 20.02 秒 | 2.72 秒 |
| 结果 | 3 项通过 | 3 项通过 |

这组交互耗时减少约 86%，不能直接外推为所有测试均加速相同比例。
未关闭样式、可访问性或隐藏元素检查，未 mock Ant Design 组件，未删减业务断言。
布局、窄屏与真实浏览器交互继续由已有 Playwright 验证。

更快的 DOM 暴露了原有动画时序依赖，测试调整如下：

- 重试按钮用稳定业务文案匹配，允许加载图标退出期间的名称前缀；仍验证导航、请求次数和幂等键。
- 三项权限撤销关闭弹窗测试先验证真实退出阶段，再模拟 CSS `animationend`，最后保留原弹窗消失与禁止写请求断言。
  jsdom 没有动画引擎，不能依赖它自动发出该事件；不因此放宽全局超时或删除权限测试。

## 最终验收记录

2026-10-10 本机实际执行：

| 命令 | 结果 |
| --- | --- |
| `pnpm node --version` | 22.22.2 |
| `pnpm install --frozen-lockfile` | 通过，锁文件一致 |
| `pnpm lint` | 通过 |
| `pnpm typecheck` | 通过 |
| `pnpm test:web:profile` | 56 文件、480 用例全部通过，169.37 秒 |
| `pnpm build:web` | 通过，Vite 构建 6.61 秒；原有大分块警告仍保留 |
| `pnpm --filter @mmos/web-admin test src/features/projects/GranularPermissions.test.tsx --maxWorkers=1 -t 'keeps .* success readable'` | 3 个对照用例通过，7.99 秒 |

上一次通过的全量记录是单 worker、999.00 秒；本次是既有配置的两个 workers、169.37 秒。
该全量差异包含并发因素，不能解释成单纯依赖升级的加速比；上方三项对照均为单 worker。
29.1.1 比较轮次因已有性能回退中止，不作为通过记录。
全量测试仍有模块导入与隔离环境启动成本，不保证每次固定耗时。
本轮未执行后端回归、Playwright 或 Docker 镜像构建；未修改其测试逻辑或业务数据。

官方依据：[jsdom 30.1.0 发布说明](https://github.com/jsdom/jsdom/releases/tag/v30.1.0)，
[jsdom 27 样式查询性能问题](https://github.com/jsdom/jsdom/issues/3984)。
