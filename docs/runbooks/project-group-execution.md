# 项目自动建群执行与人员过滤

## 执行开关

自动建群同时需要租户建群配置启用、所选额外部门、人员及可信身份配置有效（额外选择可留空，默认加入项目角色人员和发起人），以及服务器与业务 Celery worker 的 `FEISHU_PROJECT_GROUPS_ENABLED=true`。

- 公网后端：`deploy/compose/compose.public-tunnel.yaml` 的 backend.environment，私有环境文件为 `.data/mmos-public/runtime.env`。
- 局域网后端及原业务 worker：`scratch/lan-runtime-env.ps1`，分别由 `scratch/run-lan-backend.ps1`、`scratch/run-directory-worker.ps1` 加载。
- 环境变量变更后必须重新创建容器或重启进程；仅修改文件不会更新已经运行的 worker。
- 现有业务 worker 消费默认 `celery` 队列；HR 展示 worker 消费独立队列，本次没有改变其配置，也没有新增 Beat。

项目设置中的开关只控制业务配置；服务端执行开关用于运维控制，配置页面会显示其状态。

## 已确认的成员规则

立项提交时保留完整成员快照。实际建群前，通过项目应用调用飞书通讯录批量查询，读取所有拟入群人员的 `is_resigned` 和 `is_frozen`。

- 任一标记为 true 的非群主人员不加入群；有效人员继续加入。
- 若项目责任 PM 被标记为已离职或已冻结，直接阻断建群（`pm_inactive`），不创建缺少 PM 或由机器人代任群主的群。
- 原审批名单及指纹保持不变；独立保存排除人员的内部 ID、状态原因及审计记录。
- 返回缺人、重复人员、状态字段缺失或类型不正确时停止建群，不把未知状态当作正常。
- 有效人员为空时不创建空群。
- POST 前原子保存实际排除名单、预期群主（`owner_person_id`）及调用标记；建群时通过 `owner_id` 直接指定责任 PM 为群主（`set_bot_manager` 默认 `false`）；成功后核验群名、群主（`owner_id`）、租户、完整有效成员集合和机器人在群状态。
- 已观察到群的后续核验沿用保存的有效名单，不重新创建或按新的人员状态改写原结果。

需要项目应用具备读取员工状态的通讯录权限及相应可见范围，另需原有建群、读群和读群成员权限。官方接口：
[批量获取用户信息](https://open.feishu.cn/document/contact-v3/user/batch)、[创建群](https://open.feishu.cn/document/server-docs/group/chat/create)。

## 链接展示

项目主库新增“项目群”列，也可从列配置控制显示；项目详情的飞书项目群区域提供“打开项目群”。仅 `SUCCEEDED` 且取得合法群 ID 时展示飞书 AppLink；结果未知、失败或处理中显示状态。

AppLink 用于打开已有群聊，并不赋予新的入群权限。

## 失败恢复边界

普通页面只有查询结果的刷新操作，不提供盲目重建。

服务维护入口 `integration.services.resume_project_group_creation` 默认只允许恢复执行前被开关拦截且未发起外部调用的任务。操作人明确授权后，可通过 `allow_confirmed_rejection=True` 恢复飞书已经明确拒绝、没有群 ID、审批与身份快照仍有效且投递未达上限的任务。

此入口不暴露为用户 API 或 Assistant 工具。结果未知、超时、已有群 ID、超过投递预算或快照失效时禁止通过该入口重建；已观察到群只允许只读核验。恢复操作保留审计，不能重置投递预算。

## 2026-10-19 发布记录

- 后端镜像 `mmos-public-backend:20261019-project-group-status`，基于已上线的 `20261019-pmo-subproject`，仅覆盖九个建群相关文件，保留子项目立项修复。
- Migration `integration.0021_projectgrouprequest_excluded_members` 为新增 JSON 字段；发布前核对业务库已应用完整迁移图，Django check 通过。
- 更新前业务库备份：`D:/work/mmos-private-backups/20261019-project-group-status/before.dump`，仅当前运行账号与 SYSTEM 可访问；已验证归档可读，未声称完成恢复演练。SHA256：`8BAC31ACD0DBC277ADB8EA076EBAADF05D49DDFA5AFCE11768B91209E1B8A01C`。
- 公网前端：`/var/www/mmos-public/releases/20261019-project-group-status`，保留前一版哈希资源；`current` 已原子切换。构建保留已发布的子项目页面修改，没有发布其他工作区页面改动。
- 项目 `C0004202610190001` 的原请求已受控恢复一次，最终 `SUCCEEDED`：原名单 6 人，排除 1 名飞书已离职且冻结人员，核验有效成员 5 人；原快照指纹不变。
- Ruff、Django check、迁移漂移、OpenAPI 契约、ESLint、TypeScript、相关后端及 Vitest 回归通过。公网实际静态资源的项目群链接 Playwright 通过（接口为合成数据）；真实建群结果另外通过飞书读取核验。
- 公网、局域网及 8080 readiness 均为 200，数据库和缓存正常；业务 worker 与独立 HR worker 均回应，队列不重叠。

回退前端到 `/var/www/mmos-public/releases/20261019-pmo-subproject`，后端到 `mmos-public-backend:20261019-pmo-subproject`；同时恢复业务 worker 对应源码。新增字段可保留，不得恢复旧业务库覆盖新记录，也不得删除已成功的群或任务来触发重建。
