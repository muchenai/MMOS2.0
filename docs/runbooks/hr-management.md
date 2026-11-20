# 人事管理页面与审批接入

## 操作边界

人事审批按审批类型组织，审批详情可查看关联异动。人员主库的人员详情通过「人事变动」页签查询该人员的历史记录。飞书同步中心继续提供目录和账号同步功能。所有列表、详情、搜索及统计服从后端权限与数据范围。

飞书审批与 ERP 人事生效是两个独立状态。审批通过不代表 ERP 已完成异动；`OBSERVED` 表示仅观察留存。长连接观察记录不自动释放为可执行事件，HTTP 审批入口仍隔离，页面也不提供绕过开关的生效按钮。

## 人员与账号

人员主库是业务档案，LoginGrant 是访问授权，飞书身份及 UserPersonLink 是安全绑定。页面整理不删除这些后台模型或关联。

取消单独“身份关联”页面后，账号开通仍通过同步中心的独立预览和确认流程完成。目录导入不会自动开通账号，账号开通不自动授予人事、项目或其他业务权限；冲突必须明确核实，不能按姓名自动匹配。

档案启停与在职状态分别展示。任职维护保留现有影响预览、版本校验及权限约束，不能用页面删除替代安全验证。

新增人员详情只在 GRANULAR 且具有 `hr.view_people` 时开放整行点击和 Enter；关联任职、审批与异动仍分别检查权限交集。LEGACY 保留原人员列表、基础编辑、启停及任职维护，不提供新详情行点击、Enter 或 tabIndex；直接访问详情路径明确拒绝且不发送详情 GET。真实旧模式管理员可读取列表（200），新增详情 API 拒绝（403）。旧权限不能据此自动扩大为新增资料字段权限。

## 人事审批

只显示已接收到的审批实例。同一实例的多条事件合并为一条列表记录，详情保留时间线。缺少元数据时显示“详情未读取/未匹配”，不把发起人默认当作变更员工。

实例编号、目标员工和关键日期等只读展示信息不是 HR 执行证据，不能转为 ApprovalEvidence。只读摘要不能包含完整表单、离职原因、工资、手机号、证件号或认证凭据。

审批类型：转正申请、岗位变动申请、离职申请。飞书状态：审批中、已通过、已拒绝、已撤回、已删除。ERP状态显示真实回执/人事处理结果，不以飞书通过状态推断生效。

接收日期筛选按 Asia/Shanghai 自然日解释，结束日期包含当天。统计使用后端在同一权限及筛选范围内的全部可见实例，不统计当前分页的行数。

审批读取必须处于 GRANULAR 模式，同时具有 `integration.view_approval_events` 与 `hr.view_people`。两个动作的数据范围共同限制列表、计数、详情与关联；跨部门详情返回 404，缺动作权限返回 403。人事异动及任职历史还需 `hr.view_assignment_history`。本次升级不自动向管理员或用户授予这些权限。人员无法稳定匹配时显示“未匹配”；未匹配审批只在审批与人员全量范围交集下可见。

## 人事异动

只展示真实人事异动记录。仅观察审批不会生成“调岗完成”等虚构记录。已生效、待生效、取消、需补偿/人工核实等结果按实际记录展示；历史未采集的字段保持缺失提示，不从现在的人员信息伪造历史快照。

## 飞书同步中心

目录导入、账号开通、映射与配置分别组织，保留后端独立确认与开关。只读用户不能从页签绕过导入、开通或映射操作权限。飞书密钥不在页面中展示。

## 开发与部署

开发使用独立分支和测试库，前后端请求契约由 `pnpm api-client:generate` 生成。若新增展示投影表，只能使用新增 Django migration。运行中的主目录和原库不能在未备份及确认升级时直接切换。

真实回执显示、合成数据联通测试、真实 HR 生效验收分别报告，互不替代。

### 隔离验收命令

从本交付 worktree 运行；复测前必须启动专属 PostgreSQL 18 及所需测试 Redis，确认仅绑定 localhost 的专属端口。此前测试后曾停止容器，保留数据并不代表服务正在运行；本次最终修复复测重新启动同一 owned 容器。当前专属实例名为 `mmos-ws-test-20261013` / `mmos-ws-redis-test-20261013`，端口为 55434 / 56434。只在核对这两个实例归属及端口后启动，不切换原 ERP 或 4175 服务。

