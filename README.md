# MMOS

供公司内部使用的经营管理 ERP。当前采用 React 管理端、Django 模块化单体、PostgreSQL、Redis、Celery 和 Docker Compose，优先保证单人开发时的可理解性、数据正确性、权限和审计。

## MMOS CLI

客户端在 [muchenai/mmos-cli](https://github.com/muchenai/mmos-cli) 独立构建和发布。本仓库维护服务端命令、授权网页和 `contracts/cli/manifest.json`。跨仓联调见 [CLI 使用手册](docs/runbooks/mmos-cli.md)。

### 历史交付

2026-12-10，`@mmos/cli` `0.2.0` 已按 Phase 0–6 分层完成全系统 8 个业务域接入与跨平台安全凭据适配：共注册 **682 条命令**（668 条 `available` + 14 条显式 `not_enabled` 停用保留契约）、**215 个独立 scope**、**9 个只读快捷组合命令**与 **19 项内置技能**，覆盖项目经营与执行、财务开票/资金/银行/客户 CRM、审批治理（含全部 9 类真实审批任务）、组织架构与日历、职位成本与薪资、人事全生命周期（含 5 项受限 PII 只读 scope 隔离）、外部集成与飞书同步、IAM 权限治理及安全审计。所有高危写操作统一强制 ERP Session `CommandPlan` 确认门禁；非业务/OAuth/Webhook/测试桩端点均已排除。客户端凭据存储已支持 Windows CurrentUser DPAPI、macOS Keychain 与 Linux Secret Service（零运行时依赖、stdin 传密、无可用后端时 fail-closed 不降级明文）。当前验证均为 Windows 本机隔离回归、跨平台协议级单测与本机 Chromium E2E，macOS/Linux 真实宿主冒烟待对应环境执行，尚未推送远端或部署共享环境，远端 CI 未运行。详见 [CLI 安装与联调手册](docs/runbooks/mmos-cli.md) 与 [CLI M3 使用与验收](docs/runbooks/mmos-cli-m3.md)。

此前 2026-11-13 首阶段 M0–M3 实施记录保留在 [CLI M3 使用与验收](docs/runbooks/mmos-cli-m3.md)；2026-10-15 设计基线 `835652212ecf39f080e494ea5b1b3aef5824f2ce` 的 Assistant 空壳调查及 2026-11-11 仅设计修订保留在设计文档，作为历史证据。

## 业务规划与当前交付

项目中心 → 产出出勤 → 出勤提报统一使用 **PM 月度出勤**。新安装无需设置出勤模式；已有按项目提报数据的环境，升级前须先迁入有效记录并归档旧单。详见[月表使用与升级手册](docs/runbooks/attendance-pm-month.md)。

MMOS-12 工作地点初版新增人事维护清单、有效期检查和独立权限；尚未接入旧人员地点及飞书来源，也未部署业务环境。范围、验收及迁移边界见[初版交接说明](docs/runbooks/mmos-12-initial.md)。

只读运行状态页在账号与系统下汇总版本、组件心跳和项目/出勤任务摘要，使用独立权限，不提供重启或重试操作。当前开发验证不代表共享服务已经发布；发布身份、信号边界和新增迁移见[运行状态手册](docs/runbooks/system-runtime-status.md)。

站内通知中心在待办旁提供铃铛浮层，统一展示项目动态、历史产出通知及产出同步、经营计算、近期岗位成本和后台运行异常；待办不再单独承载通知。原有已读记录与权限保留，已读和问题恢复独立。异常检测需应用提醒中心迁移并启用独立观察进程；当前开发不代表共享服务已发布。交互与迁移规则见[统一通知设计](docs/superpowers/specs/2026-11-04-unified-notifications.md)，检测范围与部署见[提醒中心设计](docs/superpowers/specs/2026-11-04-reminder-center.md)及[任务服务运行手册](docs/runbooks/project-jobs-docker.md#独立提醒观察进程)。

项目管理 V1 已提供人员/客户维护、飞书通讯录批量关联技术账号与人员、需求登记、PMO 创建项目、普通 PM 有限编辑、改派、受限作废和历史查询。组织与任职维护第一版提供部门树、部门内职位、当前主任职及飞书首次导入预览；操作见[组织与任职维护手册](docs/runbooks/organization-assignment-v1.md)。项目 PM/PMO 数据范围已提供；完整组织数据范围、薪资权限和人事生命周期尚未完成。初始化角色、人员绑定、编号与升级限制见[项目 V1 操作手册](docs/runbooks/project-management-v1.md)。

权限独立化新增客户分项操作、独立报价资格、经营来源与日记账分项操作、外部人员身份操作及经营金额查看权限。旧权限需要显式预览转换，不能仅部署新代码；项目本人/全部范围保持原规则，权限发布仍仅限超级管理员。发布与回退步骤见[业务权限独立化运行手册](docs/runbooks/permission-refinements.md)。本次开发不代表已迁移业务库。

项目签单已拆为 PMO 独立维护：立项后可提前填写或后补，不阻塞报价与启动。入口、权限和历史迁移核对见[项目签单操作手册](docs/runbooks/project-signing-pmo.md)。该功能的开发验证不代表已部署当前运行服务。

财务审批提供四类只读归集与受控附件下载；首次初始化、共享配置、独立财务监听和测试交接见[财务审批接入手册](docs/runbooks/finance-approval-readiness.md)。自动化通过不代表真实飞书订阅和审批链路已验收。

薪资二期[月薪试算与财务核对](docs/runbooks/payroll-monthly-trial.md)已接入已封口考勤、版本化手工调整、个税／公积金导入确认和整月分主体对账。不开放发薪或锁账；没有经核验的来源，草稿就显示缺数而非零。上游发布件与费款月配置见[第二批接入说明](docs/runbooks/payroll-draft-inputs.md)。

以下是模块规划范围，不能据此认定全部业务已实现：

- 人事管理：员工档案、入职、转正、调岗、调部门、离职、状态与历史变更。
- 标注类型项目：项目、成员、批次、工作分配、产量、工时、质检、返工和交付验收。
- 薪资管理：数据采集、试算、核算、复核、锁定和历史记录。
- 轻量审批：仅固定流程，不建设 BPMN、流程设计器、复杂会签/或签和表达式引擎。
- Assistant / Agent：CLI 已接入查询和受控操作，复用 ERP 的身份、权限、数据范围、领域服务和审计。各业务完成度见 CLI 状态矩阵。

明确不建设银行代发、个税申报、社保公积金申报、财务凭证或完整财务系统。

## 技术栈

| 层级 | 选型 |
| --- | --- |
| 管理端 | Node.js 22.22.2、pnpm 10.27.0、React 19.2、TypeScript 5.9、Vite 7.3.6、Ant Design 6、Apache ECharts 6.0.0（经营/现金图表） |
| ERP 后端 | Python 3.13、Django 5.2.17、Django Ninja 1.7、Django ORM |
| 数据与异步 | PostgreSQL 18、Redis 8、Celery 5.6 |
| 登录 | Django Session、HttpOnly Cookie、CSRF、飞书 OAuth/SSO |
| 文件 | 火山引擎 TOS，通过 Django Storage 访问 |
| 部署 | Gunicorn、Nginx、Docker Compose、单服务器 |
| 测试 | Pytest、pytest-django、Ruff、Vitest、Testing Library、Playwright |

经营工作台新增周经营记录、独立财务日记账、来源维护和版本化重算，入口沿用 `/`；本轮已完成定向和隔离联调，**尚未部署共享业务环境**。权限与资料准备、验收和回退见[经营工作台运行手册](docs/runbooks/operating-workbench.md)，图表依赖与边界见[ECharts 决策记录](docs/adr/operating-workbench-charts.md)。此前岗位成本子项的本地部署不代表工作台整体上线；现有历史基线失败和未完成的完整 CI 必须单独报告。

## 工程结构

```text
mmos/
├── apps/
│   ├── web-admin/              # React 管理端
│   └── erp-server/             # Django 业务权威服务和 Assistant 入口
├── packages/                   # UI、TypeScript 配置、OpenAPI 客户端
├── contracts/                  # OpenAPI 与必要的异步消息契约
├── tests/                      # E2E 和性能测试
├── deploy/                     # Docker Compose 与 Nginx
└── docs/                       # ADR、领域、权限、数据库与运维资料
```

Django 运行时只保留九个模块：

```text
apps/erp-server/src/modules/
├── iam/                        # 用户、Session、飞书SSO、角色和权限
├── organization/               # 公司、部门、岗位
├── hr/                         # 员工档案和入转调离
├── annotation/                 # 标注项目全流程
├── payroll/                    # 薪资采集、计算、复核、锁定和历史
├── approval/                   # 固定轻量审批
├── integration/                # 飞书、TOS和其他外部适配
├── audit/                      # 操作、敏感访问和导出审计
└── assistant/                  # 受权限约束的Assistant/Agent入口
```

每个业务模块使用 `api.py`、`models.py` 或 `models/` 包、公开 `services.py`、`tasks.py`、`migrations/` 和 `tests/`。复杂用例按职责放入 `use_cases/`，不同时创建 `services.py` 和 `services/` 包。跨模块写操作必须调用目标模块 `services.py`，不能导入其他模块内部用例或直接保存其 Model。

模型归属纠偏已将 44 个错放于 annotation 的模型迁入 HR、薪资、审批、集成、IAM 和审计。
物理表名保持不变，annotation 负责项目、合作方、执行及历史经营配套数据，并按 partners、projects、execution、legacy_finance 分文件。
其中 JSON 骨架仍只是存量结构，不能据表数量判断业务已完成。

已有数据库不能随意删除旧模型 ContentType 或重建表。迁移需同时移动权限标签、保留权限 ID，
按[模型归属升级手册](docs/runbooks/model-ownership-upgrade.md)完成备份恢复验证和停写升级。

## 本地启动

前置条件：Node.js 22.22.2、pnpm 10.27.0、Python 3.13.13（由 uv 管理）、uv 0.11.14 和 Docker。

```bash
cp .env.example .env
pnpm install --frozen-lockfile
pnpm --filter @mmos/e2e exec playwright install chromium
(cd apps/erp-server && uv sync --locked --dev)
docker compose -f deploy/compose/compose.yaml up -d --build
```

分别启动开发进程：

```bash
cd apps/erp-server && uv run python manage.py runserver 0.0.0.0:8080
cd apps/erp-server && uv run celery -A erp_server worker -l INFO
pnpm dev:web
```

健康检查和 API 入口：

- 存活检查：`GET /health/live`
- 就绪检查：`GET /health/ready`，检查 PostgreSQL 和 Redis
- API 根入口：`GET /api/v1/`
- OpenAPI：`GET /api/v1/openapi.json`
- Swagger UI：`GET /api/v1/docs`

生成并检查 API 契约：

```bash
pnpm api-client:generate
pnpm contracts:check
```

执行工程检查：

```bash
pnpm verify
```

也可以分别执行：

```bash
pnpm lint
pnpm typecheck
pnpm test:web
pnpm build:web
cd apps/erp-server && uv run ruff check .
cd apps/erp-server && uv run ruff format --check .
cd apps/erp-server && uv run python manage.py check
cd apps/erp-server && uv run python manage.py makemigrations --check --dry-run
cd apps/erp-server && uv run pytest
pnpm test:e2e
pnpm test:e2e:project
pnpm test:e2e:sync
```

日常前端开发可运行 `pnpm test:web:changed`，只验证未提交改动影响到的测试；
提交、合并及 CI 仍运行 `pnpm test:web` 全量回归。
后端全量约 1 万项，串行需数小时（迁移图测试每项 3–10 分钟）；CI 分两次并行执行：
先 `uv run pytest -n 8 --dist loadfile --db-tests non-transactional -rfE`，
再 `uv run pytest -n 8 --dist loadfile --db-tests transactional -rfE`。事务型测试结束时会清空整库，
删掉数据迁移写入的种子数据，所以不能和普通测试混在同一个 worker 里（见 `apps/erp-server/conftest.py`）。
每个 worker 使用独立的 `test_mmos_*_gwN` 测试库、独立的 Redis 库（8–15）和媒体目录，最多 8 个 worker。
本地全量回归可使用同样的两条命令；不加 `--db-tests` 的串行运行保持原有顺序。
8 个 worker 同时清库会超出 PostgreSQL 默认的锁表容量（报 `out of shared memory`），CI 的
PostgreSQL 以 `max_locks_per_transaction=1024` 启动；本地并行运行的测试库也需要同样的设置。
`pnpm test:web:profile` 执行全量测试并生成 `scratch/test-results/frontend.json` 耗时报告。
测试环境固定使用 jsdom 30.1.0，Node 补丁版本同步固定为 22.22.2，详见
[前端测试与性能说明](docs/runbooks/frontend-testing.md)。
后端可用 `pnpm test:gate` 规划文件级均衡分片并检查固定版本；工具不执行分片，
历史耗时仅作估算，详见[后端测试耗时规划](docs/runbooks/test-gate.md)。
`pnpm test:backend` 使用专用临时 PostgreSQL/Redis 服务执行完整后端回归，默认两个隔离分片；
`pnpm verify:backend` 和 CI 串行入口也增加相同环境预检。并行入口支持 `--jobs 1..4`、精确 `--file` 专项和
`--junit-history` 历史耗时均衡；专项结果不会标记为全量通过。需先启动 Docker 并准备
`postgres:18-alpine`、`redis:8-alpine` 镜像，工具不会启动引擎、拉取镜像或使用业务库。
pnpm 会按 `pnpm-workspace.yaml` 自动准备并使用该 Node 运行仓库脚本；首次使用需联网。

## 工程边界

- Django 和 PostgreSQL 是业务事实与状态的唯一权威源。
- `assistant` 只能通过各领域模块公开服务查询或执行动作，不得绕过权限、数据范围、审批和审计直接修改其他模块数据。
- `approval` 只拥有固定审批实例、任务、动作和流转记录；领域状态由领域服务更新。
- Redis 只用于缓存、锁、限流和 Celery，不作为业务权威源。
- 外部副作用在数据库事务提交后投递 Celery；任务必须有幂等键、有限重试和失败记录。
- 浏览器使用 Django Session，长期凭据不得写入 `localStorage`。
- 业务字段未确认前，不创建猜测性的 Model、Migration、状态和审批节点。
- 本地未启用 TOS 时使用文件系统；业务附件使用私有 TOS Bucket，下载及预览经过实时业务授权。文件记录保留实际存储位置，切换默认后端不会改写已登记文件的读取位置。
- 图片与 PDF 使用统一站内预览。PDF.js 6.5.438 按需加载，以本地打包的 Worker、字体、CMap 和解码资源渲染 PDF；单文件预览上限为 20 MiB。Office 文件提供下载入口。设计与授权边界见[附件预览决策](docs/adr/controlled-file-preview.md)。
- Web 与文件处理任务使用同一份私有 `TOS_CONFIG_FILE`；凭据不入库、不进 Git。历史文件须先盘点核验并登记本地位置，再复制到 TOS、逐项核对完整哈希；本地原件保留，外部文档链接仍只保存 URL。迁移及切换步骤见[文件存储操作手册](docs/runbooks/tos-storage.md)。

领域范围见 [docs/domain/README.md](docs/domain/README.md)，架构决策见 [docs/adr/README.md](docs/adr/README.md)。

## MMOS 复用落地

管理端已接入公共布局、主题、列表/详情容器、六类页面状态、飞书登录页、会话管理和安全审计。
Django 已接入 state/PKCE、工号授权匹配、身份绑定、Session/CSRF 和安全事件。
默认未配置飞书时显示“飞书登录暂未开放”，不会提供模拟登录或本地密码绕过。

员工无需注册 ERP 密码。结构化目录流程先预览、明确映射及逐项确认，再经领域服务导入人员；不自动开通账号。账号通过独立人员选择、预览和确认，由 IAM 维护登录授权、飞书身份与人员关联；存在冲突或被停用的账号不会自动恢复。部署默认关闭导入和独立账号；本地环境已完成原库升级、权限切换并开启这两个受控入口，不等于已经确认全量目录导入。
LoginGrant 仍是登录技术授权记录，不等于人员主库；
组织/HR 的粒度读取、维护及公司任职资格已部署到本地原库；公司/任职回填及细粒度权限切换已完成。目录首次业务导入和数据权威切换仍需真实差异确认。发布状态、初始化命令及验收边界见[本地飞书入口启用记录](docs/runbooks/feishu-local-activation-2026-10-13.md)。自动离职同步、完整薪资数据权限尚未完成。

飞书审批回调当前已在 Nginx 和 Django 双层隔离：统一返回 503，不解析事件、不回显 challenge、不写入收件箱。
已接通内部 v1 验签/解密、可信 Inbox、持久化去重、有限重试、当前详情读取及 HR 生效服务，并提供显式审批部门/职位选项映射。离职截止为最后工作日次日北京时间零点，Session/SSO 检查不等待 Worker；截止后的反审只进入人工补偿，不自动恢复访问。`FEISHU_APPROVAL_PROCESSING_ENABLED` 仍关闭，真实事件接入未验收。HTTP 接收若将来启用，公网地址和 `FEISHU_EVENT_ENCRYPT_KEY`、`FEISHU_EVENT_VERIFICATION_TOKEN` 必须与平台配置一致；填写密钥或开启 Worker 均不会打开 HTTP 隔离入口。真实读取与未完成事项见[升级说明第 29 节](docs/runbooks/organization-personnel-upgrade.md#29-审批持久化生效与真实读取2026-10-13隔离开发)。

本地审批事件选择官方 SDK 长连接，不需要公网回调，也不改变 SSO OAuth 回调。新增独立 `listen_feishu_approvals` 命令及 `feishu-events` Compose profile；`FEISHU_APPROVAL_WEBSOCKET_ENABLED` 默认关闭。首批事件固定为仅观察的 `OBSERVED`，不会投递人事任务，即使开启处理开关也不自动释放历史观察事件。新增迁移须经备份升级后才能在原库启动，本批代码验证不代表运行环境已升级或真实事件已接入。预检、启停、平台配置与验收边界见[长连接接收手册](docs/runbooks/feishu-approval-websocket.md)。
2026-09-17 已在保留原数据库和数据卷的前提下应用 7 个模型归属迁移并恢复服务，详见
[`docs/runbooks/model-ownership-upgrade.md`](docs/runbooks/model-ownership-upgrade.md)。审批同步暂停不影响飞书登录路由。

项目、财务、人事飞书应用现已独立配置，SSO 与目录仍保留原应用；本地人事审批已切至新人事应用的仅观察长连接。消息发送适配器不等于业务通知已接通，切换记录与验收边界见[飞书分板块应用接入](docs/runbooks/feishu-business-apps.md)。

详见 [飞书 SSO 运维与联调](docs/runbooks/feishu-sso.md) 和
[MMOS 复用边界 ADR](docs/adr/0005-mmos-reuse-and-feishu-sso.md)。

所有上述命令默认从仓库根目录执行。PowerShell 首次准备环境使用
`Copy-Item .env.example .env`；依赖同步用 `uv sync --project apps/erp-server --locked --dev`。
Compose 读取根 `.env`，直接运行 Django 则需要在终端/IDE 注入环境变量。
局域网 HTTP 开发联调需显式设置 `FEISHU_DEV_HTTP_CALLBACK_HOSTS`、对应的 Django
访问白名单和飞书回调地址；所有电脑使用相同内网入口发起登录，详见
[局域网 SSO 配置](docs/runbooks/feishu-sso.md#局域网-http-开发联调)。生产环境不启用此 HTTP 回调例外。
本地热加载后端使用以下命令启动或更新：

```powershell
docker compose --env-file .env -f deploy/compose/compose.yaml -f deploy/compose/compose.dev.yaml up -d erp-server celery-worker celery-beat
```

开发后端启动时先执行 `migrate --noinput`，迁移成功后再启动 HTTP 服务。
新增模型字段或 Migration 后需重新执行上述命令；代码热加载不会自动应用数据库迁移。
已有业务数据先备份，迁移失败时检查日志，不得通过清空数据卷解决。
数据库和用户的 `enterprise_erp` 名称为兼容现有部署而有意保留，不代表当前产品名称。
运行后端测试前启动 PostgreSQL 18；Pytest 创建 `test_mmos_granular_<连接库名 SHA256 前20位>` 独立测试库，
不要将测试连接指向生产。Playwright 默认自动启动 Django:18080 与 Vite:4173；
设置 `E2E_BASE_URL` 时使用已有部署，不另启动进程。

`pnpm test:e2e:project` 是独立的本地业务验收：连接本机 PostgreSQL 18 的维护库 `postgres`，创建随机命名的 `erp_e2e_<UUID>` 空库，完整迁移并离线构造合成 SSO 身份、数据库 Session 和角色；启动独立随机端口的 Django/Vite（拒绝占用 4175），通过真实页面表单读写 ERP。不会迁移 `POSTGRES_DB` 指向的原库，也不调用真实飞书/TOS。需要数据库账号具备建库/删库权限；连接参数取 `POSTGRES_USER/PASSWORD/HOST/PORT`，默认与本地开发配置一致。组织重构合并验收已适配公司/主任职夹具及权限目录，分别通过 LEGACY 13 项、GRANULAR 22 项；细粒度模式仍执行真实签名权限转换，不为待实现的同步操作隐式授权。验收记录见[远端合并验收](docs/runbooks/organization-sync-merge-2026-10-13.md)。

`pnpm test:e2e:sync` 使用 Pytest-owned 随机 PostgreSQL、随机 Django/Vite 端口和 Playwright 验收统一同步中心。差异预览→确认业务导入→ERP 权威切换→独立账号确认通过真实 ERP HTTP；只在外部飞书 HTTP、缓存和队列边界使用测试替身，不代表真实飞书/Redis/Celery Worker 验收。需要本地 PostgreSQL 18 和已安装 Chromium。配置路径可通过 `--env-file <本地路径>` 指定，详情见[同步升级说明](docs/runbooks/organization-personnel-upgrade.md#27-统一飞书同步中心2026-10-12隔离开发)。

专项命令拒绝 `E2E_BASE_URL` 和非本机数据库地址；现网 Smoke 与本地业务验收应分别运行。会话只存放在忽略的 `.tmp/erp_e2e_<UUID>/sessions.json`，不记录 trace；结束后清理本次创建的精确数据库和会话文件。强制结束后的核查、截图位置与清理方法见[操作手册](docs/runbooks/project-management-v1.md#真实浏览器验收)。合成身份验收不代表真实 OAuth 授权或原库已部署。

## 权限管理基础功能

人事审批自动生效提供独立的默认关闭策略、首次启用起点、官方 API 核验、到期复核及受限执行授权；只处理启用后新发起的转正、调岗和离职。旧观察记录不自动执行。代码能力与运行环境启用状态分别验收，配置、专用进程及回退见[人事审批自动生效手册](docs/runbooks/hr-approval-execution.md)。

组织和主任职维护完成后，权限管理第一阶段提供角色、组织/职位/人员绑定、人员例外、影响预览与查询解释。新配置与当前业务鉴权分开，业务模块接入状态明确展示；本阶段不切换旧权限或自动开通登录。详见[权限管理操作说明](docs/runbooks/permission-management-v1.md)。


### 隔离开发环境的 CSRF Cookie

前端默认读取 `erp_csrftoken`。如果隔离后端自定义了 `CSRF_COOKIE_NAME`，在
`apps/web-admin/.env.development.local` 中设置同名的 `VITE_CSRF_COOKIE_NAME`，例如
`VITE_CSRF_COOKIE_NAME=mmos_isolated_csrftoken`。配置应与该前端代理的后端一致，修改后让 Vite 重载并刷新页面。
该文件由 Git 忽略且只用于开发模式；不要把隔离名称写入生产构建共用的 `.env.local`。
设置后仅读取指定 Cookie，不会回退到其他环境的令牌；Session Cookie 和 CSRF 校验仍保持隔离。

### 提交前静态检查

运行 `pnpm verify:static`，统一检查前端 ESLint、后端及工具/E2E Python 脚本的 Ruff
lint 和格式；本地与 CI 使用同一检查入口。检查工具改动另运行 `pnpm verify:test-tools`。
范围及结果报告要求见 [测试门禁说明](docs/runbooks/test-gate.md#提交前静态检查与-ci-一致性)。

### MMOS CLI

独立客户端 [mmos-cli](https://github.com/muchenai/mmos-cli) 提供员工授权的经营查询及普通项目草稿、修改与提交。从 0.2.1 起，`mmos-cli auth login` 默认申请当前版本全部已开放的 CLI 操作，含写入与敏感读取。网页确认后，实际操作和数据范围随账号实时权限变化。用 `--scopes all:read` 限制为普通只读，或用 `--scopes project:read` 仅申请项目查询。文件通过流式 multipart 上传，结果未知时凭原键查询专用回执。本人 CLI 新上传文件就绪满 24 小时且无业务引用后进入候选，经 `/cli/files` 的当前 Session 明确确认，再由后台清理并保留状态与审计记录。凭据和命令入口由现有 IAM/Assistant 模块承载，支持 Windows DPAPI。当前完成本地专项验证，尚未部署，人工验收延后。安装、部署配置和隔离联调见 [CLI 使用手册](docs/runbooks/mmos-cli.md)。

## 组织管理本地初代

部门排序、备注、经理账号、岗位部门和有效期、带保护的删除、部门初始化及停用权限处理的过程记录，见[组织管理开发记录](docs/runbooks/mmos-12-initial.md)。新增组织迁移0014至0017、HR0021（可空地点引用，不回填旧文字）；升级前在配置好连接的后端环境运行 `python manage.py check_organization_foundation` 和 `python manage.py audit_organization_stop_policy`，核对重名、旧岗位与旧停用资料，再完整执行迁移。真实SSO、来源映射和人员地点关联仍待接入验收。

### 客户项目编号前缀

新建客户时必须手动填写项目编号前缀：1–16 位 ASCII 英文字母或数字，去除首尾空格后统一转为大写；前缀全局唯一，大小写不同也不能复用。创建后只读，客户更新接口不接受该字段。客户编码仍自动生成；项目编号继续按客户前缀、北京时间日期与流水号生成。历史客户前缀和已有项目编号不重写，历史缺失前缀需单独核对后处理。

管理端统一使用 Ant Design；旧 HiUI 接入已移除。

创建需求保留单步校验，页面已改用 Ant Design；历史改造见[交付说明](docs/superpowers/specs/2026-11-12-requirement-single-create-hiui.md)。部署前须应用 annotation.0127 迁移。


### 飞书候选人来源预检

将 `FEISHU_ONBOARDING_CANDIDATE_SOURCE` 配置为 JSON 对象，包含确认过的 `tenant_key`、`base_id`、`table_id`、`view_id` 及 `fields`。其中 `fields` 按 `recruitment_number`、`arrival_date`、`role`、`first_day_status` 映射到飞书字段 ID。使用已有 HR 飞书应用读取。

在 ERP 环境执行 `python manage.py check_onboarding_candidate_source`，输出北京时间当天的读取、分流和编号异常数量。预检只读取配置视图，不创建或修改候选人；视图内重复计数仅用于核对本批。

### 飞书人员主库来源预检

将 `FEISHU_PERSONNEL_SOURCE` 配置为 JSON 对象，包含已核对的 `tenant_key`、`base_id`、`table_id`、`view_id`、`anchor_fields` 及 108 项 `fields`。`anchor_fields` 固定人员编号、招聘编号、人员阶段、在职状态、人员出勤状态同步、企业飞书账号、个人飞书账号和身份证号的字段 ID；`fields` 使用实时字段名作为键、字段 ID 作为值。系统会用 HR 飞书应用校验租户、字段类型、锚点唯一性、108 项字段名与 ID 的对应关系，再读取视图的首批记录检查稳定 `record_id`。

在 ERP 环境执行 `python manage.py check_personnel_source`。命令只输出字段数量、映射数量和首批记录数量，不写入人员、任职或登录身份。人员详情的“飞书来源”页签读取 `PersonDetail.feishu_source`，点击“刷新飞书来源”后按员工编号读取单条来源记录，保存最近一次成功快照和失败原因；失败时保留最近一次成功值。身份证、联系方式、附件、银行和薪资字段继续按现有人员、资料、银行及薪资权限脱敏。

使用 Docker Compose 时需通过根目录 `.env` 提供 `FEISHU_PERSONNEL_SOURCE`，`deploy/compose/compose.yaml` 已将该变量传入 ERP、Celery worker 和 beat。直接在宿主机运行管理命令时，要先把同一环境文件注入进程。

需要核对单条来源时执行 `python manage.py read_personnel_record <员工编号>`。自动编号字段会按飞书规则去掉固定前缀后查询，命令只输出源记录标识、映射字段数和本条实际返回的非空字段数，不回显个人资料。

### 飞书个人出勤真实读取

将 `FEISHU_PERSONAL_ATTENDANCE` 配置为 JSON 对象，例如 `{"enabled":true,"employee_type":"employee_id"}`。系统使用 HR 飞书应用调用官方考勤接口 `attendance/v1/user_tasks/query` 和 `attendance/v1/user_stats_datas/query`，每日打卡结果与月度统计分别保存为可追溯读取版本。人员定位只接受已核实的 `FeishuPersonMapping`，且员工编号快照必须与 MMOS 人员一致。

人员详情“出勤记录”页的刷新按钮调用 `POST /api/v1/hr/people/{person_id}/attendance/sync?month=YYYY-MM`。读取失败会保存失败版本并保留最近一次成功数据。HR 应用需要开通考勤数据读取权限，并在考勤管理后台将测试员工纳入应用可读数据范围。若月度统计字段不是默认的“出勤时长/实际出勤时长/考勤时长/工作时长”，可在该 JSON 中增加 `duration_codes` 或 `duration_titles`。

### 飞书招聘 Offer 与入职资料表

`HR_ONBOARDING_ENABLED=true` 开放候选人、入职及人员合同工作流，仍按 IAM 角色和范围授权。

`HR_CONTRACT_RENEWALS_ENABLED=true` 开启续签本地到期提醒任务。该任务只生成可审计的本地提醒事实，真实飞书通知和合同签署仍需单独配置并验证。

#### 正式候选同步与员工编号

正式读取使用 HR 飞书应用和服务端配置 `FEISHU_CANDIDATE_SYNC_SOURCE`。这份 JSON 包含
`tenant_key`、`base_id`、`table_id`、整数 `mapping_version`、已确认的非兼职岗位 `internal_roles`
及字段 ID 映射 `fields`。字段键为 `name`、`recruitment_number`、`arrival_date`、`role`、
`work_location`、`project`、`recruiter`、`department`、`first_day_status` 和 `second_day_status`。
仅确认候选本人旧号字段时配置 `legacy_employee_no`。可选的 `scope_map.projects` 和
`scope_map.departments` 使用经核验的源选项值与 MMOS 对象 ID。未确认的归属由人事核对。

常规新增与已知记录刷新各按 30 分钟调度。补采支持姓名、完整报到日期区间或两者交集。候选人库中的
「同步任务」展示已受理、分页进度、逐条结果、最近完整读取和受权重试。查看、同步、补采、重试分别
使用 `integration.view_candidate_sync`、`integration.sync_candidates`、`integration.supplement_candidates`
和 `integration.retry_candidate_sync`。这些权限需显式授权。

完整招聘编号范围经来源负责人确认后，可配置 `number_scope`，其中 `reference` 记录已批准范围，
`offers` 表项包含 `base_id`、`table_id`、`field_id`。在候选表和这些 Offer 表按编号定向查询，
分页和范围核验齐备后才关联资料。来源或映射变化后重新读取。正式招聘编号由来源端纠正。

核对人员主库、办理中、淘汰、放弃、离职和历史台账的编号占用及可靠的来源归属。使用
`python manage.py initialize_candidate_numbers <inventory.json> --reference <核验记录>` 预检。
文件为 `employee_no` 项数组，可信同人关系可附 `source_key` 和已有 `person_id`。重复的不同身份、
异常格式或冲突先核对。确认完整且无冲突后在授权的切换窗口使用 `--apply`，保留快照哈希并续接最高号。
初始化也纳入 MMOS 现有人员和已绑定企业账号的办理记录。

`FEISHU_CANDIDATE_SYNC_ENABLED` 默认关闭。停同步时关闭此开关并按部署流程更新 API、worker 和 beat，
检查在途批次。已保存候选、有效培训、资料绑定、任务回执及占号仍用于查询与续办。真实账号创建、
正式建档、签署及出勤由对应流程另行衔接。
本地样例补录、模拟账号和模拟签署额外受 `HR_ONBOARDING_SIMULATION_ENABLED` 限制，仅本地设置和测试设置启用。

真实法大大 FASC 5.1 UAT Provider、模板 payload、局域网轮询和 PDF 归档配置见
[法大大 UAT 联调运行手册](docs/runbooks/fadada-uat.md)。Provider 默认关闭，应用在法大大后台上线且模板参与方、控件 ID 完成核对后才配置
`FADADA_ONBOARDING_PROVIDER_FACTORY`。

使用 HR 飞书应用对指定招聘视图执行只读同步。环境变量 `FEISHU_ONBOARDING_OFFER_SOURCE` 填写 JSON 对象，字段包括 `tenant_key`、`base_id`、`table_id`、`view_id`、`recruitment_number_field_id` 和 `issuer_employee_no_field_id`。使用已确认的招聘视图，视图仅纳入可发放资料链接的 Offer。两个字段均使用文本类型，保留编号前导零。发放人按允许租户内预开通的飞书员工编号识别。HR 应用须能读取该视图及核验所属租户。

部署后先在 ERP 容器内运行只读预检。预检只输出记录数和无法解析发放人的数量。

```sh
docker compose -f deploy/compose/compose.yaml exec erp-server python manage.py sync_onboarding_offer_sources --check-only
```

预检通过后去掉 `--check-only` 可执行首次同步。只要已配置来源并启动 Celery Beat 和工作进程，系统每 30 分钟检查一次来源。拉取或租户校验失败时保留上次成功数据。完整读取后，已移出来源视图的 Offer 停止发放，未提交的旧链接失效，已提交资料保留。

在 IAM 分别授予「发放Offer入职资料链接」和「核对已提交的入职资料」。前者只可对自己负责的来源发放链接。后者可进入入职资料表的「已提交资料」，查阅关联异常、资料详情，并在可信来源修正后重新核对关联。`ONBOARDING_MATERIALS_ENABLED=true` 可用于暂不读取外部来源时继续查阅已保存的资料。


### 法大大任务结果不明后的续办

入职合同的首次请求结果不明时，以原请求编号核对。如果法大大已生成任务，请使用「核对已有签署任务」关联原任务。如果正式应用能确认请求已经终结且没有生成任务，签署集成的 `FADADA_ONBOARDING_PROVIDER_FACTORY` 实现可提供 `confirm_non_creation(reference)`，返回 `DirectContractNonCreationEvidence`。证据须绑定原请求和人员，并带有可核对的事件编号及确认时间。普通查询空结果、暂时找不到任务、超时及缺失凭据均应返回未确认。

授权人事可在入职合同详情使用「核验未创建并续办」。系统保存核验依据，并在重新核对签署条件后，使用新的请求编号续办同一份合同。实际供应方证据来源及返回语义须在公司法大大应用联调时确认。

### 兼职结算运行配置

身份保护与历史扫描配置见 [运行手册](docs/runbooks/part-time-settlement.md)。API 与 worker 使用相同的 `PART_TIME_IDENTITY_ENCRYPTION_KEYS`、`PART_TIME_IDENTITY_ACTIVE_KEY`、`PART_TIME_IDENTITY_LOOKUP_KEY` 和 `FEISHU_PROJECT_PAYMENT_HISTORY_SCOPE`。可选 JSON 配置使用 `{}`。自动历史扫描只有在明确配置启用及间隔后运行。
