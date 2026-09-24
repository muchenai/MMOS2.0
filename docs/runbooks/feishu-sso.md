# 飞书 SSO 配置和验收

## 当前状态

代码已实现 OAuth 与 ERP Session 闭环；仓库不包含真实凭证。
默认 `FEISHU_SSO_ENABLED=false`，登录页显示未开放，不伪造登录成功。
本期授权名单是 IAM 技术表，不代替 HR 人员主库。

## 本地与 Compose

在仓库根目录创建自己的 `.env`，不要提交：

```dotenv
FEISHU_SSO_ENABLED=true
FEISHU_CLIENT_ID=<本 ERP 飞书应用 ID>
FEISHU_CLIENT_SECRET=<本 ERP 飞书应用密钥>
FEISHU_ALLOWED_TENANT_KEYS=<允许登录的 tenant_key，多个以逗号分隔>
FEISHU_REDIRECT_URI=http://localhost/api/v1/iam/feishu/callback
FEISHU_OAUTH_SCOPES=contact:user.employee_id:readonly
```

飞书控制台的重定向 URI 必须与配置逐字符一致；使用 Compose 本地入口为 localhost:80。
Vite 本地开发入口则改为 `http://localhost:5173/api/v1/iam/feishu/callback`，
浏览器始终从同一入口开始登录，不能在 localhost 和 127.0.0.1 之间切换。
登录先用用户 OAuth 拿到 `open_id` / `tenant_key`，再用应用身份 `tenant_access_token`
精确查询本人通讯录的 `employee_no` 和账号状态；不要把机器人权限理解成用户 OAuth
已经能返回这些字段。飞书在缺字段权限时会直接省略 `status` / `employee_no`，
登录页就会显示“信息不完整”，而不是授权失败。
上面的工号 scope 只是 OAuth 请求配置，不等于应用已经获得通讯录及字段权限。
失败时不扩大到全租户通讯录列表兜底，只允许按本次登录的 `open_id` 精确查询。

审批身份解析同样走应用身份 `tenant_access_token`，调用
`GET /open-apis/contact/v3/users/:user_id`。
开放平台至少为本应用开通并发布（应用身份 / 机器人权限）：

- 获取用户基本信息 `contact:user.base:readonly`（`open_id` / `union_id` / `user_id`）
- 获取用户 user ID `contact:user.employee_id:readonly`（`user_id`）
- 获取用户工号（控制台字段权限，对应 `employee_no`）
- 获取用户状态（控制台字段权限，对应 `status`）

应用可用范围必须覆盖被查询员工。只按工号匹配 `Person`，禁止姓名或邮箱兜底。

登录失败时仍然不能改成拉取全员通讯录。需要把组织人员写入本地人员主库时，单独执行：

```bash
docker compose -f deploy/compose/compose.yaml exec erp-server python manage.py sync_feishu_directory
```

直接运行 Django 时使用同一组环境变量执行 `python manage.py sync_feishu_directory`。
命令用应用身份读取当前应用可见的部门树（含子部门）、根部门成员，以及通讯录范围里单独授权的用户，
再按员工编号写入 `Person`。没有工号或姓名的成员只计数跳过，不编造员工编号。
相同员工编号只更新姓名和在职状态；快照里没有的本地人员保持原状，不能解释为离职。
命令不创建登录授权。用户组读取权限未开通时不会从用户组补人。
重复执行是安全的。配置了多个允许租户时命令拒绝写入。

Compose 自动读取根目录 `.env` 并注入变量；直接运行 Django 不自动加载该文件，
应在终端/IDE 设置相同环境变量。不要把线上密钥放进命令历史。

在仓库根目录执行（仅预开通已核实的工号；下面为占位示例）：

```bash
docker compose -f deploy/compose/compose.yaml up -d --build
docker compose -f deploy/compose/compose.yaml exec erp-server python manage.py provision_sso_access --tenant-key TENANT_KEY --employee-no EMPLOYEE_NO --display-name ADMIN_NAME --administrator
```

普通员工同一命令不传 `--administrator`。重复租户+工号会失败，不覆盖已有用户。
用户无可用 ERP 密码。管理员从 `/admin/` 进入，也必须经过飞书。
开通管理员是高权限操作，只能由受信运维使用；不要把该命令直接暴露给机器人。

## 权限和停用

通过 Django 管理后台为用户分配权限/组。安全事件页面需要 `audit.view_auditevent`；
另授 `audit.view_all_audit_events` 才允许全量查看。业务数据权限还未开放。
在 LoginGrant 管理页使用“停用所选访问授权并撤销登录会话”，服务同步停用 User 并递增 auth_version。
不要直接改 open_id、工号或租户来“修复”绑定，人工核查后再设计带审计的迁移流程。

定期清理过期技术登录尝试和 Django 已过期会话：

```bash
docker compose -f deploy/compose/compose.yaml exec erp-server python manage.py cleanup_oauth_attempts
docker compose -f deploy/compose/compose.yaml exec erp-server python manage.py clearsessions
```

这两个命令不删除员工、身份绑定或审计记录。当前尚未配置自动调度。

## 生产要求

- 使用 HTTPS 回调、独立随机 Django/数据库密钥，开启 `DJANGO_SESSION_COOKIE_SECURE=true`。
- 配置准确 `DJANGO_ALLOWED_HOSTS` 与 `DJANGO_CSRF_TRUSTED_ORIGINS`，不要使用通配来源。
- TLS 终止代理可信，Django 端口不向公网暴露；代理协议头必须由可信入口覆盖。
- 网关、Nginx 错误日志、APM、浏览器分析工具不得收集 OAuth callback 查询参数。
- 仓库 Nginx 对 callback 单独禁用会附带原始 request 的 error log，但保留脱敏访问日志的状态码、耗时和请求追踪号。外围网关仍需同样配置。
- 审计保存期限、权限变更流程、离职撤权 SLA 需业务确认。当前没有自动飞书离职订阅。
- 飞书中已离职/冻结身份在再次登录时拒绝；现有会话的即时撤权依赖 ERP 停用授权。

## 联调清单

1. 已授权员工登录，员工编号、租户与人员维护记录一致。
2. 未开通、错误租户、缺工号、离职/冻结用户均拒绝，不能自动建账号。
3. 未登录业务 API 为 401，无权限审计为 403，不能通过传 user_id 越权。
4. 多标签页登录、回调重放、其他浏览器复制回调、过期 state、用户拒绝授权。
5. 退出失败仍提示失败，成功退出后业务 API 401；ERP 停用后下一请求失效。
6. 日志无 code/state/access_token/session 原文，回调错误只显示稳定错误码。

自动化测试不能替代真实飞书联调，更不能把 mock 登录记录当成员工数据。