每个新 PowerShell 会话可加载本次忽略的临时环境脚本；它含测试凭据，不打印内容，不提交它：

```powershell
Set-Location 'D:/project/Intelligent Business Analysis Platform/.worktrees/hr-approval-ui'
. 'D:/project/Intelligent Business Analysis Platform/.worktrees/hr-approval-ui/.superpowers/sdd/2026-10-13-hr-approval-ui/test-env.ps1'
pnpm test:e2e:hr
pnpm test:e2e:sync
pnpm test:e2e:project --mode GRANULAR
pnpm test:e2e:project --mode GRANULAR retained-permissions.spec.ts
pnpm contracts:check
pnpm --filter @mmos/web-admin exec tsc --noEmit --module nodenext --target es2022 --moduleResolution nodenext --types node --skipLibCheck ../../tests/e2e/hr-specs/hr-display.spec.ts ../../tests/e2e/playwright.hr.config.ts ../../tests/e2e/sync-specs/directory-sync.spec.ts ../../tests/e2e/playwright.sync.config.ts
```

HR runner 在本地 PG18 验证主版本后生成随机基库名称，Pytest 仅创建 `test_mmos_granular_<20位hash>` 数据库并在退出时销毁。Vite 与 Django live_server 使用独立随机 127.0.0.1 端口，拒绝外部 `E2E_BASE_URL` 与原前端端口 4175。测试 Session 仅写私有临时 JSON，最终删除，关闭 trace/video，不新增生产测试登录接口。环境脚本选择专属 PG18 55434/Redis8 56434；缓存是进程内测试缓存，同步 Celery 使用 eager/memory，因此不代表分布式队列验收。

该临时脚本不是长期复测依赖。其他 checkout 应自行准备受限 ACL、未提交的专属 dotenv 文件，至少配置 `POSTGRES_HOST=127.0.0.1`、专属 `POSTGRES_PORT`、`POSTGRES_USER`、`POSTGRES_PASSWORD`、与正式库不同的 `POSTGRES_DB`、专属 `REDIS_URL`，以及非正式 `DJANGO_SECRET_KEY`。数据库角色须能连接专属实例的 `postgres` 库、创建并删除自己拥有的测试数据库（CREATEDB）；不得使用正式实例凭据。禁止配置 `E2E_BASE_URL`。不复制或输出正式密钥；业务身份与提供方内容由合成夹具建立。

HR runner 支持显式 `--env-file`，由 uv 在本地服务器版本和主机校验前加载；不存在的文件立即拒绝。同步 runner 也支持该参数。示例使用自行创建的私有文件路径（不包含密钥）：

```powershell
pnpm test:e2e:hr --env-file 'D:/private/mmos-owned-tests.env'
pnpm test:e2e:sync --env-file 'D:/private/mmos-owned-tests.env'
```

HR 数据全部是测试夹具：人员、任职历史、已存在异动与 OBSERVED 审批。浏览器请求真实 ERP HTTP、Django Session、权限/范围及 PostgreSQL；没有模拟 ERP 响应。外部飞书 token/审批资料 GET 使用 `httpx.MockTransport` 合成响应，同步通讯录外部边界也使用合成响应，不调用真实提供方或机器人写接口。通过数据库读取前后快照确认资料补读和页面查询没有修改人员、任职、异动，也没有生成 ApprovalEvidence。同步闭环的导入和账号开通只写测试库。

后端最终检查从同一已加载环境的会话执行：

```powershell
Set-Location 'D:/project/Intelligent Business Analysis Platform/.worktrees/hr-approval-ui/apps/erp-server'
uv run ruff check . ../../tests/e2e/run-hr-e2e.py ../../tests/e2e/run-project-e2e.py
uv run ruff format --check . ../../tests/e2e/run-hr-e2e.py ../../tests/e2e/run-project-e2e.py
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
uv run pytest --create-db --junitxml=../../scratch/hr-display/backend-final.xml
```

### 已验证与未验证

