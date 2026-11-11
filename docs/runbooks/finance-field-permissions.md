# 财务字段权限显式转换

适用于已经完成基础 GRANULAR 切换的环境。LEGACY 环境必须先完成原有基础切换与业务权限拆分，不能把新财务码加入旧转换器自动展开。定义迁移只注册权限，不授予业务访问；新版本业务服务在转换完成前不得对普通用户开放。

本文是发布操作说明，不表示已对任何业务数据库执行命令。维护窗口、目标版本和数据库必须由发布操作者核实。

## 转换保留什么

- 来源是现有 PermissionScope、RoleProfile 权限成员和 AuthorizationBinding。角色名称、当前成员名单不参与推导，不复制为当前员工的个人授权。
- 保留 binding/person、self/all、effect、is_active、is_legacy_source、有效期、原原因和部门/人员 M2M。原始授权不修改、不删除。未来、过期、停用和历史行仍按原状态保存。
- 模块门槛 `iam.access_finance` 仅为入口，支持 all；本人来源转换为门槛 all 后，页面和字段仍保持本人范围。门槛不授予任何旧页面权限。
- 单页面禁止不转换为模块禁止。字段 view 禁止同时覆盖其 mask；旧环境没有独立脱敏允许，不自动新增 mask allow。编辑、原件保留既有业务操作与页面、公司、项目和完整分组范围。
- 来源表 `modules/iam/finance_conversion_catalog.py` 显式列出有限字段与旧路径。新增字段或操作未登记时阻止转换，不按资源通配授予。
- 报价处理的 resolution_evidence_url 原件权限仅保留旧的自填链接展示/打开能力，不授权链接指向的受控文件字节。发票 invoice_file 只按已审阅票面内容依赖；后续已收/未收/收款状态不属于其依赖。

公共服务为 `iam.preview_finance_field_permissions(actor)` 与 `iam.apply_finance_field_permissions(actor, fingerprint, reason=...)`。它们只接受数据库中真实、有效、未到离职截止时间且非集成主体的超级管理员。新命令默认只读预览，不会改运行模式。

## 停服、备份与版本化发布

1. 固定审核通过的前后端、迁移、权限目录和转换器版本。保留上一版本镜像、构建产物、部署配置与数据库恢复说明。热加载目录必须在维护窗口内整体更新，不能先替换业务代码再等授权转换。
2. 停止对外业务写入及旧/新应用进程，并停止相关 Celery worker、beat、同步和外部事件消费者。保持数据库可供维护命令访问。不要在本步骤猜测 Compose 服务名；使用该环境已审核的部署清单。
3. 对 PostgreSQL 做完整一致性备份，记录备份校验与可恢复性；记录 AuthorizationRevision、BusinessPermissionCutover 模式及现有转换回执。保留 TOS/附件配置及引用，禁止在此次转换中迁移或删除文件。
4. 在目标版本的 ERP 环境，完整执行迁移图：

   ```powershell
   python manage.py migrate
   python manage.py check
   python manage.py makemigrations --check --dry-run
   ```

   不编辑已应用迁移、不跳过分支、不只迁移 IAM 单一应用。0031–0034 等定义迁移及 0035 财务／诊断权限汇合迁移不代替授权转换。

5. 使用真实有效超级管理员 ID，只读生成预览并将完整输出留在受限的发布审阅位置：

   ```powershell
   python manage.py refine_finance_field_permissions --actor-id <管理员UserID>
   ```

6. 逐项审阅 `sources`、`role_changes`、`comparisons`、`original_evidence`、`blockers` 和 fingerprint。`comparisons` 使用字段运行时求值器检查本人、他人和未知负责人，原页面/公司/完整分组条件保持不变；来源的时间、选择器及字段前提另做结构证明。它不是当前成员快照，也不声称已在线读取所有外部文件。
7. 仅在 `can_apply=true` 且所有来源变化已经核对后，在同一停止写入窗口应用原指纹：

   ```powershell
   python manage.py refine_finance_field_permissions --actor-id <管理员UserID> --apply-fingerprint <审核指纹> --reason "财务字段发布，保留已核对旧来源"
   ```

   指纹包含授权版本、权限/角色/绑定/范围、M2M、目录/来源表、来源内容证明及规则版本。改变来源、角色或证明后必须重新预览，不能复制旧指纹强行重试。应用取得结构锁与状态/版本行锁，以单个事务复制权限、更新版本、写回执和审计；失败全部回滚。
