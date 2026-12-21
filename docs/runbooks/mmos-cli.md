# MMOS CLI 安装与联调

[MMOS CLI](https://github.com/muchenai/mmos-cli) 已独立维护。MMOS2.0 继续提供 IAM、Assistant、设备授权和审批页面。下文历史联调记录中的同仓路径仅适用于当时的版本。

## 服务端准备

1. 使用本分支后端，按既有部署流程备份后执行新增 Django Migration；不要改写已应用迁移。
2. 设置稳定且部署唯一的 `MMOS_CLI_INSTANCE_ID`。空值禁用 CLI 凭据签发；更改标识会使旧委托失效。不同部署或数据库克隆必须使用不同标识。
3. 沿用现有飞书 SSO、PostgreSQL 18、Redis 和 HTTPS。授权页面为 `/cli/authorize`，委托管理在 `/cli/devices`，也可从“我的账号”进入。
4. 如由 Nginx 代理，显式配置 `MMOS_CLI_TRUSTED_PROXY_CIDRS` 为实际代理地址段，Nginx 必须覆盖 `X-Real-IP`。不要信任任意来源；默认空配置不采信转发头。Docker 网络地址以实际部署为准，不填全网 CIDR。

## 构建与安装

安装包和沐晨市场发布步骤见[独立仓库说明](https://github.com/muchenai/mmos-cli#readme)。在独立客户端仓库使用 Node 22.22.2、pnpm 10.27.0 构建联调入口。

```powershell
pnpm install --frozen-lockfile
pnpm build
$env:MMOS_CLI_ENTRY = (Resolve-Path -LiteralPath .\dist\main.js).Path
```

Windows PowerShell 限制脚本执行时，使用 `mmos-cli.cmd` 运行下列命令。系统凭据存储见下方 Phase 6。配置默认保存在当前用户 `.mmos-cli`，隔离测试可指定 `MMOS_CLI_HOME`。配置目录不应在多个 Windows 用户间共享。

## 登录和查询

从 0.2.1 起，`mmos-cli auth login` 默认申请本版本所有已开放的 CLI 操作，包括写入和受限读取。打开终端给出的授权页，核对账号与确认码，可以取消不需要的操作。保留默认选择后，账号在这些操作上的权限增减和数据范围变化实时生效。高风险操作仍需单独在网页确认计划。

- 仅需普通只读时运行 `mmos-cli auth login --scopes all:read`。该预设不含敏感读取和写入。
- 仅需查询项目时运行 `mmos-cli auth login --scopes project:read`。显式列表是本次申请的完整范围。
- 升级不会扩大已有委托。要切换范围，先运行 `mmos-cli auth logout`，再重新登录。用 `mmos-cli whoami` 查看实际委托范围，`capabilities` 列出的是服务器命令目录。

MC Work 0.2.3 起，未配置环境时默认连接正式站。升级保留当前选择。独立安装包首次使用时先用 `mmos-cli profile add work --url https://mmos.muchenai.com` 添加环境，按需替换地址并执行 `mmos-cli profile use work`。测试环境使用独立名称，在登录前核对 `profile list` 返回的当前地址。

以下示例用 `--no-wait` 分两步申请普通只读权限。省略此参数时，终端会等待网页确认，无需另行执行 `auth wait`。

```powershell
mmos-cli profile list
mmos-cli auth login --scopes all:read --no-wait
# 打开输出的 verification_uri，核对终端和页面确认码，选择操作权限并确认。
mmos-cli auth wait --request-id <登录输出的request_id>
mmos-cli whoami
mmos-cli schema project.get
mmos-cli project list --limit 20
mmos-cli project get --id <项目ID>
mmos-cli quotation context --project-id <项目ID>
mmos-cli auth logout
```

示例中的 ID 必须替换。仅本机回环地址允许 HTTP。请求不会向重定向目标转发凭据。JSON 是默认输出，诊断走 stderr。`--dry-run` 只验证本地参数，线上仍需鉴权。

grant 限定操作类型，覆盖员工当前可见全部对象；员工权限变更实时生效。配对5分钟、access15分钟、委托/refresh最长8小时且不滑动续期。已有可用委托时先退出再登录。领取/刷新响应丢失可能要求重新配对；若提示旧委托状态未知，使用 `/cli/devices` 核实并撤销，不能把重新登录理解成旧委托已撤销。

分页达到上限返回 truncated 和退出码12。常用退出码：0成功，2参数，3需登录，4无权限，5状态冲突，6传输/协议故障。版本冲突需停止并重新读取，由使用者决定后续修改。

## 验证

本仓库的契约检查和服务端测试无需下载客户端。仅 CLI 端到端测试需要显式提供可信的独立构建入口，避免误用系统全局安装。验证市场版时，在独立仓库运行 `pnpm build:market`，将 `MMOS_CLI_ENTRY` 设为 `build/mc-work/dist/main.js` 的绝对路径。服务端命令变化时继续执行 `pnpm api-client:generate` 并校验契约。客户端维护者使用独立仓库的 `pnpm contracts:sync` 从同一个已确认提交同步契约及认证类型。

```powershell
# 在同一个终端切回 MMOS2.0 根目录，保留上面设置的 MMOS_CLI_ENTRY
pnpm verify:static
pnpm contracts:check
# 先向当前终端注入独立本地 PostgreSQL/Redis 连接变量，再运行：
pnpm test:e2e:cli
```

E2E 使用 Pytest 创建的专属数据库、合成 SSO Session、随机 Django/Vite 端口和真实 CLI 子进程；不会调用真实飞书。覆盖配对、浏览器授权、三种查询、撤销后拒绝访问，以及1440/768/390宽度。该测试需要已安装 Chromium；不要配置外部 E2E_BASE_URL。

部署前仍需按仓库工程规则执行后端 pytest/check/Migration漂移检查、前端 ESLint/TypeScript/Vitest 和对应 CI。局部通过不代表全仓或远端 CI 通过。不要把本地演示测试库当作正式运行环境。

本次实际执行结果及全仓测试限制见 [本地交付验证](mmos-cli-validation.md)。


## 2026-11-12 M1b 与 M2 更新

M1b 扩展需求、申请、项目历史和汇总、试标、报价、验收、结算、审批待办读取与受控文件下载，提供有界分页及项目经营快捷查询。M2 开放设计 5.2 的 15 项主项目受控写入，字段和适用工作流以 `schema ID` 为准。需求客户选项使用 `requirement options`，返回 id、label 与分页信息。

1. 执行 `mmos-cli auth logout` 退出已有委托，再执行 `mmos-cli auth login --no-wait --scopes requirement:read,requirement:write,requirement:submit`。逗号分隔的 scopes 是本次请求的完整列表。
2. 打开 verification_uri，核对确认码、员工与写入能力，勾选所需范围后明确授权，再运行 `auth wait`。
3. 使用 `mmos-cli requirement options --limit 20` 获取客户，再读取 `mmos-cli schema requirement.create` 准备 JSON。
4. 执行 `mmos-cli requirement create --data @create.json --idempotency-key create-001 --dry-run` 本地校验，移除 `--dry-run` 执行。
5. 修改前重新读取对象与 version，PATCH JSON 仅提供要修改的字段，保留明确 null、false、0。金额始终使用十进制字符串。
6. 网络超时或锁超时返回 `EXECUTION_OUTCOME_UNKNOWN`、退出码 6，执行 `mmos-cli operation result --command-id requirement.create --idempotency-key create-001` 查询回执。查询无需 execution_id。

`call ID` 与友好命令使用相同入口。每项写命令的键长度、格式和领域映射见 manifest。领域键声明 identity 时，JSON 中的 idempotency_key 与 flag 必须相同。可显式使用相同键与参数重发，客户端不会自动换键或版本。409 冲突使用退出码 5。NOT_OBSERVED 仅表示当前未观察到回执。

安全审计新增 nullable command_id、execution_id、grant_id 与 client_source 关联，原记录保留。服务端使用可信请求及委托信息，审计不保存凭据和完整业务载荷。M3 高危操作在该阶段仍待后续评估。该阶段未部署，人工验收延后，远端 CI 未执行。实际专项证据和既有全仓限制见验证记录。**当前 M3 实施状态、命令矩阵与验收流程见 [CLI M3 使用与验收](mmos-cli-m3.md)。**

## 2026-11-13 M2 文件上传与本人清理

上传需要 `file:write`，使用 `--scopes` 时需单独列出，授权页显示“上传项目受控文件”，每次执行仍校验实时项目和用途权限。

```powershell
mmos-cli auth logout
mmos-cli auth login --no-wait --scopes file:write
# 通过浏览器核对并授权，随后执行 auth wait。
mmos-cli file upload --project-id <项目ID> --purpose EVIDENCE --file "C:\材料\截图.png" --idempotency-key upload-001
mmos-cli file upload-result --idempotency-key upload-001
```

`call file.upload` 使用相同 multipart flags。project-id、purpose、file、idempotency-key 均必填，用途以 schema 为准并排除 OUTPUT。客户端先检查全局 20 MiB 上限，服务端继续按现有用途校验扩展名、MIME 和实际字节，图片限 2 MiB，文档/CSV 限 20 MiB。连接和空闲各限 15 秒，总时限 120 秒。

成功返回文件 ID、项目 ID、原始名称、MIME、字节大小和用途。响应丢失或不可信时返回 `EXECUTION_OUTCOME_UNKNOWN`，保留原 `file.upload` 和 key 查询专用上传回执。`operation result --command-id file.upload --idempotency-key upload-001` 也路由到上传账本。NOT_OBSERVED 仅表示当前未观察到，不能据此判定从未上传。同键同内容可恢复，同键异内容冲突，客户端不会自动换键重传。

从“我的账号”进入“清理我的 CLI 文件”（`/cli/files`）。后台发现仅覆盖本次 CLI 新上传、成功就绪满 24 小时且无业务引用的文件。页面按当前员工、项目和用途权限展示候选及清理记录。原上传委托到期或撤销后，当前有效 Session 仍可确认。确认弹窗显示具体文件与删除影响，确认提交使用 Session 和 CSRF，Bearer 无法确认。服务端会再次校验引用与权限。

确认后显示后端返回的已请求状态，点击刷新查看删除中、已删除或删除失败。存储失败保留错误码，后台对已确认任务有限重试，保留防重墓碑和审计。后台发现候选期间文件仍可正常绑定到业务。部署需运行既有 Celery worker/beat，检查 `discover_cli_file_cleanup_candidates`、`recover_cli_file_cleanup` 周期任务。实际状态以服务端返回为准。

本地真实 E2E 使用隔离 PostgreSQL、合成 Session、临时本地文件存储和真实 CLI/浏览器。队列边界在进程内执行真实 worker 任务，并注入一次存储删除故障。真实 TOS、Redis 调度及生产环境人工验收由测试员另行完成。

### 合并新版财务流程后的能力

四项旧开票入口 `settlement.invoice.create`、`settlement.group-invoice.create`、`settlement.billing-request.complete-zero` 和 `settlement.group.complete-zero` 的调用错误为 `error.code=COMMAND_NOT_ENABLED`，退出码为 `5`。离线 `schema` 中的 `reason_code=BILLING_APPLICATION_REQUIRED` 说明应转开票申请办理。已有申请时可用 `finance.billing-application.list` 和 `finance.billing-application.get` 核对申请 ID、状态和版本。对正额申请，用 `finance.billing-application.companies` 查询可选买方，再用 `finance.billing-application.confirm-company` 核对购方抬头、税号、开票项目、税收分类编码和账期。公司资料在建计划后发生变化时须重新核对。买方确认成功后，用返回的新版本和发票文件调用 `billing-application.invoice.create`。全零申请用 `finance.billing-application.complete-zero` 办结。

### 查询旧命令的正式入口

```powershell
mmos-cli schema --replacements                               # 全部 15 项，不联网
mmos-cli schema --domain settlement --replacements           # 仅项目财务与结算组
mmos-cli schema settlement.receipt.create --replacements     # 区分实际收入和发票累计回款
mmos-cli schema settlement.invoice.register-receipt          # 查看选定入口的完整参数契约
```

迁移结果给出正式命令的用途、scope、幂等要求和确认方式。`required` 来自目标输入契约的顶层必填字段，办理时还要满足账户、金额等业务条件。按旧命令的 `reason` 选择适用步骤。若旧请求结果未知，先用原命令和原幂等键查回执。迁移清单覆盖 15 条业务入口，其余 9 条用于本地样本或尚无对应的业务操作。

| 旧入口 | 如何选择正式入口 |
| --- | --- |
| `project.create` | 主项目和子项目统一用 `application.unified`。`action=SAVE` 保存草稿，PM 用 `SUBMIT` 送审，PMO 用 `initiation_entry=PMO` 和 `DIRECT` 确认立项。已有申请携带 `application_id` 和当前 `version`。历史申请按原版本及可用操作办理，旧版子项目沿用 `subproject.inheritance`、`subproject.application.save` 与对应的提交或直接立项命令。 |
| `acceptance.group.approve` | 从 `approval.pending-inbox` 取单张待办的 `approval.id`，用 `approval.get` 读取 `acceptance.version`。主项目和第 7 版起的子项目向 `approval.acceptance.approve` 提供待办 ID 和验收版本。早期子项目请在 ERP 的“我的待办”中办理。 |

收入登记及整票累计回款须提供有效 `bank_account_id`。收入登记支持成对填写 `transaction_reference` 和 `reference_scope`。预览、执行、回执和重放均遵守当前财务字段权限，隐藏字段返回空值，结果含 `field_access`。立项修改可显式传入 `company_id`，联系人须属于该公司。

## 2026-12-10 全业务域完整接入（`@mmos/cli` `0.2.0`，Phase 0–5）

在保留 M0–M3 零绕过安全边界（实时员工权限、独立 scope、显式幂等键、高危操作强制 ERP Session `CommandPlan` 确认、禁止 `--yes` 跳过）的前提下，CLI 扩展至全部 8 个业务域：

| 业务域 | 命令数（可用 / 停用） | 代表能力 |
| --- | --- | --- |
| `annotation` | 364（348 / 16） | 项目经营全流程、子项目、人员调配、产出收集、PM 月度出勤、兼职结算、经营看板与周报、开票申请、资金日记账、银行流水导入、报销冲抵借款、客户 CRM |
| `approval` | 36（36 / 0） | 待办查询、9 类固定审批类型 Session 确认审批、路由策略、改派与报价审批策略 |
| `organization` | 30（30 / 0） | 公司/部门/岗位/工作地点/年度节假日与同步策略 |
| `payroll` | 13（13 / 0） | 全局分级成本标准、岗位成本维护、批处理预览与应用、CSV 上传导入 |
| `hr` | 130（125 / 5） | 招聘需求、候选人、项目培训与签退、入职准备/建档/异常/材料与更正、入职/历史合同与续签、花名册/看板/调岗/考勤/异动/全量飞书同步 |
| `integration` | 93（90 / 3） | 运行状态、受控文件、合同/候选人同步、财务审批、项目群、项目激励、飞书通讯录/身份关联/人事审批/外出审批 |
| `iam` | 15（15 / 0） | 细粒度权限配置查询/预览/诊断/发布、登录账号与人员关联 |
| `audit` | 1（1 / 0） | 安全审计事件日志查询 |

- **命令与权限发现**：支持 `mmos-cli schema --domain DOMAIN --list`、`--search TEXT`、`mmos-cli scopes list [--domain DOMAIN]`、`mmos-cli capabilities [--domain DOMAIN]`，以及 `auth login --scopes all:read` 或分域 preset；Web 授权页按领域与风险等级分组展示并支持搜索。
- 下载项目成员学历证明原件需要授权 `project:personnel:education-attachment:read`，下载时按当前项目、成员及学历附件字段鉴权。已有 `project:personnel:read` 委托继续用于名册和脱敏画像查询。学历原件与 `part-time-settlement:identity:read`、`hr:bank-account:read`、`hr:onboarding-material:sensitive:read`、`hr:candidate:attachment:read`、`hr:person:attachment:read` 等受限只读授权均排除在 `all:read` 和分域预设之外。
- `file:read` 可查看元信息、预览和下载项目的 `EVIDENCE`、`ACCEPTANCE`、`PROFIT`、`SIGNING`、`INVOICE` 文件，每次读取均校验 ERP 项目和用途权限。持有相应产出权限的项目 PM 可在 Web 下载项目的 `OUTPUT` 原件。
- **通用文件流与异步任务**：支持通用 `/commands/{command_id}/download`（下载/ZIP 导出）与 `/commands/{command_id}/upload`（multipart 上传，兼容可选 PDF 附件）；异步后台任务统一标注 `async_mode="job"` 并返回退出码 `11`。
- **打包安装**：`pnpm --dir packages/mmos-cli pack --pack-destination ../../scratch/cli-package` 生成 `mmos-cli-0.2.1.tgz`（零第三方运行时依赖）。

### Phase 6：跨平台系统安全凭据存储（Windows / macOS / Linux）

`CredentialStore` 已抽象为 `CredentialBackend`，按宿主操作系统自动路由并保持零明文降级红线：

| 平台 | 安全后端 | 保护机制与前提条件 |
| --- | --- | --- |
| Windows (`win32`) | `Windows CurrentUser DPAPI` | 沿用现有 v1 `ProtectedData::Protect(CurrentUser)` 密文文件，通过私有 stdin/stdout 管道传递，100% 兼容已有凭据。 |
| macOS (`darwin`) | `macOS Keychain` | 随机 256-bit 封装密钥经 `/usr/bin/security -i` 私有 stdin 写入系统 Keychain（不出现在 `argv`/`ps`），凭据载荷以 AES-256-GCM（每次写入随机 96-bit IV + AAD 绑定 `backend/profile/origin`）原子落盘；按 `resolve(MMOS_CLI_HOME)+profile+origin` 哈希隔离不同目录与 profile。要求登录钥匙串已解锁。 |
| Linux (`linux`) | `Linux Secret Service` | 随机 256-bit 封装密钥经 `secret-tool store` 私有 stdin 写入 D-Bus `org.freedesktop.secrets`（GNOME Keyring / KWallet 等），凭据载荷以 AES-256-GCM 原子落盘并按目录/profile/origin 隔离。要求已安装 `libsecret-tools`（或 `libsecret`）且当前会话存在已解锁的 D-Bus Secret Service。 |
| 其他平台 / 后端不可用 | 拒绝执行（退出码 `6`） | 在发起远端配对请求前即 fail-closed 报错（`SECURE_STORE_UNSUPPORTED` / `SECURE_STORE_UNAVAILABLE`），绝不降级为明文凭据文件。 |

> **验证范围说明**：Windows 原生 CurrentUser DPAPI 路径已完成真实子进程集成测试与本地 Chromium E2E；macOS Keychain 与 Linux Secret Service 路径当前已在 Windows 宿主通过隔离命令执行替身完成协议、stdin/argv 隔离、hex 解码、静默错误拦截、AAD 防篡改与 fail-closed 自动化测试（`tests/credentials-cross-platform.test.ts`），**真实 macOS/Linux 宿主机的端到端人工冒烟仍待在对应系统上补充验收**。

## 2026-12-21 高危写操作一次授权免逐次确认与权限批量原子保存

1. **CLI 高危写操作设备授权页一次确认（全业务域生效）**：
   - 执行 `mmos-cli auth login` 并在 `/cli/authorize` 勾选包含高危写操作（`confirmation_mode="session"`）的权限完成授权时，默认勾选“允许本终端在本次委托有效期内执行所选高危写操作免逐次网页计划确认”（请求字段 `confirm_high_risk=true`），服务端在 `CliGrant.high_risk_confirmed_at` 记录确认时间。
   - 该委托有效期内（最长 8 小时，可随时在 `/cli/devices` 查看标签并一键撤销），调用任意已授权高危写命令执行 `POST /api/v1/assistant/plans`（`mmos-cli operation plan`）时，服务端完成预览与绑定事实计算后自动标记 `status="CONFIRMED"`（`confirmed_via_grant=true`）并记录 `cli_plan_created` + `cli_plan_confirmed` 审计日志，终端可直接执行 `mmos-cli operation execute`，无需逐次打开 `/cli/plans/<id>` 页面确认。
   - 如某台终端需要逐次网页计划确认，可在 `/cli/authorize` 取消勾选该选项（发送 `confirm_high_risk=false`）；发布前已签发的旧委托重新执行 `mmos-cli auth logout && mmos-cli auth login` 后即可启用。
   - 提交前加锁重验（`PLAN_STALE`）、实时业务权限、幂等键回执与 `CONFIRMATION_REQUIRED`（禁止绕过计划直接 `/invoke`）均完整保留。
2. **IAM 角色已有权限同步与多对象批量原子保存**：
   - `iam.authorization.preview` / `iam.authorization.save` 在 `kind="role"` 且 `sync_existing_bindings=true` 时，除同步新增权限外，现支持同步该角色已有权限的数据范围，并可通过可选 `sync_binding_ids` 限定仅同步指定有效绑定（未列入 `sync_scopes` 的已有权限保留原范围不变）。
   - 新增 `iam.authorization.batch-preview`（scope：`iam:authorization:preview`）与 `iam.authorization.batch-save`（scope：`iam:authorization:write`，`confirmation_mode="session"`），支持单次最多 100 项 `role` / `binding` / `exception` 按序在同一事务内原子生效（全局 `revision` 仅 +1，逐项留痕）。


