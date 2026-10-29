# 后端测试耗时规划

`pnpm test:gate` 是 Python 标准库规划工具，只执行 `pytest --collect-only`、读取显式历史 JUnit、输出文件分组与参数。它不执行测试分片、不启动数据库、不复用通过缓存。独立执行入口为 `pnpm test:backend`；`pnpm verify`、`verify:backend` 和 CI 仍保留完整回归范围。

## 隔离执行与环境预检

本地推荐使用独立执行入口。先启动 Docker，并准备 `postgres:18-alpine`、`redis:8-alpine`
镜像及锁定 Python 依赖；工具不自动启动 Docker、不拉取镜像、不连接业务服务，不读取 `.env`。

Windows 深层工作区应使用短路径虚拟环境。飞书 SDK 的生成模块文件名较长，即使文件
存在，超过系统路径限制也可能报 `ModuleNotFoundError`，不应因此升级 SDK 或跳过测试：

```powershell
$env:UV_PROJECT_ENVIRONMENT = 'D:/work/mmos-venvs/pricing-repair'
uv sync --locked --project apps/erp-server
```

并行执行入口会在收集测试、创建容器之前验证 SDK 可导入；失败给出短路径环境提示，
不输出异常中的私有信息。每个工作区使用自己的短路径环境，避免覆盖运行服务依赖。
该变量只影响当前终端及其子进程，不改系统环境或服务配置。

```powershell
# 完整回归，默认 2 并发；硬件资源充足时可显式 --jobs 4
pnpm test:backend
# 按上一轮最终且不重叠的报告均衡分片；历史报告不代表本轮成功
pnpm test:backend --jobs 2 --junit-history scratch/test-results/backend.xml
# 专项开发验证：结果明确标记 selected，不可作为全量合并依据
pnpm test:backend --jobs 2 --file tests/test_health.py --file tests/test_person_link_execution.py
```

每轮实时完整收集后，才按精确文件选择构建计划。默认包含全部测试；不支持任意 Pytest
过滤参数、跳过迁移或“通过缓存”。每个测试文件只属于一个分片；迁移文件不拆散，仍真实
执行迁移、回滚及权限数据保留断言。整个文件不可拆分，因此只有一个慢文件时增加并发无益。
并行入口沿用规划器的固定版本要求，后端源码必须已提交；未提交改动可继续使用原有
`pnpm verify:backend` 串行入口，在显式隔离的测试服务上先预检再验证。此入口未改为依赖
干净提交的分片工具，以免阻断提交前的开发验证。

每轮使用新的 PostgreSQL 18、Redis 8 临时容器，仅绑定随机的本机环回端口。每个分片使用
不同的基础数据库名称（测试库按现有规则派生）及不同的缓存/Broker/结果 Redis DB。
不会继承飞书或 TOS 凭据，不启用外部写回。退出时核对容器完整 ID 和本轮所有权标签，
只删除本轮临时容器及其匿名卷；不会清理已有 Docker 资源。进程被强制终止或 Docker
失联可能导致清理不完整，须按本轮 `mmos.test-gate` 标签人工核对，不可全局清理。

在执行任何 Pytest 前检查所有分片的实际 Django/Celery 配置、受保护测试库名称、PostgreSQL
18 与建库权限，以及三个 Redis 地址的连通性；任何遗漏、默认端口回落或数据库复用均失败。
之后执行 Django check、迁移漂移检查和一次完整空库升级，再启动测试进程。

CI 沿用其专用 service containers 和完整串行 Pytest，首先调用同一个只读预检：

```powershell
# 仅用于已明确配置的专用测试服务，不会建库或清缓存
pnpm test:backend:preflight
```

预检要求显式设置 `DJANGO_SETTINGS_MODULE=erp_server.settings.test`、`POSTGRES_DB`、
`POSTGRES_HOST`、`POSTGRES_PORT`、`REDIS_URL`、`CELERY_BROKER_URL`、`CELERY_RESULT_BACKEND`，
并配置正确的数据库凭据。单独的连通性预检不能证明某服务归测试独占；自动隔离执行入口
通过新建容器建立所有权。不要手动把预检通过的业务地址用于测试。

报告位于 `scratch/test-results/backend-<运行ID>/`：

- `plan.json`：固定后端 HEAD、实时 collection、估值、文件分片。
- `shard-N.xml` / `shard-N.log`：各分片真实 JUnit 与执行日志。
- `shard-N-phases.json`：逐用例 setup/call/teardown 时间与结果，便于区分夹具和测试本体。
- `summary.json`：全量/专项范围、用例数量、工具指纹/未提交标记、各分片退出码、分阶段时间、失败阶段及清理结果。

只有所有进程退出成功、JUnit 无失败且实际 node ID 集合与本次选择精确一致，才标记通过；
重复、遗漏、未知用例或运行中后端版本变化都会失败。未提交工具改动的验证只是工作区验证，
不能冒充对应 HEAD 的远端 CI。不同机器、库初始化成本和并发争用会影响速度，应以同版本、
同环境的真实报告比较，不承诺按并发数线性加速。

优化顺序：先消除环境重试，再根据阶段报告调整分片；只有证明夹具是主要瓶颈后，才单独
优化夹具或迁移建库策略。不可直接扩大有状态权限夹具的作用域，或以 `--no-migrations`
替代真实迁移测试。本批未删改业务测试及历史迁移。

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
- `scripts/static_checks.py`、`scripts/test-gate.py`、`scripts/test-backend.py`、`scripts/test_gate`、`scripts/tests`。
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
