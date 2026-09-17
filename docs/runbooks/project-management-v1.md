# 项目管理 V1.0 操作与升级说明

## 交付范围

V1.0 的业务链路为：维护人员和客户 → 登记需求 → PMO 创建项目并指定 PM → 项目资料维护 → 改派或受限作废 → 查询历史。

创建项目直接进入「待试标」，不需要 PM 接单，也没有额外立项审批。本期不包含试标执行、产量、报价、验收、财务、薪资或 Agent 操作。飞书审批事件入口仍返回 503；飞书 SSO 登录入口不受影响。

密级仅记录和展示，**不构成保密分级访问控制**。不要因为填写了密级就上传只允许特殊人员查看的材料。

## 上线前检查

本次代码开发和测试不代表原数据库已经升级。升级须选择停写窗口，完成备份与恢复验证，按照以下顺序执行完整迁移图。

从仓库根目录进入后端，并确保终端注入的是已确认的目标数据库配置；不要输出含密码的连接配置。

```powershell
Set-Location apps/erp-server
uv sync --locked --dev
uv run python manage.py project_v1_preflight
uv run python manage.py migrate --plan
```

预检只输出表、问题类型、数量和记录 ID，不输出人员内容或原始 JSON：

- `schema_ready: false` 表示 V1 字段尚未安装，不等于数据已损坏。
- `issues: []` 只表示此次检查未发现已定义的回填问题，不等于迁移已经执行或业务验收通过。
- 存量项目和需求保留原记录，新加的 `is_legacy` 默认标记为历史数据。未完成明确回填前不进入新的项目闭环，不自动补造 PM、客户或需求。
- 无法确认项目归属的历史 JSON 下游记录会保守阻止作废；需先制定单独回填方案，不能通过删除历史记录解除阻断。

完成备份、停写和预检问题处理后，由发布操作者执行：

```powershell
uv run python manage.py migrate --noinput
uv run python manage.py initialize_project_roles
uv run python manage.py project_v1_preflight
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
```

新增迁移涉及 annotation、hr、iam 和 audit，包含业务审计防 UPDATE/DELETE 的 PostgreSQL 触发器。不要只迁移单个模块后就恢复服务，也不要修改已经应用的历史迁移。

现有 Compose 的 ERP 启动命令自动执行 `migrate`；因此 `docker compose up --build` 属于实际升级，不应在没有升级准备时当作普通只读检查使用。

## 人员、登录和角色准备

员工不需要设置 ERP 密码。技术登录授权和人事档案仍是两个不同对象。

1. 按现有 [飞书 SSO 运维说明](feishu-sso.md) 预开通允许租户内的员工编号。
2. 员工完成真实飞书登录，建立有效的飞书身份。
3. 人员管理员维护员工编号、姓名、有效状态。
4. 身份关联管理员选择技术用户与对应人员。员工编号、允许租户及飞书身份必须一致；已占用的绑定不能覆盖，不按姓名或邮箱自动兜底。
5. 已有授权管理员在 Django 管理后台按职责分配角色。初始化命令只创建角色模板，不自动给任何用户提权。

| 角色模板 | 权限 | 用途 |
| --- | --- | --- |
| ERP Project PMO | `annotation.manage_all_projects` | 全部项目、需求、创建、改派、受限作废 |
| ERP Project PM | `annotation.view_project`、`annotation.change_project` | 已关联且有效人员查看自己当前负责的项目，编辑三个开放字段 |
| ERP Project Administrator | `hr.manage_people`、`iam.manage_person_links`、`annotation.manage_customers` | 人员、身份关联和客户基础资料维护 |

同一用户可以兼具角色。项目管理员模板不自动拥有全部项目管理权，PMO 模板也不自动拥有人员或客户维护权。

指派 PM 不会自动创建账号、分配角色或建立用户人员关联。没有登录授权的有效内部人员可以被指派，但必须完成上述授权步骤后才能登录管理项目。

人员状态改为无效会取消普通 PM 的项目数据范围，**不等于注销该用户全部系统权限**。需要禁止登录时，还应按 IAM 停用授权流程执行；本期没有自动离职同步。

## 需求与项目使用规则

### 客户和编号

客户编号与项目编号前缀分别维护。前缀当前使用大写英文字母开头、随后可含大写字母和数字，最长 16 位，并且全局唯一。

项目编号由后端在创建事务内生成，例如 `ZJ202609170001`：客户前缀 + 上海业务日期 + 按前缀每日递增流水。流水至少四位，超过四位不截断；允许断号，不回收作废项目编号。修改客户前缀不会改变旧编号。

### 需求登记与创建项目

需求名称、客户、业务类型、密级必填；其余字段可选。人数为正整数，日期使用日期类型，是否接受兼职可为未确定。目标人效、目标准确率、每日工时等尚无统一计算口径的字段只作为描述，不自动核算。

一个需求允许创建多个项目，每次填写明确用途。项目创建时选定需求和 PM，可选择一个一级父项目；不允许第三级项目。客户、业务类型和密级初始取自需求。项目编号、需求来源、所属客户和父子归属创建后不能直接改写。

创建保存项目、申请快照、初始状态及审计。申请快照是提交当时的资料，不随之后的需求修改而变化。重复提交同一申请使用幂等键；若沿用同一键但内容不同，后端返回冲突，不创建第二个项目。

### 权限和日常维护

