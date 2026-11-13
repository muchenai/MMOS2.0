# CLI M0 + M1a 本地交付验证

验证日期：2026-11-11。基线提交 `90884f92`，功能验证提交 `59be13ef`（含客户端恢复修复 `184a9e51`），设备页竞争修复 `7da468fb`。工作分支 `codex/mmos-cli-m0-m1a`。最终审阅及修复复核均通过，无未关闭的审阅问题。

## 已验证

| 范围 | 命令或方法 | 结果 |
| --- | --- | --- |
| CLI | `pnpm --filter @mmos/cli test` | 55 项通过，含 Windows DPAPI、并发锁、刷新响应丢失、撤销后重新配对和分页截断 |
| 后端相关回归 | `uv run --locked --project apps/erp-server pytest apps/erp-server/tests/test_cli_auth.py apps/erp-server/tests/test_cli_commands.py apps/erp-server/tests/test_sso.py apps/erp-server/tests/test_service_boundaries.py --reuse-db -o addopts='' -q` | 105 项通过 |
| 前端相关回归 | `pnpm --filter @mmos/web-admin exec vitest run src/features/cli/CliPages.test.tsx src/app/breadcrumbs.test.ts` | 初次 57 项通过；设备页刷新/撤销竞争修复后新增 2 项，59 项通过 |
| 静态检查 | `pnpm verify:static` | 通过，含共享 Python Ruff 入口与前端/CLI ESLint |
| 类型与构建 | 前端及 CLI 的 `typecheck`、`build` | 通过 |
| Django | `manage.py check`、`makemigrations --check --dry-run` | 无检查问题、无迁移漂移 |
| 契约 | `pnpm api-client:generate`、`pnpm contracts:check` | 已生成且快照一致 |
| 检查工具 | `pnpm verify:test-tools` | 69 项通过 |
| 真实联调 | `pnpm test:e2e:cli` | 专属本地测试库中，CLI 子进程与 Django、Chromium 联调通过 |
| 独立安装 | `pnpm pack` 后在仓库外离线安装 tarball，运行 schema/skills | 通过，无运行时 workspace 依赖 |

联调覆盖：未登录授权链接的 SSO `return_to`、配对、浏览器授权、三种查询、浏览器撤销、撤销后拒绝访问、立即重新配对、退出；页面在 1440/768/390 宽度检查横向溢出并人工查看截图。使用合成员工和 Session，飞书跳转边界被拦截，未访问真实飞书。

## 全仓验证限制

- 前端全量 Vitest 曾得到 1931 通过、26 失败。其中 1 项是本次新增面包屑测试的修复前结果，修复后相关 57 项通过。其余 25 项失败在基线 `90884f92` 的相同 8 个测试文件中全部复现（基线运行：159 通过、25 失败），涉及 App、导航、外部人员、报价调整、结算、项目权限和签单编辑。
- 后端全量 Pytest 运行约一小时，到 73% 已有失败与错误，持续无进展后中止，未完成。首个 `test_output_external_identity.py::test_unresolved_internal_or_conflicting_category_never_falls_back_external[values4-unidentified_person]` 已在基线复现：预期 `unidentified_person`，实际 `person_type_unknown`。其余失败尚未逐项归因，不能认定全是既有问题。
- 输出包含既有 pnpm `useNodeVersion` 配置警告、前端大 bundle 提示、依赖警告及 Playwright 子进程颜色配置警告。
- 未执行远端 CI、真实飞书 OAuth 或生产部署；上述结果是本地及相关范围验证，不能表述为全仓或上线验收通过。

## 首版边界

仅交付 M0 + M1a：登录委托、设备管理、`project.list`、`project.get`、`quotation.context`。业务写入、审批、财务操作、文件命令和其他操作系统安全凭据后端不在本次实现范围。合并或部署前需完成剩余全仓失败排查及目标环境验证。

审计已记录员工、请求和动作；按具体 grant 串联签发、刷新、撤销与命令的关联字段仍按设计第 12 节留在 M2，当前不能据此完整追踪同一员工多个终端的活动链。


## 2026-11-12 M1b 与 M2 客户端及授权专项

基线已包含 M1b 及 M2 领域写入提交 `cca220f8`。本节追加 Task3 实际结果，保留上方 M0 历史记录。