8. 保存回执的 scope_ids、source_mappings、revision、fingerprint。回执位于 `BusinessPermissionCutover.mapping.finance_field_permissions_v1`；审计动作为 `authorization.finance_fields_converted`。一次应用最多新增 10,000 条范围，超限会阻止应用，不能自行去掉门禁或分次套用同一个一次性回执。
9. 完成同版本前端、后端及生成契约的发布后，先恢复受控验收入口，再用普通授权账号验收：本人/他人财务行、独立项目金额、客户只读及仅创建、公司边界、字段隐藏/禁止、真实可用原件、越权整笔拒绝、现有审批/状态/幂等。超级管理员不能代替普通账号验收。确认后再恢复 worker、beat、同步和流量。

## 阻塞项处理

| kind | 具体含义 | 处理方式 |
| --- | --- | --- |
| missing_permissions / catalogue_coverage | 未完成迁移或新字段/动作未有来源分类 | 完整迁移；由代码审阅补有限来源证明，不做启动自动授权。 |
| source_collision | 同一 binding+目标码无法表达不同时间窗、范围或标记 | 不把间断窗口合并成 min/max。只接受其他条件完全相同的 all/self 精确并集；其余由管理员重新设计保留语义的绑定后重新预览。 |
| dormant_source | 旧角色没有该来源码，新增目标码将使原潜在范围生效 | 核查旧角色与范围的历史原因；禁止为了转换成功把潜在权限全部激活。 |
| target_conflict / role_conflict | 已有目标授权不是此次来源的精确副本 | 人工核实独立新授权，保留审计；转换器不覆盖或删除它们。 |
| additional_field_prerequisite | 旧路径无法证明新增字段/原件依赖 | 输出具体 source_ids、字段权限和 action。普通收款证据可能缺整笔现金事实；非 INVOICE 类不透明证据/验收 URL 可能缺后续台账事实。这是保守原件策略与旧路径的差异，不等于已保留旧原件。不得补授不存在的来源来使预览通过。 |
| alternative_path_deny | 页/操作禁止被复制为共享字段禁止后，会封禁另一条独立旧路径 | 例如发票页面禁止与独立报价差额金额读取。预览包含两侧来源和目标码；需要明确的策略裁决或更细的路径设计。不同个人或不重叠时间窗不当成同一冲突。 |
| unknown_owner_semantics | 旧 all 减 self 允许未知 PM，而新字段默认拒绝未知 owner | 核实实际数据归属；不能猜负责人或扩大为 all。 |
| original_content_unmapped | 已有、原本具备配置资格的受控审批附件，内容不能由配置控件证明 | 只读证明按现有映射 ID/有限结构分类；修正并审核明确来源映射，未知控件仍不通配授权。没有受控附件或旧配置本来不可用不冒充新权限收回。 |
| unsupported_source_scope / field_semantics_changed | 来源范围不支持，或运行时字段结果与旧路径不等价 | 核查数据与有限规则；不把被忽略的旧范围激活。 |
| plan_too_large | 超出有界事务上限 | 保持停服或恢复兼容旧版本，另行审核批次方案。不可部分应用本命令。 |

阻塞未解决时停止本次发布，保留兼容旧版本服务。对某个差异选择收紧或扩大授权是新的授权决定，必须明确审阅；不能将它伪装为“等价转换”。不要手工伪造回执或删除 blockers。

集成原件证明入口 `integration.finance_original_conversion_evidence(actor)` 同样限真实有效超级管理员，分批读取本地记录，仅输出技术记录/版本/公司/配置标识、旧资格、known/blocked 原因与证明摘要。它不访问飞书/TOS、不输出原文/金额/文件 token；实际下载仍在请求时核对外部来源、当前权限及文件用途。

## 回执重试、撤权与回滚

同一管理员使用原指纹重复 apply 只返回原回执，不重建任何授权。后来停用/删除范围、移除角色权限都不会被重试恢复。另一管理员或不同指纹不能占用旧回执。要修正新授权，走正常审核的授权修改流程。

应用前失败：事务没有授予；保持维护状态，修复原因后重新预览。代码或迁移已更新时，不能恢复半套旧进程。

应用后异常：先阻断写入，按备份与对应版本恢复方案整体恢复兼容代码/数据库/配置，或审核明确的补偿性授权变更。恢复数据库会丢失备份后的业务写入，必须先评估并保存这些变化。不要自动删除源权限、反向重写旧迁移、将 cutover 改回 LEGACY、删除一次性回执后重跑，或使用旧回执恢复已撤销的权利。

本轮开发验证限定隔离 PG18/Redis；未在业务库迁移、转换或切换服务。发布操作者仍需核对目标提交的完整 CI 与普通账号验收证据。
