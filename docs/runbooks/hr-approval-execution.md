# 人事审批自动生效

## 范围与启用规则

转正、调岗、离职由独立 HR 飞书应用读取。只处理**首次启用起点之后新发起**的审批；以飞书官方详情返回的创建时间为准，缺失时停在待处理状态。旧 `OBSERVED` 原始记录保持原样，不通过修改其状态释放历史审批。

转正和调岗按北京时间生效日零点执行；离职在最后工作日次日零点执行。未来生效计划到期前重新读取飞书、校验人员版本和授权。拒绝、撤销或反审不会被当成审批通过；已生效后的反审进入人工补偿，不自动恢复任职或登录。

已接受的可信离职计划到达截止时，即使生效 Worker 尚未运行，也会拒绝现有 Session、新 SSO 和代表人员的即时业务授权（包括管理员）。范围包含明确人员关联，以及审批来源同租户、精确员工编号的预开通 LoginGrant；不按姓名或邮箱匹配，也不自动补建绑定。异步人员关联任务在执行前及外部读取后的落库事务内重新检查同一授权，因此截止前确认不构成截止后写入凭证。受限 HR 集成主体继续单独校验其授权，能够执行到期离职。

实际撤权保留身份绑定历史，停用账号及 LoginGrant、递增 auth_version 并记录安全审计。账号已关联其他人员，或关联账号的工号/租户冲突时，自动生效事务回滚并进入异常处理；先人工核实身份，不自动覆盖关联或跨租户撤权。取消尚未到期计划会解除未来截止；已到期计划的反审仍保留截止并转人工补偿。

自动审批独立于目录导入的 `authority_mode`、`approval_enabled`、`writeback_enabled`。开启它不会切换目录权威源、创建登录授权或向飞书审批写回。

## 升级与进程

先备份现有数据库，在新镜像执行完整迁移图，再更新 API、接收器与专用进程；本次新增 HR `0020_probation_status`、integration `0022_hr_approval_execution`。与人员账号关联功能合并后，须同时执行该功能的迁移分支，并到达 `0026_merge_hr_execution_person_links`；这条空迁移仅汇合依赖，不修改既有数据。不能让旧镜像访问新功能，也不能删除数据卷来完成升级。

API 运行环境使用 `FEISHU_APPROVAL_APP_PROFILE=hr`、`FEISHU_APPROVAL_PROCESSING_ENABLED=true`、`FEISHU_APPROVAL_EXECUTION_ENABLED=true`，并配置 HR 应用凭据和允许的租户。HTTP 审批回调仍保持隔离。

专用 Compose：`deploy/compose/compose.hr-approval.yaml`。通过 `MMOS_HR_RUNTIME_IMAGE` 指定含本次迁移及代码的已验证镜像。接收器设置 `FEISHU_APPROVAL_EXECUTION_ENABLED=true` 后，只投递独立的核验任务，原始回执仍为 OBSERVED。接收器不需要旧业务处理开关。

```powershell
$env:MMOS_HR_RUNTIME_IMAGE='<已验证的新镜像>'
$env:FEISHU_APPROVAL_EXECUTION_ENABLED='true'
docker compose -f deploy/compose/compose.hr-approval.yaml --profile execution up -d listener display-worker display-scheduler execution-worker execution-scheduler
```

此命令仅启动人事专用进程；执行 worker 只消费 `hr-approval-execution` 队列，执行 scheduler 只安排新实例扫描及到期/失败恢复两项任务，不启动全局 Beat。扫描按官方最多十小时窗口分页，保留中间游标与错误，成功完成窗口后才推进水位。

进程就绪不等于业务配置已开启。API 的运行开关预检也不代表 worker 健康检查成功；上线时须确认 worker、scheduler 和接收器均存活、队列可达，并完成一条新审批验收。

## 页面操作

1. 为指定管理员显式授予 `integration.configure_hr_approvals`；不自动扩大现有角色。查看审批/异常还需 `integration.view_approval_events` 与 `hr.view_people` 的范围交集。
2. 进入“飞书同步中心 → 人事审批自动生效”，保存审批类型与授权有效期。调岗前维护飞书部门、职位选项到 ERP 目标的显式映射；目标读取及编辑仍校验组织权限和版本。
3. 执行预检；仅保存草稿不会启用。预检通过后明确确认开启，服务器记录不可回填的首次起点，生成无密码、不可交互登录的受限执行主体及有期限的授权。
4. 在审批列表/详情查看实际状态、生效时间、变更前后及安全错误提示。配置页“执行核验记录”可分页查询尚未取得详情的失败任务；这类任务不能按未知身份越权展示给部门范围账号。
5. 失败时先修正飞书读取权限、人员映射或授权，再明确“重新核验”。重试有限且幂等，始终重新读取官方详情，不接受前端传入审批表单作为执行证据。首次读取失败允许再次核验，核验后仍严格排除启用前审批。业务版本冲突仍需人工核对，不自动覆盖。

暂停及过期会阻止后续执行。恢复沿用首次启用起点；不会补齐启用前历史。恢复后核验启用范围内的审批仍受当前状态、人员版本及有限重试约束。

## 回退

先在页面暂停，再停止 execution-worker/execution-scheduler，并关闭 API/接收器的新开关。保留新表、原始观察、证据、审计和已生效业务记录。暂停不会撤销已执行的人事变更，也不会解除已经接受的离职访问截止；此类修复须人工审核。代码回退不能通过恢复旧数据库快照覆盖后续业务数据。

## 验证边界

隔离 PostgreSQL 18/Redis 与合成 HTTP 协议用于自动测试，真实 Django Session/CSRF 和浏览器表单用于端到端验证。合成验收不代表真实飞书应用权限或线上新审批已验收。测试命令为 `tests/e2e/run-hr-execution-e2e.py`，拒绝外部 E2E 地址并使用独立随机测试库。
