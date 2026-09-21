# 表关系与业务约束

> **状态：已被2026-09-03范围收敛决策替代。** 本文件保留为历史设计草案，包含当前不建设的CRM、合同、财务、考勤等范围，不得据此创建Model或Migration；当前范围以[`docs/domain/scope.md`](../domain/scope.md)和ADR-0003为准。

默认建立物理外键并使用RESTRICT/PROTECT；纯日志、审计和多态资源是明确例外。核心跨表约束包括：员工编号按公司唯一且不可复用；当前主任职有效期不得重叠；项目编号按公司唯一；验收金额不得超过合同/分配额度；开票累计不得超过可开票余额；核销累计不得超过回款或应收余额；锁定薪资不得覆盖。

| 主表 | 子表 | 关系类型 | 外键字段 | 是否物理外键 | 删除策略 | 业务约束 |
| --- | --- | --- | --- | --- | --- | --- |
| iam_user | md_dict_type | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用主数据服务层 |
| iam_user | md_dict_type | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用主数据服务层 |
| md_dict_type | md_dict_item | 一对多 | dict_type_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用主数据服务层 |
| iam_user | md_dict_item | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用主数据服务层 |
| iam_user | md_dict_item | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用主数据服务层 |
| iam_user | sys_config | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用主数据服务层 |
| iam_user | sys_config | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用主数据服务层 |
| iam_user | organization_legal_entity | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用组织服务层 |
| iam_user | organization_legal_entity | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用组织服务层 |
| organization_legal_entity | organization_department | 一对多 | company_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用组织服务层 |
| organization_department | organization_department | 一对多 | parent_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用组织服务层 |
| iam_user | organization_department | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用组织服务层 |
| iam_user | organization_department | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用组织服务层 |
| organization_legal_entity | organization_position | 一对多 | company_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用组织服务层 |
| iam_user | organization_position | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用组织服务层 |
| iam_user | organization_position | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用组织服务层 |
| organization_legal_entity | organization_work_site | 一对多 | company_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用组织服务层 |
| iam_user | organization_work_site | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用组织服务层 |
| iam_user | organization_work_site | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用组织服务层 |
| integration_feishu_tenant | iam_feishu_identity | 一对多 | tenant_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用身份权限服务层 |
| iam_user | iam_feishu_identity | 一对多 | user_id | 是 | SET NULL | 允许为空；跨模块写入必须调用身份权限服务层 |
| hr_employment | iam_feishu_identity | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用身份权限服务层 |
| iam_user | iam_feishu_identity | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用身份权限服务层 |
| iam_user | iam_feishu_identity | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用身份权限服务层 |
| django_content_type | auth_permission | 一对多 | content_type_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用身份权限服务层 |
| auth_group | auth_group_permissions | 一对多 | group_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用身份权限服务层 |
| auth_permission | auth_group_permissions | 一对多 | permission_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用身份权限服务层 |
| auth_group | iam_role_profile | 一对一 | group_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用身份权限服务层 |
| iam_user | iam_role_profile | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用身份权限服务层 |
| iam_user | iam_role_profile | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用身份权限服务层 |
| auth_permission | iam_permission_policy | 一对一 | permission_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用身份权限服务层 |
| iam_user | iam_permission_policy | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用身份权限服务层 |
| iam_user | iam_permission_policy | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用身份权限服务层 |
| iam_user | iam_user_groups | 一对多 | user_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用身份权限服务层 |
| auth_group | iam_user_groups | 一对多 | group_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用身份权限服务层 |
| iam_user_groups | iam_user_group_scope | 一对多 | user_group_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用身份权限服务层 |
| organization_legal_entity | iam_user_group_scope | 一对多 | company_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用身份权限服务层 |
| iam_user | iam_user_group_scope | 一对多 | granted_by | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用身份权限服务层 |
| iam_user | iam_user_group_scope | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用身份权限服务层 |
| iam_user | iam_user_group_scope | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用身份权限服务层 |
| auth_group | iam_data_scope | 一对多 | group_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用身份权限服务层 |
| iam_user | iam_data_scope | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用身份权限服务层 |
| iam_user | iam_data_scope | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用身份权限服务层 |
| iam_data_scope | iam_data_scope_target | 一对多 | data_scope_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用身份权限服务层 |
| iam_user | iam_data_scope_target | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用身份权限服务层 |
| iam_user | iam_data_scope_target | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用身份权限服务层 |
| iam_user | hr_person | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_person | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| hr_person | hr_person_private | 一对一 | person_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_person_private | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_person_private | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| hr_person | hr_emergency_contact | 一对多 | person_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_emergency_contact | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_emergency_contact | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| hr_person | hr_employment | 一对多 | person_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| organization_legal_entity | hr_employment | 一对多 | company_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| organization_work_site | hr_employment | 一对多 | work_site_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_employment | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_employment | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| hr_employment | hr_assignment | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| organization_department | hr_assignment | 一对多 | department_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| organization_position | hr_assignment | 一对多 | position_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用人事服务层 |
| hr_employment | hr_assignment | 一对多 | manager_employment_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_assignment | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_assignment | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| hr_employment | hr_employment_type_history | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| hr_lifecycle_case | hr_employment_type_history | 一对多 | lifecycle_case_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_employment_type_history | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| hr_employment | hr_employment_contract | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| organization_legal_entity | hr_employment_contract | 一对多 | legal_entity_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| hr_document | hr_employment_contract | 一对多 | document_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_employment_contract | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_employment_contract | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| hr_employment | hr_probation | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| hr_lifecycle_case | hr_probation | 一对多 | lifecycle_case_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_probation | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_probation | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| hr_person | hr_education | 一对多 | person_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| hr_document | hr_education | 一对多 | document_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_education | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_education | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_skill_catalog | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_skill_catalog | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| hr_person | hr_person_skill | 一对多 | person_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| hr_skill_catalog | hr_person_skill | 一对多 | skill_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_person_skill | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_person_skill | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| hr_employment | hr_development_enrollment | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_development_enrollment | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_development_enrollment | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| hr_employment | hr_benefit_enrollment | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| organization_legal_entity | hr_benefit_enrollment | 一对多 | legal_entity_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_benefit_enrollment | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_benefit_enrollment | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| hr_person | payroll_bank_account | 一对多 | person_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用薪资服务层 |
| hr_document | payroll_bank_account | 一对多 | document_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用薪资服务层 |
| iam_user | payroll_bank_account | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用薪资服务层 |
| iam_user | payroll_bank_account | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用薪资服务层 |
| hr_person | hr_document | 一对多 | person_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用人事服务层 |
| hr_employment | hr_document | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用人事服务层 |
| file_object | hr_document | 一对一 | file_object_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_document | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_document | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| hr_employment | hr_recruitment_origin | 一对一 | employment_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_recruitment_origin | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_recruitment_origin | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| hr_employment | hr_lifecycle_case | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_lifecycle_case | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| iam_user | hr_lifecycle_case | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用人事服务层 |
| hr_lifecycle_case | hr_lifecycle_event | 一对多 | case_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| hr_employment | hr_lifecycle_event | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用人事服务层 |
| integration_inbox_event | hr_lifecycle_event | 一对多 | source_inbox_event_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用人事服务层 |
| organization_legal_entity | crm_customer | 一对多 | company_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用客户商机服务层 |
| iam_user | crm_customer | 一对多 | owner_user_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用客户商机服务层 |
| iam_user | crm_customer | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用客户商机服务层 |
| iam_user | crm_customer | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用客户商机服务层 |
| crm_customer | crm_customer_contact | 一对多 | customer_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用客户商机服务层 |
| iam_user | crm_customer_contact | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用客户商机服务层 |
| iam_user | crm_customer_contact | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用客户商机服务层 |
| organization_legal_entity | crm_opportunity | 一对多 | company_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用客户商机服务层 |
| crm_customer | crm_opportunity | 一对多 | customer_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用客户商机服务层 |
| iam_user | crm_opportunity | 一对多 | owner_user_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用客户商机服务层 |
| iam_user | crm_opportunity | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用客户商机服务层 |
| iam_user | crm_opportunity | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用客户商机服务层 |
| crm_opportunity | crm_opportunity_stage_history | 一对多 | opportunity_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用客户商机服务层 |
| iam_user | crm_opportunity_stage_history | 一对多 | changed_by | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用客户商机服务层 |
| organization_legal_entity | project_project | 一对多 | company_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用项目服务层 |
| crm_customer | project_project | 一对多 | customer_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用项目服务层 |
| crm_opportunity | project_project | 一对多 | opportunity_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用项目服务层 |
| iam_user | project_project | 一对多 | project_manager_user_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用项目服务层 |
| iam_user | project_project | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用项目服务层 |
| iam_user | project_project | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用项目服务层 |
| project_project | project_stage_gate | 一对多 | project_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用项目服务层 |
| iam_user | project_stage_gate | 一对多 | decided_by | 是 | SET NULL | 允许为空；跨模块写入必须调用项目服务层 |
| approval_instance | project_stage_gate | 一对多 | approval_instance_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用项目服务层 |
| iam_user | project_stage_gate | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用项目服务层 |
| iam_user | project_stage_gate | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用项目服务层 |
| project_project | project_status_history | 一对多 | project_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用项目服务层 |
| iam_user | project_status_history | 一对多 | changed_by | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用项目服务层 |
| project_project | project_member | 一对多 | project_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用项目服务层 |
| hr_employment | project_member | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用项目服务层 |
| iam_user | project_member | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用项目服务层 |
| iam_user | project_member | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用项目服务层 |
| project_project | project_milestone | 一对多 | project_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用项目服务层 |
| iam_user | project_milestone | 一对多 | owner_user_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用项目服务层 |
| iam_user | project_milestone | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用项目服务层 |
| iam_user | project_milestone | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用项目服务层 |
| project_project | project_risk_issue | 一对多 | project_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用项目服务层 |
| iam_user | project_risk_issue | 一对多 | owner_user_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用项目服务层 |
| iam_user | project_risk_issue | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用项目服务层 |
| iam_user | project_risk_issue | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用项目服务层 |
| project_project | project_worklog | 一对多 | project_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用项目服务层 |
| hr_employment | project_worklog | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用项目服务层 |
| approval_instance | project_worklog | 一对多 | approval_instance_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用项目服务层 |
| iam_user | project_worklog | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用项目服务层 |
| iam_user | project_worklog | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用项目服务层 |
| organization_legal_entity | time_shift | 一对多 | company_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用考勤工时服务层 |
| iam_user | time_shift | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用考勤工时服务层 |
| iam_user | time_shift | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用考勤工时服务层 |
| hr_employment | time_employee_shift_assignment | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用考勤工时服务层 |
| time_shift | time_employee_shift_assignment | 一对多 | shift_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用考勤工时服务层 |
| iam_user | time_employee_shift_assignment | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用考勤工时服务层 |
| iam_user | time_employee_shift_assignment | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用考勤工时服务层 |
| integration_sync_batch | time_punch_raw | 一对多 | sync_batch_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用考勤工时服务层 |
| hr_employment | time_punch_raw | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用考勤工时服务层 |
| integration_feishu_tenant | time_punch_raw | 一对多 | tenant_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用考勤工时服务层 |
| hr_employment | time_leave_record | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用考勤工时服务层 |
| approval_instance | time_leave_record | 一对多 | approval_instance_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用考勤工时服务层 |
| iam_user | time_leave_record | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用考勤工时服务层 |
| iam_user | time_leave_record | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用考勤工时服务层 |
| hr_employment | time_overtime_record | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用考勤工时服务层 |
| approval_instance | time_overtime_record | 一对多 | approval_instance_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用考勤工时服务层 |
| iam_user | time_overtime_record | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用考勤工时服务层 |
| iam_user | time_overtime_record | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用考勤工时服务层 |
| hr_employment | time_correction_record | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用考勤工时服务层 |
| approval_instance | time_correction_record | 一对多 | approval_instance_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用考勤工时服务层 |
| iam_user | time_correction_record | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用考勤工时服务层 |
| iam_user | time_correction_record | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用考勤工时服务层 |
| hr_employment | time_daily_result | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用考勤工时服务层 |
| time_shift | time_daily_result | 一对多 | shift_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用考勤工时服务层 |
| iam_user | time_daily_result | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用考勤工时服务层 |
| iam_user | time_daily_result | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用考勤工时服务层 |
| time_daily_result | time_exception | 一对多 | daily_result_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用考勤工时服务层 |
| iam_user | time_exception | 一对多 | resolved_by | 是 | SET NULL | 允许为空；跨模块写入必须调用考勤工时服务层 |
| iam_user | time_exception | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用考勤工时服务层 |
| iam_user | time_exception | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用考勤工时服务层 |
| time_daily_result | time_manual_adjustment | 一对多 | daily_result_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用考勤工时服务层 |
| iam_user | time_manual_adjustment | 一对多 | adjusted_by | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用考勤工时服务层 |
| approval_instance | time_manual_adjustment | 一对多 | approval_instance_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用考勤工时服务层 |
| hr_employment | time_monthly_summary | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用考勤工时服务层 |
| iam_user | time_monthly_summary | 一对多 | locked_by | 是 | SET NULL | 允许为空；跨模块写入必须调用考勤工时服务层 |
| iam_user | time_monthly_summary | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用考勤工时服务层 |
| iam_user | time_monthly_summary | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用考勤工时服务层 |
| organization_legal_entity | payroll_plan | 一对多 | company_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用薪资服务层 |
| iam_user | payroll_plan | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用薪资服务层 |
| iam_user | payroll_plan | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用薪资服务层 |
| iam_user | payroll_item | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用薪资服务层 |
| iam_user | payroll_item | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用薪资服务层 |
| payroll_plan | payroll_plan_item | 一对多 | plan_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用薪资服务层 |
| payroll_item | payroll_plan_item | 一对多 | item_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用薪资服务层 |
| iam_user | payroll_plan_item | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用薪资服务层 |
| iam_user | payroll_plan_item | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用薪资服务层 |
| hr_employment | payroll_employee_config | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用薪资服务层 |
| payroll_plan | payroll_employee_config | 一对多 | plan_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用薪资服务层 |
| iam_user | payroll_employee_config | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用薪资服务层 |
| iam_user | payroll_employee_config | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用薪资服务层 |
| payroll_employee_config | payroll_employee_item | 一对多 | employee_config_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用薪资服务层 |
| payroll_item | payroll_employee_item | 一对多 | item_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用薪资服务层 |
| iam_user | payroll_employee_item | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用薪资服务层 |
| iam_user | payroll_employee_item | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用薪资服务层 |
| organization_legal_entity | payroll_period | 一对多 | company_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用薪资服务层 |
| iam_user | payroll_period | 一对多 | locked_by | 是 | SET NULL | 允许为空；跨模块写入必须调用薪资服务层 |
| iam_user | payroll_period | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用薪资服务层 |
| iam_user | payroll_period | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用薪资服务层 |
| payroll_period | payroll_batch | 一对多 | period_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用薪资服务层 |
| approval_instance | payroll_batch | 一对多 | approval_instance_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用薪资服务层 |
| iam_user | payroll_batch | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用薪资服务层 |
| iam_user | payroll_batch | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用薪资服务层 |
| payroll_batch | payroll_payslip | 一对多 | batch_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用薪资服务层 |
| hr_employment | payroll_payslip | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用薪资服务层 |
| time_monthly_summary | payroll_payslip | 一对多 | attendance_summary_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用薪资服务层 |
| iam_user | payroll_payslip | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用薪资服务层 |
| iam_user | payroll_payslip | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用薪资服务层 |
| payroll_payslip | payroll_payslip_item | 一对多 | payslip_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用薪资服务层 |
| payroll_item | payroll_payslip_item | 一对多 | item_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用薪资服务层 |
| hr_employment | payroll_adjustment | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用薪资服务层 |
| payroll_period | payroll_adjustment | 一对多 | period_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用薪资服务层 |
| payroll_item | payroll_adjustment | 一对多 | item_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用薪资服务层 |
| approval_instance | payroll_adjustment | 一对多 | approval_instance_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用薪资服务层 |
| iam_user | payroll_adjustment | 一对多 | created_by | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用薪资服务层 |
| organization_legal_entity | contract_contract | 一对多 | company_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| crm_customer | contract_contract | 一对多 | customer_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | contract_contract | 一对多 | owner_user_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | contract_contract | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | contract_contract | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用合同财务服务层 |
| contract_contract | contract_revision | 一对多 | contract_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| file_object | contract_revision | 一对多 | file_object_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | contract_revision | 一对多 | approved_by | 是 | SET NULL | 允许为空；跨模块写入必须调用合同财务服务层 |
| contract_contract | contract_project_link | 一对多 | contract_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| project_project | contract_project_link | 一对多 | project_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | contract_project_link | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | contract_project_link | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用合同财务服务层 |
| project_project | acceptance_acceptance | 一对多 | project_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| contract_contract | acceptance_acceptance | 一对多 | contract_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| contract_revision | acceptance_acceptance | 一对多 | contract_revision_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用合同财务服务层 |
| crm_customer_contact | acceptance_acceptance | 一对多 | customer_contact_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用合同财务服务层 |
| approval_instance | acceptance_acceptance | 一对多 | approval_instance_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | acceptance_acceptance | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | acceptance_acceptance | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用合同财务服务层 |
| acceptance_acceptance | acceptance_item | 一对多 | acceptance_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | acceptance_item | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | acceptance_item | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用合同财务服务层 |
| acceptance_acceptance | finance_invoice_application | 一对多 | acceptance_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| project_project | finance_invoice_application | 一对多 | project_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| contract_contract | finance_invoice_application | 一对多 | contract_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | finance_invoice_application | 一对多 | applicant_user_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| approval_instance | finance_invoice_application | 一对多 | approval_instance_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | finance_invoice_application | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | finance_invoice_application | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用合同财务服务层 |
| finance_invoice_application | finance_invoice | 一对多 | invoice_application_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用合同财务服务层 |
| finance_invoice | finance_invoice | 一对多 | original_invoice_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用合同财务服务层 |
| file_object | finance_invoice | 一对多 | file_object_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | finance_invoice | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | finance_invoice | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用合同财务服务层 |
| project_project | finance_receivable | 一对多 | project_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| contract_contract | finance_receivable | 一对多 | contract_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| acceptance_acceptance | finance_receivable | 一对多 | acceptance_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用合同财务服务层 |
| finance_invoice | finance_receivable | 一对多 | invoice_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | finance_receivable | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | finance_receivable | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用合同财务服务层 |
| organization_legal_entity | finance_receipt | 一对多 | company_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| crm_customer | finance_receipt | 一对多 | customer_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | finance_receipt | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | finance_receipt | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用合同财务服务层 |
| finance_receipt | finance_receipt_allocation | 一对多 | receipt_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| finance_receivable | finance_receipt_allocation | 一对多 | receivable_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | finance_receipt_allocation | 一对多 | allocated_by | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | finance_receipt_allocation | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | finance_receipt_allocation | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用合同财务服务层 |
| finance_financial_adjustment | finance_financial_adjustment | 一对多 | source_adjustment_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用合同财务服务层 |
| approval_instance | finance_financial_adjustment | 一对多 | approval_instance_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | finance_financial_adjustment | 一对多 | created_by | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用合同财务服务层 |
| iam_user | approval_definition | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用审批服务层 |
| iam_user | approval_definition | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用审批服务层 |
| approval_definition | approval_definition_version | 一对多 | definition_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用审批服务层 |
| iam_user | approval_definition_version | 一对多 | published_by | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用审批服务层 |
| approval_definition_version | approval_instance | 一对多 | definition_version_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用审批服务层 |
| iam_user | approval_instance | 一对多 | applicant_user_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用审批服务层 |
| iam_user | approval_instance | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用审批服务层 |
| iam_user | approval_instance | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用审批服务层 |
| approval_instance | approval_task | 一对多 | instance_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用审批服务层 |
| iam_user | approval_task | 一对多 | assignee_user_id | 是 | SET NULL | 允许为空；跨模块写入必须调用审批服务层 |
| auth_group | approval_task | 一对多 | assignee_group_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用审批服务层 |
| iam_user | approval_task | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用审批服务层 |
| iam_user | approval_task | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用审批服务层 |
| approval_instance | approval_action | 一对多 | instance_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用审批服务层 |
| approval_task | approval_action | 一对多 | task_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用审批服务层 |
| iam_user | approval_action | 一对多 | operator_user_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用审批服务层 |
| iam_user | file_object | 一对多 | uploaded_by | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用文件服务层 |
| file_object | business_attachment | 一对多 | file_object_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用文件服务层 |
| iam_user | business_attachment | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用文件服务层 |
| iam_user | business_attachment | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用文件服务层 |
| iam_user | notification_message | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用通知服务层 |
| iam_user | notification_message | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用通知服务层 |
| notification_message | notification_delivery | 一对多 | message_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用通知服务层 |
| iam_user | notification_delivery | 一对多 | recipient_user_id | 是 | SET NULL | 允许为空；跨模块写入必须调用通知服务层 |
| organization_legal_entity | integration_feishu_tenant | 一对多 | default_company_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用飞书集成服务层 |
| iam_user | integration_feishu_tenant | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用飞书集成服务层 |
| iam_user | integration_feishu_tenant | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用飞书集成服务层 |
| integration_feishu_tenant | integration_inbox_event | 一对多 | tenant_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用飞书集成服务层 |
| hr_person | integration_source_record | 一对多 | person_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用飞书集成服务层 |
| hr_employment | integration_source_record | 一对多 | employment_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用飞书集成服务层 |
| iam_user | integration_source_record | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用飞书集成服务层 |
| iam_user | integration_source_record | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用飞书集成服务层 |
| integration_feishu_tenant | integration_sync_batch | 一对多 | tenant_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用飞书集成服务层 |
| iam_user | integration_sync_batch | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用飞书集成服务层 |
| iam_user | integration_sync_batch | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用飞书集成服务层 |
| integration_sync_batch | integration_sync_record | 一对多 | batch_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用飞书集成服务层 |
| iam_user | integration_sync_record | 一对多 | created_by | 是 | SET NULL | 允许为空；跨模块写入必须调用飞书集成服务层 |
| iam_user | integration_sync_record | 一对多 | updated_by | 是 | SET NULL | 允许为空；跨模块写入必须调用飞书集成服务层 |
| integration_sync_batch | integration_sync_failure | 一对多 | batch_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用飞书集成服务层 |
| integration_sync_record | integration_sync_failure | 一对多 | sync_record_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用飞书集成服务层 |
| integration_sync_failure | integration_retry_record | 一对多 | failure_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用飞书集成服务层 |
| iam_user | audit_operation_log | 一对多 | actor_user_id | 是 | SET NULL | 允许为空；跨模块写入必须调用审计服务层 |
| audit_operation_log | audit_data_change_log | 一对多 | operation_log_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用审计服务层 |
| iam_user | audit_data_change_log | 一对多 | changed_by | 是 | SET NULL | 允许为空；跨模块写入必须调用审计服务层 |
| iam_user | audit_login_log | 一对多 | user_id | 是 | SET NULL | 允许为空；跨模块写入必须调用审计服务层 |
| iam_user | audit_export_log | 一对多 | user_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用审计服务层 |
| file_object | audit_export_log | 一对多 | file_object_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用审计服务层 |
| approval_instance | audit_export_log | 一对多 | approval_instance_id | 是 | RESTRICT/PROTECT | 允许为空；跨模块写入必须调用审计服务层 |
| iam_user | audit_sensitive_access_log | 一对多 | user_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用审计服务层 |
| iam_user | iam_user_user_permissions | 一对多 | user_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用身份权限服务层 |
| auth_permission | iam_user_user_permissions | 一对多 | permission_id | 是 | RESTRICT/PROTECT | 不允许为空；跨模块写入必须调用身份权限服务层 |
| 多态业务对象 | business_attachment | 一对多 | business_type+business_id | 否 | 应用层RESTRICT | 附件服务校验对象存在和查看权限 |
| 多态业务对象 | approval_instance | 一对多 | business_type+business_id | 否 | 应用层RESTRICT | 审批完成后仅调用领域服务变更状态 |
| 多态业务对象 | audit_* | 一对多 | business_type+business_id | 否 | 禁止删除 | 审计记录不可反向依赖业务表 |
