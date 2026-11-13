# MMOS CLI 首版安装与联调

以下首版记录为 2026-11-11 的 M0 + M1a：员工委托登录、设备撤销、项目列表/详情与报价上下文。CLI 位于同仓库独立包 `packages/mmos-cli`，可单独打包安装；IAM 和 Assistant 后端仍属于 MMOS。未开放业务写入、审批、财务操作或文件命令。

## 服务端准备

1. 使用本分支后端，按既有部署流程备份后执行新增 Django Migration；不要改写已应用迁移。
2. 设置稳定且部署唯一的 `MMOS_CLI_INSTANCE_ID`。空值禁用 CLI 凭据签发；更改标识会使旧委托失效。不同部署或数据库克隆必须使用不同标识。
3. 沿用现有飞书 SSO、PostgreSQL 18、Redis 和 HTTPS。授权页面为 `/cli/authorize`，委托管理在 `/cli/devices`，也可从“我的账号”进入。
4. 如由 Nginx 代理，显式配置 `MMOS_CLI_TRUSTED_PROXY_CIDRS` 为实际代理地址段，Nginx 必须覆盖 `X-Real-IP`。不要信任任意来源；默认空配置不采信转发头。Docker 网络地址以实际部署为准，不填全网 CIDR。

## 构建与安装

使用仓库规定的 Node 22.22.2 和 pnpm 10.27.0：

```powershell
pnpm install --frozen-lockfile
pnpm --filter @mmos/cli build
pnpm --dir packages/mmos-cli pack --pack-destination ../../scratch/cli-package
npm install --global ./scratch/cli-package/mmos-cli-0.1.0.tgz
mmos-cli --help
```

首版持久凭据使用 Windows CurrentUser DPAPI。其他系统可以查看离线 schema/help，但未实现安全凭据适配时不得降级明文登录。配置默认保存在当前用户 `.mmos-cli`，隔离测试可指定 `MMOS_CLI_HOME`。配置目录不应在多个 Windows 用户间共享。

## 登录和查询

```powershell
mmos-cli profile add production --url https://mmos.example.com
mmos-cli profile use production
mmos-cli auth login --no-wait
# 打开输出的 verification_uri，核对终端和页面确认码，选择操作权限并确认。
mmos-cli auth wait --request-id <登录输出的request_id>
mmos-cli whoami
mmos-cli schema project.get
mmos-cli project list --limit 20
mmos-cli project get --id <项目ID>
mmos-cli quotation context --project-id <项目ID>
mmos-cli auth logout
```

示例域名和 ID 必须替换。仅本机 loopback 开发地址允许 HTTP；不会接受任意 URL/raw API，不向重定向目标转发凭据。JSON 是默认输出，诊断走 stderr。`--dry-run` 只验证本地参数，不代表线上鉴权成功。

grant 限定操作类型，覆盖员工当前可见全部对象；员工权限变更实时生效。配对5分钟、access15分钟、委托/refresh最长8小时且不滑动续期。已有可用委托时先退出再登录。领取/刷新响应丢失可能要求重新配对；若提示旧委托状态未知，使用 `/cli/devices` 核实并撤销，不能把重新登录理解成旧委托已撤销。

分页达到上限返回 truncated 和退出码12。常用退出码：0成功，2参数，3需登录，4无权限，5状态冲突，6传输/协议故障。版本冲突需停止并重新读取，由使用者决定后续修改。

## 验证

```powershell
pnpm --filter @mmos/cli test
pnpm --filter @mmos/cli typecheck
pnpm verify:static
pnpm contracts:check
# 先向当前终端注入独立本地 PostgreSQL/Redis 连接变量，再运行：
pnpm test:e2e:cli
```

E2E 使用 Pytest 创建的专属数据库、合成 SSO Session、随机 Django/Vite 端口和真实 CLI 子进程；不会调用真实飞书。覆盖配对、浏览器授权、三种查询、撤销后拒绝访问，以及1440/768/390宽度。该测试需要已安装 Chromium；不要配置外部 E2E_BASE_URL。

部署前仍需按仓库工程规则执行后端 pytest/check/Migration漂移检查、前端 ESLint/TypeScript/Vitest 和对应 CI。局部通过不代表全仓或远端 CI 通过。不要把本地演示测试库当作正式运行环境。

本次实际执行结果及全仓测试限制见 [本地交付验证](mmos-cli-validation.md)。


## 2026-11-12 M1b 与 M2 更新

M1b 扩展需求、申请、项目历史和汇总、试标、报价、验收、结算、审批待办读取与受控文件下载，提供有界分页及项目经营快捷查询。M2 开放设计 5.2 的 15 项普通项目受控写入，字段和适用工作流以 `schema ID` 为准。需求客户选项使用 `requirement options`，返回 id、label 与分页信息。

1. 执行 `mmos-cli auth logout` 退出已有委托，再执行 `mmos-cli auth login --no-wait --scopes requirement:read,requirement:write,requirement:submit`。逗号分隔的 scopes 是本次请求的完整列表。
2. 打开 verification_uri，核对确认码、员工与写入能力，勾选所需范围后明确授权，再运行 `auth wait`。
3. 使用 `mmos-cli requirement options --limit 20` 获取客户，再读取 `mmos-cli schema requirement.create` 准备 JSON。
4. 执行 `mmos-cli requirement create --data @create.json --idempotency-key create-001 --dry-run` 本地校验，移除 `--dry-run` 执行。
5. 修改前重新读取对象与 version，PATCH JSON 仅提供要修改的字段，保留明确 null、false、0。金额始终使用十进制字符串。
6. 网络超时或锁超时返回 `EXECUTION_OUTCOME_UNKNOWN`、退出码 6，执行 `mmos-cli operation result --command-id requirement.create --idempotency-key create-001` 查询回执。查询无需 execution_id。

`call ID` 与友好命令使用相同入口。每项写命令的键长度、格式和领域映射见 manifest。领域键声明 identity 时，JSON 中的 idempotency_key 与 flag 必须相同。可显式使用相同键与参数重发，客户端不会自动换键或版本。409 冲突使用退出码 5。NOT_OBSERVED 仅表示当前未观察到回执。

安全审计新增 nullable command_id、execution_id、grant_id 与 client_source 关联，原记录保留。服务端使用可信请求及委托信息，审计不保存凭据和完整业务载荷。M3 高危操作仍待后续评估。此次未部署，人工验收延后，远端 CI 未执行。实际专项证据和既有全仓限制见验证记录。