| 范围 | 实际结果 |
| --- | --- |
| CLI 全量 | `pnpm --filter @mmos/cli test`，88 项通过，包含写修订与键、PATCH、默认只读、显式 scope、dry-run、网络结果未知与回执 lookup |
| CLI 静态与构建 | lint、typecheck、build 通过 |
| 后端 CLI/领域/架构专项 | 9 个测试文件，211 项通过，collect-only 实际确认 211 项，覆盖 auth、commands、reads、writes、M2 domains 和 service boundaries |
| Web 相关 | CliPages 与 breadcrumbs 共 61 项通过，Web typecheck 和 CLI 页面 ESLint 通过 |
| Django 与 Ruff | `check` 无问题，Migration 漂移检查无变化，相关 Ruff 通过 |
| 契约 | `pnpm api-client:generate` 与 `pnpm contracts:check` 通过 |
| 真实浏览器 | `pnpm test:e2e:cli` 中 Chromium 1 项通过，浏览器用例 15.1 秒，Playwright 总计 15.8 秒 |

真实联调使用随机独立 Pytest 数据库与合成 Session。覆盖默认只读授权、显式写 scope 的员工 Session 授权、客户选项、需求本地 dry-run、创建、同键防重、无 execution_id lookup、PATCH null/false、过期 version 冲突停止、版本保持与撤权后拒绝读取回执。授权页在 1440、768、390 宽度自动检查无水平溢出，已查看宽窄屏截图，图片保存于 ignored 的 scratch/cli。

安全审计已增加 nullable CLI 关联字段，签发、刷新、撤销和只读命令关联当前可信 grant、请求与命令。历史记录保留。当前登记共 18 个 scope，IAM DTO 上限按登记表数量计算，客户端默认仅请求 manifest risk=read 的 9 个 scope。

本地专项验证不代表全仓通过。前述 25 项 Web 既有失败与未完成的后端全量结果继续保留。另在旧基线独立环境已复现 `test_group_approval_preserves_original_ids_and_closes_only_final_project` 的 STAGE_DELIVERED 与 OPERATING 差异。本次未重新执行全仓测试或远端 CI，未部署，人工验收延后。M3 高危操作待后续评估，上传生命周期由独立 Task4 实施。本节不包含尚未执行的 Task4 验证。

## 2026-11-13 M2 Task4 文件生命周期专项

基线 `d9ee7f0c` 已包含 Task4A 后端及契约修复。本节追加客户端与 Session 清理页证据，保留上方历史记录。

| 范围 | 实际结果 |
| --- | --- |
| CLI | lint、typecheck、build 通过，9 个测试文件共 125 项通过，包含流式 multipart、真实 CLI 进程与专用上传 lookup |
| Web | CliFilesPage、CliPages、client、breadcrumbs 四文件共 72 项通过，typecheck、build 通过 |
| 静态检查 | `pnpm verify:static` 通过，包含共享 Python Ruff 与全工作区 ESLint |
| 契约 | `pnpm contracts:check` 输出 OpenAPI snapshot and TypeScript client are up to date |
| 真实后端与 Chromium | `pnpm test:e2e:cli` 通过，扩展既有端到端用例，覆盖 CLI 上传→发现→Session 确认→真实 worker 任务成功/存储失败展示 |

UI 先以空实现运行，6 项行为测试失败后实现转绿。中文用途和错误解释又经历 2 失败→通过。新增测试覆盖初始加载、本人候选入口、明确确认/取消、失败展示、服务端状态、CSRF 携带与 401 身份失效事件。

真实 E2E 上传三个合成 PNG，使用测试夹具推进就绪时间并发现候选，绑定文件排除。撤销上传 grant 后当前 Session 继续确认，验证 Bearer、缺 CSRF、不同员工和引用保护。任务调度边界调用真实 Celery task 的 run 和公开服务，临时本地存储执行真实删除，并注入特定文件的删除异常。该结果覆盖任务与文件状态转换，实际 Redis 队列调度、TOS 和真实飞书仍待目标环境验收。

已目视检查 1440、768、390 宽度截图，首轮窄屏表格需横向滚动，调整为逐文件列表后重跑成功。最终截图位于 ignored 的 `scratch/cli/files-{1440,768,390}.png`、`files-confirm-390.png` 和 `files-results-390.png`。用途与清理错误有中文解释，保留错误码供核查。

Task4A 已验证的后端专项 89 项及本次 CLI 阶段 125 项证据按相同代码复用。本次没有运行全仓业务测试或远端 CI，没有部署。完整本地记录在 ignored 的 `.superpowers/sdd/m2-task4b-report.md`。人工最终验收由测试员执行。
