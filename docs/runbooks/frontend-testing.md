# 前端测试与性能说明

## 日常使用

在仓库根目录执行下列命令，按 [前端工程规范](../standards/frontend/development.md#7-测试与交付) 记录实际范围。

| 场景 | 命令 | 范围 |
| --- | --- | --- |
| 日常编辑后快速检查 | `pnpm test:web:changed` | Vitest 按未提交改动和模块依赖选择受影响用例 |
| 指定页面回归 | `pnpm --filter @mmos/web-admin test src/features/projects/GranularPermissions.test.tsx` | 指定测试文件 |
| 公共组件定向回归 | `pnpm --filter @mmos/web-admin test src/test/SummaryCards.test.tsx` | 只验证该文件实际执行的用例 |
| 管理端完整回归 | `pnpm test:web:verified` | 全量 Vitest 并检查必跑用例 |
| 本地前端交付 | `pnpm verify:frontend` | ESLint、TypeScript、上述完整回归、生产构建 |
| 查看测试耗时 | `pnpm test:web:profile` | 管理端 Vitest 并输出 JSON 报告 |

**确认测试已执行**　根命令 `pnpm test:web` 只启动 `@mmos/web-admin` 的 Vitest。修改 `packages/ui` 时在 `apps/web-admin/src/test/` 编写公共组件用例，并检查调用页。运行后核对目标文件名和目标用例是否出现在结果中，记录收集数、通过数、失败数及跳过或被筛掉的数量。未匹配、未执行或被跳过不能记作通过，需修正路径、筛选条件或测试配置后再验。

**必跑用例**　[校验清单](../../apps/web-admin/build/requiredTests.ts)按文件和用例名核对汇总卡金额、请求错误和乱序响应。任一指定用例缺失，或这三个文件中已收集的用例有跳过、失败，完整回归就会失败。其他用例的删除仍需评审核对。移动文件或调整用例名时，同步核对清单和测试覆盖。日常定向运行用 `pnpm test:web`，不附加必跑检查。

修改依赖、测试底座、共享配置或发布前，执行完整回归。按 [CI 运行手册](ci-pipeline.md) 确认目标提交是否触发前端测试，跳过任务不得计入通过。不要增加重试或放宽超时来掩盖失败。

**浏览器验收**　Playwright 仅作为自动化回归证据。依据 [项目工程规则](../../AGENTS.md)，页面展示、交互和响应式验收使用 ChatGPT 内置浏览器。不可用时记录阻塞，不能用独立浏览器或自动化报告替代。用 [提测自查清单](../standards/frontend/ui-checklist.md) 分开登记自动化与实际操作结果。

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
当时使用 Playwright 验证布局、窄屏和交互。该记录只说明当次自动化范围，当前实页验收遵循上方约定。

更快的 DOM 暴露了原有动画时序依赖，测试调整如下：

- 重试按钮用稳定业务文案匹配，允许加载图标退出期间的名称前缀；仍验证导航、请求次数和幂等键。
- 三项权限撤销关闭弹窗测试先验证真实退出阶段，再模拟 CSS `animationend`，最后保留原弹窗消失与禁止写请求断言。
  jsdom 没有动画引擎，不能依赖它自动发出该事件；不因此放宽全局超时或删除权限测试。

## 2026-10-10 历史验收记录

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
