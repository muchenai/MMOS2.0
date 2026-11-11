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
