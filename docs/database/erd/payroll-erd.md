# 薪资管理ER图

```mermaid
erDiagram
  payroll_plan ||--o{ payroll_plan_item : 包含
  payroll_item ||--o{ payroll_plan_item : 定义
  hr_employment ||--o{ payroll_employee_config : 适用
  payroll_plan ||--o{ payroll_employee_config : 使用
  payroll_employee_config ||--o{ payroll_employee_item : 配置
  payroll_period ||--o{ payroll_batch : 计算批次
  payroll_batch ||--o{ payroll_payslip : 生成
  hr_employment ||--o{ payroll_payslip : 对应员工
  time_monthly_summary o|--o{ payroll_payslip : 考勤输入
  payroll_payslip ||--o{ payroll_payslip_item : 项目明细
  payroll_item ||--o{ payroll_payslip_item : 项目快照
  payroll_period ||--o{ payroll_adjustment : 调整
  payroll_payslip {
    bigint id PK
    bigint batch_id FK
    uuid employment_id FK
    integer revision_no UK
    decimal net_amount
    varchar status
  }
```
