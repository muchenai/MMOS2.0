# 本地飞书受控入口启用与验收记录

日期：2026-10-13，北京时间。仅针对本地开发环境，不代表其他部署环境已发布。

## 结论与边界

| 项目 | 本地结果 | 后续条件 |
| --- | --- | --- |
| 原库升级、公司归属与主任职回填 | 上一批已完成 | 12 名无当前主任职的人员继续人工核实，不伪造任职 |
| 权限预览及切换 | 已从 LEGACY 切换到 GRANULAR，差异 0 | 不以旧 Django 权限作新权限的运行时兜底 |
| 同步配置初始化 | 配置 1、公司 29；读取开启 | 配置权威仍为 INITIALIZING，不等于已导入 |
| 真实目录预览 | 真实 Redis/Celery Worker 已成功生成完整预览 | 全量差异未确认，禁止自动批量导入 |
| 目录业务导入开关 | 本地开启，仍要求权限交集、逐项决策及独立确认 | 本次只授权本人测试；本人数据没有变化，未制造写入来通过验收 |
| 独立账号开通开关 | 本地开启，仍要求已完成导入批次、明确选人及确认 | 本人现有账号与映射核验 READY；没有新建或恢复重复账号 |
| 审批处理 | 关闭；HTTP/Nginx 入口继续 503 | 缺公网 HTTPS 回调、与平台匹配的验签配置及真实事件验收 |
| ERP → 飞书回写、机器人发送 | 未开启、未执行 | 本次授权不包含修改飞书正式人员、部门或发送消息 |

本地原库是保留数据的 PostgreSQL 18。`INITIALIZING` 是同步配置的数据权威状态，与 `GRANULAR` 权限模式是两件事；开启入口不会自动改变它。首次业务导入只有在真实变更经确认、Worker 成功且留存凭证后才切换为 ERP 权威。

## 执行顺序

1. 只读预览原授权，发现差异后拒绝切换。
2. 根据管理员明确确认，按最小权限收紧一个人员绑定角色的报价审核、报价编辑；保留查看及其他独立授权。
3. 外置、私有 ACL 备份原库，在独立 PostgreSQL 18 恢复；137 张表的内容、结构与序列指纹匹配。
4. 在恢复库演练授权调整、零差异转换、切换及幂等重放，清理的仅是本次创建的临时容器。
5. 回归通过后短暂停止 ERP/Worker/Beat，在原库调用公开权限预览/保存/转换服务，完成相同操作。枚举 1308 个普通活跃账号及 1321 名人员，22 个候选授权来源，差异和阻塞均为 0。原来源作为历史证据保留。
6. 调用公开初始化服务，固定当前 ERP 应用、唯一允许租户及明确公司 ID；默认不打开审批、回写，不创建人员或登录授权。
7. 本地 `.env` 显式开启目录导入、账号开通；Compose 转发到 ERP、Worker、Beat。重新创建服务并重载 Nginx。
8. 用管理员本人授权的飞书账号核对员工编号、当前应用 open_id、user_id、union_id 与既有 ERP 身份。仅建立本人、当前部门和当前职位的稳定映射；不按姓名自动匹配人员。
9. 真实队列预览暴露未展开用户组和空末页响应问题；修复后重新生成新批次，不覆盖旧失败记录。

## 新增初始化命令

从后端目录执行；应先完成全图迁移及独立权限切换：

```powershell
uv run --env-file ../../.env python manage.py initialize_feishu_sync --confirmed-by 1 --company-id 29 --enable-read
```

这里的 ID 是本地已经核对的真实对象；其他环境必须使用自己的 ID。命令要求有效全量映射维护权限、有效唯一公司根节点，以及配置中的唯一允许飞书租户。初始化只负责配置；不包含 HR 导入、账号开通、外部调用或任务投递。已有一致配置原样返回；不一致配置拒绝覆盖。

权限预览使用 `permission_cutover --preview --output <仓库外私有路径>`；预览文件包含短期签名凭证，不能提交、贴到聊天或打印。正式确认通过公开服务使用已审阅、未过期的凭证；配置变化必须重新预览。操作步骤另见[权限切换手册](granular-permission-cutover.md)。

## 飞书读取修复

