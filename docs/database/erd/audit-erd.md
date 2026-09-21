# 日志审计ER图

```mermaid
erDiagram
  iam_user o|--o{ audit_operation_log : 操作
  audit_operation_log o|--o{ audit_data_change_log : 变更明细
  iam_user o|--o{ audit_login_log : 登录
  iam_user ||--o{ audit_export_log : 导出
  iam_user ||--o{ audit_sensitive_access_log : 敏感访问
  file_object o|--o{ audit_export_log : 导出文件
  approval_instance o|--o{ audit_export_log : 导出审批
  audit_operation_log {
    bigint id PK
    uuid request_id
    bigint actor_user_id FK
    varchar action
    varchar business_type
    varchar business_id
    timestamptz occurred_at
  }
```
