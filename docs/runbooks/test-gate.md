# 后端测试耗时规划

`pnpm test:gate` 是 Python 标准库规划工具，只执行 `pytest --collect-only`、读取显式历史 JUnit、输出文件分组与参数。它不执行测试分片、不启动数据库、不复用通过缓存。`pnpm verify`、`verify:backend` 和 CI 仍保留原来的完整回归范围。

## 固定版本和收集

先在目标提交的隔离工作树中准备依赖：

```powershell
uv sync --project apps/erp-server --locked --dev
pnpm test:gate --help
pnpm test:gate collect --output scratch/test-gate/collection.txt
```

工具记录完整 HEAD，并拒绝 `apps/erp-server` 内已修改、已暂存或未跟踪的文件；仅 HEAD 相同不足以把未提交业务代码当成原版本。忽略文件、解释器及环境依赖不属于源码身份保证，执行验证时仍应记录锁文件、命令、Python/PostgreSQL 版本及隔离环境。不要在收集或检查期间切换提交或编辑后端文件。

收集使用虚拟环境 Python，固定 `erp_server.settings.test`、清空继承的 `FEISHU_*`、`TOS_*` 和 Pytest 参数、固定 `TOS_ENABLED=false`，关闭插件自动加载并显式加载 pytest-django。PostgreSQL、Redis 和 Celery 地址覆盖为本机端口 9 的无效服务地址，避免继承业务连接。收集会导入测试模块，不执行 fixture；本工具不是针对恶意导入代码的沙箱。它不会读取根 `.env`。

输出必须是逐个 node ID 加最终数量的完整收集结果。解析错误、零用例、重复 node ID、同一文件的重复路径拼写和数量不符都会失败。`--collection` 可回放这个文本；不支持把 `file.py: N` 计数摘要冒充完整用例集合。

## 用历史耗时规划

显式列出同一轮的最终、不重叠报告，不使用通配符收进首次失败或重复运行：

```powershell
pnpm test:gate plan --collection scratch/test-gate/collection.txt --junit scratch/test-results/backend-0.xml --junit scratch/test-results/backend-1.xml --junit scratch/test-results/backend-2.xml --junit scratch/test-results/backend-3.xml --shards 4 --concurrency 2 --output scratch/test-gate/plan.json
```

省略 `--collection` 会重新实时收集；省略 `--junit` 则全部使用未知耗时估值。输出文件必须不存在，重新规划使用新文件名，避免覆盖旧证据。CLI 默认分 4 组、同时最多 2 组；分片数必须介于 1 与当前文件数之间，并发数必须介于 1 与分片数之间。只分 1 组时需显式 `--concurrency 1`。

JUnit 通过 `file`（支持 Windows 绝对路径）或 `classname` 映射当前文件，并保留类与参数化用例标识。重复报告路径、相同报告内容、报告间重叠用例、坏 XML、缺失或负数/NaN/Infinity 耗时都会拒绝。旧文件或旧用例只列入 `unknown_history`，不能取代当前 collection 中的任何项目。

当前缺失耗时的每个用例使用 `max(1 秒, 所有已匹配历史用例的最大耗时)`。这是明确偏保守的补值，可能把首次数据库初始化费用放大到每个新用例；它不是统计置信上界。计划列出 `missing_nodeids`、`coverage`、补值、来源 SHA256 和每个文件估值。`known_files` 表示至少一个用例匹配，文件内的新用例仍会单独补值。

LPT 按文件总估值从长到短放入当前预计总耗时最小的分片，文件名与分片索引固定打破平局，零耗时优先填空组。整个文件只出现一次，因此迁移测试文件不会被拆开。对照组在完全相同的文件集合和组数上，按“用例数 + 文件名包含 migration 时额外 400”分配，再用同一份耗时估值计算每组耗时。

总耗时模拟按组序号把任务交给最先空闲的 worker，使用 `--concurrency` 指定的同一并发数，分别计算两种分组的完成时间。因此 4 组/2 并发不能误报为 4 组全并发的最慢组时间；`comparison.concurrency` 保存这个条件。这里只做数值模拟，不启动 worker。

## 检查和参数交付

执行前重新实时收集并检查：

```powershell
pnpm test:gate check scratch/test-gate/plan.json
```

