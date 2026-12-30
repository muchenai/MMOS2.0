# CI 运行手册

在 GitHub Actions 打开 **Engineering baseline**。`changes` 判断受影响的检查，`frontend-static`、`backend` 和 `e2e` 在有空闲 Runner 时并行执行，`ci-result` 汇总结果。要验收 20 分钟目标，记录 Runner 空闲时从第一个 Job 开始到 `ci-result` 结束的墙钟时间，连续观察三次触发后端的正常 PR，另行核对 main 和夜间全量运行。排队时间单列，失败或提前终止的运行不计入达标样本。

## 哪些检查会运行

| 事件 | 前端、后端、镜像 | 项目 E2E |
| --- | --- | --- |
| PR | 合并结果相对目标分支的差异决定检查范围 | 命中 E2E 时运行 GRANULAR |
| push 到 main | 路径判断无命中时仅基础与汇总。任一范围命中即全部检查，包括命中路径规则的文档数据 | 命中时运行 GRANULAR |
| 定时或手动运行 | 全部检查 | LEGACY 和 GRANULAR |

定时任务为每天北京时间 02:00（UTC 18:00）。同一 PR 的新提交会取消旧运行。main、定时和手动运行以各自的 run ID 分组，避免短时间内连续推送时 GitHub 用新的待执行提交替换先前的待执行提交。

`changes` 的日志列出改动路径及命中的范围。重命名按旧路径和新路径分别判断。无法取得差异、无法解码路径，或出现规则未识别的文件时，启用全部检查。纯文档也有 `ci-result`。通用规则如下，精确匹配以[路径规则](../../scripts/test_gate/ci.py)为准。

| PR 改动示例 | 额外运行的检查 |
| --- | --- |
| 管理端源码、共享 UI | 前端类型检查、Vitest、Vite 构建、E2E |
| ERP 源码和测试 | 两轮完整后端测试、E2E |
| OpenAPI 契约或生成客户端 | 前端、后端、E2E |
| `tests/e2e/` | E2E 和前端。管理端预览页面实际导入这里的 fixtures |
| `deploy/` | 后端、Compose 校验和镜像构建 |
| `scripts/` | 前端、后端、E2E |
| `.github/` 或 pnpm 锁文件 | 所有范围 |