本次联通覆盖四个菜单、身份页面入口移除、人员列表点击及 Enter、详情当前任职与缺失历史提示、person_id 关联过滤、审批待审批/仅观察统计、仅观察不生效、安全摘要、真实异动前后对比、直接跨范围 404/缺权限 403。现有同步测试覆盖目录预览→接受→预检→确认导入→独立账号预览→确认开通，确认合成人员及账号关联各生成一条；账号开通不混入导入对话框。

最终审查修复补充真实 LEGACY 能力返回、列表 200/详情 403、维护按钮保留、直接详情路径不发 GET；GRANULAR 原点击和 Enter 继续验收。新增同部门第二人员及其审批/结构化异动，在全局列表可见；人员详情分别断言审批与异动的精确路径、person_id、200 状态和每行人员归属。全局仅观察/待审批统计更新为 3/2，人员自身关联计数仍为 2 个审批和 1 个异动。夹具建立后继续比较全量人员、任职、异动快照并禁止生成 ApprovalEvidence。

Task 3 完整前端 Vitest 为 64 个文件、604/604 通过（218.22s）；局部修复后的 HR 14/14、ESLint、TypeScript、e2e TypeScript 与生产构建也通过。当时 HR 与同步真实 HTTP 浏览器各 1 项通过（10.7s / 8.8s）。契约重新导出比对一致、Ruff 检查及格式、Django check 与迁移漂移检查均通过。

最终审查修复后再次完整运行前端一次：64 个文件、606/606 通过（213.76s）；人员详情/列表/任职/粒度权限专项 60/60（24.90s）。全新 owned PG18 的完整 HR 展示文件 38/38（34.59s），runner 安全 10/10（3.196s）。更新夹具及缓存清理后的实际 `--env-file` HR 复测两种模式的 Pytest wrapper 为 2/2（JUnit 40.488s，无失败/跳过）；Playwright GRANULAR / LEGACY 场景各通过 1 项（11.3s / 1.9s），每次只跳过另一模式的场景，没有未执行的对应模式验收。ESLint、TypeScript、e2e TypeScript、生产构建、契约检查、Ruff/格式、Django check 和迁移漂移检查均通过。没有重复完整后端或完整项目浏览器。既有 jsdom 导航提示、约 811kB 的共享 chunk 警告，以及浏览器启动时 NO_COLOR/FORCE_COLOR 环境提示保留，不宣称输出无警告。

后端一次完整初跑为 2590 通过、1 失败、2 跳过、9 警告（1393.46s）。唯一失败是旧目录测试仍期待 95 个已接入动作和三个 pending；审批读取已在本分支接入，实际应为 96/两个 pending。经复核只修测试及项目 runner 的旧期望，保留总目录 98、默认 LEGACY、零自动授权、manual_only12 项及范围约束。新建测试库运行完整权限目录与 HR 展示两文件，41/41 通过（32.89s）。未重复完整后端，不把初跑描述为全量通过。两个跳过项是需显式启用的 HR/同步浏览器，已另外成功运行。9 条警告分别来自 TOS 正则转义、6 条 JUnit performance property 兼容提示及2条 Lark SDK 弃用提示；无正式凭据或 Session 输出，不在本交付更换 SDK 或隐藏警告。

GRANULAR 项目浏览器完整回归初跑 23 通过、1 失败（4.1m）。唯一旧用例仍期待三个 pending，且后续仍会打开已取消的身份页面。用例保留全部权限预览、授予、数据范围、禁止、撤权及审计断言，改为验证旧页面和菜单不可见，同时用已明确的测试账号/人员 ID 调用原公开身份绑定 API；接入审批查询仍属于 manual_only，不自动转换权限。此回归的项目/IAM写入仅发生在 runner 随机创建并最终删除的 `erp_e2e_...` 数据库，原库没有被迁移或写入；实际 LEGACY 项目模式未重复运行。

修正后的整个保留权限场景在另一全新 owned 库单独运行，1/1 通过（22.4s），公开转换、原绑定 API、审计范围、禁止和撤权均通过，退出后精确测试库删除并确认不存在。原 23 项通过和这 1 项专项通过分别报告，不冒称修改后的整套项目浏览器已重跑全绿。额外 runner 安全检查 9/9 通过（4.295s），包含真实 ACL 与已有库拒绝；e2e TypeScript 包含该保留权限文件并通过。

