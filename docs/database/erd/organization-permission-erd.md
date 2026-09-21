# 组织与权限ER图

```mermaid
erDiagram
  organization_legal_entity ||--o{ organization_department : 组织部门
  organization_department o|--o{ organization_department : 上级部门
  organization_legal_entity ||--o{ organization_position : 定义岗位
  organization_legal_entity ||--o{ organization_work_site : 定义地点
  iam_user ||--o{ iam_user_groups : 授权
  auth_group ||--o{ iam_user_groups : 被授予
  iam_user_groups ||--o{ iam_user_group_scope : 限定公司
  auth_group ||--o{ auth_group_permissions : 拥有权限
  auth_permission ||--o{ auth_group_permissions : 权限点
  django_content_type ||--o{ auth_permission : 定义模型权限
  iam_user ||--o{ iam_user_user_permissions : 直接授权
  auth_permission ||--o{ iam_user_user_permissions : 被直接授予
  auth_group ||--|| iam_role_profile : 角色扩展
  auth_permission ||--|| iam_permission_policy : 策略扩展
  auth_group ||--o{ iam_data_scope : 限制数据
  iam_data_scope ||--o{ iam_data_scope_target : 自定义目标
  iam_user {
    bigint id PK
    varchar username UK
    boolean is_active
  }
  auth_group {
    bigint id PK
    varchar name
  }
  auth_permission {
    bigint id PK
    bigint content_type_id FK
    varchar codename UK
  }
  django_content_type {
    bigint id PK
    varchar app_label UK
    varchar model UK
  }
  iam_user_user_permissions {
    bigint id PK
    bigint user_id FK
    bigint permission_id FK
  }
  iam_permission_policy {
    bigint id PK
    bigint permission_id FK
    varchar code UK
    varchar resource_type
  }
  iam_data_scope {
    bigint id PK
    bigint role_id FK
    varchar resource_code
    varchar scope_type
  }
```