每次运行的 `changes` 检查竞争锁文件、根规则体积和文档指针。不要据此认定全部文档链接、示例或历史迁移已经验证。对照实际发布版本的步骤见 [迁移与恢复规范](../standards/database/migration.md#1-确定对照版本和升级路径)。

任何命中检查范围的 PR 都会执行 `pnpm verify:static`、`pnpm verify:test-tools` 和 `pnpm contracts:check`。前端范围执行管理端 Vitest，另按 [前端测试手册](frontend-testing.md#日常使用) 核对收集结果。Markdown 通常仅运行基础检查与汇总。`docs/` 和 `diagrams/` 中的材料按文档处理，岗位成本测试读取的 `docs/superpowers/specs/` 下的 CSV 和预览读取的 `docs/permissions/<版本>/catalog.json` 除外。若工作树扩展了 UI 规范的路径判定，单独核对该版本的匹配结果及工作流，无对应任务时手动核验示例。

代码开始读取新的文档数据文件时，请同步更新路径规则，并在[工具单测](../../scripts/tests/test_test_gate_ci.py)中覆盖读它的范围。自动扫描能发现带引号的字面路径。动态拼接、分段路径及其他语言的读取方仍需核对，main 代码推送和夜间回归提供全量验证。

## Runner 分配与回退

Runner 配置使用仓库 Actions variables。三个 `CI_*_RUNS_ON` 都接收 **JSON 字符串数组**，Runner 必须具备其中全部标签。未配置时三个变量均回退到 `["self-hosted","linux","x64","mmos2"]`。只有一个 Runner 实例时，同一时刻只能执行一个 Job。

| 变量 | 影响的 Job | 专用 Runner 上线后的示例值 |
| --- | --- | --- |
| `CI_LIGHT_RUNS_ON` | `changes`、`frontend-static`、`ci-result` | `["self-hosted","linux","x64","mmos2-light"]` |
| `CI_BACKEND_RUNS_ON` | `backend` | `["self-hosted","linux","x64","mmos2-backend"]` |
| `CI_E2E_RUNS_ON` | `e2e`，含镜像构建 | `["self-hosted","linux","x64","mmos2-e2e"]` |
| `VITEST_MAX_WORKERS` | `frontend-static` 的 Vitest | 默认 `6`，按实际 CPU 配额调整 |
| `CI_ENABLE_REMOTE_CACHE` | `setup-uv` 远程缓存 | 自托管 Runner 默认关闭，依赖本机 pnpm/uv 缓存 |

切换前先在 Actions → Runners 确认实例在线、空闲且标签齐全。配置错误或专用实例下线时，清除对应变量即可让后续运行回到 `mmos2`。`ci-result` 要求 `changes` 成功，并检查其余 Job 的最终结果；失败和取消会使汇总失败。其余作业允许 `skipped`，逐项核对预期范围与实际日志。PR 核对被测合并结果及对应的来源提交和目标基线，不能把另一版本的汇总当作当前结果。若启用保护，推荐将 `ci-result` 设为必需检查。工作流只申请 `contents: read`，不执行部署，也不能证明远端保护已经启用。

## 浏览器与镜像

E2E Job 使用临时 PostgreSQL 和 Redis。smoke 先迁移本次 Job 的空数据库，再通过启动脚本分配前后端端口。项目 E2E 为自己的分区创建数据库。项目 E2E 的权限模式由触发事件决定。实际收集还受 [项目分区](../../tests/e2e/playwright.project.config.ts) 限制。HR、CLI、同步中心的独立命令没有在该工作流中逐项执行。涉及这些路径时核实专项覆盖，Playwright 自动化与内置浏览器实页记录分开。

请以执行 E2E 的 Runner 服务账户，在装好浏览器系统依赖的机器上运行以下命令，供安装步骤、smoke 和项目 E2E 共用同一缓存。在 Linux 上默认目录为 `~/.cache/ms-playwright`，如配置了 `PLAYWRIGHT_BROWSERS_PATH` 则使用该目录。

```sh
pnpm --filter @mmos/e2e exec playwright install --only-shell chromium
```

当前锁定的 Playwright 1.62.1 使用 `chromium_headless_shell-1234`。新 Runner 可使用同架构现有 Runner 上预置的对应缓存，再用上述命令检查其余所需组件。升级 Playwright 时同步预置锁文件指定的新 revision。CI 安装步骤的超时为 10 分钟，整个 `e2e` Job 为 60 分钟。

Docker 范围涵盖部署配置、Dockerfile、`.dockerignore`、相关依赖清单和锁文件、补丁及 workflow。命中时，`e2e` Job 最后校验 Compose，以当前提交 SHA 作为 `MMOS_RELEASE_REVISION` 构建 `erp-server` 和 `nginx`。只命中 Docker 时直接执行镜像检查。

## 查看后端耗时与失败原因

后端非事务轮和事务轮分开运行，避免清库影响迁移种子数据。每轮最多 8 个 worker，各用独立测试库、Redis 缓存库 8–15 和媒体目录。并行复现需在独占测试服务核对锁容量，当前工作流为 PostgreSQL 设置 `max_locks_per_transaction=1024`。不要把 CI 的临时数据库参数沿用到业务环境。

1. 在运行首页的 **Summary → Backend test timings** 查看两轮的用例数、失败数、错误数、收集错误数、跳过数及墙钟时间。文件映射率按本轮已识别的文件数除以该数与未知来源数之和计算。秒数映射率按已归属文件的耗时除以本轮全部用例耗时计算。展开各轮榜单可见最慢的 20 个文件和 20 个用例。
2. 点开 `backend` 的 `Run non-transactional backend tests` 或 `Run transactional backend tests` 查看断言。Django 检查和模板库迁移成功后，两轮分别通过 `scripts/test-backend.py clone-template --workers 8` 从已迁移模板库克隆 8 份独立 worker 测试库，执行 `pytest -n 8 --dist loadfile --reuse-db --timings-file ...`。非事务轮保留 xdist 按用例数重排的默认行为。仅事务轮用 `--no-loadscope-reorder` 保留耗时顺序，无可用历史时优先调度 `test_permission_conversion.py` 和 `test_person_link_acceptance.py`。第一轮断言失败时，第二轮仍重新克隆干净模板库并收集结果。
3. JUnit 的用例秒数包含 setup、call 和 teardown。并行 worker 的秒数可以相加用于分配工作量，整次 CI 的耗时按起止时间计算。
4. 两轮 pytest 均成功、报告完整且用例无重叠、文件全部映射并有有效权重时，才生成 `scratch/test-results/backend-timings.json`。旧 `apps.erp-server.` 前缀可用于诊断，但会触发根目录漂移告警并阻止更新。仅 main 的非 PR 运行在确认新文件写入成功后发布 `backend-timings-v2-` 缓存，异常时保留上次有效历史。首次切换缓存前缀时冷启动。JUnit XML 仅在失败时作为 `backend-test-timings` artifact 保存 3 天，每次运行的耗时榜单保留在步骤摘要中。

完整工作流见 [baseline.yml](../../.github/workflows/baseline.yml)，本地隔离运行与分片规划见[后端测试耗时规划](test-gate.md)。
