# 组织同步分支远端合并验收（2026-10-13）

## 合并范围与部署边界

用户明确选择：先推送并合并远端 main，本地主目录保持不动。合并工作在 `.worktrees/organization-sync-integration` 进行；取组织同步提交 `5fe5370` 与本地主线已提交快照 `456f819` 进行真实合并。保留双方历史，不强制推送、不移动本地 main、不重启 4175、不迁移原库。

本记录更新升级说明第 28～29 节的“尚未适配项目 E2E”状态，不抹去此前失败记录。代码集成不是生产部署；七步集成任务尚未全部完成。

## 合并修复

- 两条 annotation/0047 迁移分支新增空的 `0048_merge_20261013_1150` 汇合；不改写已应用 Migration。
- 合成 E2E 人员补明确公司、部门、职位及主任职，只有 PMO 进入授权部门。生产资格检查未放宽。
- 验证权限目录 98 项业务操作、106 项含保留操作；三项未实现同步操作保持 pending，不隐式赋权，真实签名转换仍执行。
- 旧 schema 1 同步批次只能只读；前端隐藏不适用的导入准备按钮，后端原有拒绝边界保留。
- 修正需求详情从折叠面板改成标签页后的选择器及权限断言；请求等待绑定本次触发并完整传输的响应，允许 React 取消后重发，不接收旧请求。
- 任职候选接口带明确 person_id；补缺少参数 422 的断言，保留越权 403 和允许操作 200 的验收。
- 后端两项直接立项测试为人员补明确公司夹具，不削弱实际校验。

## 已执行验证

所有临时数据仅写本次拥有的随机测试库；项目 E2E 结束确认精确数据库已删除。开发原库未升级。

| 实际命令/范围 | 结果 |
| --- | --- |
| `pnpm verify:frontend` | lint、typecheck、Vitest 及 build 通过；保留既有大 chunk 警告 |
| `uv run --project apps/erp-server --env-file ../../.env python tests/e2e/run-project-e2e.py` | LEGACY 13 项、GRANULAR 22 项通过，分别 2.6 分钟、4.2 分钟；实际 ERP HTTP、PostgreSQL、合成 Session，不是真实飞书 SSO |
| `pnpm test:e2e:sync --env-file ../../.env` | 1 项通过，9.5 秒；飞书与队列边界为测试替身 |
| `uv run --project apps/erp-server --env-file ../../.env python tests/e2e/test_runner_safety.py` | 9 项通过 |
| `uv run --project apps/erp-server --env-file ../../.env python tests/e2e/verify-runtime-migrations.py` | fresh、主线固定提交及旧分支固定提交三条迁移路径通过；保留历史字段与权限/ContentType ID、授权关系 |
| Playwright Smoke 临时端口运行 | 21 项通过，24.9 秒；见下文环境说明 |
| `uv run ruff check .`、`uv run ruff format --check .`（后端） | 通过，609 文件符合格式 |
| `uv run --env-file ../../../../.env python manage.py check`、`makemigrations --check --dry-run` | 0 系统问题，无模型漂移 |
| E2E Python Ruff check / format check | 通过 |
| `pnpm api-client:generate`、`pnpm contracts:check` | 通过，OpenAPI 和 TypeScript Client 一致 |
| `docker compose -f deploy/compose/compose.yaml config --quiet`、`build erp-server nginx` | 配置与两镜像构建通过；未启动替换现有容器 |
| 后端 `uv run --env-file ../../../../.env pytest -q -o addopts="--strict-markers --tb=short" --durations=10` | 修复后完整重跑 2468 通过、1 默认 opt-in 浏览器跳过，无失败，1184.42 秒；使用独立随机 POSTGRES_DB 对应的测试库 |

后端首轮完整回归 2466 通过、2 失败、1 默认 opt-in 浏览器跳过（1474.79 秒），仅两项直接立项公司夹具失败。定向回归 `test_requirement_read_performance.py`、`test_requirement_sections.py`、`test_requirement_unpublish.py` 首次 2 失败、66 通过，补齐公司夹具后 68 通过（34.61 秒）。首次前端整轮的失败来自隐藏复盘标签页的旧选择器；真实浏览器首次也暴露旧权限数量、组织夹具、旧 UI 协议和 schema 1 操作按钮问题，修复后重新执行以上完整相关套件，未删除测试或放宽权限。

Windows 本机默认 Smoke 后端端口 18080 绑定被系统拒绝。使用忽略的 `scratch/organization-sync/playwright.smoke-merge.config.ts`，将 Django/Vite 配置为动态空闲端口；`E2E_BASE_URL` 与 CSRF trusted origin 指向该次前端端口。未占用 4175，未关闭 CSRF，未改 CI 默认端口。

## 尚未发布的能力

- 原库公司/任职回填、全部新增迁移及权威切换仍须先备份、演练、确认再执行。
- 飞书公网 HTTPS、与平台匹配的 Encrypt Key / Verification Token、真实事件订阅链路未验收；HTTP/Nginx 回调继续隔离，处理开关默认关闭。
- ERP → 飞书回写、机器人真实验收暂无授权测试对象，不对正式人员写入或发送测试消息。
- 真实审批详情读取曾成功，不等于真实事件触发、HR 生效及离职撤权生产闭环已完成。

## 推送状态

本次合并树的本地验证已完成，允许提交合并结果及正常推送。远端 main 最终 SHA 以 Git 查询为准；本记录不预先宣称推送成功，也不代表 GitHub Actions 已通过。保留集成分支及隔离工作区，供原库升级前继续开发与复核。
