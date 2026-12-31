# MMOS

供公司内部使用的经营管理 ERP。当前采用 React 管理端、Django 模块化单体、PostgreSQL、Redis、Celery 和 Docker Compose，以清晰的模块职责、数据正确性、权限和审计支撑独立开发与多人协作。

本文描述代码提供的能力、入口和约束，内容已按 2026-12-31 的 `main`（`9fab9ce9`）核对。代码具备某项能力，不代表某个环境已部署、已开启开关或已完成迁移。环境状态按对应运行手册和 [版本核对](docs/runbooks/system-runtime-status.md#版本核对) 确认。

## 开发规范

先按 [变更与交付清单](docs/standards/common/change-delivery.md) 确认工作区、授权和验证范围。从 [开发规范索引](docs/standards/README.md) 查阅 [前端工程](docs/standards/frontend/development.md)、[UI 与交互](docs/standards/frontend/ui-standards.md)、[后端开发](docs/standards/backend/development.md) 和 [数据库开发](docs/standards/database/development.md)。涉及数据变更时先核对 [迁移与恢复](docs/standards/database/migration.md)。提测前使用各端清单和 [跨端验收清单](docs/standards/common/integration-checklist.md)。

## 当前功能

管理端菜单按账号的实际权限逐项显示，没有授权的入口不出现。下表按菜单列出页面，办理细节见对应手册。

| 菜单 | 页面 | 手册 |
| --- | --- | --- |
| 工作台 | 经营工作台：周经营记录、来源维护和版本化重算，财务首页是其中一个页签。顶栏提供待办中心和通知铃铛 | [经营工作台](docs/runbooks/operating-workbench.md)、[统一通知](docs/superpowers/specs/2026-11-04-unified-notifications.md) |
| 项目中心 | 需求列表、项目主库；项目管理下的立项申请、试标管理、报价管理、产出出勤、验收管理、开票安排和在项人员；可用人员；项目配置 | [项目 V1](docs/runbooks/project-management-v1.md)、[流程 rev7](docs/runbooks/project-flow-rev7-rollout.md)、[PM 月度出勤](docs/runbooks/attendance-pm-month.md)、[PMO 开票申请](docs/runbooks/pmo-billing-applications.md)、[人员调配](docs/runbooks/personnel-scheduling.md)、[自动建群](docs/runbooks/project-groups.md) |
| 客户管理 | 顶级入口，只有汇总查看权限时显示为客户台账。维护客户、公司主体、联系人和开票资料 | [客户台账详情](docs/runbooks/customer-ledger-details.md) |
| 招聘 | 招聘提报 | — |
| 人事管理 | 候选人库；人事变动下的入职清单、入职资料表和续签管理；人员合同管理（员工合同、合同模板与派发、证明开具、学校材料）；人员主库；外部人员库；人事审批；飞书同步中心 | [人事管理](docs/runbooks/hr-management.md)、[升级与续签](docs/runbooks/hr-upgrade-and-renewals.md)、[人事审批目录](docs/runbooks/hr-approval-pages.md)、[新人培训与候选同步](docs/runbooks/training-214.md) |
| 薪资管理 | 公司发薪主体、个人薪资档案、月薪试算、月薪核对归档、发薪备资预估、项目利润提成、公积金与责任险、每月工资条、补贴与稳岗、月度考勤核对、社保五险管理、提成与保底 | [月薪试算](docs/runbooks/payroll-monthly-trial.md)、[归档与更正](docs/runbooks/payroll-monthly-close.md)、[工资条](docs/runbooks/payroll-payslips.md)、[报税准备](docs/runbooks/payroll-tax-filings.md)、[备资预估](docs/runbooks/payroll-funding.md) |
| 财务 | 资金下的日记账和银行账户；开票与回款；审批与付款（项目付款、费用报销、对公付款、借款）；公司合同；岗位成本 | [日记账与回款](docs/runbooks/finance-cash-1030.md)、[银行账户与流水](docs/runbooks/bank-accounts-and-statements.md)、[财务审批](docs/runbooks/finance-approval-readiness.md)、[岗位成本](docs/runbooks/position-cost-versions.md) |
| 组织管理 | 组织与职位维护（公司、部门、职位、工作地点）、公司工作日历 | [组织与任职](docs/runbooks/organization-assignment-v1.md)、[工作地点](docs/runbooks/mmos-12-initial.md)、[工作日历](docs/runbooks/company-holiday-calendar.md) |
| 账号与系统 | 我的账号（含 CLI 委托和 CLI 文件清理）、运行状态、安全审计、权限管理 | [运行状态](docs/runbooks/system-runtime-status.md)、[权限管理](docs/runbooks/permission-management-v1.md)、[CLI](docs/runbooks/mmos-cli.md) |

办理与升级要点：

- 出勤提报统一使用 PM 月度出勤。新安装无需设置出勤模式；已有按项目提报数据的环境，升级前须先迁入有效记录并归档旧单。
- 项目签单由 PMO 独立维护，立项后可提前填写或后补，不阻塞报价与启动，见 [项目签单手册](docs/runbooks/project-signing-pmo.md)。
- 创建需求保留单步校验，部署前须应用 `annotation.0127` 迁移，历史改造见 [交付说明](docs/superpowers/specs/2026-11-12-requirement-single-create-hiui.md)。
- 通知铃铛统一展示项目动态、历史产出通知及产出同步、经营计算、近期岗位成本和后台运行异常，待办不再承载通知。原有已读记录与权限保留，已读和问题恢复相互独立。异常检测需应用提醒中心迁移并启用独立观察进程，见 [提醒中心设计](docs/superpowers/specs/2026-11-04-reminder-center.md) 和 [任务服务手册](docs/runbooks/project-jobs-docker.md#独立提醒观察进程)。
- 运行状态页汇总版本、组件心跳和项目/出勤任务摘要，使用独立权限，不提供重启或重试操作。
- 财务审批对四类飞书审批做只读归集，附件经受控下载。自动化通过不代表真实飞书订阅和审批链路已验收。
- 薪资把试算、财务确认代扣、飞书终审、ERP 锁账和实际发薪作为不同事件办理，2026-12 以前的历史批次不迁算。报税准备只生成收入底表，税务系统返回的个税结果由财务导入核对，见 [个税结果核对](docs/runbooks/payroll-split-tax.md)。没有经核验的来源时，草稿显示缺数而非零。

明确不建设：银行代发、税务申报、社保公积金网厅或保险公司申报、财务凭证和完整财务系统。审批只做固定步骤，不建设 BPMN、流程设计器、复杂会签/或签和表达式引擎。

## 技术栈

| 层级 | 选型 |
| --- | --- |
| 管理端 | Node.js 22.22.2、pnpm 10.27.0、React 19.2、TypeScript 5.9、Vite 7.3.6、Ant Design 6、Apache ECharts 6.0.0（经营/现金图表）、PDF.js 6.5.438（站内预览） |
| 接口契约 | OpenAPI 快照、openapi-typescript 生成类型、openapi-fetch 请求客户端、CLI 命令清单 |
| ERP 后端 | Python 3.13、Django 5.2.17、Django Ninja 1.7、Django ORM |
| 数据与异步 | PostgreSQL 18、Redis 8、Celery 5.6 |
| 登录 | Django Session、HttpOnly Cookie、CSRF、飞书 OAuth/SSO |
| 文件 | 火山引擎 TOS，通过 Django Storage 访问 |
| 外部集成 | 飞书开放平台（lark-oapi 1.7.4）、法大大 FASC 5.1 电子签，均经 `integration` 模块适配 |
| 部署 | Gunicorn、Nginx、Docker Compose、单服务器 |
| 测试 | Pytest、pytest-django、Ruff、Vitest、Testing Library、Playwright |

管理端统一使用 Ant Design，旧 HiUI 接入已移除。图表依赖与边界见 [ECharts 决策记录](docs/adr/operating-workbench-charts.md)。

## 工程结构

```text
mmos/
├── apps/
│   ├── web-admin/              # React 管理端（app、pages、features、entities、shared）
│   └── erp-server/             # Django 业务权威服务和 Assistant 入口
├── packages/
│   ├── api-client/             # 由 OpenAPI 快照生成类型的请求客户端
│   ├── ui/                     # 公共布局、页面容器、表单、反馈、主题和站内预览
│   └── config/                 # 共享 TypeScript 配置
├── contracts/                  # OpenAPI 快照、CLI 命令清单，events 仅预留
├── tests/
│   ├── e2e/                    # Playwright 配置与隔离启动器
│   └── performance/            # 性能测试说明
├── deploy/
│   ├── compose/                # 主 Compose、开发覆盖、Nginx 与镜像构建
│   ├── project-jobs/           # 项目 Worker / Beat 与提醒观察容器
│   └── k8s/                    # 仅说明暂不使用 Kubernetes
├── scripts/                    # 静态检查、后端测试门禁和契约检查
├── patches/                    # pnpm 依赖补丁
└── docs/                       # ADR、领域、权限、数据库与运维资料
    └── standards/              # 前端、后端、数据库规范与跨端验收清单
```

Django 运行时只保留九个模块：

```text
apps/erp-server/src/modules/
├── iam/                        # 用户、Session、飞书身份、角色、权限、数据范围和 CLI 委托
├── organization/               # 公司、部门、岗位、工作地点和公司工作日历
├── hr/                         # 招聘提报、候选与培训、员工档案、合同与证明、入转调离和历史
├── annotation/                 # 项目、成员、产出出勤、验收交付，以及客户、报价、结算和资金
├── payroll/                    # 岗位成本、薪资档案、试算、核对归档、工资条和历史
├── approval/                   # 固定轻量审批
├── integration/                # 飞书、TOS、法大大和其他外部适配
├── audit/                      # 操作、敏感访问和导出审计
└── assistant/                  # 受权限约束的 Assistant/Agent 与 CLI 命令计划
```

模块结构与调用方向见 [模块入口](apps/erp-server/src/modules/README.md)，职责与不负责范围见 [领域说明](docs/domain/README.md)。领域状态由所属模块维护，其他模块只能通过其公开服务写入。

模型归属纠偏已将 44 个错放于 annotation 的模型迁入 HR、薪资、审批、集成、IAM 和审计，物理表名保持不变。annotation 的模型按主题拆在 `models/` 包内，例如 partners、projects、execution、quotations、settlement、cash_journal 和 legacy_finance。JSON 骨架仍只是存量结构，不能据表数量判断业务已完成。

已有数据库不能随意删除旧模型 ContentType 或重建表。迁移需同时移动权限标签、保留权限 ID，按 [模型归属升级手册](docs/runbooks/model-ownership-upgrade.md) 完成备份恢复验证和停写升级。

[主 Compose](deploy/compose/compose.yaml) 包含 postgres、redis、erp-server、celery-worker、只消费 `contract_signing` 队列的 celery-contract-worker、celery-beat 和 nginx。erp-server 启动时先执行迁移再启动 Gunicorn。飞书审批接收器只在显式启用 `feishu-events` 或 `finance-events` profile 时运行。

## 本地启动

前置条件：Node.js 22.22.2、pnpm 10.27.0、Python 3.13.13（由 uv 管理）、uv 0.11.14 和 Docker。

先看 [本地开发手册](docs/runbooks/local-development.md)。初次准备只在缺失时创建本地环境文件，按 [连接基线](docs/local-dev-db.md) 核对目标和启动方式。宿主开发只启动依赖容器，整栈启动会执行迁移。测试使用独占环境。部分部署保留 `enterprise_erp` 库名和用户名以兼容历史环境，不能据此推定本机连接。

健康检查和 API 入口：

- 存活检查：`GET /health/live`
- 就绪检查：`GET /health/ready`，检查 PostgreSQL 和 Redis
- API 根入口：`GET /api/v1/`
- OpenAPI：`GET /api/v1/openapi.json`
- Swagger UI：`GET /api/v1/docs`

### 选择验证入口

- 先查 [本地检查与命令范围](docs/standards/README.md#本地检查)。接口修改按 [契约流程](contracts/openapi/README.md) 同步快照、客户端与 CLI 清单。
- 前端按 [前端测试与性能说明](docs/runbooks/frontend-testing.md) 区分日常筛选、完整收集、交付构建与实页验收。pnpm 会按工作区配置准备 Node 运行时，首次可能需要联网。
- 后端测试先读 [隔离与预检](docs/runbooks/test-gate.md#隔离执行与环境预检)。即使只跑单例也不得直接复用开发缓存。CI 分开执行非事务与事务测试，避免事务清库影响其他样例，具体入口和限制见 [CI 手册](docs/runbooks/ci-pipeline.md)。
- `pnpm verify` 是本地组合检查，含后端和端到端测试，须先具备隔离环境。`Taskfile.yml` 的 `server:test` 未含隔离预检，`verify` 也未组合完整的静态、工具和端到端检查，不能替代 `pnpm verify`。

### 提交前静态检查

[静态检查与 CI 一致性](docs/runbooks/test-gate.md#提交前静态检查与-ci-一致性) 列出统一入口、工具改动的追加检查和报告范围。

### 端到端自动化

`pnpm test:e2e` 默认由 [Smoke 启动器](tests/e2e/run-smoke-e2e.py) 分配两个本机端口并通过 Playwright 启动服务。设置 `E2E_BASE_URL` 时复用已获授权的目标，不另起服务。测试配置里的固定端口是回退值。自动化和 [内置浏览器实页验收](AGENTS.md#浏览器验收约定2026-11-12) 分开记录。

`pnpm test:e2e:project` 是项目专项自动化，在独立临时 PostgreSQL 库上使用合成身份与 Session，需要专用的本机建库和删库权限。实际执行范围取决于 [项目配置](tests/e2e/playwright.project.config.ts) 的分区与模式。

`pnpm test:e2e:sync` 在隔离环境用 Playwright 自动化检查统一同步中心。差异预览→确认业务导入→ERP 权威切换→独立账号确认通过真实 ERP HTTP；只在外部飞书 HTTP、缓存和队列边界使用测试替身，不代表真实飞书/Redis/Celery Worker 验收。需要本地 PostgreSQL 18 和已安装 Chromium。配置路径可通过 `--env-file <本地路径>` 指定，详情见[同步升级说明](docs/runbooks/organization-personnel-upgrade.md#27-统一飞书同步中心2026-10-12隔离开发)。

项目与同步专项命令拒绝 `E2E_BASE_URL` 和非本机数据库地址；Smoke 与本地专项自动化应分别运行。会话只存放在忽略的 `.tmp/erp_e2e_<UUID>/sessions.json`，不记录 trace；结束后清理本次创建的精确数据库和会话文件。强制结束后的核查、截图位置与清理方法见[操作手册](docs/runbooks/project-management-v1.md#真实浏览器验收)。合成身份验收不代表真实 OAuth 授权或原库已部署。

`pnpm test:e2e:cli` 在隔离的本机 PostgreSQL 测试库上执行 CLI 与浏览器读写验收；`pnpm test:e2e:hr` 在 Pytest 管理的 PostgreSQL 和随机本机端口上验收人事页面展示。其他专项 Playwright 配置位于 `tests/e2e/playwright.*.config.ts`，CI 实际运行范围以 [CI 手册](docs/runbooks/ci-pipeline.md) 为准。

### 隔离开发环境的 CSRF Cookie

前端默认读取 `erp_csrftoken`。如果隔离后端自定义了 `CSRF_COOKIE_NAME`，在
`apps/web-admin/.env.development.local` 中设置同名的 `VITE_CSRF_COOKIE_NAME`，例如
`VITE_CSRF_COOKIE_NAME=mmos_isolated_csrftoken`。配置应与该前端代理的后端一致，修改后让 Vite 重载并刷新页面。
该文件由 Git 忽略且只用于开发模式；不要把隔离名称写入生产构建共用的 `.env.local`。
设置后仅读取指定 Cookie，不会回退到其他环境的令牌；Session Cookie 和 CSRF 校验仍保持隔离。

## 工程边界

- Django 和 PostgreSQL 是业务事实与状态的唯一权威源。
- `assistant` 只能通过各领域模块公开服务查询或执行动作，不得绕过权限、数据范围、审批和审计直接修改其他模块数据。
- 固定步骤的审批分派与业务授权分开，见 [ADR-0008](docs/adr/0008-configurable-project-approval.md)。
- Redis 只用于缓存、锁、限流和 Celery，不作为业务权威源。
- 提交触发的异步任务与受控文件的同步保存按 [后端开发规范](docs/standards/backend/development.md) 分别处理。
- 浏览器使用 Django Session，长期凭据不得写入 `localStorage`。
- 业务字段未确认前，不创建猜测性的 Model、Migration、状态和审批节点。
- 本地未启用 TOS 时使用文件系统；业务附件使用私有 TOS Bucket，下载及预览经过实时业务授权。文件记录保留实际存储位置，切换默认后端不会改写已登记文件的读取位置。
- 图片与 PDF 使用统一站内预览。PDF.js 6.5.438 按需加载，以本地打包的 Worker、字体、CMap 和解码资源渲染 PDF；单文件预览上限为 20 MiB。Office 文件提供下载入口。设计与授权边界见[附件预览决策](docs/adr/controlled-file-preview.md)。
- Web 与文件处理任务使用同一份私有 `TOS_CONFIG_FILE`；凭据不入库、不进 Git。历史文件须先盘点核验并登记本地位置，再复制到 TOS、逐项核对完整哈希；本地原件保留，外部文档链接仍只保存 URL。迁移及切换步骤见[文件存储操作手册](docs/runbooks/tos-storage.md)。

领域范围见 [docs/domain/README.md](docs/domain/README.md)，架构决策见 [docs/adr/README.md](docs/adr/README.md)。

## 登录与身份

管理端已接入公共布局、主题、列表/详情容器、六类页面状态、飞书登录页、会话管理和安全审计。
Django 已接入 state/PKCE、工号授权匹配、身份绑定、Session/CSRF 和安全事件。
默认未配置飞书时显示“飞书登录暂未开放”，不会提供模拟登录或本地密码绕过。

员工无需注册 ERP 密码。结构化目录流程先预览、明确映射及逐项确认，再经领域服务导入人员；不自动开通账号。账号通过独立人员选择、预览和确认，由 IAM 维护登录授权、飞书身份与人员关联；存在冲突或被停用的账号不会自动恢复。目录导入和独立账号入口由 `FEISHU_DIRECTORY_IMPORT_ENABLED`、`FEISHU_DIRECTORY_ACCOUNTS_ENABLED` 控制，默认关闭。

LoginGrant 仍是登录技术授权记录，不等于人员主库。目录首次业务导入和数据权威切换需真实差异确认，不得据目录缺失自动离职。薪资权限按入口逐项验证。早期启用过程、初始化命令及验收边界见[本地飞书入口启用记录](docs/runbooks/feishu-local-activation-2026-10-13.md)。

登录使用 `FEISHU_CLIENT_ID` 对应的应用。项目、财务、人事业务应用分别由 `FEISHU_PROJECT_APP_ID`、`FEISHU_FINANCE_APP_ID`、`FEISHU_HR_APP_ID` 配置，缺少业务凭据时不会借用其他应用。消息发送适配器不等于业务通知已接通，切换记录与验收边界见[飞书分板块应用接入](docs/runbooks/feishu-business-apps.md)。SSO 配置见 [飞书 SSO 运维与联调](docs/runbooks/feishu-sso.md) 和 [MMOS 复用边界 ADR](docs/adr/0005-mmos-reuse-and-feishu-sso.md)。

局域网 HTTP 开发联调需显式设置 `FEISHU_DEV_HTTP_CALLBACK_HOSTS`、对应的 Django
访问白名单和飞书回调地址；所有电脑使用相同内网入口发起登录，详见
[局域网 SSO 配置](docs/runbooks/feishu-sso.md#局域网-http-开发联调)。生产环境不启用此 HTTP 回调例外。

## 权限

全新安装跑完整迁移图后直接处于 GRANULAR 细粒度模式（`iam.0048_fresh_install_granular`），该迁移只切换没有任何用户、组权限、角色绑定和授权范围的空库。仍处于 LEGACY 且有授权数据的旧库，须按 [细粒度权限切换手册](docs/runbooks/granular-permission-cutover.md) 显式转换。新环境的 PMO 审核人策略用 `configure_pmo_policy` 配置，见 [权限说明](docs/permissions/README.md)。

实际范围按入口、角色、对象和字段核对，不从模块完成度推定授权。权限独立化提供客户分项操作、独立报价资格、经营来源与日记账分项操作、外部人员身份操作及经营金额查看权限。旧权限需要显式预览转换，不能仅部署新代码；项目本人/全部范围保持原规则。查看权限管理需 `iam.view_permission_management`，发布和修改仍仅限超级管理员。发布与回退步骤见[业务权限独立化运行手册](docs/runbooks/permission-refinements.md)。

组织和主任职维护完成后，权限管理第一阶段提供角色、组织/职位/人员绑定、人员例外、影响预览与查询解释。新配置与当前业务鉴权分开，业务模块接入状态明确展示；不切换旧权限，也不自动开通登录。详见[权限管理操作说明](docs/runbooks/permission-management-v1.md)。

人事审批自动生效提供独立的默认关闭策略、首次启用起点、官方 API 核验、到期复核及受限执行授权；只处理启用后新发起的转正、调岗和离职。旧观察记录不自动执行。代码能力与运行环境启用状态分别验收，配置、专用进程及回退见[人事审批自动生效手册](docs/runbooks/hr-approval-execution.md)。

## MMOS CLI

客户端在 [muchenai/mmos-cli](https://github.com/muchenai/mmos-cli) 独立构建和发布。本仓库维护服务端命令、授权页 `/cli/authorize`、委托管理 `/cli/devices`、文件清理 `/cli/files` 和 [命令清单](contracts/cli/manifest.json)。服务端配置、安装和跨仓联调见 [CLI 使用手册](docs/runbooks/mmos-cli.md)。

当前清单覆盖项目经营与财务、审批、组织与日历、职位成本与薪资、人事、文件与外部集成、权限与账号、安全审计 8 个业务域，共 977 条命令（950 条 `available`、27 条 `not_enabled`），其中读 515 条、写 462 条，独立 scope 306 个。数量随契约变化，以 `pnpm openapi:export` 生成的清单为准。命令复用 ERP 的身份、权限、数据范围、领域服务和审计，高风险操作须在网页另行确认命令计划。

从 0.2.1 起，`mmos-cli auth login` 默认申请当前版本全部已开放的 CLI 操作，含写入与敏感读取。网页确认后，实际操作和数据范围随账号实时权限变化。用 `--scopes all:read` 限制为普通只读，或用 `--scopes project:read` 仅申请项目查询。文件通过流式 multipart 上传，结果未知时凭原键查询专用回执。本人 CLI 新上传文件就绪满 24 小时且无业务引用后进入候选，经 `/cli/files` 的当前 Session 明确确认，再由后台清理并保留状态与审计记录。

## 飞书与外部集成配置

### 审批事件接收

仓内两份 Nginx 配置均拒绝飞书审批 HTTP 回调并返回 503。Django [接收入口](apps/erp-server/src/modules/integration/api.py) 会调用 [验签与入箱服务](apps/erp-server/src/modules/integration/use_cases/approval_inbox.py)，按验签结果和配置处理挑战、拒绝或持久化。核对网关、应用、可信收件箱与 HR 生效四个阶段。开启 Worker 不改变网关路由，收到事件也不表示人事状态已变更。已接受的离职计划在最后工作日次日北京时间零点截止访问，Session 和 SSO 检查不等待 Worker。已生效后的反审转人工补偿。部署与实际订阅另验，见 [人事审批手册](docs/runbooks/hr-approval-execution.md) 和 [早期升级记录](docs/runbooks/organization-personnel-upgrade.md#29-审批持久化生效与真实读取2026-10-13隔离开发)。

审批事件选择官方 SDK 长连接，不需要公网回调，也不改变 SSO OAuth 回调。人事审批使用 `listen_feishu_approvals` 命令及 `feishu-events` Compose profile；`FEISHU_APPROVAL_WEBSOCKET_ENABLED` 默认关闭。首批事件固定为仅观察的 `OBSERVED`，不会投递人事任务，即使开启处理开关也不自动释放历史观察事件。预检、启停、平台配置与验收边界见[长连接接收手册](docs/runbooks/feishu-approval-websocket.md)。财务审批使用 `listen_feishu_finance_approvals` 命令及 `finance-events` profile，普通 `up` 不会启动该接收器，见[财务审批接入手册](docs/runbooks/finance-approval-readiness.md)。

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

人员详情“出勤记录”页的刷新按钮调用 `POST /api/v1/hr/people/{person_id}/attendance/sync?month=YYYY-MM`。读取失败会保存失败版本并保留最近一次成功数据。HR 应用需要开通考勤数据读取权限，并在考勤管理后台将测试员工纳入应用可读数据范围。若月度统计字段不是默认的“出勤时长/实际出勤时长/考勤时长/工作时长”，可在该 JSON 中增加 `duration_codes` 或 `duration_titles`。自动读取与人事同步见[个人考勤手册](docs/runbooks/personal-attendance-sync.md)。

### 飞书招聘 Offer 与入职资料表

`HR_ONBOARDING_ENABLED=true` 开放候选人、入职及人员合同工作流，仍按 IAM 角色和范围授权。

`HR_CONTRACT_RENEWALS_ENABLED=true` 开启续签本地到期提醒任务。该任务只生成可审计的本地提醒事实，真实飞书通知和合同签署仍需单独配置并验证。

#### 正式候选同步与员工编号

正式读取使用 HR 飞书应用和服务端配置 `FEISHU_CANDIDATE_SYNC_SOURCE`。这份 JSON 包含
`tenant_key`、`base_id`、`table_id`、整数 `mapping_version`、已确认的非兼职岗位 `internal_roles`
及字段 ID 映射 `fields`。字段键为 `name`、`recruitment_number`、`arrival_date`、`role`、
`work_location`、`project`、`recruiter`、`department`、`first_day_status` 和 `second_day_status`。
仅确认候选本人旧号字段时配置 `legacy_employee_no`。可选的 `scope_map.projects` 和
`scope_map.departments` 使用经核验的源选项值与 MMOS 对象 ID。未确认的归属由人事核对。字段映射见[候选人库来源字段](docs/runbooks/candidate-sync-fields.md)。

同时开启 `HR_ONBOARDING_ENABLED` 和 `FEISHU_CANDIDATE_SYNC_ENABLED` 后，Beat 在北京时间每日零点按当天前后各 7 个日历日的报到日期建立同步任务，并每分钟执行一次恢复检查。手动同步使用所选完整区间，补采支持姓名、完整报到日期区间或两者交集，见[调度与恢复](docs/runbooks/training-214.md#调度与恢复)。候选人库中的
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

#### Offer 资料链接

使用 HR 飞书应用对指定招聘视图执行只读同步。环境变量 `FEISHU_ONBOARDING_OFFER_SOURCE` 填写 JSON 对象，字段包括 `tenant_key`、`base_id`、`table_id`、`view_id`、`recruitment_number_field_id` 和 `issuer_employee_no_field_id`。使用已确认的招聘视图，视图仅纳入可发放资料链接的 Offer。两个字段均使用文本类型，保留编号前导零。发放人按允许租户内预开通的飞书员工编号识别。HR 应用须能读取该视图及核验所属租户。

部署后先在 ERP 容器内运行只读预检。预检只输出记录数和无法解析发放人的数量。

```sh
docker compose -f deploy/compose/compose.yaml exec erp-server python manage.py sync_onboarding_offer_sources --check-only
```

预检通过后去掉 `--check-only` 可执行首次同步。只要已配置来源并启动 Celery Beat 和工作进程，系统每 30 分钟检查一次来源。拉取或租户校验失败时保留上次成功数据。完整读取后，已移出来源视图的 Offer 停止发放，未提交的旧链接失效，已提交资料保留。

在 IAM 分别授予「发放Offer入职资料链接」和「核对已提交的入职资料」。前者只可对自己负责的来源发放链接。后者可进入入职资料表的「已提交资料」，查阅关联异常、资料详情，并在可信来源修正后重新核对关联。`ONBOARDING_MATERIALS_ENABLED=true` 可用于暂不读取外部来源时继续查阅已保存的资料。

### 法大大签署

真实法大大 FASC 5.1 UAT Provider、模板 payload、局域网轮询和 PDF 归档配置见
[法大大 UAT 联调运行手册](docs/runbooks/fadada-uat.md)。Provider 默认关闭，应用在法大大后台上线且模板参与方、控件 ID 完成核对后才配置
`FADADA_ONBOARDING_PROVIDER_FACTORY`。

入职合同的首次请求结果不明时，以原请求编号核对。如果法大大已生成任务，请使用「核对已有签署任务」关联原任务。如果正式应用能确认请求已经终结且没有生成任务，签署集成的 `FADADA_ONBOARDING_PROVIDER_FACTORY` 实现可提供 `confirm_non_creation(reference)`，返回 `DirectContractNonCreationEvidence`。证据须绑定原请求和人员，并带有可核对的事件编号及确认时间。普通查询空结果、暂时找不到任务、超时及缺失凭据均应返回未确认。

授权人事可在入职合同详情使用「核验未创建并续办」。系统保存核验依据，并在重新核对签署条件后，使用新的请求编号续办同一份合同。实际供应方证据来源及返回语义须在公司法大大应用联调时确认。

### 兼职结算运行配置

身份保护与历史扫描配置见 [运行手册](docs/runbooks/part-time-settlement.md)。API 与 worker 使用相同的 `PART_TIME_IDENTITY_ENCRYPTION_KEYS`、`PART_TIME_IDENTITY_ACTIVE_KEY`、`PART_TIME_IDENTITY_LOOKUP_KEY` 和 `FEISHU_PROJECT_PAYMENT_HISTORY_SCOPE`。可选 JSON 配置使用 `{}`。自动历史扫描只有在明确配置启用及间隔后运行。

## 组织与客户数据规则

### 组织基础升级检查

部门排序、备注、经理账号、岗位部门和有效期、带保护的删除、部门初始化及停用权限处理的过程记录，见[组织管理开发记录](docs/runbooks/mmos-12-initial.md)。组织迁移 0014 至 0017 与 HR `0021_person_work_location_reference`（可空地点引用，不回填旧文字）升级前，在配置好连接的后端环境运行 `python manage.py check_organization_foundation` 和 `python manage.py audit_organization_stop_policy`，核对重名、旧岗位与旧停用资料，再完整执行迁移。入职记录可为已建档人员首次登记工作地点，获批的地点变更按审批证据写入。

### 客户项目编号前缀

新建客户时必须手动填写项目编号前缀：1–16 位 ASCII 英文字母或数字，去除首尾空格后统一转为大写；前缀全局唯一，大小写不同也不能复用。创建后只读，客户更新接口不接受该字段。客户编码仍自动生成；项目编号继续按客户前缀、北京时间日期与流水号生成。历史客户前缀和已有项目编号不重写，历史缺失前缀需单独核对后处理。

## 历史记录

- 2026-09-17：在保留原数据库和数据卷的前提下应用 7 个模型归属迁移并恢复服务，见[模型归属升级手册](docs/runbooks/model-ownership-upgrade.md)。审批同步暂停不影响飞书登录路由。
- 2026-10-13：组织重构合并验收适配公司/主任职夹具及权限目录，分别通过 LEGACY 13 项、GRANULAR 22 项；细粒度模式仍执行真实签名权限转换，不为待实现的同步操作隐式授权。见[远端合并验收](docs/runbooks/organization-sync-merge-2026-10-13.md)。
- 2026-11-10：合并更新日志见 [CHANGELOG](CHANGELOG.md)。
- 2026-11-13：CLI 首阶段 M0–M3 实施记录见 [CLI M3 使用与验收](docs/runbooks/mmos-cli-m3.md)。2026-10-15 设计基线的 Assistant 空壳调查及 2026-11-11 仅设计修订保留在 [CLI 设计文档](docs/superpowers/specs/2026-11-11-mmos-cli-design.md)。
- 2026-12-10：`@mmos/cli` `0.2.0` 按 Phase 0–6 接入 8 个业务域，当时为 682 条命令、215 个 scope、9 个只读快捷组合命令和 19 项内置技能，客户端凭据支持 Windows CurrentUser DPAPI、macOS Keychain 与 Linux Secret Service。2026-12-15 起客户端移至独立仓库发布。