`check` 验证白名单 JSON 结构、固定 HEAD、干净后端源码、完整 node ID 集合及其 SHA256、文件覆盖闭包、无空分片和估值一致性。同文件内用例改名，即使数量没变也会失败；提交改变后须在明确选定的提交重新生成计划，不自动追入 main。它只输出 `shards[].pytest_args` 数据数组，不从计划执行任何命令。

离线复现可以用：

```powershell
pnpm test:gate check scratch/test-gate/plan.json --collection scratch/test-gate/collection.txt
```

离线输出明确标注 `offline snapshot`：它证明与提供的快照一致，不能证明快照仍反映当前的实时发现结果。实际执行前使用不带 `--collection` 的检查。新用例必须进入实时 collection 和新计划。

需要真实运行时，由操作者在单独明确配置的测试环境中，把选定 `pytest_args` 作为参数数组传给该环境的 Python/Pytest，工作目录为 `apps/erp-server`。每个并发分片必须使用独立的测试库身份，不得继承业务数据库连接，也不要把整个 JSON 或参数数组拼成 shell 字符串。本工具不会配置或启动这些运行环境。

## 如何解释结果

`estimate_only: true` 的最慢分片时间只是同一历史样本上的模拟，不是实际执行速度。JUnit 单例耗时包含 fixture 分摊，数据库初始化、迁移、并发资源争用和环境变化都会影响预测；未知文件可能完全主导结果。历史报告即使全绿，也不能证明当前代码通过。

人工复用既有通过证据至少核对固定 SHA、命令、环境、完整用例集合与原始报告；这里没有缓存命中后跳过测试的机制。日常选择性验证不能标作完整回归。

CI 保留全量 `pytest`，额外生成 `scratch/test-results/backend.xml` 与 25 项慢测试列表，使用 `always()` 上传 JUnit，即使 pytest 失败也保留已有报告；不会吞掉 pytest 退出码。CI 同时运行规划工具自身单测和 Ruff。

工具自测不连接数据库：

```powershell
uv run --project apps/erp-server python -m unittest discover -s scripts/tests -v
uv run --project apps/erp-server ruff check --config apps/erp-server/pyproject.toml scripts/test-gate.py scripts/test_gate scripts/tests
uv run --project apps/erp-server ruff format --check --config apps/erp-server/pyproject.toml scripts/test-gate.py scripts/test_gate scripts/tests
```


## 提交前静态检查与 CI 一致性

本地与 GitHub Actions 统一执行 `pnpm verify:static`，包含前端 ESLint 和 Python
Ruff lint/format 检查。Python 入口 `pnpm verify:python-static` 使用 `uv run --locked`，
读取 `apps/erp-server/uv.lock` 中的工具版本和同一份 `pyproject.toml` 配置，检查范围为：

- `apps/erp-server`：后端源码、测试、管理脚本；保留既有历史迁移格式豁免。
- `scripts/static_checks.py`、`scripts/test-gate.py`、`scripts/test_gate`、`scripts/tests`。
- `tests/e2e`：递归包含 Python 测试入口和 `project-settings` 等子目录。

使用参数数组和目录发现，不依赖 Bash 通配符展开；Windows 和 Linux 调用同一个脚本。
检查命令只读、不自动修复、不跳过失败；任何 lint 或 format 失败都会返回非零退出码。
新增 Python 工具目录时，须同步扩展共享入口及覆盖测试，不能只改 workflow。

提交前执行：

```powershell
pnpm verify:static
pnpm verify:test-tools
```

`pnpm verify:backend` 也先运行完整 Python 静态检查。`pnpm verify` 会先运行统一静态检查
和工具单测，再运行原有验证流程。CI 在依赖安装后立即执行相同的静态入口，避免在耗时的
数据库测试、镜像构建和 Playwright 之后才发现格式问题；原有后续检查均保留。

修复格式时使用锁定版本的 Ruff，仅针对自己修改的文件执行 `check --fix` 和 `format`，
随后重新执行只读检查。不要关闭规则、扩大历史迁移豁免，或格式化他人未提交的工作。

交付记录必须说明提交 SHA（未提交时明确标注工作区修改）、命令、范围和结果。
“相关测试通过”“本地 verify 通过”和“对应提交远端 CI 全部通过”是不同结论；
CI 还包含镜像构建等额外门禁，本地通过不能替代远端结果。尚在运行时不得报已通过。

GitHub 分支保护属于仓库设置，应单独评审后启用；本地 hook 可作为辅助，不能取代 CI。
