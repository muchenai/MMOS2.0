# 索引设计

> **状态：已被2026-09-03范围收敛决策替代。** 本文件保留为历史设计草案，包含当前不建设的CRM、合同、财务、考勤等范围，不得据此创建Model或Migration；当前范围以[`docs/domain/scope.md`](../domain/scope.md)和ADR-0003为准。

| 表名 | 索引名 | 索引类型 | 字段及顺序 | 对应查询场景 | 设计理由 |
| --- | --- | --- | --- | --- | --- |
| organization_department | uq_org_department_company_code | 唯一 | company_id, code | 按公司维护部门编码 | 公司内稳定业务键 |
| organization_department | ix_org_department_parent_status | 普通 | parent_id, status, valid_to | 组织树查询 | 父部门等值在前，状态和有效期过滤在后 |
| hr_employment | uq_hr_employment_company_employee_no | 唯一 | company_id, employee_no | 员工编号精确匹配/飞书SSO绑定 | 员工编号仅公司范围唯一 |
| hr_employment | ix_hr_employment_status_hire | 普通 | company_id, employment_status, hire_date DESC | 在职员工列表 | 先隔离公司和状态，再按日期排序 |
| hr_assignment | ix_hr_assignment_department_active | 普通 | department_id, effective_to, is_primary | 部门在岗人员 | 支持当前主岗位过滤 |
| hr_assignment | uq_hr_assignment_primary_active | 条件唯一 | employment_id WHERE is_primary=true AND effective_to IS NULL AND is_deleted=false | 当前主任职 | 同一任职只能有一个当前主岗位 |
| hr_assignment | ex_hr_assignment_effective_range | 排斥约束 | employment_id WITH =, daterange(effective_from, effective_to, '[)') WITH && | 任职有效期 | 防止同一任职组织履历时间重叠 |
| hr_emergency_contact | uq_hr_emergency_primary_active | 条件唯一 | person_id WHERE is_primary=true AND valid_to IS NULL AND is_deleted=false | 当前主要紧急联系人 | 每人最多一个主要联系人 |
| payroll_bank_account | uq_payroll_bank_primary_active | 条件唯一 | person_id WHERE is_primary=true AND valid_to IS NULL AND is_deleted=false | 当前工资卡 | 每人最多一个有效主工资卡 |
| iam_feishu_identity | uq_iam_feishu_identity_app_tenant_open | 唯一 | app_id, tenant_key, open_id | 飞书SSO定位 | 不同应用open_id不可混用 |
| iam_feishu_identity | ix_iam_feishu_identity_employee_no | 普通 | tenant_key, employee_no_snapshot, status | 按飞书工作号匹配 | 先租户后员工编号 |
| iam_user_groups | iam_user_groups_user_group_uniq | 唯一 | user_id, group_id | 角色成员去重 | 复用Django自动中间表约束 |
| iam_user_user_permissions | iam_user_user_permissions_user_permission_uniq | 唯一 | user_id, permission_id | 用户直接权限去重 | 复用Django AbstractUser自动中间表约束；仅限受控例外 |
| iam_user_group_scope | uq_iam_user_group_scope_membership_company | 唯一 | user_group_id, company_id | 角色公司范围 | 防止同公司范围重复授权 |
| django_content_type | django_content_type_app_label_model_uniq | 唯一 | app_label, model | 权限内容类型定位 | 复用Django contenttypes框架约束 |
| auth_group_permissions | auth_group_permissions_group_permission_uniq | 唯一 | group_id, permission_id | 权限装载 | 复用Django角色权限约束 |
| crm_customer | uq_crm_customer_company_code | 唯一 | company_id, customer_code | 客户编号查询 | 公司内唯一 |
| crm_customer | ix_crm_customer_company_name | 普通 | company_id, name | 客户名称搜索 | 配合pg_trgm GIN可选优化模糊检索 |
| crm_opportunity | ix_crm_opportunity_owner_stage | 普通 | company_id, owner_user_id, stage, expected_close_date | 销售漏斗 | 匹配常用权限和阶段过滤 |
| project_project | uq_project_company_code | 唯一 | company_id, project_code | 项目精确定位与同步 | 项目名称不得作为同步键 |
| project_project | ix_project_company_status_manager | 普通 | company_id, status, project_manager_user_id, updated_at DESC | 项目列表及权限过滤 | 等值过滤在前，排序在后 |
| project_project | ix_project_customer_status | 普通 | customer_id, status, updated_at DESC | 客户项目列表 | 客户维度高频 |
| project_member | ix_project_member_employment_active | 普通 | employment_id, status, end_date | 项目成员数据权限 | 按当前员工查可见项目 |
| project_worklog | uq_project_worklog_member_date | 唯一 | project_id, employment_id, work_date | 按日工时去重 | 防重复填报 |
| contract_contract | uq_contract_company_no | 唯一 | company_id, contract_no | 合同编号查询 | 公司内唯一 |
| contract_contract | ix_contract_customer_status | 普通 | customer_id, status, signed_date DESC | 客户合同列表 | 匹配查询和排序 |
| acceptance_acceptance | ix_acceptance_project_status | 普通 | project_id, status, accepted_at DESC | 项目验收查询 | 项目与状态为等值条件 |
| finance_invoice | uq_finance_invoice_code_no | 唯一 | invoice_code, invoice_no | 发票去重 | 发票代码为空时另以号码规则校验 |
| finance_invoice | ix_finance_invoice_status_date | 普通 | status, issued_date DESC | 开票台账 | 状态过滤+时间排序 |
| finance_receivable | ix_receivable_project_status_due | 普通 | project_id, status, due_date | 项目应收和逾期 | 支持OPEN+到期范围 |
| finance_receipt | ix_receipt_customer_date | 普通 | customer_id, received_date DESC | 客户回款查询 | 客户等值+日期排序 |
| finance_receipt_allocation | uq_receipt_allocation_pair_no | 唯一 | receipt_id, receivable_id, allocation_no | 核销幂等 | 允许撤销后新增新序号 |
| time_punch_raw | uq_time_punch_tenant_record | 唯一 | tenant_id, record_id | 打卡同步幂等 | 飞书租户内记录唯一 |
| time_punch_raw | ix_time_punch_employee_time | 普通 | employment_id, punch_time | 员工打卡流水 | 人员等值+时间范围 |
| time_daily_result | uq_time_daily_employee_date | 唯一 | employment_id, work_date | 每日结果去重 | 每天每任职一条 |
| time_employee_shift_assignment | uq_time_shift_assignment_employee_from | 唯一 | employment_id, effective_from | 排班版本 | 同一天仅一个新排班版本 |
| time_monthly_summary | uq_time_monthly_employee_month | 唯一 | employment_id, month | 月度汇总 | 每员工每月一条锁定快照 |
| time_monthly_summary | ix_time_monthly_month_status | 普通 | month, status, employment_id | 月度考勤处理 | 月份范围先行 |
| payroll_period | uq_payroll_period_company_month | 唯一 | company_id, month | 工资月份 | 每公司每月一个期间 |
| payroll_payslip | uq_payroll_payslip_batch_employee_revision | 唯一 | batch_id, employment_id, revision_no | 工资单版本 | 历史版本不可覆盖 |
| payroll_payslip | uq_payroll_payslip_current | 条件唯一 | batch_id, employment_id WHERE is_current=true AND is_deleted=false | 当前工资单版本 | 每批次员工仅一个当前版本 |
| payroll_employee_config | uq_payroll_employee_config_from | 唯一 | employment_id, effective_from | 员工方案版本 | 生效月唯一 |
| payroll_employee_item | uq_payroll_employee_item_from | 唯一 | employee_config_id, item_id, effective_from | 员工薪资项版本 | 生效月唯一 |
| payroll_payslip | ix_payroll_payslip_employee_current | 普通 | employment_id, is_current, status | 员工查看工资单 | 本人范围查询 |
| integration_inbox_event | uq_inbox_provider_event | 唯一 | provider, event_id | Webhook幂等 | 拒绝重复事件 |
| integration_inbox_event | ix_inbox_status_received | 普通 | status, received_at | 失败事件重试扫描 | 状态等值+时间范围 |
| integration_source_record | uq_source_base_table_record | 唯一 | base_token, table_id, record_id | 飞书Base来源定位 | 完整来源身份 |
| integration_sync_batch | ix_sync_batch_resource_status_time | 普通 | resource_type, status, started_at DESC | 同步任务监控 | 按资源和状态筛选 |
| audit_operation_log | ix_audit_operation_object_time | 普通 | business_type, business_id, occurred_at DESC | 对象操作历史 | 对象等值+时间倒序 |
| audit_operation_log | ix_audit_operation_actor_time | 普通 | actor_user_id, occurred_at DESC | 用户行为审计 | 用户等值+时间倒序 |
| audit_data_change_log | ix_audit_change_record_time | 普通 | table_name, record_id, changed_at DESC | 记录变更历史 | 表+记录+时间 |
| audit_login_log | ix_audit_login_user_time | 普通 | user_id, occurred_at DESC | 登录历史 | 用户+时间 |
| audit_export_log | ix_audit_export_user_time | 普通 | user_id, exported_at DESC | 导出审计 | 导出人+时间 |
| audit_sensitive_access_log | ix_sensitive_access_object_time | 普通 | business_type, business_id, occurred_at DESC | 敏感对象访问追踪 | 对象+时间 |

除唯一约束、外键索引和上表索引外，不为低选择性字段机械建单列索引。中文名称模糊查询数据量上升后启用`pg_trgm`并创建GIN索引；上线前必须用真实SQL与`EXPLAIN (ANALYZE, BUFFERS)`验证。
