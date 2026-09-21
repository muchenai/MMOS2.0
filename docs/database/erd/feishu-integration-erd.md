# 飞书集成ER图

```mermaid
erDiagram
  integration_feishu_tenant ||--o{ iam_feishu_identity : 租户身份
  iam_user o|--o{ iam_feishu_identity : 登录绑定
  hr_employment o|--o{ iam_feishu_identity : 员工绑定
  integration_feishu_tenant ||--o{ integration_sync_batch : 同步任务
  integration_sync_batch ||--o{ integration_sync_record : 逐条结果
  integration_sync_batch ||--o{ integration_sync_failure : 失败隔离
  integration_sync_record o|--o{ integration_sync_failure : 对应失败
  integration_sync_failure ||--o{ integration_retry_record : 有限重试
  hr_person o|--o{ integration_source_record : 来源绑定
  hr_employment o|--o{ integration_source_record : 来源绑定
  integration_inbox_event o|--o{ hr_lifecycle_event : 建议追溯_待确认
  iam_feishu_identity {
    uuid id PK
    bigint tenant_id FK
    bigint user_id FK
    uuid employment_id FK
    varchar open_id UK
    varchar union_id
    varchar feishu_user_id
  }
```
