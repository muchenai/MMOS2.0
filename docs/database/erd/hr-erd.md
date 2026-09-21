# 人事管理ER图

```mermaid
erDiagram
  hr_person ||--|| hr_person_private : 隔离隐私
  hr_person ||--o{ hr_employment : 建立任职
  organization_legal_entity ||--o{ hr_employment : 雇佣主体
  hr_employment ||--o{ hr_assignment : 组织履历
  organization_department ||--o{ hr_assignment : 所属部门
  organization_position o|--o{ hr_assignment : 担任岗位
  hr_employment ||--o{ hr_employment_type_history : 类型历史
  hr_employment ||--o{ hr_employment_contract : 劳动合同
  hr_employment ||--o{ hr_probation : 试用转正
  hr_employment ||--o{ hr_lifecycle_case : 生命周期单据
  hr_lifecycle_case ||--o{ hr_lifecycle_event : 状态事件
  integration_inbox_event o|--o{ hr_lifecycle_event : 建议来源追溯_待确认
  hr_person {
    uuid id PK
    varchar legal_name
    varchar person_status
  }
  hr_employment {
    uuid id PK
    uuid person_id FK
    uuid company_id FK
    varchar employee_no UK
    varchar employment_type
    varchar employment_status
  }
  hr_lifecycle_event {
    uuid id PK
    uuid case_id FK
    uuid employment_id FK
    uuid source_inbox_event_id FK
  }
```
