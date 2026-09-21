# 客户、商机与项目ER图

```mermaid
erDiagram
  crm_customer ||--o{ crm_customer_contact : 联系人
  crm_customer ||--o{ crm_opportunity : 商机
  crm_opportunity ||--o{ crm_opportunity_stage_history : 阶段历史
  crm_opportunity o|--o{ project_project : 转项目
  crm_customer ||--o{ project_project : 客户项目
  project_project ||--o{ project_stage_gate : 阶段门
  project_project ||--o{ project_status_history : 状态历史
  project_project ||--o{ project_member : 成员
  hr_employment ||--o{ project_member : 参与
  project_project ||--o{ project_milestone : 里程碑
  project_project ||--o{ project_risk_issue : 风险问题
  project_project ||--o{ project_worklog : 工时
  project_project {
    bigint id PK
    uuid company_id FK
    varchar project_code UK
    bigint customer_id FK
    varchar status
    varchar current_gate
  }
```
