# 全局核心ER图

```mermaid
erDiagram
  organization_legal_entity ||--o{ organization_department : 包含
  organization_department ||--o{ hr_assignment : 分配
  hr_person ||--o{ hr_employment : 建立任职
  hr_employment ||--o{ iam_feishu_identity : 绑定飞书
  iam_user ||--o{ iam_feishu_identity : 获得登录主体
  iam_user ||--o{ iam_user_groups : 授予
  auth_group ||--o{ iam_user_groups : 分配
  iam_user_groups ||--o{ iam_user_group_scope : 限定公司
  auth_group ||--o{ auth_group_permissions : 拥有
  auth_permission ||--o{ auth_group_permissions : 定义
  crm_customer ||--o{ crm_opportunity : 产生
  crm_opportunity o|--o{ project_project : 转化
  crm_customer ||--o{ project_project : 委托
  project_project ||--o{ project_member : 配置
  hr_employment ||--o{ project_member : 参与
  project_project }o--o{ contract_contract : 关联
  contract_contract ||--o{ acceptance_acceptance : 分批验收
  acceptance_acceptance ||--o{ finance_invoice_application : 分次申请开票
  finance_invoice_application ||--o{ finance_invoice : 形成
  finance_invoice o|--o{ finance_receivable : 形成
  finance_receipt ||--o{ finance_receipt_allocation : 核销
  finance_receivable ||--o{ finance_receipt_allocation : 被核销
  hr_employment ||--o{ time_daily_result : 产生考勤
  time_monthly_summary o|--o{ payroll_payslip : 作为输入
  hr_employment ||--o{ payroll_payslip : 生成工资单
  file_object ||--o{ business_attachment : 绑定业务
  iam_user ||--o{ audit_operation_log : 执行操作
```
