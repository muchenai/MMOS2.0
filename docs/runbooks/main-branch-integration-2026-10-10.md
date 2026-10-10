# 2026-10-10 分支集成验收记录

## 范围与授权

起始 `main` / `origin/main`：`2d3575d4d52cca9a7161b9d5eedc773929607047`。
用户授权在隔离工作区验证后更新、推送 main，保留原分支。
用户明确选择组织同步单独适配，其余分支先合并。本次不接入真实飞书、不执行业务库升级、不重启现有 4175/8080 开发服务。

| 分支 | 来源提交 | 处理 |
| --- | --- | --- |
| `codex/test-performance` | `d05c7d3` | 合入测试性能、Node 补丁基线及锁文件 |
| `codex/quotation-query-performance` | `37df7e7` | 合入权限范围内报价查询性能优化 |
| `codex/trial-status-filter` | `3ae2fbf` | 适配当前权限、列表和汇总布局，增加服务器状态筛选 |
| `codex/requirement-status-filter` | `7de384b` | 旧实现已被主线筛选覆盖，保留当前权限与展示实现，合并分支历史 |
| `codex/global-breadcrumbs` | `931ffe0` | 旧实现已被主线导航覆盖，保留当前导航与面包屑实现，合并分支历史 |
| `codex/project-review-trial-closure` | `b87d14c` | 保留主线新流程、版本和权限规则，补齐仍适用的试标异步回调修复 |
| `codex/organization-feishu-sync` | `d6b6e8f` | 本次排除：需适配主线任职、权限和通讯录导入规则后再单独验证 |

隔离分支：`codex/all-branches-main-merge`。所有纳入分支以 merge 保留来源历史；不使用强制推送、不删除原分支。

## 必要修复

- 试标写操作的请求生命周期由列表/详情页面持有，筛选或同页权限刷新卸载行组件时，已提交的请求仍能触发当前列表与汇总刷新。新增两项延迟响应回归，先复现失败再验证通过。
- 移除窄屏详情页 Ant Design Tabs 导航的自定义折行规则，避免布局滚动后点击点落在容器而非分类标签；保留所有分类和来源需求入口。
- 烟测使用明确的权限模式及真实 DTO 形状，不将缺失权限模式作为授权依据。
- 详情进展断言先切换到对应分类；报价/验收断言等待操作后的真实 GET 响应传输完成，仍保留状态、响应体与权限断言。
- 授权角色选择测试使用当前 Ant Design 的真实虚拟列表容器，滚动找到可见选项后选择；准备 12 个合成角色使离屏场景独立复现，并通过真实表格翻页找到目标角色执行撤权。不跳过预览、禁止或撤权校验。
- 按后端 Ruff 配置统一外部 Python 验证脚本格式。格式调整不改变语法树及数据库所有权保护逻辑。

## 验证记录

后端命令在 `apps/erp-server` 执行，其余命令在仓库根目录执行。
迁移验收使用预先确认不存在的专属 PostgreSQL 18 数据库 `mmos_all_branches_gate_20261010`；完成后校验所有权与无活动连接，准确删除并确认不存在。Pytest 临时库也已确认不存在。真实 HTTP 测试使用 runner 创建的独立随机数据库，完成后验证删除。

| 实际命令 | 结果 |
| --- | --- |
| `pnpm install --frozen-lockfile` | 通过 |
| `uv sync --locked` | 通过 |
| `uv run ruff check .` | 通过 |
| `uv run ruff format --check .` | 通过，430 文件 |
| `uv run python manage.py check` | 通过 |
| `uv run python manage.py makemigrations --check --dry-run` | 通过，无模型漂移 |
| `uv run python manage.py migrate --noinput`、`uv run python manage.py migrate --check` | 独立空库全量迁移及检查通过 |
| `uv run pytest -q` | 1295 通过，949.77 秒 |
| `pnpm verify:frontend` | 最终 ESLint、TypeScript、56 文件 / 483 用例及构建通过 |
| `pnpm api-client:generate`、`pnpm contracts:check` | 通过，契约与客户端一致 |
| `pnpm typecheck` | 再次通过 |
| `docker compose -f deploy/compose/compose.yaml config --quiet` | 通过 |
| `docker compose -f deploy/compose/compose.yaml build erp-server nginx` | 通过 |
| `uv run --project apps/erp-server ruff check --config apps/erp-server/pyproject.toml tests/e2e` | 通过 |
| `uv run --project apps/erp-server ruff format --check --config apps/erp-server/pyproject.toml tests/e2e` | 通过，5 文件 |
| `uv run --project apps/erp-server python tests/e2e/test_runner_safety.py` | 9 通过 |
| `pnpm test:e2e` | 最终 17 通过，12.5 秒 |
| `pnpm test:e2e:project --mode LEGACY` | 最终 8 通过，3.9 分钟，退出码 0 |
| `pnpm test:e2e:project --mode GRANULAR` | 最终 17 通过，8.7 分钟，退出码 0；独立测试库删除并验证不存在 |
| `pnpm test:e2e:project --mode GRANULAR retained-permissions.spec.ts` | 最终独立回归 1 通过，34.9 秒，退出码 0 |

## 失败记录及限制

- 初始烟测 3 项失败、真实 LEGACY 2 项失败、真实 GRANULAR 3 项失败；定位后修正测试上下文、分类导航、完整响应等待及虚拟列表交互，不删测试，不增加重试，不关闭权限检查。
- GRANULAR 第二次完整复测为 16 通过、1 失败：虚拟列表定位仍使用旧类名。专项复现后，修正当前容器类名并补齐角色表分页导航；专项完整流程已通过，随后重新执行全量。
- 一次前端全量回归的权限刷新事件次数出现不稳定失败；相关 60 项集中复测及最终 483 项全量复测通过。尚未确定该单次波动根因，不宣称已修复所有潜在时序不稳定性。
- 首次外部脚本 Ruff 格式检查失败，统一按 `apps/erp-server/pyproject.toml` 配置修复后通过；从根目录不指定此配置会使用不同格式默认值。
- Vite 既有大分块警告、TOS SDK 既有字符串转义警告保留，不属于测试失败。
- 真实业务流程使用 PostgreSQL、Django 和浏览器，但登录身份为隔离库离线合成会话，上传为测试存储；不等同于真实飞书 OAuth 或 TOS 云端验收。
- 本次没有修改或新增业务 Migration。`verify-runtime-migrations.py` 是验证工具的格式变化，不是数据库 Migration 文件。
- GitHub 云端 Actions 结果需以推送后的实际运行状态为准，本地通过不代表云端已经通过。

## 集成结论

纳入范围的六个分支及必要回归修复通过本地验收，可以将已验证提交快进合入 `main` 并正常推送。组织同步分支保留，后续单独适配、评审和测试；不将其描述为已合入。保留所有原分支及本次集成分支。

验收原始日志保存于原仓库忽略目录 `scratch/main-merge-verification-20261010-*`，不提交测试身份、运行日志或本地配置。