- 官方[用户组成员 API](https://open.feishu.cn/document/server-docs/contact-v3/group-member/simplelist.md)要求分别读取用户和部门成员。适配器以 `user/open_id` 和 `department/department_id` 调用，完整分页并校验返回的成员类型；重叠成员去重。
- 授权范围的前后两次读取都展开组成员，范围变化、分页缺失、身份冲突或权限错误仍拒绝整个快照，不导入部分数据。
- 已核对 ERP 应用的 `contact:user.employee_id:readonly` 本来已开通；补开 `contact:group:readonly` 后平台显示“当前修改均已发布”，数据范围仍与应用可用范围一致，未扩大。
- 实际飞书空末页可只返回 `has_more=false`；仅这种明确终止状态允许缺省空列表。显式 null、错误类型、缺少 has_more 或缺少续页数据仍拒绝。
- 没有修改飞书人员、部门或审批；原始手机号、邮件、Token 不进入验收输出或审计。

## 真实批次与本人验证

- 批次 10、11：失败 `snapshot_incomplete`，保留失败原因，没有部分明细或业务写入。
- 批次 12：真实 Worker 完整预览 29 个部门、1380 名人员，暴露本人当前应用的部门/职位映射尚未建立。
- 根据本人既有部门稳定 ID 和实际职位证据维护映射后，配置版本为 4。
- 批次 13：真实 Worker 成功到 PREVIEW；完整性证明包含 29 个部门、1380 名人员、47 个显式/用户组用户以及 10 个部门范围。本人明细 `READY/UNCHANGED`，员工编号、姓名、部门 ID 和职位 ID 一致。
- 批次 13 包含其他未确认的目录差异；没有替管理员批量 APPLY、SKIP 或确认导入。该批次没有确认凭证、业务导入记录或数据权威切换。
- IAM 本人账号就绪核验为 READY，现有账号/授权/人员关联一致。这是已有账号核验，不是“新账号开通成功”的证据；真实新账号创建与导入后账号确认仍需另一个明确授权、满足条件的对象。
- 已在内置浏览器以本人真实飞书 SSO 登录本地 4175，同步中心可查看批次 13 并搜索到本人一致记录；只读预检返回 `conflicts_unresolved、decisions_incomplete`，确认业务导入按钮禁用。没有点击接受、跳过或导入。
- 真实浏览器发现局域网 HTTP 没有 `crypto.randomUUID()`，导致批次详情白屏。同步中心、批次确认、账号确认统一使用 `crypto.getRandomValues()` 生成 128 位请求幂等键，保持原有重试复用机制，不改 Session/权限/认证。新增缺 randomUUID 的回归测试先复现错误再通过，真实页面已复测不再白屏。

## 自动化证据

| 检查 | 结果 | 真实性边界 |
| --- | --- | --- |
| 提交前权限转换、财务转换、查询预算、配置初始化、模块边界及飞书读取组合 | 103 通过 | 使用独立 Pytest PostgreSQL，不操作原库 |
| 目录预览、确认、执行、独立账号、Feishu 单元组合 | 100 通过、1 跳过 | 飞书 HTTP/队列为测试边界；浏览器默认需显式启用 |
| `ORG_SYNC_BROWSER_E2E=1` 同步中心 + 用户组边界 | 8 通过 | 真实 ERP HTTP、PostgreSQL 和 Playwright；外部飞书 HTTP及队列仍替身 |
| 飞书客户端及新增用户组/末页单元测试 | 15 通过 | HTTP MockTransport；不能替代真实飞书结果 |
| Ruff check / format check | 通过 | 本次改动文件 |
| Django system check / makemigrations --check --dry-run | 通过 | 没有新增迁移或模型漂移 |
| Compose config | 通过 | 不输出带凭证的完整展开配置 |
| 本地 8080 与 4175 代理 live/ready | 200 | 真实数据库、Redis 健康检查 |
| 同步中心、幂等键 Vitest 组合 | 14 通过 | 含局域网 HTTP 缺 randomUUID 的渲染和请求回归 |
| 前端全量 Vitest | 61 个文件、560 项通过 | 测试请求使用契约级替身；不替代真实 ERP/飞书验收 |
| 前端 ESLint、TypeScript、Vite build | 通过 | build 保留既有 >500KB chunk 提示，没有关闭校验 |
| Nginx 与 Django 审批隔离 POST | 503 | 真实入口不回显 challenge，不放行事件 |

典型组合命令在 `apps/erp-server` 执行：

```powershell
uv run --env-file ../../.env pytest tests/test_permission_conversion.py tests/test_permission_conversion_settlement.py tests/test_permission_conversion_performance.py tests/test_sync_configuration_initialization.py tests/test_service_boundaries.py -q
uv run pytest tests/test_contact_group_scope.py tests/test_feishu_client.py -q
uv run --env-file ../../.env python manage.py check
uv run --env-file ../../.env python manage.py makemigrations --check --dry-run
```

测试数据库必须使用隔离配置，不能把原库当测试库。全量后端测试、真实新账号写入、真实审批回调及飞书写回不在本次通过结论中。未修改路由或 DTO，无需重新生成 OpenAPI；新增的是离线命令及公开内部服务。

## 后续必须完成

1. 明确授权全量目录差异处理范围；按稳定 ID 完成部门、职位和人员映射。已知冲突必须先解决，不按姓名批量猜测。
2. 从新的完整预览中逐项确认真实需要的变更，再执行首次业务导入及权威切换。本人“无变更”不是失败，也不能通过修改数据制造验收条件。
3. 导入成功后独立选人开通账号，校验重复提交、既有账号、停用和冲突情形。没有新对象时保留已有账号核验结论。
4. 准备公网 HTTPS 回调和平台匹配的加密/Verification Token；明确审批员工字段及稳定部门/职位映射，验证真实事件后再放开入口与处理开关。当前不创建临时公网隧道、不使用随机密钥冒充平台配置。
5. 飞书回写和机器人需另行提供授权测试对象、接收范围并完成验收，保持与 ERP 权限和操作审计一致。

本次数据库备份、授权预览凭证、真实身份核验及 UI 截图保存在仓库外私有目录；不纳入 Git。`.env` 和 `scratch/` 也不提交。发布源码与本记录经管理员确认后本地提交；远端推送另行授权。