- PMO 可以管理全部项目。普通 PM 仅能访问当前由自己负责的项目，没有父子项目的隐式权限继承。
- 普通 PM 仅能修改备注、管理文档链接和关键进展。
- 子项目 PM 只能看到父项目编号与名称，不能访问父项目详情或其他子项目。
- PMO 改派必须填写原因，提交后原 PM 即失去该项目访问权，新 PM 可查看项目和历史；原 PM 若兼具 PMO 则仍有全量权限。
- 编辑遇到版本冲突应先刷新并核对他人的修改，不应自动覆盖。
- 文档链接仅接受 HTTP(S)。外部文档自身的权限仍由外部平台控制，ERP 可见性不自动授予飞书文档权限。

### 作废

只有 PMO 可以作废，且项目必须处于待试标、没有有效子项目和下游业务，必须填写原因。作废后不能再编辑或改派，本期不提供恢复入口；编号、申请及历史记录保留。

发现无法归属的历史下游记录时，作废可能被保守阻断。应按预检报告核实，而不是直接删除记录或修改数据库状态。

## 开发验证

从仓库根目录运行前端与契约检查：

```powershell
pnpm verify:frontend
pnpm api-client:generate
pnpm contracts:check
```

后端使用独立 PostgreSQL 测试库；不要把测试环境指向生产数据库。

```powershell
pnpm verify:backend
```

真实飞书 OAuth、TOS 和审批事件联调不由合成身份测试替代。测试报告必须分别注明真实 ERP 请求、合成外部身份，以及未执行的真实外部集成。

### 真实浏览器验收

从仓库根目录运行，先确认本机 PostgreSQL 18 可用、开发依赖及 Chromium 已安装：

```powershell
pnpm --filter @enterprise-erp/e2e exec playwright install chromium
pnpm test:e2e
uv run --project apps/erp-server python tests/e2e/test_runner_safety.py
pnpm test:e2e:project
```

`test:e2e` 保留五个 Smoke；安全检查验证部署模式/远程库拒绝及已存在数据库不被覆盖或删除；`test:e2e:project` 的两个浏览器测试通过真实 Django/PostgreSQL 验证合成管理员维护客户和人员、PMO 登记需求和创建父子项目、普通 PM 三字段编辑、父摘要和越权保护、改派后旧 PM 详情/历史失权、新 PM 深链接刷新、作废后历史保留及 401 清屏。写请求保留 CSRF 校验，并断言不带 CSRF 的写请求被拒绝、带正确 CSRF 的 PM 越权改名仍被拒绝。测试没有生产登录后门，不伪造业务 API 响应。

专项脚本只接受本机 `POSTGRES_HOST`，使用 `POSTGRES_USER/PASSWORD/PORT` 连接 `postgres` 维护库，需要建库/删库权限。每次创建全新 `erp_e2e_<32位随机十六进制>` 库，若名称已存在则拒绝覆盖；迁移仅作用于这个新库。`POSTGRES_DB` 即使原先指向业务库，也会在导入 Django 前替换为本次新库。测试使用 18082/4175 端口，若已有服务占用则失败，不复用它们。Redis 使用进程内测试缓存；不修改现有 Redis 或 Compose。

数据库和 Session 由离线脚本建立。所有测试角色均为非超级用户，权限来自真实 Django Group/Permission；PMO 和主数据管理员分别授权。没有真实飞书 OAuth/TOS 网络调用，不能用这套结果替代外部联调。设置 `E2E_BASE_URL` 时专项命令明确报错；现网 Smoke 使用 `pnpm test:e2e`。

合成会话文件位于忽略的 `.tmp/erp_e2e_<UUID>/sessions.json`，不要上传或打印。专项禁用 trace/video，合成数据截图位于 `tests/e2e/test-results/project/`，HTML 报告位于 `tests/e2e/playwright-report/project/`。Smoke 的产物分别位于对应目录的 `smoke/` 子目录，避免两套报告相互清理。CI 实际运行专项命令，不上传会话或网络 trace。

正常退出、断言失败和可处理的中断会进入 `finally`，结束本次子进程并删除精确的本次数据库，随后查询确认不存在。操作系统强杀、断电或 PostgreSQL 不可用可能绕过/阻塞清理，此时：

1. 读取本次 `.tmp/erp_e2e_<UUID>/owner.json`，核对完整数据库名、运行进程 ID 与命令输出中的创建记录。
2. 只终止确认属于该次测试的进程树；不要按 Python/Node 名称批量杀进程。确认 18082/4175 不再运行该次服务。
3. 用本机维护连接核对精确数据库名，确认符合完整 `erp_e2e_` + 32 位十六进制格式，并且属于失败的本次运行。由操作者对这个完整标识符执行 `DROP DATABASE "erp_e2e_完整UUID" WITH (FORCE)`，然后查询 `pg_database` 确认已删除。不要批量删除 `test_*` 或所有 `erp_e2e_*` 数据库。
4. 仅删除本次目录下的 `sessions.json`、`owner.json` 和空目录，保留其他运行和业务资源。数据库名不明确或缺少所有权记录时，先调查，不猜测清理目标。

## 回滚和审计边界

发生问题时先停写、保留故障现场，再决定修复或按已验证备份恢复。上线后已有新业务数据时，不应直接反向迁移删除字段或新表；优先前向修复，恢复备份须明确备份后的数据损失范围。

业务审计独立于登录安全事件，通过允许的业务服务记录操作人、对象、前后值和原因。应用及数据库触发器拒绝业务审计 UPDATE/DELETE；数据库超级用户的 TRUNCATE/DDL 等特权操作仍需要运维权限和外部审计控制，不能声称应用触发器能防住数据库管理员。
