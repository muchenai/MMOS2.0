# 历史客户公司主体核对作业

此工具用于明确来源的人工核对，不做名称匹配、自动拆分联系人或税号自动合并。默认只读。不得直接在生产执行本文示例；先使用显式合成数据或获批离线副本验证。

## 权限和执行边界

执行人和审核人均须有独立 `annotation.reconcile_customer_companies` 权限。它是 manual-only 权限，升级和旧权限转换不会自动授予。还需客户查看/维护以及各对象的项目、联系人、拜访/申请可见范围；项目补填需 `change_project_company`，联系人补填需 `manage_customer_contacts`。复制旧客户财务资料需要相应客户字段完整读取权限。账户被撤销后不能用旧清单继续执行。

预检仅输出稳定 ID、版本、摘要、关联 ID、状态、时间和计数，不导出拜访正文、工资、简历、税号或金额明细。摘要参与完整字段变化检测。合同 `ContractReadRecord.company_id` 指我方经营组织，预检明确标记 `operating_company_id`，只能作为来源清单，不参与客户公司主体写入。旧 JSON Invoice、ProjectAcceptance、ProjectRequirement 和引用行同样只盘点，不猜测结构。

## 1. 形成来源清单

`source-models.json` 是明确对象数组（不填写该参数会盘点全部受支持对象；任一对象无读取权限会拒绝整次导出）：

```json
[{"model":"customer","id":101},{"model":"project","id":201}]
```

```powershell
python manage.py customer_company_preflight --actor 7 --sources source-models.json > preflight.json
```

保留原导出和其文件 SHA256。预检不会写业务、审计或核对记录。`original` 是脱敏原引用；`record_digest` 绑定完整原行，`digest` 还绑定双向直接引用行。当前原始业务记录继续保存正文和财务事实。

## 2. 审阅并制作 manifest

从预检逐项复制全部原字段，保留 `model/id/version/original/record_digest/references/digest`，增加以下字段。不要手工修补来源摘要或伪造已审核状态：

```json
{
  "batch_key": "customer-history-reviewed-2026-11-10-01",
  "items": [{
    "key": "project-201-review-1",
    "model": "project", "id": 201,
    "version": 1, "original": {}, "record_digest": "COPY_FROM_PREFLIGHT",
    "references": [], "digest": "COPY_FROM_PREFLIGHT",
    "action": "attribute",
    "target_customer_id": 301, "target_customer_version": 2,
    "target_company_id": 401, "target_company_version": 3,
    "reviewer_id": 7, "reviewed_at": "2026-11-10T08:00:00+08:00",
    "evidence": [{"reference":"approved-document:stable-id", "digest":"64_HEX_SHA256_OF_REVIEWED_EVIDENCE"}]
  }]
}
```

上例占位符不可直接执行。证据用可追溯文档/授权核实记录标识与 SHA256，不把拜访正文或敏感业务全文放入 reference。目标版本由有权正常查询取得，不依据名称猜测目标。

支持动作：

- `create_subject_from_source`：来源必须是有明确真实全称和非空税号的 Customer；显式选择上层 Customer。目标公司 ID/version 为空。沿用来源 ID、编号、创建时间、原始税号和财务字段；ID/编号或保留编号冲突会失败，规范化税号重复必须改为显式 canonical 公司映射。编号不会静默重分配。
- `attribute`：Customer 来源映射、Project/CustomerContact 首次空主体补填，或 Visit/已通过申请/AcceptanceBatch/已通过组/BillingRequest/SettlementInvoice 的独立历史归属。现有有效主体禁止覆盖。项目和联系人当前归属补填保留原标识、编号、创建时间并增加版本；其他业务原行和快照不写，新增不可变侧表。
- `retire_alias`：显式将旧 Customer 标记为目标统一客户的来源别名；必须没有任何尚挂在旧客户的当前项目、联系人、公司、需求或未完结申请。旧客户不删除；新业务候选不再显示别名，历史详情仍可追溯。存在未解决关联时保留可见并报告原因。

联系人依据须覆盖申请、当前角色、角色历史和拜访。组成员必须已逐项明确为同一公司。建议分阶段审阅：客户公司 → 项目/联系人 → 拜访/验收 → 组/开票待办 → 发票 → 可退役来源别名。前一阶段改变被后一阶段摘要引用的原行时，重新预检后一阶段，不能重用过期摘要。

## 3. 只读试运行与明确执行

```powershell
python manage.py customer_company_reconcile reviewed.json --actor 7
python manage.py customer_company_reconcile reviewed.json --actor 7 --apply
```

未指定 `--apply` 只验证，返回 `READY` 或 `PENDING`，不会写核对记录。已完成同一 batch/item 的相同清单返回真实 `APPLIED` 回执。`--apply` 每项独立事务，记录审核人、审核时间、执行人、结果、来源摘要、证据、实际目标和失败原因，调用 audit 公共服务保存脱敏审计。

每项应用前锁定结构变更以及受支持来源表，并重新验证来源全字段/直接引用图、目标版本和权限。表锁为 `SHARE ROW EXCLUSIVE`，5 秒获取超时；这是维护作业，可能短暂阻塞这些表的写入，应使用小批量和维护窗口。不是在线无影响迁移。单项成功后释放锁，后项失败不回滚前项。源记录身份和各金额字段摘要在单项前后核对，变化则整项回滚。公司及核对记录是预期新增项。

## 4. 失败、续跑和复核

保留原清单直接重跑，已成功项复用回执，未完成项重新检查。改变相同 batch/item 的来源、目标或证据产生 `IDEMPOTENCY_CONFLICT`；重新审阅后使用新 item key（或新 batch）。退出码非零表示仍有 PENDING，不代表此前成功项被回滚。

常见原因：`STALE_SOURCE`、`STALE_TARGET` 要重新读取和审阅；`EFFECTIVE_RELATION_USE_CORRECTION` 转正常更正流程；`UNRESOLVED_GROUP_MEMBERS` 先逐成员核对；`RELATED_COMPANY_CONFLICT`/`HISTORICAL_COMPANY_CONFLICT` 不得改写组或历史来消除；`EXPLICIT_CANONICAL_REQUIRED` 明确核实唯一主体；`UNRESOLVED_CURRENT_BUSINESS` 保持旧客户在当前列表中；`CONCURRENT_OR_UNIQUE_CONFLICT` 检查冲突后续跑。进程意外中止时，已提交项仍在，正在执行项由事务回滚。

已确认发票的票面、购买方、税号、金额和回款快照不会从当前主档补写。主体侧表只提供已审核的公司归属和基础名称；新开票、待开票同步和账期重算沿已验证公司执行，当前关系矛盾继续拒绝。历史不确定项保留待核对，不会用上层客户财务字段兜底。

核对人应比较预检来源清单、每项实际回执及业务原始 ID/金额；在授权财务界面复核金融事实，通用终端输出仅显示摘要。本实现没有自动授予权限、生产数据执行、自动更正工作流或自动合同映射。
