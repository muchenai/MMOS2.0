# 人员关联后的审批展示刷新

人员身份关联的成功回执与审批展示刷新独立。`APPLIED` / `UNCHANGED` 只说明所选应用的身份已核验；不会创建账号、修改 HR 人事数据或执行审批。

## 刷新范围与状态

显式选择 HR 关联并成功核验的人员事务保存 `display_refresh_status=PENDING`，提交后投递 `refresh_person_link_approvals_task(item_id)`。只选通讯录关联时保持 `NOT_REQUESTED`，不请求刷新，既有 HR 映射也不会使其自动刷新。服务入口为 `integration.services.refresh_person_link_approvals(item_id)`，供后台任务使用，不是人员写入或审批执行入口。

刷新必须有该明细的有效 `hr` 成功回执，且映射、当前人员身份及当前应用/租户/公司仍一致。登录应用与 HR 应用可以配置为同一个应用；必须存在明确的 `hr` 回执，不能用仅有的 `login` 回执代替。

只检查本系统已收到并已验证的审批事件，每个实例取最新事件。首次执行冻结事件主键上限，按主键游标每页最多 20 条；后续新收到的事件继续由既有观察调度处理。已关联其他人员的展示不读取、不修改。对未匹配事件只读取得明确主体，与已核验身份一致后才更新展示；表单主体不明确时不以发起人兜底。同一份只读结果在本次 enrichment 内复用。

`PersonIdentityLinkItem.display_refresh_context` 持久化 `cursor`、`ceiling`、`check_version`、`attempt`、`token`、`lease_until`、`error_code`。租约 120 秒，每次 worker 的读取时间预算 90 秒；分页完成后继续投递。每个待处理页最多初次执行加 3 次瞬时故障重试；连续预算耗尽且游标无进展同样受四次上限约束。读取后和落库前重新核对租约、配置与核验回执。

worker 丢失后，活动租约下的 late-ACK 重投会在事务提交后安排“剩余租约秒数向上取整再加 1 秒”的延迟续作，而非直接确认后丢失后续执行。队列接受发布后才保存 `recovery_token`；同租约重复重投不会再次发布，发布前进程退出也不会阻止下一次重投安排续作。当前 worker 在读取期间租约到期时同样自动续排。延迟任务按原游标、事件上限、检查版本与四次尝试上限恢复，第四次已耗尽则直接失败、不增加 HTTP 读取。队列发布失败只将刷新标记为 `FAILED/queue_unavailable`。无需新增 Beat 扫描。

终态为 `SUCCEEDED` 或 `FAILED`。失败只保存固定安全错误码，不回滚身份映射；需要新的核验刷新时重新预检并确认，已有正确映射返回 `UNCHANGED`。队列故障记录 `queue_unavailable`。该流程不修改审批观察事件、不生成 `ApprovalEvidence` 或 `PersonnelChange`，也不修改 HR 处理开关。

## 旧人员 PUT 兼容约束

`PUT /api/v1/integrations/feishu/configs/{config_id}/mappings/persons/{person_id}` 仅保留精确无变更读取兼容，任何创建或替换均须走人员关联预检确认。原部门、职位 PUT 不变。

人员 PUT 增加 `preview_item_id`、`preview_version`。`preview_version` 是该明细所属批次在确认后持久化的 `batch.version`；它不是映射版本，也不是客户端声明的可信证据。服务端要求明细属于当前操作者与目标人员，且具有成功执行回执。当前配置版本、人员任职版本、映射版本和所有身份字段都必须准确匹配，重新检查当前映射维护和人员读写范围。通过后只返回当前映射，不递增版本、不写映射或审计。缺少有效依据返回 409，字段不合法返回 422，无权限/不可见返回 403/404。

现有目录导入使用独立服务 `integration.services.apply_confirmed_directory_person(actor, item_id)`。它只接受已存储且正在执行的目录确认明细 ID，重新检查确认来源、租约、版本、摘要及权限，再按该存储明细调用原 HR 导入命令并维护映射。命令幂等键仍为 `directory-item:<item_id>`。此入口没有 HTTP 路由，不接受客户端 source receipt、人员 ID 或绕过校验的布尔参数。它不用于新的人员关联流程。

人员旧编辑器的交互迁移由人员关联工作台接管；后端不会继续接受其手填身份写入。