390px 浏览器暴露并修复两项局部视觉问题：HR 详情网格自动轨道受 760px 时间线表格的最小宽度撑开，限定三个详情容器为 `minmax(0, 1fr)` 后保留表格内部横向滚动；异动详情标签列原约 63px 导致逐字换行，局部标签宽 144px 后可正常阅读。没有使用全局 overflow 隐藏内容。人员用工类型目前是无 choices 的自由字符串，现有 FULL_TIME 原值保留；中文枚举规范化需后续业务字段确认。

合成截图保存在忽略目录 `scratch/hr-display/`：`person-desktop.png`、`person-mobile.png`、`approvals-desktop.png`、`approval-desktop.png`、`approval-mobile.png`、`change-mobile.png`。同步截图位于 `scratch/organization-sync/sync-center-desktop.png` 和 `sync-center-mobile.png`。截图不含正式人员、Session 或飞书密钥。

上述隔离验收本身不能证明真实飞书审批资料 GET、真实 Worker/Beat/Redis 消费、生产权限分配、真实 HR 生效或提供方回写。真实飞书接收事实与 synthetic ERP 联通结果分开报告。2026-10-14 已另行完成用户授权的本地备份、恢复演练及部署，真实只读补读结果见[本地发布记录](hr-local-release-2026-10-14.md)；仍未释放 OBSERVED、启用业务处理或回写。

### 正式入职清单的飞书企业账号

第二天培训通过后，同一张入职清单保存一个账号请求。人事在「入职清单 → 办理 → 飞书账号」查看处理结果。有查看和办理权限、覆盖该候选人范围且获授 `hr.provision_onboarding_accounts` 的人员可发起或重试。页面会显示飞书回执、既有绑定或原请求核对的依据。正式受理只表示任务已登记。

新建须启用正式入职、账号激活核验和 `FEISHU_ONBOARDING_ACCOUNT_CREATION_ENABLED`，并在允许的租户中为人事应用配置通讯录写入及目标部门映射。新建所用姓名来自正式来源，联系电话来自已匹配的本人资料，工号来自该候选人的 MCE 占用记录。企业通讯录先按已核实的工号核对已有账号。请求超时后只按原请求的租户内用户 ID 查回同一账号。飞书明确报告已有账号时，可重新按已核实的工号复查。

首次成功创建回执的服务端时间提供计时依据。查回或复用账号时如缺原创建时间，页面显示待核实。只有核实未激活、未建档且严格超过 72 小时才判放弃。超时后补激活保留原判定。需要暂停新建时关闭上述创建开关，仍可查回已发出的原请求、核对已绑定账号的激活状态。运行队列需要对应版本的 Worker 和 Beat。[飞书创建用户](https://open.feishu.cn/document/server-docs/contact-v3/user/create.md) · [飞书获取用户](https://open.feishu.cn/document/server-docs/contact-v3/user/get.md)

### 已授权的本地升级

用户已同意“备份后部署到本地”。2026-10-14 已将 `codex/hr-approval-ui` 快进合入本地 `main`，完成原库备份、独立 PG18 恢复演练和原库新增迁移，并更新开发运行服务；没有推送远端。新增迁移为 integration `0017_approvaldisplaymetadata`、`0018_approvaldisplaymetadata_lease_until`、`0019_approvaldisplaymetadata_source_event_and_more`。完整证据、回退边界及仍需真实账号验收的事项见[本地发布记录](hr-local-release-2026-10-14.md)，不得改写旧迁移。

正式部署需同时更新 ERP、前端、Celery Worker 与 Beat；现有 Beat 每 60 秒调用 `queue_approval_display_reads_task`，Worker 执行安全展示资料读取。只切前端或只启动旧 Worker 可能导致编号/人员仍“待读取”，不能据此判断审批接入失效。需确认当前 app/租户配置、`read_enabled`、飞书审批实例只读 GET 权限及两个查询权限的交集范围。首次元数据读取是当前 app 的只读 GET，不是审批生效；业务处理开关继续保持原值，OBSERVED 不释放。读取失败应核查安全 error_code、重试状态及 Worker/Beat，而不是手工强制生效。
